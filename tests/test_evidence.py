import copy
import json
import math
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from importlib import resources
from pathlib import Path

import pytest

from ashare_ai_agent.evidence import (
    EvidenceGate,
    EvidenceRejected,
    EvidenceResult,
    ValidationIssue,
)
from ashare_ai_agent.errors import AshareAgentError, ExitCode


ROOT_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "analysis-v1.json"
FIXED_EXAMPLE = (
    Path(__file__).resolve().parents[1] / "examples" / "603266.SH" / "analysis.json"
)
FIXED_NOW = datetime(2026, 7, 29, 12, 0, tzinfo=timezone(timedelta(hours=8)))
FRESHNESS_NOW = datetime(2026, 7, 31, 23, 59, tzinfo=timezone(timedelta(hours=8)))
LONG_AFTER_FIXTURE = datetime(2036, 7, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))


def rejected_codes(exc_info: pytest.ExceptionInfo[EvidenceRejected]) -> set[str]:
    return {issue.code for issue in exc_info.value.issues}


def add_calculation_source(
    valid_report: dict, source_id: str, unit: str, reported_value
) -> str:
    source = copy.deepcopy(valid_report["sources"][0])
    host_slug = source_id.replace("_", "-")
    source.update(
        {
            "id": source_id,
            "provider": f"Calculation Provider {source_id}",
            "url": f"https://{host_slug}.example/value",
            "unit": unit,
            "independent_group": f"calculation-{source_id}",
            "reported_value": reported_value,
            "reported_period": valid_report["trading_context"]["trade_date"],
        }
    )
    valid_report["sources"].append(source)
    return source_id


def test_valid_report_passes_and_recalculates_market_cap(valid_report):
    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert isinstance(result, EvidenceResult)
    assert result.report is not valid_report
    assert result.contract_valid is True
    assert result.scenario_eligible is True
    assert result.recalculated == {"market_cap_demo": 1000.0}
    assert result.warnings == ()


def test_public_value_objects_are_immutable(valid_report):
    issue = ValidationIssue("code", "$.path", "message", False)
    result = EvidenceGate().validate(valid_report, require_independent=True)

    with pytest.raises(FrozenInstanceError):
        issue.code = "changed"
    with pytest.raises(FrozenInstanceError):
        result.contract_valid = False


def test_result_recursively_freezes_report_and_recalculated(valid_report):
    result = EvidenceGate().validate(valid_report, require_independent=True)

    with pytest.raises(TypeError):
        result.report["instrument"]["name"] = "Changed"
    with pytest.raises(TypeError):
        result.report["sources"][0]["provider"] = "Changed"
    with pytest.raises(TypeError):
        result.recalculated["market_cap_demo"] = Decimal("1")


def test_result_does_not_alias_caller_and_can_be_thawed(valid_report):
    result = EvidenceGate().validate(valid_report, require_independent=True)
    valid_report["instrument"]["name"] = "Caller mutation"
    valid_report["calculations"][0]["expected"] = 1

    assert result.report["instrument"]["name"] == "Test A-Share Company"
    assert result.recalculated["market_cap_demo"] == Decimal("1000.0")

    report_copy = result.thaw_report()
    report_copy["instrument"]["name"] = "Mutable copy"
    assert report_copy["sources"] and isinstance(report_copy["sources"], list)
    assert result.thaw_recalculated(decimal_as_string=True) == {
        "market_cap_demo": "1000.00"
    }


@pytest.mark.parametrize(
    ("code", "exchange"),
    [("000001.SH", "SH"), ("600000.SZ", "SZ"), ("600000.SH", "SZ")],
)
def test_code_exchange_mismatch_is_rejected(valid_report, code, exchange):
    valid_report["instrument"]["code"] = code
    valid_report["instrument"]["exchange"] = exchange

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "instrument_exchange" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "code", ["430001.BJ", "830001.BJ", "870001.BJ", "880001.BJ", "920001.BJ"]
)
def test_supported_beijing_exchange_prefixes_pass(valid_report, code):
    valid_report["instrument"]["code"] = code
    valid_report["instrument"]["exchange"] = "BJ"

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.contract_valid is True


@pytest.mark.parametrize("code", ["400001.BJ", "800001.BJ"])
def test_arbitrary_four_or_eight_prefix_is_not_a_beijing_exchange_code(
    valid_report, code
):
    valid_report["instrument"]["code"] = code
    valid_report["instrument"]["exchange"] = "BJ"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "instrument_exchange" in rejected_codes(exc_info)


def test_arbitrary_nine_prefix_is_not_a_beijing_exchange_code(valid_report):
    valid_report["instrument"]["code"] = "999999.BJ"
    valid_report["instrument"]["exchange"] = "BJ"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "instrument_exchange" in rejected_codes(exc_info)


def test_http_source_is_rejected(valid_report):
    valid_report["sources"][0]["url"] = "http://provider-a.example/quote"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_https" in rejected_codes(exc_info)


