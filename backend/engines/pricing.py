import logging

import numpy as np
import pandas as pd

from app.services.econometrics import estimate_causal_elasticity
from app.services.pricing_optimizer import optimize_constrained_price
from backend.config import settings

SKU_COSTS = {"SKU_001": 10.00, "SKU_002": 8.00, "SKU_003": 5.00, "SKU_004": 25.00, "SKU_005": 9.00}
logger = logging.getLogger(__name__)


def filter_by_period(df: pd.DataFrame, period: str) -> pd.DataFrame:
    frame = df.copy()
    timestamp_col = "Timestamp" if "Timestamp" in frame else "timestamp"
    frame["_timestamp_dt"] = pd.to_datetime(frame[timestamp_col], utc=True)
    max_date = frame["_timestamp_dt"].max()
    if period == "Last 7 Days":
        frame = frame[frame["_timestamp_dt"] >= max_date - pd.Timedelta(days=7)]
    elif period == "Last 30 Days":
        frame = frame[frame["_timestamp_dt"] >= max_date - pd.Timedelta(days=30)]
    return frame.drop(columns=["_timestamp_dt"])


def _add_wholesale_costs(frame: pd.DataFrame, sku_col: str | None = None) -> pd.DataFrame:
    frame = frame.copy()
    sku_col = sku_col or ("SKU_ID" if "SKU_ID" in frame else "sku_id")
    column = (
        "Wholesale_Cost"
        if "Wholesale_Cost" in frame
        else "wholesale_cost"
        if "wholesale_cost" in frame
        else None
    )
    if column is None:
        frame["Wholesale_Cost"] = frame[sku_col].map(SKU_COSTS).fillna(6.0)
    else:
        fallback = frame[sku_col].map(SKU_COSTS).fillna(6.0)
        frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0)
        frame[column] = frame[column].where(frame[column] > 0, fallback)
    return frame


