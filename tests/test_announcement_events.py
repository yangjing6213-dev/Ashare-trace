from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from ashare_ai_agent.announcement_events import (
    classify_announcement_dataset,
    classify_event_types,
)
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    Conflict,
    CoverageProof,
    Gap,
    Observation,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")


def _observation(*, exchange="SH", effective_at="2026-07-31T00:00:00+08:00"):
    providers = {
        "SH": ("Shanghai Stock Exchange", "https://query.sse.com.cn/report.pdf"),
        "SZ": ("Shenzhen Stock Exchange", "https://www.szse.cn/report.pdf"),
        "BJ": ("Beijing Stock Exchange", "https://www.bse.cn/report.pdf"),
    }
    provider, source_url = providers[exchange]
    code = {"SH": "603266.SH", "SZ": "000858.SZ", "BJ": "920670.BJ"}[exchange]
    return Observation(
        observation_id=f"{exchange.casefold()}-announcement-1",
        instrument_code=code,
        exchange=exchange,
        dataset_type="announcement_metadata",
        effective_at=effective_at,
        retrieved_at="2026-08-01T10:00:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider=provider,
        source_url=source_url,
        endpoint="announcements",
        source_kind="first_party_exchange",
        source_status="ok",
        raw_hash="a" * 64,
        currency=None,
        unit="document_metadata",
        value_units={},
        adjustment_method=None,
        report_version=None,
        method_version="exchange-announcements-v1",
        license_status="review_required",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=(),
        evidence_class="first_party_reported",
        values={
            "title": "董事会关于利润分配的公告",
            "published_date": effective_at[:10],
            "category": "company_announcement",
            "pdf_url": source_url,
        },
    )


def _dataset(*observations, complete=True, conflicts=(), gaps=()):
    return CapturedDataset(
        dataset_id="announcements",
        dataset_type="announcement_metadata",
        critical=True,
        observations=tuple(observations),
        coverage=CoverageProof(
            requested_start="2025-08-02",
            requested_end="2026-08-02",
            actual_start="2026-07-31" if observations else None,
            actual_end="2026-07-31" if observations else None,
            requested_code=observations[0].instrument_code if observations else "603266.SH",
            returned_codes=(observations[0].instrument_code,) if observations else (),
            row_count=len(observations),
            page_count=1,
            file_count=0,
            source_reported_total=len(observations),
            configured_limits={"records": 1000},
            complete=complete,
            reason=None if complete else "source_error",
            truncated=False,
        ),
        conflicts=tuple(conflicts),
        gaps=tuple(gaps),
    )


def test_fixed_title_taxonomy_is_normalized_and_multi_label():
    assert classify_event_types("2025 年年度报告") == ("periodic_report",)
    assert classify_event_types("董事会关于利润分配及股份回购的公告") == (
        "corporate_action_candidate",
        "governance",
    )
    assert classify_event_types("股票交易异常波动暨监管问询回复公告") == (
        "legal_regulatory",
        "trading_status",
    )


def test_unmatched_title_uses_explicit_other_disclosure_label():
    assert classify_event_types("自愿性信息披露公告") == ("other_disclosure",)


@pytest.mark.parametrize("exchange", ["SH", "SZ", "BJ"])
def test_dataset_retains_first_party_provenance_cutoff_and_freshness(exchange):
    source = _observation(exchange=exchange)
    cutoff = datetime(2026, 8, 2, 15, tzinfo=SHANGHAI)

    first = classify_announcement_dataset(_dataset(source), cutoff_at=cutoff)
    second = classify_announcement_dataset(_dataset(source), cutoff_at=cutoff)

    assert first.dataset_id == "official_announcement_events"
    assert first.dataset_type == "official_announcement_event"
    assert first.coverage.complete is True
    event = first.observations[0]
    assert event.instrument_code == source.instrument_code
    assert event.exchange == exchange
    assert event.provider == source.provider
    assert event.source_url == source.source_url
    assert event.license_status == "review_required"
    assert event.external_transmission_allowed is False
    assert event.evidence_class == "calculated"
    assert event.values["source_observation_id"] == source.observation_id
    assert event.values["classification_scope"] == "title_metadata_only"
    assert event.values["event_types"] == (
        "corporate_action_candidate",
        "governance",
    )
    assert event.values["cutoff_at"] == cutoff.isoformat()
    assert event.values["freshness_days_at_cutoff"] == 2
    assert event.raw_hash == second.observations[0].raw_hash
    assert event.observation_id == second.observations[0].observation_id


def test_dataset_propagates_source_conflicts_and_gaps():
    source = _observation()
    conflict = Conflict(
        conflict_id="announcement.version_conflict",
        conflict_type="version_conflict",
        severity="critical",
        observation_ids=(source.observation_id,),
        candidate_values=("one", "two"),
        attempted_resolution="none",
        rationale="source versions conflict",
        resolved=False,
    )
    gap = Gap(
        gap_id="announcement.source_error",
        dataset_type="announcement_metadata",
        code="source_error",
        critical=True,
        reason="source coverage failed",
        recovery_step="retry source collection",
    )

    result = classify_announcement_dataset(
        _dataset(source, complete=False, conflicts=(conflict,), gaps=(gap,)),
        cutoff_at=datetime(2026, 8, 2, 15, tzinfo=SHANGHAI),
    )

    assert result.coverage.complete is False
    assert result.conflicts == (conflict,)
    assert result.gaps == (gap,)


def test_future_publication_date_fails_closed_without_emitting_event():
    source = _observation(effective_at="2026-08-03T00:00:00+08:00")

    result = classify_announcement_dataset(
        _dataset(source),
        cutoff_at=datetime(2026, 8, 2, 15, tzinfo=SHANGHAI),
    )

    assert result.observations == ()
    assert result.coverage.complete is False
    assert result.gaps[0].gap_id == "official_announcement_event.metadata_invalid"
    assert result.gaps[0].code == "source_error"


@pytest.mark.parametrize(
    "source",
    (
        replace(_observation(), source_kind="third_party_vendor"),
        replace(_observation(), source_url="https://example.com/report.pdf"),
    ),
)
def test_non_first_party_source_identity_fails_closed(source):
    result = classify_announcement_dataset(
        _dataset(source),
        cutoff_at=datetime(2026, 8, 2, 15, tzinfo=SHANGHAI),
    )

    assert result.observations == ()
    assert result.coverage.complete is False
    assert result.gaps[0].gap_id == "official_announcement_event.metadata_invalid"
