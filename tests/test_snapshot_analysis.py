import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from ashare_ai_agent.data_snapshot import DataSnapshotBuilder
from ashare_ai_agent.evidence import EvidenceGate, EvidenceRejected
from ashare_ai_agent.filing_extraction import FINANCIAL_FIELDS
from ashare_ai_agent.market_data import (
    QuoteEvidence,
    QuoteSnapshot,
    resolve_instrument,
)
from ashare_ai_agent.snapshot_analysis import (
    SnapshotAnalysisAdapter,
    SnapshotProjectionError,
)
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    Conflict,
    CoverageProof,
    Gap,
    Observation,
)


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 8, 1, 16, 0, tzinfo=SHANGHAI_TZ)


def _quote(
    *,
    source_id: str,
    provider: str,
    independent_group: str,
    price: str,
    raw_hash: str,
    source_status: str = "ok",
) -> QuoteSnapshot:
    host = "qt.gtimg.cn" if source_id == "tencent_quote" else "hq.sinajs.cn"
    return QuoteSnapshot(
        source_id=source_id,
        provider=provider,
        independent_group=independent_group,
        url=f"https://{host}/{source_id}/600000.SH",
        code="600000.SH",
        name="Pudong Development Bank",
        exchange="SH",
        price=Decimal(price),
        previous_close=Decimal("10.00"),
        effective_at=datetime(2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ),
        retrieved_at=datetime(2026, 8, 1, 15, 5, tzinfo=SHANGHAI_TZ),
        trade_date=date(2026, 8, 1),
        source_status=source_status,
        issues=(),
        raw_hash=raw_hash,
    )


def _dataset(
    *,
    value: str = "100",
    conflict: bool = False,
    missing: bool = False,
) -> CapturedDataset:
    observation = Observation(
        observation_id="tushare.moneyflow.600000.SH.2026-07-31",
        instrument_code="600000.SH",
        exchange="SH",
        dataset_type="moneyflow",
        effective_at="2026-07-31T15:00:00+08:00",
        retrieved_at="2026-08-01T15:10:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Tushare",
        source_url="https://api.tushare.pro",
        endpoint="moneyflow",
        source_kind="licensed_vendor",
        source_status="ok",
        raw_hash="c" * 64,
        currency="CNY",
        unit="CNY",
        value_units={"net_mf_amount": "CNY"},
        adjustment_method=None,
        report_version=None,
        method_version="tushare-v1",
        license_status="personal_noncommercial",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=(),
        evidence_class="provider_derived",
        values={"net_mf_amount": None if missing else Decimal(value)},
    )
    return CapturedDataset(
        dataset_id="moneyflow",
        dataset_type="moneyflow",
        critical=False,
        observations=(observation,),
        coverage=CoverageProof(
            requested_start="2026-02-02",
            requested_end="2026-08-01",
            actual_start="2026-07-31",
            actual_end="2026-07-31",
            requested_code="600000.SH",
            returned_codes=("600000.SH",),
            row_count=1,
            page_count=1,
            file_count=0,
            source_reported_total=1,
            configured_limits={"rows": 60},
            complete=True,
            reason=None,
            truncated=False,
        ),
        conflicts=(
            (
                Conflict(
                    conflict_id="moneyflow.vendor-model",
                    conflict_type="provider_model_only",
                    severity="critical",
                    observation_ids=(observation.observation_id,),
                    candidate_values=(value,),
                    attempted_resolution="retain vendor value as provider-derived",
                    rationale="vendor-derived value has no independent reproduction",
                    resolved=False,
                ),
            )
            if conflict
            else ()
        ),
        gaps=(
            (
                Gap(
                    gap_id="moneyflow.net_mf_amount.missing",
                    dataset_type="moneyflow",
                    code="not_disclosed",
                    critical=False,
                    reason="vendor did not disclose the field",
                    recovery_step="obtain a disclosed source value",
                ),
            )
            if missing
            else ()
        ),
    )