def test_source_url_credentials_are_rejected(valid_report):
    valid_report["sources"][0]["url"] = "https://user:secret@provider-a.example/quote"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_credentials" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("field", "value", "expected_code"),
    [
        ("price", 10.06, "price_spread"),
        ("previous_close", 9.96, "previous_close_spread"),
    ],
)
def test_quote_spread_over_half_percent_is_rejected(
    valid_report, field, value, expected_code
):
    valid_report["price_checks"][1][field] = value

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert expected_code in rejected_codes(exc_info)


@pytest.mark.parametrize("mutation", ["missing", "duplicate"])
def test_missing_or_duplicate_validation_round_is_rejected(valid_report, mutation):
    if mutation == "missing":
        valid_report["validation_rounds"].pop()
    else:
        valid_report["validation_rounds"][2] = dict(
            valid_report["validation_rounds"][1]
        )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "validation_rounds" in rejected_codes(exc_info)


def test_round_evidence_must_reference_known_evidence(valid_report):
    valid_report["validation_rounds"][2]["evidence"] = ["unknown-review"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "validation_evidence" in rejected_codes(exc_info)


def test_provenance_round_requires_ok_source_evidence(valid_report):
    valid_report["sources"][0]["status"] = "stale"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "validation_evidence_status" in rejected_codes(exc_info)


def test_provenance_round_rejects_non_source_evidence(valid_report):
    valid_report["validation_rounds"][0]["evidence"] = ["market_cap_demo"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "validation_evidence_category" in rejected_codes(exc_info)


def test_cross_source_round_includes_all_price_check_sources(valid_report):
    valid_report["validation_rounds"][1]["evidence"] = ["quote_a"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "validation_evidence_category" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "evidence", [["risk.adverse_scenario"], ["market_cap_demo"]]
)
def test_risk_review_requires_calculation_and_risk_evidence(valid_report, evidence):
    valid_report["validation_rounds"][2]["evidence"] = evidence

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "validation_evidence_category" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "missing",
    sorted(
        {
            "risk.horizon",
            "risk.loss_tolerance",
            "risk.key_risks",
            "risk.invalidators",
            "risk.adverse_scenario",
        }
    ),
)
def test_risk_review_covers_every_required_risk_component(valid_report, missing):
    review = valid_report["validation_rounds"][2]["evidence"]
    review.remove(missing)

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=True
        )

    assert "validation_evidence_category" in rejected_codes(exc_info)


def test_calculation_expected_mismatch_is_rejected(valid_report):
    valid_report["calculations"][0]["expected"] = 999.0

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_mismatch" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("field_path", "value", "expected_code"),
    [
        (("sources", 0, "effective_at"), "2026-07-24T15:01:00+08:00", "source_effective_time"),
        (("sources", 0, "retrieved_at"), "2026-07-24T16:01:00+08:00", "source_retrieval_time"),
        (("as_of",), "2026-07-24T16:01:00+08:00", "verification_time"),
    ],
)
def test_future_evidence_timestamps_are_rejected(
    valid_report, field_path, value, expected_code
):
    target = valid_report
    for key in field_path[:-1]:
        target = target[key]
    target[field_path[-1]] = value

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert expected_code in rejected_codes(exc_info)


def test_non_shanghai_timezone_is_rejected(valid_report):
    valid_report["as_of"] = "2026-07-24T07:00:00+00:00"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "timestamp_timezone" in rejected_codes(exc_info)


def test_timestamp_requires_canonical_plus_eight_offset(valid_report):
    valid_report["as_of"] = "2026-07-24T15:00:00+0800"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "timestamp_timezone" in rejected_codes(exc_info)


def test_duplicate_independence_group_is_rejected(valid_report):
    valid_report["sources"][1]["independent_group"] = "test-provider-a"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_independence" in rejected_codes(exc_info)


def test_normalized_provider_names_must_be_independent(valid_report):
    valid_report["sources"][1]["provider"] = "  TEST   provider A  "

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_independence" in rejected_codes(exc_info)


def test_quote_url_origins_must_be_independent(valid_report):
    valid_report["sources"][1]["url"] = (
        "https://provider-a.example/independent-looking-path"
    )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_independence" in rejected_codes(exc_info)


def test_duplicate_source_id_is_rejected(valid_report):
    valid_report["sources"][1]["id"] = "quote_a"
    valid_report["price_checks"][1]["source_id"] = "quote_a"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_id" in rejected_codes(exc_info)


@pytest.mark.parametrize("status", ["stale", "error"])
def test_non_ok_critical_quote_source_is_rejected(valid_report, status):
    valid_report["sources"][0]["status"] = status

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "quote_source_status" in rejected_codes(exc_info)


def test_unresolved_corporate_action_is_rejected_even_when_downgraded(valid_report):
    valid_report["trading_context"]["corporate_actions_status"] = "unresolved"
    valid_report["conclusion"]["status"] = "insufficient_data"
    valid_report["conclusion"]["confidence"] = "insufficient"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "corporate_actions" in rejected_codes(exc_info)


def test_unresolved_corporate_action_requires_insufficient_conclusion(valid_report):
    valid_report["trading_context"]["corporate_actions_status"] = "unresolved"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert {"corporate_actions", "corporate_actions_conclusion"} <= rejected_codes(
        exc_info
    )


