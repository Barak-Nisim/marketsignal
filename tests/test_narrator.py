"""Tests for the AI narrator. The Claude API is always mocked here -- these
tests never make a network call and never require ANTHROPIC_API_KEY.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from marketsignal.ai import narrative_cache
from marketsignal.ai.narrator import generate_narrative
from marketsignal.ai.prompts import build_user_prompt
from marketsignal.models import RawFinancials, WhatChanged
from marketsignal.scoring import score_financials

FAKE_NARRATIVE = {
    "bull_case": "Growth and profitability are strong, with margins well above peers.",
    "bear_case": "Valuation looks stretched relative to the growth rate.",
    "confidence": "Medium",
    "key_evidence": ["Valuation", "Growth"],
    "catalysts": [
        {
            "catalyst": "Next quarterly earnings report",
            "claim_type": "Fact",
            "based_on": "Growth: Revenue Growth",
        },
        {
            "catalyst": "Revenue growth trend continuing or reversing",
            "claim_type": "Inference",
            "based_on": "Growth: Revenue Growth",
        },
    ],
    "risk_factors": [
        {
            "factor": "Elevated valuation multiples",
            "claim_type": "Fact",
            "based_on": "Valuation: Trailing P/E",
        },
        {
            "factor": "Slowing revenue growth could compress the multiple further",
            "claim_type": "Opinion",
            "based_on": "Growth: Revenue Growth",
        },
    ],
    "what_would_change_my_mind": [
        "If revenue growth turns negative next quarter",
        "If margins compress below sector average",
    ],
    "invalidation_check": [],
    "claim_accuracy_check": [],
}


def _sample_result():
    financials = RawFinancials(
        ticker="AAPL",
        company_name="Apple Inc.",
        sector="Technology",
        industry="Consumer Electronics",
        as_of="2026-01-01",
        trailing_pe=28,
        revenue_growth=0.08,
        gross_margin=0.44,
    )
    return score_financials(financials)


def _mock_client_with_response(payload: dict) -> MagicMock:
    mock_client = MagicMock()
    mock_response = SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(payload))]
    )
    mock_client.messages.create.return_value = mock_response
    return mock_client


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_parses_mocked_response(mock_anthropic, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)

    narrative = generate_narrative(_sample_result())

    assert narrative == FAKE_NARRATIVE
    mock_anthropic.return_value.messages.create.assert_called_once()


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_uses_structured_output_schema(mock_anthropic, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)

    generate_narrative(_sample_result())

    _, kwargs = mock_anthropic.return_value.messages.create.call_args
    assert kwargs["model"] == "claude-opus-4-8"
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    schema = kwargs["output_config"]["format"]["schema"]
    assert "bull_case" in schema["required"]
    assert "bear_case" in schema["required"]
    assert "confidence" in schema["required"]
    assert "key_evidence" in schema["required"]
    assert "catalysts" in schema["required"]
    assert "what_would_change_my_mind" in schema["required"]
    assert "invalidation_check" in schema["required"]
    risk_factor_schema = schema["properties"]["risk_factors"]["items"]
    assert set(risk_factor_schema["required"]) == {"factor", "claim_type", "based_on"}
    claim_types = ["Fact", "Inference", "Opinion"]
    assert risk_factor_schema["properties"]["claim_type"]["enum"] == claim_types
    catalyst_schema = schema["properties"]["catalysts"]["items"]
    assert set(catalyst_schema["required"]) == {"catalyst", "claim_type", "based_on"}
    assert catalyst_schema["properties"]["claim_type"]["enum"] == claim_types
    invalidation_schema = schema["properties"]["invalidation_check"]["items"]
    assert set(invalidation_schema["required"]) == {"condition", "status", "explanation"}
    assert invalidation_schema["properties"]["status"]["enum"] == [
        "Triggered",
        "Not triggered",
        "Unclear",
    ]
    assert "claim_accuracy_check" in schema["required"]
    accuracy_schema = schema["properties"]["claim_accuracy_check"]["items"]
    assert set(accuracy_schema["required"]) == {"claim", "status", "explanation"}
    assert accuracy_schema["properties"]["status"]["enum"] == [
        "Held up",
        "Did not hold up",
        "Too early to tell",
    ]


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_includes_previous_invalidation_conditions_in_prompt(
    mock_anthropic, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)

    generate_narrative(
        _sample_result(),
        previous_invalidation_conditions=["If revenue growth turns negative"],
    )

    _, kwargs = mock_anthropic.return_value.messages.create.call_args
    user_message = kwargs["messages"][0]["content"]
    assert "If revenue growth turns negative" in user_message
    assert "previous_invalidation_conditions" in user_message


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_includes_previous_claims_in_prompt(
    mock_anthropic, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)

    generate_narrative(
        _sample_result(),
        previous_claims=[
            {
                "claim": "Elevated valuation multiples",
                "based_on": "Valuation",
                "source": "risk_factor",
            }
        ],
    )

    _, kwargs = mock_anthropic.return_value.messages.create.call_args
    user_message = kwargs["messages"][0]["content"]
    assert "Elevated valuation multiples" in user_message
    assert "previous_claims" in user_message


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_includes_what_changed_in_prompt(mock_anthropic, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)
    what_changed = WhatChanged(
        previous_as_of="2025-12-01", overall_score_delta=0.5, category_deltas={"growth": 0.5}
    )

    generate_narrative(_sample_result(), what_changed)

    _, kwargs = mock_anthropic.return_value.messages.create.call_args
    user_message = kwargs["messages"][0]["content"]
    assert "2025-12-01" in user_message


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_second_identical_call_is_served_from_cache(
    mock_anthropic, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)

    first = generate_narrative(_sample_result())
    second = generate_narrative(_sample_result())

    assert first == second == FAKE_NARRATIVE
    mock_anthropic.return_value.messages.create.assert_called_once()


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_cache_misses_when_previous_claims_differ(
    mock_anthropic, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)

    generate_narrative(_sample_result())
    generate_narrative(
        _sample_result(),
        previous_claims=[{"claim": "New claim", "based_on": "Growth", "source": "catalyst"}],
    )

    assert mock_anthropic.return_value.messages.create.call_count == 2


# ---------- Thesis depth ----------


def test_standard_depth_reproduces_the_original_prompt():
    result = _sample_result()

    default = build_user_prompt(result, None)

    assert build_user_prompt(result, None, depth="standard") == default
    assert build_user_prompt(result, None, depth="nonsense") == default
    assert default.count("about 80-120 words") == 2


def test_quick_and_deep_change_only_the_case_length():
    result = _sample_result()

    quick = build_user_prompt(result, None, depth="quick")
    deep = build_user_prompt(result, None, depth="deep")

    assert quick.count("about 40-60 words") == 2
    assert deep.count("about 200-280 words") == 2
    # list lengths are pinned at every depth so thesis_history diffs stay honest
    for prompt in (quick, deep):
        assert "2-4 'catalysts'" in prompt
        assert "2-3 'what_would_change_my_mind'" in prompt


def test_standard_depth_cache_key_matches_the_pre_depth_key():
    result = _sample_result()

    assert narrative_cache._input_key(result, None, None) == narrative_cache._input_key(
        result, None, None, "standard"
    )
    assert narrative_cache._input_key(result, None, None, "deep") != (
        narrative_cache._input_key(result, None, None)
    )


@patch("marketsignal.ai.narrator.anthropic.Anthropic")
def test_generate_narrative_sends_the_depth_and_misses_cache_on_a_new_depth(
    mock_anthropic, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_NARRATIVE_CACHE_DIR", str(tmp_path))
    mock_anthropic.return_value = _mock_client_with_response(FAKE_NARRATIVE)
    create = mock_anthropic.return_value.messages.create

    generate_narrative(_sample_result(), depth="quick")
    assert "about 40-60 words" in create.call_args.kwargs["messages"][0]["content"]

    generate_narrative(_sample_result(), depth="quick")  # hit
    generate_narrative(_sample_result(), depth="deep")  # miss

    assert create.call_count == 2