def _event_dataset(*, complete: bool = True) -> CapturedDataset:
    event = Observation(
        observation_id="official-event-" + "f" * 64,
        instrument_code="600000.SH",
        exchange="SH",
        dataset_type="official_announcement_event",
        effective_at="2026-07-31T00:00:00+08:00",
        retrieved_at="2026-08-01T15:10:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Shanghai Stock Exchange",
        source_url="https://query.sse.com.cn/report.pdf",
        endpoint="sse_announcements",
        source_kind="derived_first_party_metadata",
        source_status="ok",
        raw_hash="f" * 64,
        currency=None,
        unit="event_metadata",
        value_units={},
        adjustment_method=None,
        report_version=None,
        method_version="official-announcement-event-v1",
        license_status="review_required",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=("title_metadata_only",),
        evidence_class="calculated",
        values={
            "source_observation_id": "sse-announcement-1",
            "title": "董事会决议公告",
            "published_date": "2026-07-31",
            "event_types": ("governance",),
            "classification_scope": "title_metadata_only",
            "cutoff_at": NOW.isoformat(),
            "freshness_days_at_cutoff": 1,
        },
    )
    gaps = (
        ()
        if complete
        else (
            Gap(
                gap_id="official_announcement_event.metadata_invalid",
                dataset_type="official_announcement_event",
                code="source_error",
                critical=True,
                reason="classification failed",
                recovery_step="recover valid metadata",
            ),
        )
    )
    return CapturedDataset(
        dataset_id="official_announcement_events",
        dataset_type="official_announcement_event",
        critical=True,
        observations=(event,),
        coverage=CoverageProof(
            requested_start="2025-08-02",
            requested_end="2026-08-01",
            actual_start="2026-07-31",
            actual_end="2026-07-31",
            requested_code="600000.SH",
            returned_codes=("600000.SH",),
            row_count=1,
            page_count=1,
            file_count=0,
            source_reported_total=1,
            configured_limits={"records": 1000},
            complete=complete,
            reason=None if complete else "source_error",
            truncated=False,
        ),
        gaps=gaps,
    )


def _financial_datasets(
    *,
    delta_basic_eps: str = "0",
    cross_checked_fields: tuple[str, ...] = FINANCIAL_FIELDS,
    official_basic_eps_unit: str = "CNY/share",
) -> tuple[CapturedDataset, CapturedDataset]:
    version = {
        "ann_date": "2026-04-25",
        "f_ann_date": "2026-04-25",
        "end_date": "2025-12-31",
        "report_type": "1",
        "comp_type": "1",
        "update_flag": "1",
    }
    units = {
        "basic_eps": "CNY/share",
        "total_revenue": "CNY",
        "revenue": "CNY",
        "operate_profit": "CNY",
        "total_profit": "CNY",
        "n_income": "CNY",
        "n_income_attr_p": "CNY",
    }
    values = {
        "basic_eps": "0.53",
        "total_revenue": "1323905056.20",
        "revenue": "1323905056.20",
        "operate_profit": "119314351.47",
        "total_profit": "119022088.26",
        "n_income": "106091460.58",
        "n_income_attr_p": "106091460.58",
    }
    vendor = Observation(
        observation_id="tushare.income.600000.SH.2025-12-31.2026-04-25.1",
        instrument_code="600000.SH",
        exchange="SH",
        dataset_type="income",
        effective_at="2026-04-25T00:00:00+08:00",
        retrieved_at="2026-08-01T15:10:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Tushare Pro",
        source_url="https://api.tushare.pro",
        endpoint="income",
        source_kind="licensed_vendor",
        source_status="ok",
        raw_hash="d" * 64,
        currency="CNY",
        unit="mixed",
        value_units=units,
        adjustment_method=None,
        report_version=version,
        method_version="tushare-income-v1",
        license_status="personal_noncommercial",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=("official_filing_extraction_missing",),
        evidence_class="licensed_vendor_reported",
        values=values,
    )
    official_values = {
        "official_announcement_id": "sse-2025-report",
        "official_published_date": "2026-04-25",
        "official_published_precision": "date",
        "official_pdf_url": "https://static.sse.com.cn/report.pdf",
        "official_final_url": "https://star.sse.com.cn/report.pdf",
        "fiscal_period": "2025-12-31",
        "publication_date_delta_days": 0,
        "statement_page_start": 79,
        "statement_page_end": 81,
        "statement_unit_text": "单位:元 币种:人民币",
        "matched_tushare_observation_id": vendor.observation_id,
        "cross_checked_fields": cross_checked_fields,
        "cross_check_status": "matched" if delta_basic_eps == "0" else "mismatch",
    }
    official_units = {}
    for field in FINANCIAL_FIELDS:
        official_values[f"official_{field}"] = values[field]
        official_values[f"tushare_{field}"] = values[field]
        official_values[f"delta_{field}"] = (
            delta_basic_eps if field == "basic_eps" else "0"
        )
        official_values[f"label_{field}"] = field
        for prefix in ("official", "tushare", "delta"):
            official_units[f"{prefix}_{field}"] = units[field]
    official_units["official_basic_eps"] = official_basic_eps_unit
    official = Observation(
        observation_id="official_filing_extraction.600000.SH.2025-12-31",
        instrument_code="600000.SH",
        exchange="SH",
        dataset_type="official_filing_extraction",
        effective_at="2026-04-25T00:00:00+08:00",
        retrieved_at="2026-08-01T15:10:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Shanghai Stock Exchange",
        source_url="https://star.sse.com.cn/report.pdf",
        endpoint="official_filing_pdf",
        source_kind="first_party_exchange",
        source_status="ok" if delta_basic_eps == "0" else "partial",
        raw_hash="e" * 64,
        currency="CNY",
        unit="mixed",
        value_units=official_units,
        adjustment_method=None,
        report_version=version,
        method_version="official-income-statement-v1",
        license_status="review_required",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=() if delta_basic_eps == "0" else ("cross_check_mismatch",),
        evidence_class="first_party_reported",
        values=official_values,
    )

    def dataset(dataset_id, dataset_type, observation):
        return CapturedDataset(
            dataset_id=dataset_id,
            dataset_type=dataset_type,
            critical=True,
            observations=(observation,),
            coverage=CoverageProof(
                requested_start="2025-01-01",
                requested_end="2026-08-01",
                actual_start="2026-04-25",
                actual_end="2026-04-25",
                requested_code="600000.SH",
                returned_codes=("600000.SH",),
                row_count=1,
                page_count=1,
                file_count=1 if dataset_type == "official_filing_extraction" else 0,
                source_reported_total=1,
                configured_limits={"rows": 1},
                complete=True,
                reason=None,
                truncated=False,
            ),
        )

    return (
        dataset("tushare.income", "income", vendor),
        dataset("official_filing_extraction", "official_filing_extraction", official),
    )