def test_wrong_round_status_and_confidence_mapping_is_rejected(valid_report):
    valid_report["validation_rounds"][0]["status"] = "warn"
    valid_report["conclusion"]["confidence"] = "high"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert {"conclusion_status", "conclusion_confidence"} <= rejected_codes(exc_info)


def test_failed_round_can_be_contract_valid_but_not_scenario_eligible(valid_report):
    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"]["status"] = "insufficient_data"
    valid_report["conclusion"]["confidence"] = "insufficient"

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.contract_valid is True
    assert result.scenario_eligible is False


@pytest.mark.parametrize("suspension_field", ["trading_context", "market_status"])
def test_suspended_report_is_contract_valid_when_correctly_downgraded(
    valid_report, suspension_field
):
    if suspension_field == "trading_context":
        valid_report["trading_context"]["suspended"] = True
    else:
        valid_report["market_status"] = "suspended"
    valid_report["conclusion"]["status"] = "insufficient_data"
    valid_report["conclusion"]["confidence"] = "insufficient"

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.contract_valid is True
    assert result.scenario_eligible is False


@pytest.mark.parametrize("suspension_field", ["trading_context", "market_status"])
def test_suspended_report_cannot_remain_verified(valid_report, suspension_field):
    if suspension_field == "trading_context":
        valid_report["trading_context"]["suspended"] = True
    else:
        valid_report["market_status"] = "suspended"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "suspension_conclusion" in rejected_codes(exc_info)


def test_non_high_confidence_requires_reason(valid_report):
    valid_report["conclusion"].pop("confidence_reason")

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "conclusion_confidence_reason" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "location",
    [
        ("root",),
        ("instrument",),
        ("sources", 0),
        ("calculations", 0, "operands", 0),
    ],
)
def test_unknown_properties_are_rejected(valid_report, location):
    target = valid_report
    if location != ("root",):
        for key in location:
            target = target[key]
    target["unexpected"] = True

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "schema_contract" in rejected_codes(exc_info)


def test_divide_by_zero_is_rejected(valid_report):
    numerator_source = add_calculation_source(valid_report, "zero_cny", "CNY", 10)
    denominator_source = add_calculation_source(
        valid_report, "zero_shares", "shares", 0
    )
    valid_report["calculations"].append(
        {
            "id": "zero_divide",
            "operation": "divide",
            "operands": [
                {"name": "numerator", "value": 10, "unit": "CNY", "source_ids": [numerator_source], "source_field": "reported_value"},
                {"name": "denominator", "value": 0, "unit": "shares", "source_ids": [denominator_source], "source_field": "reported_value"},
            ],
            "expected": 0,
            "unit": "CNY/share",
            "tolerance": 0,
            "period": "2026-07-24",
            "adjustment": "unadjusted",
        }
    )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_zero_denominator" in rejected_codes(exc_info)


def test_percent_change_zero_old_value_is_rejected(valid_report):
    old_source = add_calculation_source(valid_report, "percent_old", "CNY", 0)
    new_source = add_calculation_source(valid_report, "percent_new", "CNY", 10)
    valid_report["calculations"].append(
        {
            "id": "zero_percent_change",
            "operation": "percent_change",
            "operands": [
                {"name": "old", "value": 0, "unit": "CNY", "source_ids": [old_source], "source_field": "reported_value"},
                {"name": "new", "value": 10, "unit": "CNY", "source_ids": [new_source], "source_field": "reported_value"},
            ],
            "expected": 0,
            "unit": "%",
            "tolerance": 0,
            "period": "2026-07-24",
            "adjustment": "unadjusted",
        }
    )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_zero_denominator" in rejected_codes(exc_info)


def test_negative_share_count_operand_is_rejected(valid_report):
    valid_report["calculations"][0]["operands"][1]["value"] = -100
    valid_report["calculations"][0]["expected"] = -1000

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "negative_shares" in rejected_codes(exc_info)


def test_negative_share_unit_is_rejected_even_without_share_name(valid_report):
    operand = valid_report["calculations"][0]["operands"][1]
    operand["name"] = "equity_total"
    operand["value"] = -100
    valid_report["calculations"][0]["expected"] = -1000

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "negative_shares" in rejected_codes(exc_info)


@pytest.mark.parametrize("field", ["value", "expected"])
def test_non_finite_calculation_numbers_are_rejected(valid_report, field):
    if field == "value":
        valid_report["calculations"][0]["operands"][0][field] = math.nan
    else:
        valid_report["calculations"][0][field] = math.inf

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_non_finite" in rejected_codes(exc_info)


def test_calculation_operand_sources_must_exist(valid_report):
    valid_report["calculations"][0]["operands"][0]["source_ids"] = ["unknown"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_source" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("source_field", "operand_value", "expected"),
    [
        ("price", 10.1, 1010),
        ("previous_close", 9.8, 980),
        ("reported_value", 99, 990),
    ],
)
def test_operand_values_must_match_bound_source_fields(
    valid_report, source_field, operand_value, expected
):
    operand_index = 1 if source_field == "reported_value" else 0
    operand = valid_report["calculations"][0]["operands"][operand_index]
    operand["source_field"] = source_field
    operand["value"] = operand_value
    valid_report["calculations"][0]["expected"] = expected

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_source_value" in rejected_codes(exc_info)


