"""Profit maximization under non-negotiable enterprise price constraints."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from scipy.optimize import minimize_scalar

DEFAULT_ENDINGS = {"INR": (9, 49, 99), "USD": (0.95, 0.99)}


def psychological_candidates(
    price: float, currency: str = "INR", endings: Sequence[float] | None = None
) -> list[float]:
    endings = tuple(
        endings if endings is not None else DEFAULT_ENDINGS.get(currency.upper(), (0.95, 0.99))
    )
    if endings and all(float(ending).is_integer() and 0 <= ending <= 99 for ending in endings):
        hundred = math.floor(price / 100) * 100
        return sorted(
            {
                float(hundred + 100 * offset + int(ending))
                for offset in range(-2, 3)
                for ending in endings
            }
        )
    whole = math.floor(price)
    return sorted(
        {round(whole + offset + ending, 2) for offset in range(-2, 3) for ending in endings}
    )


def optimize_constrained_price(
    *,
    current_price: float,
    unit_cost: float,
    competitor_price: float | None,
    baseline_log_demand: float,
    elasticity: float,
    inventory: int,
    holding_cost_rate: float = 0.2,
    max_daily_delta: float = 0.05,
    map_price: float = 0.0,
    min_margin: float = 0.10,
    max_premium_pct: float = 0.30,
    currency: str = "INR",
    endings: Sequence[float] | None = None,
    log_demand_bounds: tuple[float, float] | None = None,
) -> dict:
    if current_price <= 0 or unit_cost < 0 or inventory <= 0:
        raise ValueError(
            "current price and inventory must be positive; unit cost cannot be negative"
        )
    daily_min = current_price * (1 - max_daily_delta)
    daily_max = current_price * (1 + max_daily_delta)
    margin_floor = max(float(map_price), unit_cost * (1 + min_margin))
    competitor_ceiling = None
    if competitor_price is not None and math.isfinite(competitor_price) and competitor_price > 0:
        competitor_ceiling = competitor_price * (1 + max_premium_pct)
    lower = max(daily_min, margin_floor)
    upper = min(daily_max, competitor_ceiling) if competitor_ceiling is not None else daily_max
    guardrail_conflict = lower > upper + 1e-9

    def evaluate(price):
        log_demand = baseline_log_demand + elasticity * np.log(price)
        if log_demand_bounds is not None:
            log_demand = float(np.clip(log_demand, *log_demand_bounds))
        demand = max(0.0, float(np.expm1(log_demand)))
        sales = min(float(inventory), demand)
        unsold = max(0.0, float(inventory) - demand)
        profit = (price - unit_cost) * sales - unsold * (unit_cost * holding_cost_rate)
        revenue = price * sales
        return demand, revenue, profit

    def maximize_profit(search_lower: float, search_upper: float) -> float:
        if search_upper - search_lower <= 1e-9:
            return search_lower
        result = minimize_scalar(
            lambda p: -evaluate(p)[2],
            method="bounded",
            bounds=(search_lower, search_upper),
            options={"xatol": 0.001, "maxiter": 500},
        )
        candidates = [
            search_lower,
            float(np.clip(result.x, search_lower, search_upper)),
            search_upper,
        ]
        return float(max(candidates, key=lambda p: evaluate(p)[2]))

    unconstrained_min = max(0.01, current_price * 0.5)
    unconstrained_max = current_price * 1.5
    unconstrained_optimal = maximize_profit(unconstrained_min, unconstrained_max)
    if guardrail_conflict:
        # Preserve MAP and minimum margin even when that requires a one-day cap exception.
        continuous = margin_floor
        optimal_price = math.ceil((margin_floor - 1e-10) * 100) / 100
        rounding_status = "SKIPPED_GUARDRAIL_CONFLICT_SAFETY_FLOOR"
        binding = "GUARDRAIL_CONFLICT"
        warning = "GUARDRAIL_CONFLICT: Minimum margin floor exceeds daily delta cap"
    else:
        continuous = maximize_profit(lower, upper)
        bounded_endings = [
            p
            for p in psychological_candidates(continuous, currency, endings)
            if lower - 1e-8 <= p <= upper + 1e-8
        ]
        if not bounded_endings:
            # When price caps leave no valid charm ending, preserve exact enterprise bounds.
            optimal_price = min(
                max(round(continuous, 2), math.ceil(lower * 100) / 100),
                math.floor(upper * 100) / 100,
            )
            rounding_status = "SKIPPED_NO_VALID_ENDING_WITHIN_GUARDRAILS"
        else:
            optimal_price = min(bounded_endings, key=lambda p: (abs(p - continuous), p))
            rounding_status = "SNAPPED_TO_CONFIGURED_ENDING"

        tolerance = max(0.011, (upper - lower) * 0.002)
        if continuous < margin_floor - tolerance and margin_floor >= daily_min - tolerance:
            binding = "MAP_FLOOR"
        elif (
            competitor_ceiling is not None
            and continuous > competitor_ceiling + tolerance
            and competitor_ceiling <= daily_max + tolerance
        ):
            binding = "COMPETITOR_CEILING"
        elif continuous < daily_min - tolerance or continuous > daily_max + tolerance:
            binding = "DAILY_DELTA_CAP"
        elif abs(continuous - margin_floor) <= tolerance and margin_floor > daily_min + tolerance:
            binding = "MAP_FLOOR"
        elif (
            competitor_ceiling is not None
            and abs(continuous - competitor_ceiling) <= tolerance
            and competitor_ceiling < daily_max - tolerance
        ):
            binding = "COMPETITOR_CEILING"
        elif abs(continuous - daily_min) <= tolerance or abs(continuous - daily_max) <= tolerance:
            binding = "DAILY_DELTA_CAP"
        else:
            binding = "UNCONSTRAINED"

        warning = None
    if not guardrail_conflict and not (daily_min - 1e-8 <= optimal_price <= daily_max + 1e-8):
        raise AssertionError("Rounded recommendation violated daily delta cap")
    if optimal_price + 1e-8 < margin_floor or (
        not guardrail_conflict
        and (competitor_ceiling is not None and optimal_price > competitor_ceiling + 1e-8)
    ):
        raise AssertionError("Rounded recommendation violated margin/MAP/competitor guardrails")

    demand, revenue, profit = evaluate(optimal_price)
    current_demand, current_revenue, current_profit = evaluate(current_price)
    return {
        "optimal_price": round(optimal_price, 2),
        "optimal_predicted_demand": round(demand, 2),
        "optimal_predicted_revenue": round(revenue, 2),
        "optimal_predicted_profit": round(profit, 2),
        "unconstrained_optimal_price": round(unconstrained_optimal, 2),
        "current_predicted_demand": round(current_demand, 2),
        "current_predicted_revenue": round(current_revenue, 2),
        "current_predicted_profit": round(current_profit, 2),
        "guardrail_audit": {
            "binding_constraint": binding,
            "daily_delta_min": round(daily_min, 2),
            "daily_delta_max": round(daily_max, 2),
            "margin_floor": round(margin_floor, 2),
            "map_price": round(float(map_price), 2),
            "competitor_ceiling": round(competitor_ceiling, 2)
            if competitor_ceiling is not None
            else None,
            "feasible_min": round(lower, 2),
            "feasible_max": round(upper, 2),
            "max_daily_delta": max_daily_delta,
            "min_margin": min_margin,
            "max_premium_pct": max_premium_pct,
            "currency": currency.upper(),
            "rounding_ending": round(optimal_price - math.floor(optimal_price), 2),
            "rounding_status": rounding_status,
            "guardrail_conflict": guardrail_conflict,
            "warning": warning,
            "guardrail_warning": warning,
            "unconstrained_search_min": round(unconstrained_min, 2),
            "unconstrained_search_max": round(unconstrained_max, 2),
        },
    }
