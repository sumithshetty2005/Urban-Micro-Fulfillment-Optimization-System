import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.econometrics import estimate_causal_elasticity
from app.services.pricing_optimizer import optimize_constrained_price
from backend.engines.pricing import optimize_pricing


def synthetic_confounded_transactions(n=1800, seed=17):
    rng = np.random.default_rng(seed)
    timestamps = pd.date_range("2025-01-01", periods=n, freq="h", tz="UTC")
    cost_iv = rng.normal(0, 0.5, n)
    shocks = rng.normal(0, 0.2, n)
    competitor_log = np.cumsum(np.r_[0.0, shocks[:-1]])
    lagged_shock = np.r_[np.nan, np.nan, np.diff(competitor_log)[:-1]]
    demand_shock = rng.normal(0, 0.8, n)
    log_price = (
        2.2
        + 0.55 * cost_iv
        + 0.65 * np.nan_to_num(lagged_shock)
        + 0.8 * demand_shock
        + rng.normal(0, 0.04, n)
    )
    true_elasticity = -1.35
    competitor_log = np.log(12.0) + competitor_log
    log_quantity = (
        4.0
        + true_elasticity * log_price
        + 0.3 * competitor_log
        + 0.5 * demand_shock
        + 0.2 * (timestamps.dayofweek >= 5)
        + rng.normal(0, 0.12, n)
    )
    return pd.DataFrame(
        {
            "Timestamp": timestamps,
            "SKU_ID": "SYNTH",
            "Price": np.exp(log_price),
            "Wholesale_Cost": np.exp(cost_iv),
            "Competitor_Price": np.exp(competitor_log),
            "Promotion_Active": rng.integers(0, 2, n),
            "Temperature": rng.normal(25, 3, n),
            "Rain": rng.integers(0, 2, n),
            "Weekend": (timestamps.dayofweek >= 5).astype(int),
            "Festival": 0,
            "Holiday": 0,
            "Time_of_Day": timestamps.hour.map(lambda h: "Morning" if h < 12 else "Evening"),
            "Quantity_Sold": np.maximum(0, np.round(np.exp(log_quantity) - 1)),
        }
    ), true_elasticity


def test_iv_recovers_structural_elasticity_better_than_observational_ols():
    frame, truth = synthetic_confounded_transactions()
    y = np.log1p(frame["Quantity_Sold"])
    x = np.log(frame["Price"])
    naive = float(sm.OLS(y, sm.add_constant(x)).fit().params.iloc[1])
    estimate = estimate_causal_elasticity(frame, category_frame=frame)
    assert abs(estimate.elasticity - truth) < abs(naive - truth)
    assert estimate.first_stage_f_stat >= 10
    assert estimate.estimation_method == "2SLS"
    assert estimate.ci_low < estimate.elasticity < estimate.ci_high
    assert 0.0 <= estimate.r_squared <= 1.0
    assert np.isfinite(estimate.r_squared_raw)
    for price in (1e-8, 1e8):
        prediction = estimate.predict_log_demand(price)
        assert estimate.log_demand_min <= prediction <= estimate.log_demand_max
        predicted_units = np.expm1(prediction)
        assert (
            frame["Quantity_Sold"].min() - 1e-9
            <= predicted_units
            <= (frame["Quantity_Sold"].max() + 1e-9)
        )


def test_low_volume_sku_shrinks_to_category_elasticity_and_reports_diagnostics():
    frame, _ = synthetic_confounded_transactions()
    estimate = estimate_causal_elasticity(frame.iloc[:24].copy(), category_frame=frame)
    assert estimate.n_observations < 30
    assert "EMPIRICAL_BAYES_SHRINKAGE" in estimate.estimation_method
    assert np.isfinite(estimate.first_stage_f_stat)
    assert np.isfinite(estimate.ci_low) and np.isfinite(estimate.ci_high)