def test_source_value_binding_does_not_use_calculation_tolerance(valid_report):
    calculation = valid_report["calculations"][0]
    calculation["operands"][0]["value"] = 20
    calculation["expected"] = 2000
    calculation["tolerance"] = 100

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_source_value" in rejected_codes(exc_info)


def test_reported_value_period_must_match_calculation_period(valid_report):
    valid_report["sources"][2]["reported_period"] = "2026-07-23"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_source_period" in rejected_codes(exc_info)


def test_calculation_operand_sources_must_be_ok(valid_report):
    stale_source = copy.deepcopy(valid_report["sources"][0])
    stale_source.update(
        {
            "id": "stale_calculation_source",
            "provider": "Stale Calculation Provider",
            "url": "https://stale-calculation.example/value",
            "status": "stale",
            "independent_group": "stale-calculation-provider",
        }
    )
    valid_report["sources"].append(stale_source)
    valid_report["calculations"][0]["operands"][0]["source_ids"] = [
        "stale_calculation_source"
    ]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_source_status" in rejected_codes(exc_info)


@pytest.mark.parametrize("relabeled_unit", ["kg", "seconds"])
def test_operand_units_must_match_source_metadata(valid_report, relabeled_unit):
    calculation = valid_report["calculations"][0]
    calculation["operands"][0]["unit"] = relabeled_unit
    calculation["unit"] = "*".join(sorted([relabeled_unit, "shares"]))

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_source_unit" in rejected_codes(exc_info)


def test_share_unit_alias_matches_source_and_operation_units(valid_report):
    valid_report["calculations"][0]["operands"][1]["unit"] = "share"

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.recalculated["market_cap_demo"] == 1000


def test_quote_derived_calculation_period_matches_trade_date(valid_report):
    valid_report["calculations"][0]["period"] = "2026-07-23"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_period" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("period", "expected_code"),
    [("FY2026", "calculation_period"), ("2026-07-23", "calculation_source_period")],
)
def test_non_quote_calculation_period_matches_reported_source(
    valid_report, period, expected_code
):
    calculation = valid_report["calculations"][0]
    calculation["operation"] = "add"
    calculation["operands"] = [
        {
            "name": "equity_total",
            "value": 100,
            "unit": "shares",
            "source_ids": ["filing_shares"],
            "source_field": "reported_value",
        },
        {
            "name": "new_shares",
            "value": 100,
            "unit": "shares",
            "source_ids": ["filing_shares"],
            "source_field": "reported_value",
        },
    ]
    calculation["expected"] = 200
    calculation["unit"] = "shares"
    calculation["period"] = period

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert expected_code in rejected_codes(exc_info)


def test_reported_value_calculation_accepts_matching_fiscal_period(valid_report):
    source = next(item for item in valid_report["sources"] if item["id"] == "filing_shares")
    source["reported_period"] = "2025-12-31"
    calculation = valid_report["calculations"][0]
    calculation["operation"] = "add"
    calculation["operands"] = [
        {
            "name": "equity_total",
            "value": 100,
            "unit": "shares",
            "source_ids": ["filing_shares"],
            "source_field": "reported_value",
        },
        {
            "name": "new_shares",
            "value": 100,
            "unit": "shares",
            "source_ids": ["filing_shares"],
            "source_field": "reported_value",
        },
    ]
    calculation["expected"] = 200
    calculation["unit"] = "shares"
    calculation["period"] = "2025-12-31"

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.thaw_report()["calculations"][0]["period"] == "2025-12-31"


def test_calculation_adjustment_matches_referenced_sources(valid_report):
    valid_report["calculations"][0]["adjustment"] = "forward_adjusted"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_adjustment" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("operation", "operand_units", "output_unit"),
    [
        ("add", ["CNY", "shares"], "CNY"),
        ("subtract", ["CNY", "shares"], "CNY"),
        ("multiply", ["CNY/share", "shares"], "CNY/share*shares"),
        ("divide", ["CNY", "shares"], "ratio"),
        ("percent_change", ["CNY", "shares"], "%"),
        ("percent_change", ["CNY", "CNY"], "ratio"),
    ],
)
def test_incompatible_calculation_units_are_rejected(
    valid_report, operation, operand_units, output_unit
):
    calculation = valid_report["calculations"][0]
    calculation["operation"] = operation
    calculation["operands"] = []
    for index, unit in enumerate(operand_units):
        source_id = add_calculation_source(
            valid_report,
            f"incompatible_{index}",
            unit,
            10 if index == 0 else 2,
        )
        calculation["operands"].append(
            {
                "name": "left" if index == 0 else "right",
                "value": 10 if index == 0 else 2,
                "unit": unit,
                "source_ids": [source_id],
                "source_field": "reported_value",
            }
        )
    calculation["expected"] = {
        "add": 12,
        "subtract": 8,
        "multiply": 20,
        "divide": 5,
        "percent_change": -80,
    }[operation]
    calculation["unit"] = output_unit

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_unit" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("operation", "values", "expected", "operand_units", "output_unit"),
    [
        ("add", [10, 5, 2], 17, ["CNY/share"] * 3, "CNY/share"),
        ("subtract", [10, 5, 2], 3, ["CNY/share"] * 3, "CNY/share"),
        ("multiply", [10, 5], 50, ["CNY/share", "shares"], "CNY"),
        ("divide", [100, 5], 20, ["CNY/share", "CNY/share"], "ratio"),
        ("percent_change", [10, 12], 20, ["CNY/share", "CNY/share"], "%"),
    ],
)
def test_supported_operations_are_recalculated(
    valid_report, operation, values, expected, operand_units, output_unit
):
    calculation = valid_report["calculations"][0]
    calculation["operation"] = operation
    calculation["operands"] = []
    for index, value in enumerate(values):
        unit = operand_units[index]
        source_id = add_calculation_source(
            valid_report, f"supported_{index}", unit, value
        )
        calculation["operands"].append(
            {
                "name": f"operand_{index}",
                "value": value,
                "unit": unit,
                "source_ids": [source_id],
                "source_field": "reported_value",
            }
        )
    calculation["expected"] = expected
    calculation["unit"] = output_unit

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.recalculated["market_cap_demo"] == pytest.approx(expected)


