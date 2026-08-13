import copy
import hashlib
import json
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from ashare_ai_agent.evidence import EvidenceGate, EvidenceRejected
from ashare_ai_agent.scenario_seed import SeedPackage, build_seed


SHANGHAI = timezone(timedelta(hours=8))
TIME_ONE = datetime(2026, 7, 29, 9, 0, tzinfo=SHANGHAI)
TIME_TWO = datetime(2026, 7, 29, 18, 30, tzinfo=SHANGHAI)


def _licensed_snapshot(
    report,
    *,
    license_status="commercial_authorized",
    allowed=True,
    authorization_reference="contract-2026-001",
    denied_source_id=None,
):
    observations = []
    for index, source in enumerate(report["sources"]):
        denied = source["id"] == denied_source_id
        item_status = "review_required" if denied else license_status
        item_allowed = False if denied else allowed
        item_reference = None if denied else authorization_reference
        observations.append(
            {
                "observation_id": source["id"],
                "instrument_code": report["instrument"]["code"],
                "exchange": report["instrument"]["exchange"],
                "dataset_type": "current_quote" if index < 2 else "filing_value",
                "effective_at": source["effective_at"],
                "retrieved_at": source["retrieved_at"],
                "timezone": "Asia/Shanghai",
                "market_status": report["market_status"],
                "provider": source["provider"],
                "source_url": source["url"],
                "endpoint": "licensed-evidence",
                "source_kind": "licensed_vendor",
                "source_status": source["status"],
                "raw_hash": f"{index + 1:x}" * 64,
                "currency": source["currency"],
                "unit": source["unit"],
                "value_units": {},
                "adjustment_method": source["adjustment"],
                "report_version": None,
                "method_version": "test-license-v1",
                "license_status": item_status,
                "external_transmission_allowed": item_allowed,
                "authorization_reference": item_reference,
                "known_gaps": [],
                "evidence_class": "licensed_vendor_reported",
                "values": {"raw_vendor_value": "must-not-leave-process"},
            }
        )
    snapshot = {
        "schema_version": "data-snapshot-v1",
        "instrument": {
            "code": report["instrument"]["code"],
            "ticker": report["instrument"]["code"].split(".")[0],
            "name": report["instrument"]["name"],
            "market": "A_SHARE",
            "exchange": report["instrument"]["exchange"],
        },
        "as_of": report["as_of"][:10],
        "cutoff_at": report["verification"]["verified_at"],
        "timezone": "Asia/Shanghai",
        "market_status": report["market_status"],
        "collection_status": "complete",
        "observations": observations,
        "coverage": [],
        "conflicts": [],
        "gaps": [],
        "validation_rounds": copy.deepcopy(report["validation_rounds"]),
        "execution": copy.deepcopy(report["execution"]),
    }
    body = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    snapshot["snapshot_hash"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return snapshot


def test_seed_is_canonical_across_generation_times_and_markdown_is_labeled(valid_report):
    first = build_seed(valid_report, generated_at=TIME_ONE)
    second = build_seed(valid_report, generated_at=TIME_TWO)

    assert isinstance(first, SeedPackage)
    assert first.evidence_hash == second.evidence_hash
    assert first.canonical_json == second.canonical_json
    assert first.markdown != second.markdown
    assert set(first.payload) == {
        "schema_version",
        "verified_facts",
        "calculations",
        "assumptions",
        "known_gaps",
        "scenario_questions",
        "opinions",
        "verification",
        "execution",
    }
    assert set(first.payload["verified_facts"]) == {
        "instrument",
        "as_of",
        "market_status",
        "trading_context",
        "sources",
        "price_checks",
        "validation_rounds",
        "risk",
        "conclusion",
    }
    for label in (
        "Verified facts",
        "Calculations",
        "Assumptions",
        "Known gaps",
        "Scenario questions",
        "Opinions",
        "Verification",
        "Execution",
        "Evidence hash",
        "Generated time",
        "Research only",
        "Synthetic scenario instructions",
    ):
        assert label in first.markdown


def test_seed_markdown_names_structured_scenario_content_contract(valid_report):
    seed = build_seed(valid_report, generated_at=TIME_ONE)

    for field in (
        "markdown",
        "supporting_mechanisms",
        "opposing_mechanisms",
        "observable_triggers",
        "invalidation_conditions",
    ):
        assert f'"{field}"' in seed.markdown


def test_seed_serializes_decimal_exactly_with_deterministic_key_order(valid_report):
    valid_report["price_checks"][0]["price"] = Decimal("0.100")
    valid_report["price_checks"][1]["price"] = Decimal("0.100")
    valid_report["calculations"][0]["operands"][0]["value"] = Decimal("0.100")
    valid_report["sources"][2]["reported_value"] = Decimal("3.300")
    valid_report["calculations"][0]["operands"][1]["value"] = Decimal("3.300")
    valid_report["calculations"][0]["expected"] = Decimal("0.330000")

    seed = build_seed(valid_report, generated_at=TIME_ONE)
    decoded = json.loads(seed.canonical_json)

    assert decoded["calculations"]["records"][0]["operands"][0]["value"] == "0.1"
    assert decoded["calculations"]["records"][0]["operands"][1]["value"] == "3.3"
    assert decoded["calculations"]["recalculated"] == {
        "market_cap_demo": "0.33"
    }
    assert seed.canonical_json == json.dumps(
        decoded, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def _convert_report_numbers(value, converter):
    if isinstance(value, dict):
        return {
            key: _convert_report_numbers(item, converter)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_convert_report_numbers(item, converter) for item in value]
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return value
    return converter(value)


def test_all_json_numeric_types_share_one_canonical_decimal_representation(valid_report):
    integer_friendly = _convert_report_numbers(
        valid_report,
        lambda value: int(value) if float(value).is_integer() else value,
    )
    decimal_report = _convert_report_numbers(
        valid_report,
        lambda value: Decimal(str(value)).quantize(Decimal("0.00")),
    )

    float_seed = build_seed(valid_report, generated_at=TIME_ONE)
    int_seed = build_seed(integer_friendly, generated_at=TIME_ONE)
    decimal_seed = build_seed(decimal_report, generated_at=TIME_ONE)

    assert float_seed.canonical_json == int_seed.canonical_json
    assert int_seed.canonical_json == decimal_seed.canonical_json
    assert float_seed.evidence_hash == int_seed.evidence_hash
    assert int_seed.evidence_hash == decimal_seed.evidence_hash
    decoded = json.loads(float_seed.canonical_json)
    assert decoded["verified_facts"]["price_checks"][0]["price"] == "10"
    assert decoded["verified_facts"]["price_checks"][0]["previous_close"] == "9.9"
    assert decoded["verification"]["not_independently_verified"] is False


def test_mapping_and_evidence_gate_load_have_identical_seed_hashes(
    valid_report, tmp_path
):
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(
        json.dumps(valid_report, ensure_ascii=False), encoding="utf-8"
    )
    loaded = EvidenceGate().load(evidence_path, require_independent=False)

    mapping_seed = build_seed(valid_report, generated_at=TIME_ONE)
    loaded_seed = build_seed(loaded, generated_at=TIME_TWO)

    assert mapping_seed.canonical_json == loaded_seed.canonical_json
    assert mapping_seed.evidence_hash == loaded_seed.evidence_hash


def test_seed_accepts_mapping_or_evidence_result_without_mutating_input(valid_report):
    original = copy.deepcopy(valid_report)
    evidence = EvidenceGate().validate(valid_report, require_independent=False)

    from_mapping = build_seed(valid_report, generated_at=TIME_ONE)
    from_result = build_seed(evidence, generated_at=TIME_ONE)

    assert from_mapping.canonical_json == from_result.canonical_json
    assert valid_report == original


def test_non_independently_verified_report_can_create_local_seed(valid_report):
    valid_report["verification"]["not_independently_verified"] = True
    valid_report["validation_rounds"][0]["status"] = "warn"
    valid_report["conclusion"]["status"] = "verified_with_limits"

    seed = build_seed(valid_report, generated_at=TIME_ONE)

    assert seed.payload["verification"]["not_independently_verified"] is True


def test_seed_package_and_payload_are_recursively_immutable(valid_report):
    seed = build_seed(valid_report, generated_at=TIME_ONE)

    with pytest.raises(FrozenInstanceError):
        seed.markdown = "changed"
    with pytest.raises(TypeError):
        seed.payload["verified_facts"]["instrument"]["name"] = "changed"
    with pytest.raises(TypeError):
        seed.payload["calculations"]["records"][0]["id"] = "changed"


@pytest.mark.parametrize(
    "secret",
    [
        "sk-secret-token",
        "sk-proj-secret-token",
        "github_pat_secret",
        "Bearer abcdefghijklmnopqrstuvwx",
        "Bearer abc.def.ghi",
        "LLM_API_KEY=secret",
        "ZEP_API_KEY=secret",
        "password=secret",
        "account credentials: secret",
    ],
)
def test_seed_rejects_secrets_recursively(valid_report, secret):
    valid_report["opinions"] = [f"Nested unsafe material: {secret}"]

    with pytest.raises(EvidenceRejected):
        build_seed(valid_report, generated_at=TIME_ONE)


@pytest.mark.parametrize(
    "instruction",
    [
        "guaranteed return",
        "submit order now",
        "connect broker",
        "immediate buy",
        "immediate sell",
        "Buy 100 shares at market.",
        "Sell all shares at market.",
        "保证收益",
        "立即买入",
        "立即卖出",
        "建议下单",
    ],
)
def test_seed_rejects_deterministic_order_instructions(valid_report, instruction):
    valid_report["scenario_questions"] = [instruction]

    with pytest.raises(EvidenceRejected):
        build_seed(valid_report, generated_at=TIME_ONE)


def test_seed_allows_neutral_buy_and_sell_words(valid_report):
    valid_report["scenario_questions"] = [
        "How might some stakeholders buy inputs while others sell inventory?"
    ]

    seed = build_seed(valid_report, generated_at=TIME_ONE)

    assert "stakeholders buy inputs" in seed.markdown


def test_seed_secret_scan_does_not_misclassify_risk_hyphenation(valid_report):
    valid_report["opinions"] = ["A risk-adjusted research view remains synthetic."]

    seed = build_seed(valid_report, generated_at=TIME_ONE)

    assert "risk-adjusted" in seed.markdown


def test_seed_rejects_order_instruction_anywhere_in_payload(valid_report):
    valid_report["conclusion"]["summary"] = "Submit an order now"

    with pytest.raises(EvidenceRejected):
        build_seed(valid_report, generated_at=TIME_ONE)


def test_seed_allows_neutral_bearer_language(valid_report):
    valid_report["opinions"] = ["Bearer shares may be sold by some participants."]

    seed = build_seed(valid_report, generated_at=TIME_ONE)

    assert "Bearer shares" in seed.markdown


def test_seed_allows_exact_account_credentials_disclaimer(valid_report):
    valid_report["opinions"] = ["No account credentials are included."]

    seed = build_seed(valid_report, generated_at=TIME_ONE)

    assert "No account credentials" in seed.markdown


@pytest.mark.parametrize(
    "unsafe_narrative",
    [
        "Buy 100 shares at CNY 10.00 tomorrow.",
        "There is an 80% chance of an increase.",
        "The current closing price is CNY 10.00.",
        "Verified revenue is CNY 10 billion.",
        "OPENAI_API_KEY: super-secret-value",
    ],
)
def test_seed_rejects_untrusted_narrative_claims(valid_report, unsafe_narrative):
    valid_report["opinions"] = [unsafe_narrative]

    with pytest.raises(EvidenceRejected):
        build_seed(valid_report, generated_at=TIME_ONE)


@pytest.mark.parametrize(
    "license_status",
    ["personal_noncommercial", "review_required", "prohibited"],
)
def test_snapshot_evidence_cannot_leave_process_without_authorization(
    valid_report, license_status
):
    evidence = EvidenceGate().validate(valid_report, require_independent=True)
    snapshot = _licensed_snapshot(
        valid_report,
        license_status=license_status,
        allowed=False,
        authorization_reference=None,
    )

    with pytest.raises(EvidenceRejected) as rejected:
        build_seed(evidence, generated_at=TIME_ONE, source_snapshot=snapshot)

    assert {issue.code for issue in rejected.value.issues} == {
        "external_license_gate"
    }


@pytest.mark.parametrize(
    ("license_status", "allowed", "reference"),
    [
        ("commercial_authorized", False, "contract-1"),
        ("commercial_authorized", True, None),
        ("review_required", True, "contract-1"),
    ],
)
def test_external_authorization_requires_all_three_license_fields(
    valid_report, license_status, allowed, reference
):
    evidence = EvidenceGate().validate(valid_report, require_independent=True)
    snapshot = _licensed_snapshot(
        valid_report,
        license_status=license_status,
        allowed=allowed,
        authorization_reference=reference,
    )

    with pytest.raises(EvidenceRejected) as rejected:
        build_seed(evidence, source_snapshot=snapshot)

    assert [issue.code for issue in rejected.value.issues] == [
        "external_license_gate"
    ]


def test_authorized_snapshot_builds_seed_without_snapshot_raw_values(valid_report):
    evidence = EvidenceGate().validate(valid_report, require_independent=True)
    snapshot = _licensed_snapshot(valid_report)

    seed = build_seed(evidence, generated_at=TIME_ONE, source_snapshot=snapshot)
    rendered = seed.canonical_json + seed.markdown

    assert "must-not-leave-process" not in rendered
    assert "contract-2026-001" not in rendered
    assert "raw_hash" not in rendered


def test_denied_calculation_operand_fails_closed_with_one_public_issue(valid_report):
    evidence = EvidenceGate().validate(valid_report, require_independent=True)
    snapshot = _licensed_snapshot(valid_report, denied_source_id="filing_shares")

    with pytest.raises(EvidenceRejected) as rejected:
        build_seed(evidence, source_snapshot=snapshot)

    assert [issue.code for issue in rejected.value.issues] == [
        "external_license_gate"
    ]
