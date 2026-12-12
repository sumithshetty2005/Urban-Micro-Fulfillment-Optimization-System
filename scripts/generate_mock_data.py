from datetime import datetime, timedelta
import os

import numpy as np
import pandas as pd

np.random.seed(42)

skus = [f"SKU_{str(i).zfill(3)}" for i in range(1, 6)]
SKU_COGS = {"SKU_001": 10.0, "SKU_002": 8.0, "SKU_003": 5.0, "SKU_004": 25.0, "SKU_005": 9.0}
MIN_MARGIN = 0.12
MAX_COMPETITOR_PREMIUM = 0.03
SKU_BASE_PRICES = {
    "SKU_001": 16.0,
    "SKU_002": 15.0,
    "SKU_003": 12.0,
    "SKU_004": 45.0,
    "SKU_005": 15.0,
}
start_date = datetime(2026, 1, 1)
total_days = 90
periods = ["Morning", "Afternoon", "Evening", "Night"]

sku_dynamics = {
    "SKU_001": {
        "base_demand": 110,
        "elasticity": -1.15,
        "cross_elasticity": 0.35,
        "promo_lift": 0.12,
    },
    "SKU_002": {
        "base_demand": 135,
        "elasticity": -1.30,
        "cross_elasticity": 0.28,
        "promo_lift": 0.15,
    },
    "SKU_003": {
        "base_demand": 55,
        "elasticity": -0.95,
        "cross_elasticity": 0.30,
        "promo_lift": 0.10,
    },
    "SKU_004": {
        "base_demand": 80,
        "elasticity": -1.25,
        "cross_elasticity": 0.40,
        "promo_lift": 0.13,
    },
    "SKU_005": {
        "base_demand": 95,
        "elasticity": -1.10,
        "cross_elasticity": 0.32,
        "promo_lift": 0.12,
    },
}

time_of_day_multipliers = {
    "SKU_001": [0.88, 1.00, 1.16, 0.66],
    "SKU_002": [1.10, 0.94, 1.15, 0.62],
    "SKU_003": [0.92, 1.04, 1.18, 0.72],
    "SKU_004": [0.86, 1.02, 1.20, 0.70],
    "SKU_005": [0.94, 1.00, 1.14, 0.74],
}

festival_days = set(np.random.choice(range(total_days), size=5, replace=False))
holiday_days = set(np.random.choice(range(total_days), size=4, replace=False))

records = []
competitor_log_prices = {sku: float(np.log(SKU_BASE_PRICES[sku])) for sku in skus}
previous_competitor_shocks = {sku: 0.0 for sku in skus}