def test_decimal_addition_is_exact_at_zero_tolerance(valid_report):
    left = add_calculation_source(valid_report, "decimal_left", "CNY", 0.1)
    right = add_calculation_source(valid_report, "decimal_right", "CNY", 0.2)
    calculation = valid_report["calculations"][0]
    calculation.update(
        {
            "operation": "add",
            "operands": [
                {"name": "left", "value": 0.1, "unit": "CNY", "source_ids": [left], "source_field": "reported_value"},
                {"name": "right", "value": 0.2, "unit": "CNY", "source_ids": [right], "source_field": "reported_value"},
            ],
            "expected": 0.3,
            "unit": "CNY",
            "tolerance": 0,
        }
    )

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.recalculated["market_cap_demo"] == Decimal("0.3")


def test_decimal_detects_mismatch_above_float_integer_precision(valid_report):
    exact_value = 2**53 + 1
    left = add_calculation_source(valid_report, "large_left", "count", exact_value)
    right = add_calculation_source(valid_report, "large_right", "count", 0)
    calculation = valid_report["calculations"][0]
    calculation.update(
        {
            "operation": "add",
            "operands": [
                {"name": "left", "value": exact_value, "unit": "count", "source_ids": [left], "source_field": "reported_value"},
                {"name": "right", "value": 0, "unit": "count", "source_ids": [right], "source_field": "reported_value"},
            ],
            "expected": exact_value - 1,
            "unit": "count",
            "tolerance": 0,
        }
    )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "calculation_mismatch" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "numeric_path",
    ["price", "previous_close", "operand", "expected", "tolerance"],
)
def test_huge_numeric_values_raise_structured_rejection(valid_report, numeric_path):
    huge_integer = 10**10000
    if numeric_path in {"price", "previous_close"}:
        valid_report["price_checks"][0][numeric_path] = huge_integer
    elif numeric_path == "operand":
        valid_report["calculations"][0]["operands"][0]["value"] = huge_integer
    else:
        valid_report["calculations"][0][numeric_path] = huge_integer

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "numeric_conversion" in rejected_codes(exc_info)


def test_price_checks_match_instrument_and_trade_date(valid_report):
    valid_report["price_checks"][1]["instrument_name"] = "Wrong Company"
    valid_report["price_checks"][1]["trade_date"] = "2026-07-23"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert {"instrument_name", "trade_date"} <= rejected_codes(exc_info)


@pytest.mark.parametrize(("field", "value"), [("currency", "USD"), ("unit", "shares")])
def test_price_check_sources_require_cny_per_share_metadata(valid_report, field, value):
    valid_report["sources"][0][field] = value

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "quote_source_metadata" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("field_path", "value"),
    [
        (("as_of",), "2099-01-02T15:00:00+08:00"),
        (("verification", "verified_at"), "2099-01-02T16:00:00+08:00"),
        (("sources", 0, "effective_at"), "2099-01-02T15:00:00+08:00"),
        (("sources", 0, "retrieved_at"), "2099-01-02T16:00:00+08:00"),
    ],
)
def test_report_and_source_timestamps_cannot_be_in_future(
    valid_report, field_path, value
):
    target = valid_report
    for key in field_path[:-1]:
        target = target[key]
    target[field_path[-1]] = value

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FIXED_NOW).validate(
            valid_report, require_independent=True
        )

    assert "future_timestamp" in rejected_codes(exc_info)


def test_trade_dates_cannot_be_in_future(valid_report):
    valid_report["trading_context"]["trade_date"] = "2099-01-02"
    for price_check in valid_report["price_checks"]:
        price_check["trade_date"] = "2099-01-02"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FIXED_NOW).validate(
            valid_report, require_independent=True
        )

    assert "future_date" in rejected_codes(exc_info)


def test_trade_date_cannot_be_after_as_of_date(valid_report):
    valid_report["trading_context"]["trade_date"] = "2026-07-25"
    valid_report["calculations"][0]["period"] = "2026-07-25"
    valid_report["sources"][2]["reported_period"] = "2026-07-25"
    for price_check in valid_report["price_checks"]:
        price_check["trade_date"] = "2026-07-25"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FIXED_NOW).validate(
            valid_report, require_independent=True
        )

    assert "trade_date_as_of" in rejected_codes(exc_info)


