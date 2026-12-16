import json

import requests

from backend.config import GROQ_API_KEY, settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
PRIMARY_MODEL = settings.groq_model
FALLBACK_MODEL = settings.groq_fallback_model


def _analytical_fallback(
    *,
    price: float,
    comp_price: float,
    predicted_demand: float,
    predicted_profit: float,
    elasticity: float,
    unit_cost: float,
    inventory: int,
    user_question: str | None,
) -> str:
    stock = max(int(inventory), 1)
    demand_ratio = predicted_demand / stock
    margin_pct = (price - unit_cost) / price * 100 if price > 0 else 0.0
    competitor_gap_pct = (price - comp_price) / comp_price * 100 if comp_price > 0 else 0.0
    if demand_ratio >= 1:
        demand_note = f"Forecast demand ({predicted_demand:.0f}) reaches or exceeds stock ({stock}); availability is the main sales limit."
        recommendation = (
            "Protect availability and test a modest price increase within the approved guardrails."
        )
    elif demand_ratio < 0.65:
        demand_note = f"Forecast demand uses about {max(0.0, demand_ratio) * 100:.0f}% of available stock, leaving inventory exposure."
        recommendation = "Test a targeted promotion or a small price reduction, while preserving the margin floor."
    else:
        demand_note = f"Forecast demand is about {demand_ratio * 100:.0f}% of available stock, leaving a moderate buffer."
        recommendation = (
            "Maintain the current price and review sell-through before changing the offer."
        )
    if predicted_profit < 0:
        recommendation = "Review price and cost assumptions before expanding promotions; forecast profit is negative."
    question_note = ""
    if user_question and user_question.strip():
        question_note = (
            f' Your question was: "{user_question.strip()}". At the submitted settings, '
            f"forecast demand is {predicted_demand:.1f} units against {stock} units of inventory "
            f"and forecast margin is {margin_pct:.1f}%; no alternative settings were simulated."
        )
    return (
        f"**Causal drivers**: Price elasticity is {elasticity:.2f}; forecast margin is {margin_pct:.1f}% and "
        f"price is {competitor_gap_pct:+.1f}% versus the competitor. {demand_note} "
        f"Forecast net profit is ₹{predicted_profit:,.2f}.{question_note}\n\n"
        f"**Operational recommendation**: {recommendation}"
    )


def _request_model(model: str, headers: dict[str, str], prompt: str) -> str:
    response = requests.post(
        GROQ_URL,
        headers=headers,
        json={
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an executive retail pricing strategist. Be concise and evidence-led. "
                        "For hypothetical what-if changes that differ from current simulator settings, "
                        "estimate directional unit-demand impact instead of saying no forecast exists. "
                        "Use the log-log approximation D_new = D_current * exp(beta_price * ln(P_new/P_current) "
                        "+ beta_comp * ln(C_new/C_current)); read beta_price from beta_1 or the price-elasticity "
                        "field and beta_comp from beta_2 in the supplied OLS coefficients. Hold unspecified "
                        "inputs constant. Estimate profit using inventory-capped sales, unit cost, and the "
                        "20% unsold-stock holding penalty. Label hypothetical results as directional estimates, "
                        "not a newly optimized forecast, and respect guardrails. Never invent missing coefficients."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 250,
        },
        timeout=10.0,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Groq returned an empty assistant response")
    return content.strip()


def explain_pricing(
    sku_id: str,
    price: float,
    comp_price: float,
    promo: int,
    temp: float,
    rain: int,
    weekend: int,
    festival: int,
    holiday: int,
    tod: str,
    predicted_demand: float,
    predicted_revenue: float,
    predicted_profit: float,
    elasticity: float,
    unit_cost: float,
    inventory: int,
    user_question: str | None = None,
    simulation_context: dict | None = None,
) -> str:
    """
    Calls Groq for an executive explanation, with a deterministic local fallback,
    inventory levels, economic conditions, and predictions.
    """
    prompt = (
        f"You are a Senior Pricing Strategy Consultant advising a retail operations manager. "
        f"Analyze these simulation details for SKU: {sku_id}:\n"
        f"- Unit Price: ₹{price:.2f}\n"
        f"- Competitor Price: ₹{comp_price:.2f}\n"
        f"- Unit Margin Cost: ₹{unit_cost:.2f}\n"
        f"- Available Stock Inventory: {inventory} units\n"
        f"- Promotion: {'Active' if promo == 1 else 'Inactive'}\n"
        f"- Local Temp: {temp:.1f}°C, Weather: {'Raining' if rain == 1 else 'Clear'}\n"
        f"- Context: {'Weekend' if weekend == 1 else 'Weekday'}, "
        f"{'Festival Day' if festival == 1 else 'No Festival'}, "
        f"{'Holiday' if holiday == 1 else 'No Holiday'}, Time of Day: {tod}\n\n"
        f"Econometric forecast outputs:\n"
        f"- Predicted Demand: {predicted_demand:.1f} units\n"
        f"- Gross Revenue: ₹{predicted_revenue:.2f}\n"
        f"- Expected Net Profit (reflecting stock caps & 20% unit holding penalties for unsold stock): ₹{predicted_profit:.2f}\n"
        f"- SKU Price Elasticity: {elasticity:.4f}\n\n"
        f"Additional fitted-model and guardrail context:\n"
        f"{json.dumps(simulation_context or {}, ensure_ascii=False, default=str)}\n\n"
        f"User's custom question or constraint: "
        f"{user_question.strip() if user_question and user_question.strip() else 'No custom question supplied.'}\n"
        f"Directly address the custom question using the supplied simulation values. For hypothetical "
        f"changes not currently represented by the sliders, estimate directional demand with the supplied "
        f"OLS elasticities and the current predicted demand: D_new = D_current * exp(beta_price * "
        f"ln(P_new/P_current) + beta_comp * ln(C_new/C_current)). Use beta_1 (or the supplied price "
        f"elasticity) for beta_price and beta_2 for beta_comp; hold other inputs constant unless the question "
        f"changes them. Estimate profit from inventory-capped sales, unit cost, and the 20% unsold-stock "
        f"holding penalty. Clearly call these directional what-if estimates, not a new optimization. "
        f"Do not say no forecast exists merely because the hypothetical is not already simulated. "
        f"Treat user constraints as decision criteria and never recommend violating supplied guardrails; "
        f"if a required coefficient is absent, state that limitation rather than inventing it.\n\n"
        f"Provide an executive analysis under 100 words in exactly two short sections: "
        f"**Causal drivers** and **Operational recommendation**. State the demand-versus-stock "
        f"position and profit implications. Recommend only measured price or promotion actions."
    )

    def fallback() -> str:
        return _analytical_fallback(
            price=price,
            comp_price=comp_price,
            predicted_demand=predicted_demand,
            predicted_profit=predicted_profit,
            elasticity=elasticity,
            unit_cost=unit_cost,
            inventory=inventory,
            user_question=user_question,
        )

    if not GROQ_API_KEY.strip():
        return fallback()

    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    for model in (PRIMARY_MODEL, FALLBACK_MODEL):
        try:
            return _request_model(model, headers, prompt)
        except (requests.RequestException, KeyError, TypeError, ValueError):
            continue
    return fallback()