for day in range(total_days):
    current_date = start_date + timedelta(days=day)
    is_weekend = 1 if current_date.weekday() in (5, 6) else 0
    is_festival = 1 if day in festival_days else 0
    is_holiday = 1 if day in holiday_days else 0

    base_daily_temp = 26.0 + (day / total_days) * 8.0 + np.random.normal(0, 1.5)

    is_rainy_day = 1 if np.random.rand() < (0.1 if current_date.month < 3 else 0.25) else 0

    for period_idx, period in enumerate(periods):
        if period == "Morning":
            temp = base_daily_temp - 2.0
            rain = 1 if (is_rainy_day and np.random.rand() > 0.4) else 0
            time_str = "08:00:00"
        elif period == "Afternoon":
            temp = base_daily_temp + 4.0
            rain = 1 if (is_rainy_day and np.random.rand() > 0.3) else 0
            time_str = "13:00:00"
        elif period == "Evening":
            temp = base_daily_temp
            rain = 1 if (is_rainy_day and np.random.rand() > 0.2) else 0
            time_str = "18:00:00"
        else:
            temp = base_daily_temp - 4.0
            rain = 1 if (is_rainy_day and np.random.rand() > 0.5) else 0
            time_str = "23:00:00"

        temp = np.round(temp, 1)
        timestamp = f"{current_date.strftime('%Y-%m-%d')} {time_str}"

        for sku in skus:
            dynamics = sku_dynamics[sku]
            base_price = max(SKU_BASE_PRICES[sku], SKU_COGS[sku] / (1 - MIN_MARGIN) + 2.0)
            wholesale_cost = SKU_COGS[sku] * np.exp(np.random.normal(0.0, 0.035))
            margin_floor = wholesale_cost / (1 - MIN_MARGIN)
            floor_with_buffer = np.ceil((margin_floor + 0.01) * 100) / 100

            previous_comp_log = competitor_log_prices[sku]
            competitor_log = (
                0.82 * previous_comp_log + 0.18 * np.log(base_price) + np.random.normal(0.0, 0.025)
            )
            competitor_shock = competitor_log - previous_comp_log
            competitor_log_prices[sku] = competitor_log
            comp_floor = margin_floor / (1 + MAX_COMPETITOR_PREMIUM) + 0.01
            comp_price = max(float(np.exp(competitor_log)), comp_floor)

            cost_shock = np.log(wholesale_cost / SKU_COGS[sku])
            log_price = (
                np.log(base_price)
                + 0.55 * cost_shock
                + 0.20 * previous_competitor_shocks[sku]
                + np.random.normal(0.0, 0.018)
            )
            previous_competitor_shocks[sku] = competitor_shock
            price = max(floor_with_buffer, float(np.round(np.exp(log_price), 2)))
            promo = 1 if np.random.rand() > 0.8 else 0
            log_expected_demand = (
                np.log1p(dynamics["base_demand"])
                + dynamics["elasticity"] * np.log(price / base_price)
                + dynamics["cross_elasticity"] * np.log(comp_price / base_price)
                + dynamics["promo_lift"] * promo
                + 0.004 * (temp - 25.0)
                - 0.07 * rain
                + 0.08 * is_weekend
                + 0.12 * is_festival
                + 0.10 * is_holiday
                + np.log(time_of_day_multipliers[sku][period_idx])
                + np.random.normal(0.0, 0.10)
            )
            quantity = int(max(0, np.round(np.expm1(log_expected_demand))))

            records.append(
                {
                    "Timestamp": timestamp,
                    "SKU_ID": sku,
                    "Price": price,
                    "Wholesale_Cost": round(float(wholesale_cost), 2),
                    "Competitor_Price": comp_price,
                    "Promotion_Active": promo,
                    "Temperature": temp,
                    "Rain": rain,
                    "Weekend": is_weekend,
                    "Festival": is_festival,
                    "Holiday": is_holiday,
                    "Time_of_Day": period,
                    "Quantity_Sold": quantity,
                }
            )

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_TRANSACTIONS = os.path.abspath(
    os.path.join(BASE_DIR, "..", "data", "raw", "transactions.parquet")
)
OUTPUT_DELIVERIES = os.path.abspath(
    os.path.join(BASE_DIR, "..", "data", "raw", "pending_deliveries.parquet")
)

df_transactions = pd.DataFrame(records)
df_transactions.to_parquet(OUTPUT_TRANSACTIONS, index=False)
print(f"* Successfully created '{OUTPUT_TRANSACTIONS}' with {len(df_transactions)} records.")

depot_lat, depot_lng = 19.0330, 73.0297
num_orders = 100
order_records = []

for i in range(1, num_orders + 1):
    lat_offset = np.random.uniform(-0.04, 0.04)
    lng_offset = np.random.uniform(-0.04, 0.04)

    order_records.append(
        {
            "Order_ID": f"ORD_{str(i).zfill(4)}",
            "Customer_Lat": depot_lat + lat_offset,
            "Customer_Lng": depot_lng + lng_offset,
            "Package_Weight_KG": np.round(np.random.uniform(0.5, 6.0), 2),
        }
    )

df_deliveries = pd.DataFrame(order_records)
df_deliveries.to_parquet(OUTPUT_DELIVERIES, index=False)
print(f"* Successfully created '{OUTPUT_DELIVERIES}' with {len(df_deliveries)} pending orders.")