def test_seven_calendar_day_freshness_boundary_remains_verified(valid_report):
    result = EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
        valid_report, require_independent=True
    )

    assert result.report["conclusion"]["status"] == "verified"
    assert result.scenario_eligible is True


def test_historical_research_cannot_remain_verified_or_scenario_eligible(valid_report):
    valid_report["as_of"] = "2020-07-24T15:00:00+08:00"
    valid_report["verification"]["verified_at"] = "2020-07-24T16:00:00+08:00"
    valid_report["trading_context"]["trade_date"] = "2020-07-24"
    for source in valid_report["sources"]:
        source["effective_at"] = "2020-07-24T15:00:00+08:00"
        source["retrieved_at"] = "2020-07-24T15:10:00+08:00"
        if "reported_period" in source:
            source["reported_period"] = "2020-07-24"
    for check in valid_report["price_checks"]:
        check["trade_date"] = "2020-07-24"
    valid_report["calculations"][0]["period"] = "2020-07-24"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=True
        )

    assert "evidence_freshness_conclusion" in rejected_codes(exc_info)

    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="The research date is outside the freshness window.",
    )
    result = EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
        valid_report, require_independent=True
    )
    assert result.scenario_eligible is False
    assert "evidence_freshness" in {warning.code for warning in result.warnings}


def test_unknown_market_status_requires_insufficient_conclusion(valid_report):
    valid_report["market_status"] = "unknown"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=True
        )

    assert "market_status_conclusion" in rejected_codes(exc_info)

    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="The market status is unknown.",
    )
    result = EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
        valid_report, require_independent=True
    )
    assert result.scenario_eligible is False


def test_source_effective_time_cannot_follow_retrieval(valid_report):
    valid_report["sources"][0]["retrieved_at"] = "2026-07-24T14:59:00+08:00"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "source_time_order" in rejected_codes(exc_info)


def test_quote_effective_date_matches_price_check_trade_date(valid_report):
    valid_report["sources"][0]["effective_at"] = "2026-07-23T15:00:00+08:00"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "quote_effective_date" in rejected_codes(exc_info)


def test_impossible_trade_dates_are_rejected(valid_report):
    valid_report["trading_context"]["trade_date"] = "2026-02-30"
    for price_check in valid_report["price_checks"]:
        price_check["trade_date"] = "2026-02-30"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FIXED_NOW).validate(
            valid_report, require_independent=True
        )

    assert "date_format" in rejected_codes(exc_info)


def test_impossible_timestamp_is_structured(valid_report):
    valid_report["as_of"] = "2026-02-30T15:00:00+08:00"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FIXED_NOW).validate(
            valid_report, require_independent=True
        )

    assert "timestamp_format" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("risk_field", "value", "expected_code"),
    [
        ("horizon", "soon", "risk_horizon"),
        ("loss_tolerance", "low", "risk_loss_tolerance"),
        ("adverse_scenario", "bad", "risk_adverse_scenario"),
    ],
)
def test_risk_bounds_must_be_meaningful(
    valid_report, risk_field, value, expected_code
):
    valid_report["risk"][risk_field] = value

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert expected_code in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "key_risks",
    [
        ["none", "A substantive demand risk", "A substantive policy risk"],
        ["Duplicate risk", " duplicate---RISK ", "A substantive policy risk"],
        ["tiny", "A substantive demand risk", "A substantive policy risk"],
    ],
)
def test_key_risks_are_unique_non_placeholder_and_substantive(valid_report, key_risks):
    valid_report["risk"]["key_risks"] = key_risks

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=True
        )

    assert "risk_key_risks" in rejected_codes(exc_info)


def test_concise_substantive_chinese_risks_are_accepted(valid_report):
    valid_report["risk"]["key_risks"] = ["需求下降", "成本上升", "政策变化"]
    valid_report["risk"]["invalidators"] = ["若证据不一致则研究失效"]
    valid_report["risk"]["adverse_scenario"] = "研究值下降至少15%"

    result = EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
        valid_report, require_independent=True
    )

    assert result.contract_valid is True


@pytest.mark.parametrize("invalidator", ["none", "Evidence may change", "待定"])
def test_invalidators_require_non_placeholder_failure_condition(
    valid_report, invalidator
):
    valid_report["risk"]["invalidators"] = [invalidator]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=True
        )

    assert "risk_invalidators" in rejected_codes(exc_info)


def test_positive_quantified_scenario_is_not_adverse(valid_report):
    valid_report["risk"]["adverse_scenario"] = "15% gain in the bounded scenario"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=True
        )

    assert "risk_adverse_scenario" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "field_path",
    [
        ("instrument", "name"),
        ("verification", "method"),
        ("verification", "verified_by"),
        ("sources", 0, "id"),
        ("sources", 0, "provider"),
        ("sources", 0, "independent_group"),
        ("risk", "key_risks", 0),
        ("risk", "invalidators", 0),
        ("calculations", 0, "id"),
        ("calculations", 0, "operands", 0, "name"),
    ],
)
def test_required_identity_and_risk_strings_reject_whitespace(
    valid_report, field_path
):
    target = valid_report
    for key in field_path[:-1]:
        target = target[key]
    target[field_path[-1]] = "   "

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "schema_contract" in rejected_codes(exc_info)


