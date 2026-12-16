import sys
from pathlib import Path
from unittest.mock import Mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services import explainability

INSIGHT_INPUTS = {
    "sku_id": "SKU_001",
    "price": 18.0,
    "comp_price": 17.5,
    "promo": 0,
    "temp": 26.0,
    "rain": 0,
    "weekend": 1,
    "festival": 0,
    "holiday": 0,
    "tod": "Evening",
    "predicted_demand": 80.0,
    "predicted_revenue": 1440.0,
    "predicted_profit": 520.0,
    "elasticity": -1.2,
    "unit_cost": 11.0,
    "inventory": 100,
}


def test_missing_groq_key_returns_deterministic_executive_insight(monkeypatch):
    monkeypatch.setattr(explainability, "GROQ_API_KEY", "")
    insight = explainability.explain_pricing(**INSIGHT_INPUTS)
    assert "**Causal drivers**" in insight
    assert "**Operational recommendation**" in insight
    assert "80" in insight
    assert "Failed to retrieve" not in insight


def test_active_secondary_groq_model_is_used_after_primary_failure(monkeypatch):
    monkeypatch.setattr(explainability, "GROQ_API_KEY", "test-key")
    primary_error = requests.HTTPError("model unavailable")
    primary_response = Mock()
    primary_response.raise_for_status.side_effect = primary_error
    fallback_response = Mock()
    fallback_response.raise_for_status.return_value = None
    fallback_response.json.return_value = {
        "choices": [{"message": {"content": "Two short, actionable pricing insights."}}]
    }
    post = Mock(side_effect=[primary_response, fallback_response])
    monkeypatch.setattr(explainability.requests, "post", post)

    insight = explainability.explain_pricing(**INSIGHT_INPUTS)

    assert insight == "Two short, actionable pricing insights."
    assert post.call_args_list[0].kwargs["json"]["model"] == explainability.PRIMARY_MODEL
    assert post.call_args_list[1].kwargs["json"]["model"] == explainability.FALLBACK_MODEL


def test_rate_limited_groq_models_fall_back_to_local_analytical_insight(monkeypatch):
    monkeypatch.setattr(explainability, "GROQ_API_KEY", "test-key")
    rate_limited_response = Mock()
    rate_limited_response.raise_for_status.side_effect = requests.HTTPError("429 rate limited")
    post = Mock(side_effect=[rate_limited_response, rate_limited_response])
    monkeypatch.setattr(explainability.requests, "post", post)

    insight = explainability.explain_pricing(**INSIGHT_INPUTS)

    assert post.call_count == 2
    assert "**Causal drivers**" in insight
    assert "**Operational recommendation**" in insight


def test_custom_question_is_grounded_in_simulation_context_for_groq(monkeypatch):
    monkeypatch.setattr(explainability, "GROQ_API_KEY", "test-key")
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "choices": [{"message": {"content": "Question answered with the supplied forecast."}}]
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(explainability.requests, "post", post)

    explainability.explain_pricing(
        **INSIGHT_INPUTS,
        user_question="What if inventory drops to 80 units?",
        simulation_context={
            "sku_metrics": {"current_price": 18.0},
            "ols_coefficients": {"beta_1": -1.2, "beta_2": 0.4},
            "guardrail_status": {"guardrail_warning": "Margin floor applies"},
            "xai_contributions": {"My Price Impact": 2.5},
        },
    )

    messages = post.call_args.kwargs["json"]["messages"]
    system_prompt = messages[0]["content"]
    prompt = messages[1]["content"]
    assert "What if inventory drops to 80 units?" in prompt
    assert '"beta_1": -1.2' in prompt
    assert '"beta_2": 0.4' in prompt
    assert '"My Price Impact": 2.5' in prompt
    assert "D_new = D_current * exp(beta_price" in prompt
    assert (
        "Do not say no forecast exists merely because the hypothetical is not already simulated"
        in prompt
    )
    assert "directional unit-demand impact instead of saying no forecast exists" in system_prompt
    assert "20% unsold-stock holding penalty" in system_prompt


def test_deterministic_fallback_acknowledges_custom_question(monkeypatch):
    monkeypatch.setattr(explainability, "GROQ_API_KEY", "")

    insight = explainability.explain_pricing(
        **INSIGHT_INPUTS,
        user_question="What if inventory drops to 80 units?",
    )

    assert "What if inventory drops to 80 units?" in insight
    assert "no alternative settings were simulated" in insight
