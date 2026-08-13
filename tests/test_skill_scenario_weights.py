import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "a-share-super-agent"
    / "scripts"
    / "calculate_scenario_weights.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location("scenario_weights", SCRIPT_PATH)
    if spec is None or spec.loader is None:
        raise AssertionError("could not create the scenario-weight module spec")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def available(score, rationale="Checked evidence.", refs=None):
    return {
        "status": "available",
        "score": score,
        "rationale": rationale,
        "evidence_refs": refs or ["source-1"],
    }


def unavailable(rationale="Required evidence is missing."):
    return {
        "status": "unavailable",
        "rationale": rationale,
        "evidence_refs": [],
    }


def valid_payload():
    return {
        "instrument": {"code": "688018.SH", "exchange": "SH"},
        "as_of": "2026-08-03T15:30:00+08:00",
        "horizons": {
            "short_term_20d": {
                "factors": {
                    "price_trend_volatility": available(-1),
                    "volume_liquidity": unavailable(),
                    "announcements_events": unavailable(),
                    "fundamentals": available(2),
                    "valuation": available(-1),
                    "data_quality_freshness": available(-2),
                }
            },
            "medium_term_6_12m": {
                "factors": {
                    "earnings_growth_profit_quality": available(2),
                    "valuation": available(-1),
                    "cash_flow_balance_sheet": available(0),
                    "products_industry_outlook": available(1),
                    "governance_announcement_risk": available(-1),
                    "data_quality_freshness": available(-2),
                }
            },
        },
    }


def test_fixed_weights_and_approved_example_are_deterministic():
    module = load_module()

    assert sum(module.HORIZON_WEIGHTS["short_term_20d"].values()) == 100
    assert sum(module.HORIZON_WEIGHTS["medium_term_6_12m"].values()) == 100

    result = module.calculate_scenario_weights(valid_payload())
    short = result["horizons"]["short_term_20d"]
    medium = result["horizons"]["medium_term_6_12m"]

    assert result["formula_version"] == "evidence-weight-v1"
    assert short["coverage_pct"] == 65
    assert short["evidence_balance"] == "-0.230769"
    assert short["adjusted_balance"] == "-0.150000"
    assert (short["bull_weight"], short["bear_weight"]) == (44, 56)
    assert (medium["bull_weight"], medium["bear_weight"]) == (55, 45)


@pytest.mark.parametrize("score", [-3, 3, True, 0.5, "1"])
def test_available_score_must_be_an_integer_from_minus_two_to_two(score):
    module = load_module()
    payload = valid_payload()
    payload["horizons"]["short_term_20d"]["factors"][
        "fundamentals"
    ]["score"] = score

    with pytest.raises(module.ScenarioWeightError, match="score"):
        module.calculate_scenario_weights(payload)


def test_available_factor_requires_evidence_and_rationale():
    module = load_module()
    payload = valid_payload()
    factor = payload["horizons"]["short_term_20d"]["factors"][
        "fundamentals"
    ]
    factor["evidence_refs"] = []

    with pytest.raises(module.ScenarioWeightError, match="evidence_refs"):
        module.calculate_scenario_weights(payload)

    factor["evidence_refs"] = ["source-1"]
    factor["rationale"] = "   "
    with pytest.raises(module.ScenarioWeightError, match="rationale"):
        module.calculate_scenario_weights(payload)


def test_missing_or_unknown_factor_is_rejected():
    module = load_module()
    payload = valid_payload()
    factors = payload["horizons"]["short_term_20d"]["factors"]
    del factors["valuation"]

    with pytest.raises(module.ScenarioWeightError, match="factor names"):
        module.calculate_scenario_weights(payload)

    payload = valid_payload()
    payload["horizons"]["short_term_20d"]["factors"]["mystery"] = unavailable()
    with pytest.raises(module.ScenarioWeightError, match="factor names"):
        module.calculate_scenario_weights(payload)


def test_unavailable_factor_cannot_hide_a_score():
    module = load_module()
    payload = valid_payload()
    factor = payload["horizons"]["short_term_20d"]["factors"][
        "volume_liquidity"
    ]
    factor["score"] = 0

    with pytest.raises(module.ScenarioWeightError, match="must not include score"):
        module.calculate_scenario_weights(payload)


def test_no_available_evidence_suppresses_percentages():
    module = load_module()
    payload = valid_payload()
    for horizon in payload["horizons"].values():
        for name in tuple(horizon["factors"]):
            horizon["factors"][name] = unavailable()

    result = module.calculate_scenario_weights(payload)

    for horizon in result["horizons"].values():
        assert horizon["coverage_pct"] == 0
        assert horizon["evidence_balance"] is None
        assert horizon["adjusted_balance"] is None
        assert horizon["bull_weight"] is None
        assert horizon["bear_weight"] is None


@pytest.mark.parametrize("score, expected", [(2, (90, 10)), (-2, (10, 90))])
def test_complete_extreme_evidence_is_bounded(score, expected):
    module = load_module()
    payload = valid_payload()
    for horizon in payload["horizons"].values():
        for name in tuple(horizon["factors"]):
            horizon["factors"][name] = available(score)

    result = module.calculate_scenario_weights(payload)

    for horizon in result["horizons"].values():
        assert (horizon["bull_weight"], horizon["bear_weight"]) == expected
        assert horizon["bull_weight"] + horizon["bear_weight"] == 100


def test_cli_writes_utf8_json(tmp_path):
    module = load_module()
    input_path = tmp_path / "scores.json"
    output_path = tmp_path / "weights.json"
    payload = valid_payload()
    payload["horizons"]["short_term_20d"]["factors"][
        "fundamentals"
    ]["rationale"] = "半年报收入和利润增长。"
    input_path.write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )

    assert module.main([str(input_path), "--output", str(output_path)]) == 0

    text = output_path.read_text(encoding="utf-8")
    assert "半年报收入和利润增长。" in text
    assert json.loads(text)["horizons"]["short_term_20d"]["bull_weight"] == 44