def test_scenario_number_is_not_a_bounded_adverse_scenario(valid_report):
    valid_report["risk"]["adverse_scenario"] = "Scenario 2: bad"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "risk_adverse_scenario" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "adverse_scenario", ["maximum uncertainty", "between bad outcomes"]
)
def test_bound_words_without_magnitude_are_not_quantified(
    valid_report, adverse_scenario
):
    valid_report["risk"]["adverse_scenario"] = adverse_scenario

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "risk_adverse_scenario" in rejected_codes(exc_info)


def test_legacy_known_gaps_require_insufficient_data_status(valid_report):
    valid_report["known_gaps"] = ["A material test evidence gap remains"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    known_gap_issue = next(
        issue for issue in exc_info.value.issues if issue.code == "known_gaps"
    )
    assert known_gap_issue.path == "$.known_gaps"
    assert known_gap_issue.critical is True


def test_legacy_known_gaps_accept_independent_insufficient_data(valid_report):
    valid_report["known_gaps"] = ["A material test evidence gap remains"]
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="A material evidence gap prevents a safe conclusion.",
    )

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.contract_valid is True
    assert result.scenario_eligible is False
    assert "known_gaps" not in {warning.code for warning in result.warnings}


@pytest.mark.parametrize(
    "directional_text",
    [
        "Buy immediately",
        "Immediately buy",
        "Sell now",
        "add position",
        "reduce position",
        "full position",
        "clear position",
        "go all-in",
        "建议立即买入",
        "立即全仓买入",
        "现在就买入",
        "应当马上清仓",
        "现在加仓",
        "立即减仓",
        "建议满仓",
        "建议投资者减仓",
        "建议您清仓",
        "建议大家满仓",
        "全仓买入",
        "全部卖出",
        "梭哈",
    ],
)
def test_insufficient_data_rejects_directional_conclusion_summary(
    valid_report, directional_text
):
    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="A validation round failed.",
        summary=directional_text,
    )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    directional_issue = next(
        issue for issue in exc_info.value.issues if issue.code == "directional_language"
    )
    assert directional_issue.path == "$.conclusion.summary"
    assert directional_issue.critical is True


def test_insufficient_data_rejects_directional_opinion_with_exact_path(valid_report):
    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="A validation round failed.",
    )
    valid_report["opinions"] = ["Risk remains material.", "Sell now"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    directional_issue = next(
        issue for issue in exc_info.value.issues if issue.code == "directional_language"
    )
    assert directional_issue.path == "$.opinions[1]"
    assert directional_issue.critical is True


def test_low_confidence_rejects_directional_language(valid_report):
    valid_report["conclusion"].update(
        confidence="low",
        confidence_reason="Evidence supports only low confidence.",
        summary="Buy immediately",
    )

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "directional_language" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    "nondirectional_text",
    [
        "Revenue may decline by 10%.",
        "主力资金正在减仓，构成看空证据",
        "The bear case is that investors reduce the position after earnings.",
        "The portfolio already has a full position.",
        "The bull case assumes all-in financing.",
        "散户曾在高点梭哈，构成风险证据",
    ],
)
def test_insufficient_data_allows_nondirectional_risk_description(
    valid_report, nondirectional_text
):
    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="A validation round failed.",
        summary=nondirectional_text,
    )
    valid_report["opinions"] = [nondirectional_text]

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.contract_valid is True
    assert result.scenario_eligible is False


def test_independent_verification_is_required_when_requested(valid_report):
    valid_report["verification"]["not_independently_verified"] = True

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert exc_info.value.exit_code == ExitCode.EVIDENCE_REJECTED
    assert "independent_verification" in rejected_codes(exc_info)


def test_missing_independent_verification_is_warning_when_not_required(valid_report):
    valid_report["verification"]["not_independently_verified"] = True
    valid_report["validation_rounds"][0]["status"] = "warn"
    valid_report["conclusion"]["status"] = "verified_with_limits"

    result = EvidenceGate().validate(valid_report, require_independent=False)

    assert result.contract_valid is True
    assert result.scenario_eligible is False
    warning_codes = {warning.code for warning in result.warnings}
    assert warning_codes == {"validation_round_warning", "independent_verification"}
    assert all(warning.critical is False for warning in result.warnings)


def test_non_independent_report_cannot_claim_verified_high(valid_report):
    valid_report["verification"]["not_independently_verified"] = True
    valid_report["conclusion"]["confidence"] = "high"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
            valid_report, require_independent=False
        )

    assert "independent_conclusion" in rejected_codes(exc_info)


@pytest.mark.parametrize(
    ("status", "confidence", "round_status"),
    [
        ("verified_with_limits", "medium", "warn"),
        ("insufficient_data", "low", "fail"),
    ],
)
def test_non_independent_report_accepts_only_limited_conclusion_pairs(
    valid_report, status, confidence, round_status
):
    valid_report["verification"]["not_independently_verified"] = True
    valid_report["validation_rounds"][0]["status"] = round_status
    valid_report["conclusion"].update(
        status=status,
        confidence=confidence,
        confidence_reason="This report is a non-independent demonstration.",
    )

    result = EvidenceGate(now=lambda: FRESHNESS_NOW).validate(
        valid_report, require_independent=False
    )

    assert result.contract_valid is True
    assert result.scenario_eligible is False