def _snapshot(
    *,
    datasets: tuple[CapturedDataset, ...] = (),
    source_status: str = "ok",
) -> dict:
    quotes = (
        _quote(
            source_id="tencent_quote",
            provider="Tencent",
            independent_group="tencent",
            price="10.10",
            raw_hash="a" * 64,
            source_status=source_status,
        ),
        _quote(
            source_id="sina_quote",
            provider="Sina",
            independent_group="sina",
            price="10.11",
            raw_hash="b" * 64,
            source_status=source_status,
        ),
    )
    result = DataSnapshotBuilder().build(
        instrument=resolve_instrument("600000.SH"),
        name="Pudong Development Bank",
        as_of=date(2026, 8, 1),
        cutoff_at=NOW,
        market_status="closed",
        datasets=datasets,
        quote_evidence=QuoteEvidence(
            status="verified" if source_status == "ok" else "insufficient_data",
            code="600000.SH",
            exchange="SH",
            name="Pudong Development Bank",
            cutoff=NOW,
            timezone="Asia/Shanghai",
            observations=quotes,
            failures=(),
            price_relative_difference=Decimal("0.000990099"),
            previous_close_relative_difference=Decimal("0"),
            issues=(),
            summary="Two independent quote providers were checked.",
        ),
    )
    return result.thaw_snapshot()


@pytest.fixture
def complete_snapshot() -> dict:
    return _snapshot()


def test_projection_is_deterministic_schema_valid_and_fail_closed(
    complete_snapshot,
):
    adapter = SnapshotAnalysisAdapter(now=lambda: NOW)
    first = adapter.project(complete_snapshot)
    second = adapter.project(complete_snapshot)

    assert first.analysis == second.analysis
    assert first.snapshot_hash == complete_snapshot["snapshot_hash"]
    assert first.analysis["schema_version"] == "1.0"
    assert "raw_hash" not in json.dumps(first.thaw_analysis(), default=str)
    assert first.analysis["conclusion"]["status"] == "insufficient_data"
    assert first.analysis["conclusion"]["confidence"] == "insufficient"
    assert first.analysis["trading_context"]["corporate_actions_status"] == (
        "unresolved"
    )

    with pytest.raises(EvidenceRejected) as rejected:
        EvidenceGate(now=lambda: NOW).validate(
            first.thaw_analysis(), require_independent=True
        )
    assert {issue.code for issue in rejected.value.issues} == {"corporate_actions"}


def test_projection_uses_only_tencent_and_sina_for_price_checks(
    complete_snapshot,
):
    result = SnapshotAnalysisAdapter(now=lambda: NOW).project(complete_snapshot)

    assert [item["source_id"] for item in result.analysis["price_checks"]] == [
        "tencent_quote",
        "sina_quote",
    ]
    assert {
        source["independent_group"] for source in result.analysis["sources"]
    } == {"tencent", "sina"}
    assert all("reported_value" not in source for source in result.analysis["sources"])


