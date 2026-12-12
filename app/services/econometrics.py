"""Instrumental-variable elasticity estimation with weak/low-volume shrinkage."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

ALIASES = {
    "Timestamp": "timestamp",
    "SKU_ID": "sku_id",
    "Price": "unit_price",
    "Store_ID": "store_id",
    "Wholesale_Cost": "wholesale_cost",
    "Competitor_Price": "competitor_price",
    "Promotion_Active": "promo_flag",
    "Quantity_Sold": "quantity",
    "Temperature": "temperature",
    "Rain": "rain",
    "Weekend": "weekend",
    "Festival": "festival",
    "Holiday": "holiday",
    "Time_of_Day": "time_of_day",
}
EXOG_CONTINUOUS = [
    "ln_competitor_price",
    "promo_flag",
    "temperature",
    "rain",
    "festival",
    "holiday",
]


@dataclass
class ElasticityEstimate:
    elasticity: float
    raw_elasticity: float
    standard_error: float
    ci_low: float
    ci_high: float
    first_stage_f_stat: float
    estimation_method: str
    r_squared: float
    r_squared_raw: float
    coefficients: dict[str, float]
    p_values: dict[str, float]
    t_stats: dict[str, float]
    control_means: dict[str, float]
    category_mean_elasticity: float
    n_observations: int
    log_demand_min: float
    log_demand_max: float
    smearing_factor: float

    def predict_log_demand(self, price: float) -> float:
        value = self.coefficients["const"] + self.elasticity * np.log(price)
        for name, mean in self.control_means.items():
            value += self.coefficients.get(name, 0.0) * mean
        value += np.log(max(self.smearing_factor, 1e-12))
        return float(np.clip(value, self.log_demand_min, self.log_demand_max))


def _normalize(frame: pd.DataFrame) -> pd.DataFrame:
    data = frame.rename(columns=ALIASES).copy()
    required = {"timestamp", "sku_id", "unit_price", "competitor_price", "quantity"}
    missing = required - set(data.columns)
    if missing:
        raise ValueError(f"Missing econometric columns: {', '.join(sorted(missing))}")
    defaults = {
        "wholesale_cost": np.nan,
        "promo_flag": 0,
        "temperature": 0,
        "rain": 0,
        "weekend": 0,
        "festival": 0,
        "holiday": 0,
        "time_of_day": "Morning",
        "store_id": "default",
    }
    for name, default in defaults.items():
        if name not in data:
            data[name] = default
    data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True, errors="coerce")
    for name in (
        "unit_price",
        "competitor_price",
        "wholesale_cost",
        "quantity",
        *EXOG_CONTINUOUS[1:],
    ):
        data[name] = pd.to_numeric(data[name], errors="coerce")
    data = data.dropna(subset=["timestamp", "unit_price", "competitor_price", "quantity"])
    data = data[(data.unit_price > 0) & (data.competitor_price > 0) & (data.quantity >= 0)].copy()
    data = data.sort_values(["sku_id", "timestamp"]).reset_index(drop=True)
    data["ln_quantity"] = np.log1p(data.quantity)
    data["ln_unit_price"] = np.log(data.unit_price)
    data["ln_competitor_price"] = np.log(data.competitor_price)
    data["ln_wholesale_cost"] = np.log(data.wholesale_cost.where(data.wholesale_cost > 0))
    grouping = ["sku_id", "store_id"]
    competitor_log = data.groupby(grouping)["ln_competitor_price"]
    data["lag_competitor_shock"] = (
        competitor_log.diff().groupby([data[name] for name in grouping]).shift(1)
    )
    data["day_of_week"] = data.timestamp.dt.dayofweek.astype(str)
    data["month"] = data.timestamp.dt.month.astype(str)
    return data


def _fit_iv(frame: pd.DataFrame, sku_fixed_effects: bool = False):
    data = _normalize(frame)
    log_demand_min = float(data["ln_quantity"].min())
    log_demand_max = float(data["ln_quantity"].max())
    data = data.replace([np.inf, -np.inf], np.nan).dropna(
        subset=["ln_wholesale_cost", "lag_competitor_shock"]
    )
    if sku_fixed_effects:
        data = data.dropna(subset=["sku_id"])
    if len(data) < 5:
        raise ValueError("Insufficient usable rows for instrumental-variable estimation")

    categorical = ["day_of_week", "month", "time_of_day"]
    if sku_fixed_effects:
        categorical.append("sku_id")
    dummies = pd.get_dummies(
        data[categorical].astype(str), prefix=categorical, drop_first=True, dtype=float
    )
    exog = pd.concat(
        [
            data[EXOG_CONTINUOUS].astype(float).reset_index(drop=True),
            dummies.reset_index(drop=True),
        ],
        axis=1,
    )
    exog.insert(0, "const", 1.0)
    # Remove constant/collinear controls (common for short windows) before constructing IV matrices.
    selected = []
    rank = 0
    for name in exog.columns:
        trial = exog[selected + [name]].to_numpy(float)
        next_rank = np.linalg.matrix_rank(trial)
        if next_rank > rank:
            selected.append(name)
            rank = next_rank
    exog = exog[selected]
    endog = data["ln_unit_price"].to_numpy(dtype=float)
    outcome = data["ln_quantity"].to_numpy(dtype=float)
    excluded_all = (
        data[["ln_wholesale_cost", "lag_competitor_shock"]].astype(float).reset_index(drop=True)
    )
    excluded_names = []
    rank = np.linalg.matrix_rank(exog.to_numpy(float))
    for name in excluded_all.columns:
        trial = np.column_stack(
            [exog.to_numpy(float), excluded_all[excluded_names + [name]].to_numpy(float)]
        )
        next_rank = np.linalg.matrix_rank(trial)
        if next_rank > rank:
            excluded_names.append(name)
            rank = next_rank
    excluded = excluded_all[excluded_names]
    Zdf = pd.concat([exog.reset_index(drop=True), excluded], axis=1)
    Xdf = pd.concat([pd.Series(endog, name="ln_unit_price"), exog.reset_index(drop=True)], axis=1)
    X, Z = Xdf.to_numpy(float), Zdf.to_numpy(float)
    if np.linalg.matrix_rank(Z) < X.shape[1]:
        ols = sm.OLS(outcome, X).fit(cov_type="HC1")
        residuals = np.asarray(ols.resid, dtype=float)
        coefficients = dict(zip(Xdf.columns, np.asarray(ols.params, dtype=float)))
        control_means = {name: float(exog[name].mean()) for name in exog.columns if name != "const"}
        p_values = dict(zip(Xdf.columns, np.asarray(ols.pvalues, dtype=float)))
        t_stats = dict(zip(Xdf.columns, np.asarray(ols.tvalues, dtype=float)))
        return {
            "elasticity": float(ols.params[0]),
            "standard_error": float(ols.bse[0]),
            "first_stage_f_stat": 0.0,
            "coefficients": coefficients,
            "p_values": p_values,
            "t_stats": t_stats,
            "control_means": control_means,
            "r_squared": float(ols.rsquared),
            "r_squared_raw": float(ols.rsquared),
            "smearing_factor": float(np.mean(np.exp(np.clip(residuals, -20, 20)))),
            "log_demand_min": log_demand_min,
            "log_demand_max": log_demand_max,
            "n": len(data),
            "identified": False,
        }

    first_stage = sm.OLS(endog, Z).fit()
    restriction = np.zeros((len(excluded_names), Z.shape[1]))
    for row, name in enumerate(excluded_names):
        restriction[row, Zdf.columns.get_loc(name)] = 1
    try:
        first_stage_f = (
            float(np.asarray(first_stage.f_test(restriction).fvalue).item())
            if len(excluded_names)
            else 0.0
        )
    except (ValueError, np.linalg.LinAlgError, ZeroDivisionError):
        first_stage_f = 0.0
    first_stage_f = max(0.0, first_stage_f) if np.isfinite(first_stage_f) else 0.0

    z_inverse = np.linalg.pinv(Z.T @ Z)
    xz = X.T @ Z
    bread = np.linalg.pinv(xz @ z_inverse @ xz.T)
    beta = bread @ xz @ z_inverse @ Z.T @ outcome
    residual = outcome - X @ beta
    influence = bread @ xz @ z_inverse @ Z.T
    covariance = (influence * (residual**2)) @ influence.T
    covariance *= len(outcome) / max(1, len(outcome) - X.shape[1])
    standard_errors = np.sqrt(np.maximum(0.0, np.diag(covariance)))
    t_values = beta / np.where(standard_errors > 0, standard_errors, np.inf)
    p_values = 2 * stats.t.sf(np.abs(t_values), df=max(1, len(outcome) - X.shape[1]))
    predictions = X @ beta
    ss_total = np.sum((outcome - outcome.mean()) ** 2)
    r_squared_raw = float(1 - np.sum((outcome - predictions) ** 2) / ss_total) if ss_total else 0.0
    r_squared = float(np.clip(r_squared_raw, 0.0, 1.0))

    coefficients = dict(zip(Xdf.columns, beta.astype(float)))
    control_means = {name: float(exog[name].mean()) for name in exog.columns if name != "const"}
    return {
        "elasticity": float(beta[0]),
        "standard_error": float(standard_errors[0]),
        "first_stage_f_stat": first_stage_f,
        "coefficients": coefficients,
        "p_values": dict(zip(Xdf.columns, p_values.astype(float))),
        "t_stats": dict(zip(Xdf.columns, t_values.astype(float))),
        "control_means": control_means,
        "r_squared": r_squared,
        "r_squared_raw": r_squared_raw,
        "smearing_factor": float(np.mean(np.exp(np.clip(residual, -20, 20)))),
        "log_demand_min": log_demand_min,
        "log_demand_max": log_demand_max,
        "n": len(data),
        "identified": True,
    }


def _ols_elasticity(frame: pd.DataFrame) -> float:
    data = _normalize(frame)
    if len(data) < 3:
        return -1.0
    return float(sm.OLS(data.ln_quantity, sm.add_constant(data.ln_unit_price)).fit().params.iloc[1])


def estimate_causal_elasticity(
    frame: pd.DataFrame, category_frame: pd.DataFrame | None = None
) -> ElasticityEstimate:
    """Estimate 2SLS elasticity and shrink low-volume/weak-IV estimates to a pooled mean."""
    raw = _fit_iv(frame)
    category_mean = raw["elasticity"]
    category_se = raw["standard_error"]
    category_source = category_frame if category_frame is not None else frame
    try:
        pooled = _fit_iv(category_source, sku_fixed_effects=True)
        if pooled["first_stage_f_stat"] >= 10:
            category_mean, category_se = pooled["elasticity"], pooled["standard_error"]
        else:
            category_mean = _ols_elasticity(category_source)
            category_se = pooled["standard_error"]
    except (ValueError, np.linalg.LinAlgError):
        category_mean = _ols_elasticity(category_source)
        category_se = raw["standard_error"]

    low_volume = raw["n"] < 30
    weak_instrument = raw["first_stage_f_stat"] < 10
    if low_volume or weak_instrument:
        alpha = raw["n"] / (raw["n"] + 30.0)
        if weak_instrument:
            alpha = min(alpha, raw["first_stage_f_stat"] / (raw["first_stage_f_stat"] + 10.0))
        alpha = float(np.clip(alpha, 0.0, 0.8))
        elasticity = alpha * raw["elasticity"] + (1 - alpha) * category_mean
        standard_error = float(
            np.sqrt((alpha * raw["standard_error"]) ** 2 + ((1 - alpha) * category_se) ** 2)
        )
        base_method = "2SLS" if raw.get("identified", True) else "OLS_FALLBACK"
        method = f"{base_method}+EMPIRICAL_BAYES_SHRINKAGE"
    else:
        elasticity, standard_error = raw["elasticity"], raw["standard_error"]
        method = "2SLS" if raw.get("identified", True) else "OLS_FALLBACK"
    critical = float(stats.t.ppf(0.975, max(1, raw["n"] - 1)))
    return ElasticityEstimate(
        elasticity=float(elasticity),
        raw_elasticity=raw["elasticity"],
        standard_error=standard_error,
        ci_low=float(elasticity - critical * standard_error),
        ci_high=float(elasticity + critical * standard_error),
        first_stage_f_stat=raw["first_stage_f_stat"],
        estimation_method=method,
        r_squared=raw["r_squared"],
        r_squared_raw=raw["r_squared_raw"],
        coefficients=raw["coefficients"],
        p_values=raw["p_values"],
        t_stats=raw["t_stats"],
        control_means=raw["control_means"],
        category_mean_elasticity=float(category_mean),
        n_observations=raw["n"],
        log_demand_min=raw["log_demand_min"],
        log_demand_max=raw["log_demand_max"],
        smearing_factor=raw["smearing_factor"],
    )