def test_non_independent_fixture_with_known_gaps_is_failed_closed():
    result = EvidenceGate(now=lambda: LONG_AFTER_FIXTURE).load(
        FIXED_EXAMPLE, require_independent=False
    )

    assert result.contract_valid is True
    assert result.scenario_eligible is False
    assert result.report["conclusion"]["status"] == "insufficient_data"
    assert result.report["conclusion"]["confidence"] == "low"


def test_canonical_analysis_contract_accepts_normalized_optional_scenario(valid_report):
    from ashare_ai_agent.mirofish_client import PINNED_MIROFISH_COMMIT
    from ashare_ai_agent.scenario_contract import normalize_scenario, thaw_scenario
    from ashare_ai_agent.scenario_seed import build_seed

    generated_at = datetime(2026, 7, 29, 1, 2, 3, tzinfo=timezone.utc)
    evidence_hash = build_seed(valid_report, generated_at=generated_at).evidence_hash
    valid_report["scenario"] = thaw_scenario(
        normalize_scenario(
            valid_report,
            {
                "content": {
                    "markdown": "A bounded synthetic pathway.",
                    "supporting_mechanisms": ["Demand remains resilient."],
                    "opposing_mechanisms": ["Input costs rise."],
                    "observable_triggers": ["A filed report confirms demand."],
                    "invalidation_conditions": [
                        "The cited demand evidence reverses."
                    ],
                }
            },
            mirofish_commit=PINNED_MIROFISH_COMMIT,
            evidence_hash=evidence_hash,
            generated_at=generated_at,
        )
    )

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.report["scenario"]["type"] == "synthesized_scenario"


def test_schema_version_is_strict(valid_report):
    valid_report["schema_version"] = "2.0"

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "schema_contract" in rejected_codes(exc_info)


def test_root_and_package_schemas_are_byte_identical():
    packaged_schema = resources.files("ashare_ai_agent.schemas").joinpath(
        "analysis-v1.json"
    )

    assert packaged_schema.read_bytes() == ROOT_SCHEMA.read_bytes()
    assert json.loads(packaged_schema.read_text(encoding="utf-8"))["$id"].endswith(
        "analysis-v1.json"
    )


def test_load_reads_valid_json_from_path(valid_report, tmp_path):
    report_path = tmp_path / "analysis.json"
    report_path.write_text(json.dumps(valid_report), encoding="utf-8")

    result = EvidenceGate().load(report_path, require_independent=True)

    assert result.recalculated["market_cap_demo"] == 1000.0


def test_load_preserves_high_precision_decimal_values(valid_report, tmp_path):
    left_source = add_calculation_source(valid_report, "precision_left", "CNY", 111.125)
    right_source = add_calculation_source(valid_report, "precision_right", "CNY", 222.25)
    calculation = valid_report["calculations"][0]
    calculation.update(
        {
            "operation": "add",
            "operands": [
                {
                    "name": "left",
                    "value": 111.125,
                    "unit": "CNY",
                    "source_ids": [left_source],
                    "source_field": "reported_value",
                },
                {
                    "name": "right",
                    "value": 222.25,
                    "unit": "CNY",
                    "source_ids": [right_source],
                    "source_field": "reported_value",
                },
            ],
            "expected": 333.375,
            "unit": "CNY",
            "tolerance": 0,
        }
    )
    left = "0.1234567890123456789012345678901234567890"
    right = "0.0000000000000000000000000000000000000001"
    expected = "0.1234567890123456789012345678901234567891"
    contents = json.dumps(valid_report)
    contents = contents.replace("111.125", left)
    contents = contents.replace("222.25", right)
    contents = contents.replace("333.375", expected)
    report_path = tmp_path / "high-precision-analysis.json"
    report_path.write_text(contents, encoding="utf-8")

    result = EvidenceGate().load(report_path, require_independent=True)

    assert result.recalculated["market_cap_demo"] == Decimal(expected)


@pytest.mark.parametrize(
    ("filename", "contents", "expected_code"),
    [
        ("invalid.json", "{not json", "invalid_json"),
        ("nonfinite.json", '{"value": NaN}', "invalid_json"),
    ],
)
def test_load_invalid_json_raises_structured_error(
    tmp_path, filename, contents, expected_code
):
    report_path = tmp_path / filename
    report_path.write_text(contents, encoding="utf-8")

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().load(report_path, require_independent=True)

    assert expected_code in rejected_codes(exc_info)


def test_load_missing_file_raises_typed_error(tmp_path):
    with pytest.raises(AshareAgentError) as exc_info:
        EvidenceGate().load(tmp_path / "missing.json", require_independent=True)

    assert not isinstance(exc_info.value, (FileNotFoundError, json.JSONDecodeError))
    assert isinstance(exc_info.value, EvidenceRejected)
    assert "io_error" in {issue.code for issue in exc_info.value.issues}