def optimize_pricing(
    source,
    sku_id: str,
    inventory: int = 250,
    holding_cost_rate: float = 0.2,
    period: str = "Last Quarter",
    category_frame: pd.DataFrame | None = None,
    max_daily_delta: float | None = None,
    map_price: float | None = None,
    min_margin: float | None = None,
    max_premium_pct: float | None = None,
    currency: str | None = None,
    currency_endings: tuple[float, ...] | None = None,
):
    """Estimate causal log-log elasticity, then optimize inside enforceable price bounds."""
    frame = source.copy() if isinstance(source, pd.DataFrame) else pd.read_parquet(source)
    sku_col = "SKU_ID" if "SKU_ID" in frame else "sku_id"
    frame = _add_wholesale_costs(frame, sku_col)
    category_source = category_frame.copy() if category_frame is not None else frame.copy()
    category_sku_col = "SKU_ID" if "SKU_ID" in category_source else "sku_id"
    category = _add_wholesale_costs(category_source, category_sku_col)
    df_sku = frame[frame[sku_col] == sku_id].copy()
    df_sku = filter_by_period(df_sku, period)
    category = filter_by_period(category, period)
    if len(df_sku) < 5:
        raise ValueError(
            f"Insufficient transaction data in selected period {period} (found {len(df_sku)} records) for SKU: {sku_id}"
        )

    estimate = estimate_causal_elasticity(df_sku, category_frame=category)
    logger.info(
        "Causal elasticity estimate sku=%s method=%s f_stat=%.3f elasticity=%.4f ci=[%.4f, %.4f] n=%d",
        sku_id,
        estimate.estimation_method,
        estimate.first_stage_f_stat,
        estimate.elasticity,
        estimate.ci_low,
        estimate.ci_high,
        estimate.n_observations,
    )
    timestamp_col = "Timestamp" if "Timestamp" in df_sku else "timestamp"
    df_sku = df_sku.sort_values(timestamp_col)
    latest = df_sku.iloc[-1]
    current_price = float(latest.get("Price", latest.get("unit_price")))
    competitor_price = float(latest.get("Competitor_Price", latest.get("competitor_price")))
    cost_field = "Wholesale_Cost" if "Wholesale_Cost" in df_sku else "wholesale_cost"
    unit_cost = float(latest[cost_field])
    if unit_cost <= 0:
        unit_cost = SKU_COSTS.get(sku_id, 6.0)

    current_log_demand = estimate.predict_log_demand(current_price)
    baseline_log = current_log_demand - estimate.elasticity * np.log(current_price)
    guards = optimize_constrained_price(
        current_price=current_price,
        unit_cost=unit_cost,
        competitor_price=competitor_price,
        baseline_log_demand=baseline_log,
        elasticity=estimate.elasticity,
        inventory=inventory,
        holding_cost_rate=holding_cost_rate,
        max_daily_delta=settings.max_daily_delta if max_daily_delta is None else max_daily_delta,
        map_price=settings.map_prices.get(sku_id, 0.0) if map_price is None else map_price,
        min_margin=settings.min_margin if min_margin is None else min_margin,
        max_premium_pct=settings.max_premium_pct if max_premium_pct is None else max_premium_pct,
        currency=currency or settings.pricing_currency,
        endings=currency_endings
        or settings.pricing_currency_endings.get((currency or settings.pricing_currency).upper()),
        log_demand_bounds=(estimate.log_demand_min, estimate.log_demand_max),
    )

    optimal_price = guards["optimal_price"]
    low, high = guards["guardrail_audit"]["feasible_min"], guards["guardrail_audit"]["feasible_max"]
    if guards["guardrail_audit"]["guardrail_conflict"]:
        low = min(
            current_price,
            guards["guardrail_audit"]["margin_floor"],
            guards["unconstrained_optimal_price"],
        )
        high = max(
            current_price,
            guards["guardrail_audit"]["margin_floor"],
            guards["unconstrained_optimal_price"],
        )
    # Dense display curve over the feasible interval; the chosen rounded point is always included.
    prices = np.round(np.linspace(low, high, num=201), 2).tolist()
    prices = sorted(
        set(prices + [optimal_price, current_price, guards["unconstrained_optimal_price"]])
    )
    curve = []
    for price in prices:
        log_demand = baseline_log + estimate.elasticity * np.log(price)
        log_demand = float(np.clip(log_demand, estimate.log_demand_min, estimate.log_demand_max))
        demand = max(0.0, float(np.expm1(log_demand)))
        sales = min(float(inventory), demand)
        unsold = max(0.0, float(inventory) - demand)
        revenue = price * sales
        profit = (price - unit_cost) * sales - unsold * (unit_cost * holding_cost_rate)
        curve.append(
            {
                "price": float(price),
                "predicted_demand": round(demand, 2),
                "predicted_revenue": round(revenue, 2),
                "predicted_profit": round(profit, 2),
            }
        )

    metric = guards
    uplift = metric["optimal_predicted_profit"] - metric["current_predicted_profit"]
    uplift_pct = (
        uplift / metric["current_predicted_profit"] * 100
        if metric["current_predicted_profit"] > 0
        else 0.0
    )
    coef = estimate.coefficients
    coefs = {
        "beta_0": round(coef.get("const", 0.0), 4),
        "beta_1": round(estimate.elasticity, 4),
        "beta_2": round(coef.get("ln_competitor_price", 0.0), 4),
        "beta_3": round(coef.get("promo_flag", 0.0), 4),
        "beta_temp": round(coef.get("temperature", 0.0), 4),
        "beta_rain": round(coef.get("rain", 0.0), 4),
        "beta_weekend": round(coef.get("weekend", 0.0), 4),
        "beta_festival": round(coef.get("festival", 0.0), 4),
        "beta_holiday": round(coef.get("holiday", 0.0), 4),
        "beta_tod_afternoon": round(coef.get("time_of_day_Afternoon", 0.0), 4),
        "beta_tod_evening": round(coef.get("time_of_day_Evening", 0.0), 4),
        "beta_tod_night": round(coef.get("time_of_day_Night", 0.0), 4),
    }
    mean = estimate.control_means
    mean_comp = float(np.exp(mean.get("ln_competitor_price", np.log(competitor_price))))
    baselines = {
        "mean_comp_price": round(mean_comp, 2),
        "mean_promo": round(mean.get("promo_flag", 0), 2),
        "mean_temp": round(mean.get("temperature", 0), 2),
        "mean_rain": round(mean.get("rain", 0), 2),
        "mean_weekend": round(
            float(pd.to_numeric(df_sku.get("Weekend", 0), errors="coerce").mean())
            if "Weekend" in df_sku
            else 0,
            2,
        ),
        "mean_festival": round(mean.get("festival", 0), 2),
        "mean_holiday": round(mean.get("holiday", 0), 2),
        "prop_afternoon": round(mean.get("time_of_day_Afternoon", 0), 2),
        "prop_evening": round(mean.get("time_of_day_Evening", 0), 2),
        "prop_night": round(mean.get("time_of_day_Night", 0), 2),
    }
    optimal_demand = metric["optimal_predicted_demand"]
    floor_price = metric["guardrail_audit"]["margin_floor"]
    ceiling_price = min(
        metric["guardrail_audit"]["daily_delta_max"],
        metric["guardrail_audit"]["competitor_ceiling"]
        if metric["guardrail_audit"]["competitor_ceiling"] is not None
        else metric["guardrail_audit"]["daily_delta_max"],
    )
    recommended_price = float(optimal_price)
    expected_margin = (recommended_price - unit_cost) / recommended_price
    return {
        "sku_id": sku_id,
        "optimal_price": recommended_price,
        "recommended_price": recommended_price,
        "unconstrained_optimal_price": metric["unconstrained_optimal_price"],
        "current_price": round(current_price, 2),
        "floor_price": floor_price,
        "ceiling_price": ceiling_price,
        "expected_profit": metric["optimal_predicted_profit"],
        "expected_margin": round(expected_margin, 6),
        "price_elasticity": round(estimate.elasticity, 4),
        "elasticity": round(estimate.elasticity, 4),
        "r_squared": round(estimate.r_squared, 4),
        "r_squared_raw": round(estimate.r_squared_raw, 4),
        "prediction_log_min": estimate.log_demand_min,
        "prediction_log_max": estimate.log_demand_max,
        "smearing_factor": round(estimate.smearing_factor, 6),
        "unit_cost": round(unit_cost, 2),
        "first_stage_f_stat": round(estimate.first_stage_f_stat, 4),
        "elasticity_ci_low": round(estimate.ci_low, 4),
        "elasticity_ci_high": round(estimate.ci_high, 4),
        "estimation_method": estimate.estimation_method,
        "raw_elasticity": round(estimate.raw_elasticity, 4),
        "category_mean_elasticity": round(estimate.category_mean_elasticity, 4),
        "guardrail_audit": metric["guardrail_audit"],
        "coefs": coefs,
        "stats": {
            "p_values": {k: round(float(v), 4) for k, v in estimate.p_values.items()},
            "t_stats": {k: round(float(v), 4) for k, v in estimate.t_stats.items()},
        },
        "baselines": baselines,
        "metrics": {
            "current_price": round(current_price, 2),
            "optimal_price": optimal_price,
            "recommended_price": recommended_price,
            "unconstrained_optimal_price": metric["unconstrained_optimal_price"],
            "floor_price": floor_price,
            "ceiling_price": ceiling_price,
            "expected_profit": metric["optimal_predicted_profit"],
            "expected_margin": round(expected_margin, 6),
            "price_elasticity": round(estimate.elasticity, 4),
            "current_predicted_demand": metric["current_predicted_demand"],
            "optimal_predicted_demand": optimal_demand,
            "current_predicted_revenue": metric["current_predicted_revenue"],
            "optimal_predicted_revenue": metric["optimal_predicted_revenue"],
            "current_predicted_profit": metric["current_predicted_profit"],
            "optimal_predicted_profit": metric["optimal_predicted_profit"],
            "profit_uplift": round(uplift, 2),
            "profit_uplift_pct": round(uplift_pct, 2),
        },
        "curve": curve,
    }
