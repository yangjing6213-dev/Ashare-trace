from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest

from ashare_ai_agent.errors import ExitCode
from ashare_ai_agent.source_contract import (
    COLLECTION_STATUSES,
    EVIDENCE_CLASSES,
    FAILURE_CODES,
    LICENSE_STATUSES,
    CapturedDataset,
    Conflict,
    CoverageProof,
    Gap,
    Observation,
    SourceFailure,
)


def observation(**changes):
    values = {
        "observation_id": "tushare.daily.603266.SH.2026-07-31",
        "instrument_code": "603266.SH",
        "exchange": "SH",
        "dataset_type": "daily",
        "effective_at": "2026-07-31T15:00:00+08:00",
        "retrieved_at": "2026-08-01T13:00:00+08:00",
        "timezone": "Asia/Shanghai",
        "market_status": "closed",
        "provider": "Tushare Pro",
        "source_url": "https://api.tushare.pro",
        "endpoint": "daily",
        "source_kind": "licensed_vendor",
        "source_status": "ok",
        "raw_hash": "a" * 64,
        "currency": "CNY",
        "unit": "mixed",
        "value_units": {"close": "CNY/share", "vol": "lot"},
        "adjustment_method": "unadjusted",
        "report_version": None,
        "method_version": "tushare-daily-v1",
        "license_status": "personal_noncommercial",
        "external_transmission_allowed": False,
        "authorization_reference": None,
        "known_gaps": ("no_audited_historical_second_source",),
        "evidence_class": "licensed_vendor_reported",
        "values": {"trade_date": "2026-07-31", "close": Decimal("22.310")},
    }
    values.update(changes)
    return Observation(**values)


def coverage(**changes):
    values = {
        "requested_start": "2025-01-01",
        "requested_end": "2026-08-01",
        "actual_start": "2025-01-02",
        "actual_end": "2026-07-31",
        "requested_code": "603266.SH",
        "returned_codes": ("603266.SH",),
        "row_count": 260,
        "page_count": 1,
        "file_count": 0,
        "source_reported_total": 260,
        "configured_limits": {"rows": 400},
        "complete": True,
        "reason": None,
        "truncated": False,
    }
    values.update(changes)
    return CoverageProof(**values)


def test_closed_source_vocabularies_match_the_approved_contract():
    assert FAILURE_CODES == frozenset(
        {
            "permission_denied",
            "rate_limited",
            "source_error",
            "stale",
            "truncated",
            "identity_mismatch",
            "unit_unknown",
            "version_conflict",
            "unavailable",
            "not_disclosed",
            "provider_model_only",
        }
    )
    assert LICENSE_STATUSES == frozenset(
        {
            "personal_noncommercial",
            "commercial_authorized",
            "review_required",
            "prohibited",
        }
    )
    assert EVIDENCE_CLASSES == frozenset(
        {
            "first_party_reported",
            "licensed_vendor_reported",
            "public_secondary",
            "provider_derived",
            "calculated",
            "synthesized_scenario",
        }
    )
    assert COLLECTION_STATUSES == frozenset(
        {"complete", "partial", "insufficient_data"}
    )


def test_source_failure_exposes_only_stable_public_fields():
    failure = SourceFailure("tushare", "permission_denied", transport_failure=False)
    assert failure.exit_code == ExitCode.EVIDENCE_REJECTED
    assert failure.to_public_dict() == {
        "source": "tushare",
        "code": "permission_denied",
        "transport_failure": False,
    }
    assert "token" not in str(failure).casefold()


def test_source_failure_maps_transport_to_endpoint_exit_code():
    failure = SourceFailure("sse", "unavailable", transport_failure=True)
    assert failure.exit_code == ExitCode.ENDPOINT_POLICY_OR_NETWORK


def test_source_failure_rejects_unknown_public_code():
    with pytest.raises(ValueError, match="unsupported source failure code"):
        SourceFailure("tushare", "secret_error", transport_failure=False)


def test_observation_and_nested_values_are_immutable():
    item = observation(values={"close": Decimal("22.310"), "nested": {"x": [1]}})
    assert item.values["close"] == "22.31"
    with pytest.raises(TypeError):
        item.values["close"] = "0"
    with pytest.raises(TypeError):
        item.values["nested"]["x"] = ()
    with pytest.raises(FrozenInstanceError):
        item.provider = "changed"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"known_gaps": []}, "known_gaps"),
        ({"raw_hash": "a" * 63}, "raw_hash"),
        ({"retrieved_at": "2026-08-01T05:00:00+00:00"}, "Asia/Shanghai"),
        ({"values": {"close": Decimal("NaN")}}, "finite"),
        ({"license_status": "unknown"}, "license_status"),
        ({"evidence_class": "rumor"}, "evidence_class"),
    ],
)
def test_observation_rejects_invalid_contract_values(changes, message):
    with pytest.raises(ValueError, match=message):
        observation(**changes)


def test_external_transmission_requires_explicit_commercial_authorization():
    with pytest.raises(ValueError, match="commercial_authorized"):
        observation(external_transmission_allowed=True)

    authorized = observation(
        license_status="commercial_authorized",
        external_transmission_allowed=True,
        authorization_reference="contract-2026-01",
    )
    assert authorized.external_transmission_allowed is True


@pytest.mark.parametrize(
    "changes",
    [
        {"row_count": -1},
        {"returned_codes": ("603266.SH", "603266.SH")},
        {"complete": True, "truncated": True, "reason": "row_limit_reached"},
        {"complete": True, "reason": "unexpected"},
    ],
)
def test_coverage_rejects_false_complete_claims(changes):
    with pytest.raises(ValueError):
        coverage(**changes)


def test_captured_dataset_contracts_are_frozen():
    item = observation()
    proof = coverage()
    conflict = Conflict(
        conflict_id="price-1",
        conflict_type="value",
        severity="critical",
        observation_ids=(item.observation_id,),
        candidate_values=("22.31",),
        attempted_resolution="none",
        rationale="single source",
        resolved=False,
    )
    gap = Gap(
        gap_id="daily-1",
        dataset_type="daily",
        code="unavailable",
        critical=True,
        reason="missing row",
        recovery_step="retry source",
    )
    dataset = CapturedDataset(
        dataset_id="tushare.daily.603266.SH",
        dataset_type="daily",
        critical=True,
        observations=(item,),
        coverage=replace(proof, complete=False, reason="missing row"),
        conflicts=(conflict,),
        gaps=(gap,),
    )
    with pytest.raises(FrozenInstanceError):
        dataset.critical = False