def test_vendor_moneyflow_cannot_change_projected_conclusion_or_rounds():
    first = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=(_dataset(value="100"),))
    )
    second = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=(_dataset(value="999999999"),))
    )

    assert first.analysis["conclusion"] == second.analysis["conclusion"]
    assert first.analysis["validation_rounds"] == second.analysis[
        "validation_rounds"
    ]


def test_projection_records_classified_announcements_but_keeps_policy_gap():
    result = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=(_event_dataset(),))
    )

    assert "news_policy:first_party_policy_missing" in result.analysis["known_gaps"]
    assert (
        "news_policy:announcement_classification_missing"
        not in result.analysis["known_gaps"]
    )
    assert result.analysis["trading_context"]["corporate_actions_status"] == (
        "unresolved"
    )
    assert result.analysis["conclusion"]["status"] == "insufficient_data"


def test_projection_requires_complete_announcement_classification():
    absent = SnapshotAnalysisAdapter(now=lambda: NOW).project(_snapshot())
    incomplete = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=(_event_dataset(complete=False),))
    )

    assert "news_policy:announcement_classification_missing" in absent.analysis[
        "known_gaps"
    ]
    assert "news_policy:announcement_classification_missing" in incomplete.analysis[
        "known_gaps"
    ]


def test_projected_gaps_and_conflicts_are_bounded_and_fail_risk_round():
    result = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=(_dataset(conflict=True, missing=True),))
    )

    assert "snapshot_gap:moneyflow:not_disclosed" in result.analysis["known_gaps"]
    assert (
        "snapshot_conflict:provider_model_only:moneyflow.vendor-model"
        in result.analysis["known_gaps"]
    )
    rounds = {item["id"]: item for item in result.analysis["validation_rounds"]}
    assert rounds["risk_calculation_review"]["status"] == "fail"
    assert all("999999999" not in gap for gap in result.analysis["known_gaps"])


def test_projection_rejects_tampered_hash_and_non_ok_quote_sources(
    complete_snapshot,
):
    complete_snapshot["market_status"] = "open"
    with pytest.raises(ValueError, match="snapshot_hash"):
        SnapshotAnalysisAdapter(now=lambda: NOW).project(complete_snapshot)

    with pytest.raises(SnapshotProjectionError, match="verified Tencent and Sina"):
        SnapshotAnalysisAdapter(now=lambda: NOW).project(
            _snapshot(source_status="stale")
        )


def test_projection_adds_fourteen_financial_sources_and_seven_zero_deltas():
    result = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=_financial_datasets())
    )

    financial_sources = [
        source
        for source in result.analysis["sources"]
        if source["id"].startswith(("official_filing.", "tushare_income."))
    ]
    financial_calculations = [
        item
        for item in result.analysis["calculations"]
        if item["id"].startswith("official_filing_cross_check.")
    ]
    assert len(financial_sources) == 14
    assert len(financial_calculations) == 7
    assert {item["expected"] for item in financial_calculations} == {Decimal("0")}
    assert {item["tolerance"] for item in financial_calculations} == {Decimal("0")}
    assert {
        item["id"].rsplit(".", 1)[-1] for item in financial_calculations
    } == set(FINANCIAL_FIELDS)
    assert (
        "financials:no_official_filing_extraction"
        not in result.analysis["known_gaps"]
    )


@pytest.mark.parametrize(
    "datasets",
    [
        _financial_datasets(cross_checked_fields=FINANCIAL_FIELDS[:-1]),
        _financial_datasets(delta_basic_eps="0.01"),
        _financial_datasets(official_basic_eps_unit="CNY"),
    ],
)
def test_projection_rejects_partial_or_forged_financial_evidence(datasets):
    result = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=datasets)
    )

    assert all(
        not source["id"].startswith(("official_filing.", "tushare_income."))
        for source in result.analysis["sources"]
    )
    assert all(
        not item["id"].startswith("official_filing_cross_check.")
        for item in result.analysis["calculations"]
    )
    assert (
        "financials:no_official_filing_extraction"
        in result.analysis["known_gaps"]
    )


def test_projection_rejects_duplicate_successful_official_extractions():
    income, official_dataset = _financial_datasets()
    official = official_dataset.observations[0]
    duplicate = replace(
        official,
        observation_id="official_filing_extraction.600000.SH.2025-12-31.duplicate",
    )
    duplicated_dataset = replace(
        official_dataset,
        observations=(official, duplicate),
        coverage=replace(
            official_dataset.coverage,
            row_count=2,
            source_reported_total=2,
        ),
    )

    result = SnapshotAnalysisAdapter(now=lambda: NOW).project(
        _snapshot(datasets=(income, duplicated_dataset))
    )

    assert (
        "financials:no_official_filing_extraction"
        in result.analysis["known_gaps"]
    )