@pytest.mark.parametrize("case", ["map", "daily", "competitor"])
def test_recommendation_respects_guardrails_and_currency_ending(case):
    common = dict(
        current_price=100,
        unit_cost=20,
        competitor_price=200,
        baseline_log_demand=10,
        elasticity=-0.2,
        inventory=10000,
        max_daily_delta=0.05,
        map_price=0,
        min_margin=0.1,
        max_premium_pct=0.15,
        currency="INR",
    )
    if case == "map":
        common.update(
            unit_cost=90,
            min_margin=0.15,
            elasticity=-8.0,
            baseline_log_demand=8 * np.log(100) + np.log(1000),
        )
    elif case == "daily":
        common.update(elasticity=-0.05)
    else:
        common.update(competitor_price=97, max_premium_pct=0, elasticity=-0.05)
    result = optimize_constrained_price(**common)
    price = result["optimal_price"]
    audit = result["guardrail_audit"]
    assert 95 <= price <= 105
    assert price >= max(common["map_price"], common["unit_cost"] * (1 + common["min_margin"]))
    assert common["competitor_price"] is None or price <= common["competitor_price"] * (
        1 + common["max_premium_pct"]
    )
    if audit["rounding_status"] == "SNAPPED_TO_CONFIGURED_ENDING":
        assert int(round(price)) % 100 in {9, 49, 99}
    else:
        assert audit["rounding_status"] == "SKIPPED_NO_VALID_ENDING_WITHIN_GUARDRAILS"
    assert (
        audit["binding_constraint"]
        == {"map": "MAP_FLOOR", "daily": "DAILY_DELTA_CAP", "competitor": "COMPETITOR_CEILING"}[
            case
        ]
    )


def test_guardrail_conflict_returns_safety_floor_and_audit_warning():
    result = optimize_constrained_price(
        current_price=100,
        unit_cost=100,
        competitor_price=90,
        baseline_log_demand=5,
        elasticity=-1,
        inventory=100,
        max_daily_delta=0.05,
        map_price=0,
        min_margin=0.2,
        max_premium_pct=0,
    )
    assert result["optimal_price"] == 120
    assert np.isfinite(result["unconstrained_optimal_price"])
    assert np.isfinite(result["optimal_predicted_profit"])
    audit = result["guardrail_audit"]
    assert audit["guardrail_conflict"] is True
    assert audit["binding_constraint"] == "GUARDRAIL_CONFLICT"
    assert audit["guardrail_warning"] == (
        "GUARDRAIL_CONFLICT: Minimum margin floor exceeds daily delta cap"
    )


def test_pricing_engine_returns_elasticity_and_profit_curve_on_conflict():
    frame, _ = synthetic_confounded_transactions()
    frame["Wholesale_Cost"] = 200 * np.exp(np.log(frame["Wholesale_Cost"]))
    result = optimize_pricing(frame, "SYNTH", category_frame=frame, inventory=100)
    assert result["elasticity"] != 0
    assert result["first_stage_f_stat"] >= 0
    numeric_fields = (
        "optimal_price",
        "recommended_price",
        "unconstrained_optimal_price",
        "current_price",
        "floor_price",
        "ceiling_price",
        "expected_profit",
        "expected_margin",
        "price_elasticity",
        "r_squared",
    )
    assert all(np.isfinite(result[field]) for field in numeric_fields)
    assert len(result["curve"]) > 2
    assert any(point["price"] == result["unconstrained_optimal_price"] for point in result["curve"])
    assert all(
        np.isfinite(point[field])
        for point in result["curve"]
        for field in ("price", "predicted_demand", "predicted_revenue", "predicted_profit")
    )
    maximum_observed = float(frame["Quantity_Sold"].max())
    assert result["metrics"]["current_predicted_demand"] <= maximum_observed
    assert max(point["predicted_demand"] for point in result["curve"]) <= maximum_observed
    assert 0 <= result["r_squared"] <= 1
    assert result["guardrail_audit"]["guardrail_warning"].startswith("GUARDRAIL_CONFLICT:")
