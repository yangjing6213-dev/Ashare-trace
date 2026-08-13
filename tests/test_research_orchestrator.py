import json
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from importlib import resources
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from jsonschema import Draft202012Validator

from ashare_ai_agent.announcement_events import classify_announcement_dataset
from ashare_ai_agent.research_orchestrator import (
    EXECUTION,
    ROLE_ORDER,
    ResearchOrchestrator,
    ResearchInputError,
    derive_risk_veto,
)
from ashare_ai_agent.data_snapshot import DataSnapshotBuilder
from ashare_ai_agent.filing_extraction import FINANCIAL_FIELDS
from ashare_ai_agent.market_data import QuoteEvidence, resolve_instrument
from ashare_ai_agent.source_contract import CapturedDataset, CoverageProof, Observation
from ashare_ai_agent.snapshot_analysis import (
    SnapshotAnalysisAdapter,
    SnapshotAnalysisResult,
)

ROOT = Path(__file__).resolve().parents[1]
ROOT_SCHEMA = ROOT / "schemas" / "orchestration-v1.json"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _financial_datasets(
    *,
    cross_checked_fields: tuple[str, ...] = FINANCIAL_FIELDS,
    delta_basic_eps: str = "0",
    official_gaps: tuple[str, ...] = (),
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
    reported = {
        "basic_eps": "0.53",
        "total_revenue": "1323905056.20",
        "revenue": "1323905056.20",
        "operate_profit": "119314351.47",
        "total_profit": "119022088.26",
        "n_income": "106091460.58",
        "n_income_attr_p": "106091460.58",
    }
    vendor = Observation(
        observation_id="tushare.income.603266.SH.2025-12-31.2026-04-25.1",
        instrument_code="603266.SH",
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
        values=reported,
    )
    values = {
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
        "cross_check_status": "matched",
    }
    official_units = {}
    for field in FINANCIAL_FIELDS:
        values[f"official_{field}"] = reported[field]
        values[f"tushare_{field}"] = reported[field]
        values[f"delta_{field}"] = delta_basic_eps if field == "basic_eps" else "0"
        values[f"label_{field}"] = field
        for prefix in ("official", "tushare", "delta"):
            official_units[f"{prefix}_{field}"] = units[field]
    official = Observation(
        observation_id="official_filing_extraction.603266.SH.2025-12-31",
        instrument_code="603266.SH",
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
        source_status="ok",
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
        known_gaps=official_gaps,
        evidence_class="first_party_reported",
        values=values,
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
                requested_code="603266.SH",
                returned_codes=("603266.SH",),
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


def _announcement_event_dataset() -> CapturedDataset:
    cutoff = datetime(2026, 8, 1, 16, 0, tzinfo=SHANGHAI)
    source = Observation(
        observation_id="sse-announcement-1",
        instrument_code="603266.SH",
        exchange="SH",
        dataset_type="announcement_metadata",
        effective_at="2026-07-31T00:00:00+08:00",
        retrieved_at="2026-08-01T15:10:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Shanghai Stock Exchange",
        source_url="https://query.sse.com.cn/report.pdf",
        endpoint="sse_announcements",
        source_kind="first_party_exchange",
        source_status="ok",
        raw_hash="f" * 64,
        currency=None,
        unit="document_metadata",
        value_units={},
        adjustment_method=None,
        report_version=None,
        method_version="sse-announcements-v1",
        license_status="review_required",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=(),
        evidence_class="first_party_reported",
        values={
            "title": "董事会决议公告",
            "published_date": "2026-07-31",
            "category": "company_announcement",
            "pdf_url": "https://query.sse.com.cn/report.pdf",
        },
    )
    metadata = CapturedDataset(
        dataset_id="announcements",
        dataset_type="announcement_metadata",
        critical=True,
        observations=(source,),
        coverage=CoverageProof(
            requested_start="2025-08-02",
            requested_end="2026-08-01",
            actual_start="2026-07-31",
            actual_end="2026-07-31",
            requested_code="603266.SH",
            returned_codes=("603266.SH",),
            row_count=1,
            page_count=1,
            file_count=0,
            source_reported_total=1,
            configured_limits={"records": 1000},
            complete=True,
            reason=None,
            truncated=False,
        ),
    )
    return classify_announcement_dataset(metadata, cutoff_at=cutoff)


def _snapshot_json(
    *,
    moneyflow: str = "100",
    financial: bool = False,
    events: bool = False,
    cross_checked_fields: tuple[str, ...] = FINANCIAL_FIELDS,
    delta_basic_eps: str = "0",
    official_gaps: tuple[str, ...] = (),
) -> str:
    cutoff = datetime(2026, 8, 1, 16, 0, tzinfo=SHANGHAI)
    observation = Observation(
        observation_id="tushare.moneyflow.603266.SH.2026-07-31",
        instrument_code="603266.SH",
        exchange="SH",
        dataset_type="moneyflow",
        effective_at="2026-07-31T15:00:00+08:00",
        retrieved_at="2026-08-01T15:10:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Tushare Pro",
        source_url="https://api.tushare.pro",
        endpoint="moneyflow",
        source_kind="licensed_vendor",
        source_status="ok",
        raw_hash="a" * 64,
        currency="CNY",
        unit="CNY",
        value_units={"net_mf_amount": "CNY"},
        adjustment_method=None,
        report_version=None,
        method_version="tushare-moneyflow-v1",
        license_status="personal_noncommercial",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=("provider_model_only",),
        evidence_class="provider_derived",
        values={"net_mf_amount": Decimal(moneyflow)},
    )
    dataset = CapturedDataset(
        dataset_id="tushare.moneyflow.603266.SH",
        dataset_type="moneyflow",
        critical=False,
        observations=(observation,),
        coverage=CoverageProof(
            requested_start="2026-02-02",
            requested_end="2026-08-01",
            actual_start="2026-07-31",
            actual_end="2026-07-31",
            requested_code="603266.SH",
            returned_codes=("603266.SH",),
            row_count=1,
            page_count=1,
            file_count=0,
            source_reported_total=1,
            configured_limits={"rows": 60},
            complete=True,
            reason=None,
            truncated=False,
        ),
    )

    def quote(source_id, provider, group, host, price, raw_hash):
        return SimpleNamespace(
            source_id=source_id,
            provider=provider,
            independent_group=group,
            url=f"https://{host}/quote/603266.SH",
            code="603266.SH",
            name="Test Company",
            exchange="SH",
            price=Decimal(price),
            previous_close=Decimal("22.10"),
            effective_at=datetime(2026, 8, 1, 15, 0, tzinfo=SHANGHAI),
            retrieved_at=datetime(2026, 8, 1, 15, 5, tzinfo=SHANGHAI),
            trade_date=date(2026, 8, 1),
            source_status="ok",
            issues=(),
            currency="CNY",
            unit="CNY/share",
            adjustment="none",
            raw_hash=raw_hash,
        )

    quote_evidence = QuoteEvidence(
        status="verified",
        code="603266.SH",
        exchange="SH",
        name="Test Company",
        cutoff=cutoff,
        timezone="Asia/Shanghai",
        observations=(
            quote(
                "tencent_quote",
                "Tencent Finance",
                "tencent",
                "qt.gtimg.cn",
                "22.31",
                "b" * 64,
            ),
            quote(
                "sina_quote",
                "Sina Finance",
                "sina",
                "hq.sinajs.cn",
                "22.32",
                "c" * 64,
            ),
        ),
        failures=(),
        price_relative_difference=Decimal("0.000448"),
        previous_close_relative_difference=Decimal("0"),
        issues=(),
        summary="verified",
    )
    datasets = [dataset]
    if events:
        datasets.append(_announcement_event_dataset())
    if financial:
        datasets.extend(
            _financial_datasets(
                cross_checked_fields=cross_checked_fields,
                delta_basic_eps=delta_basic_eps,
                official_gaps=official_gaps,
            )
        )
    return DataSnapshotBuilder().build(
        instrument=resolve_instrument("603266.SH"),
        name="Test Company",
        as_of=date(2026, 8, 1),
        cutoff_at=cutoff,
        market_status="closed",
        datasets=tuple(datasets),
        quote_evidence=quote_evidence,
    ).canonical_json


def _snapshot_path(
    tmp_path: Path,
    *,
    moneyflow: str = "100",
    financial: bool = False,
    events: bool = False,
    cross_checked_fields: tuple[str, ...] = FINANCIAL_FIELDS,
    delta_basic_eps: str = "0",
    official_gaps: tuple[str, ...] = (),
) -> Path:
    path = tmp_path / "snapshot.json"
    path.write_text(
        _snapshot_json(
            moneyflow=moneyflow,
            financial=financial,
            events=events,
            cross_checked_fields=cross_checked_fields,
            delta_basic_eps=delta_basic_eps,
            official_gaps=official_gaps,
        ),
        encoding="utf-8",
    )
    return path


def valid_envelope() -> dict:
    role_names = (
        "data_verifier",
        "fundamentals_valuation",
        "technical_capital_flow",
        "news_policy",
        "risk_auditor",
        "core_adviser",
    )
    input_hash = "a" * 64
    return {
        "schema_version": "1.0",
        "run_id": "b" * 64,
        "instrument": {
            "resolved": True,
            "code": "603266.SH",
            "name": "Test A-share",
            "market": "A_SHARE",
            "exchange": "SH",
        },
        "as_of": "2026-08-01T15:00:00+08:00",
        "timezone": "Asia/Shanghai",
        "market_status": "closed",
        "input_hash": input_hash,
        "evidence_hash": "c" * 64,
        "role_results": [
            {
                "role": role,
                "status": "pass",
                "input_hash": input_hash,
                "output_hash": f"{index:x}" * 64,
                "source_ids": ["source-1"],
                "calculation_ids": ["calc-1"],
                "issues": [],
            }
            for index, role in enumerate(role_names, start=1)
        ],
        "risk_veto": {
            "veto": False,
            "issue_ids": [],
            "reason": "All required local gates passed.",
        },
        "final": {
            "status": "verified",
            "confidence": "high",
            "directional_allowed": True,
            "summary": "All required local evidence gates passed.",
            "recovery_steps": [],
        },
        "base_analysis": {"status": "validated", "issues": []},
        "execution": {
            "mode": "research_only",
            "broker_connected": False,
            "order_submission": False,
        },
    }


def validator() -> Draft202012Validator:
    return Draft202012Validator(
        json.loads(ROOT_SCHEMA.read_text(encoding="utf-8"))
    )


def test_orchestration_schema_is_packaged_byte_identically():
    packaged = resources.files("ashare_ai_agent.schemas").joinpath(
        "orchestration-v1.json"
    )
    assert ROOT_SCHEMA.read_bytes() == packaged.read_bytes()


def test_orchestration_schema_accepts_complete_envelope():
    assert list(validator().iter_errors(valid_envelope())) == []


def test_orchestration_schema_requires_research_only_controls():
    schema = json.loads(ROOT_SCHEMA.read_text(encoding="utf-8"))
    execution = schema["$defs"]["execution"]["properties"]
    assert execution == {
        "mode": {"const": "research_only"},
        "broker_connected": {"const": False},
        "order_submission": {"const": False},
    }


def test_orchestration_schema_rejects_extra_fields():
    envelope = valid_envelope()
    envelope["broker"] = "forbidden"
    assert list(validator().iter_errors(envelope))


def test_orchestration_schema_rejects_veto_with_directional_final():
    envelope = valid_envelope()
    envelope["risk_veto"] = {
        "veto": True,
        "issue_ids": ["news.first_party_adapter_missing"],
        "reason": "A required role is insufficient.",
    }

    assert list(validator().iter_errors(envelope))


def test_orchestration_schema_rejects_evidence_hash_for_rejected_base():
    envelope = valid_envelope()
    envelope["base_analysis"] = {
        "status": "rejected",
        "issues": [{"code": "schema_contract", "path": "$"}],
    }

    assert list(validator().iter_errors(envelope))


def test_orchestration_schema_allows_explicit_unresolved_instrument():
    envelope = valid_envelope()
    envelope["instrument"] = {
        "resolved": False,
        "code": None,
        "name": None,
        "market": None,
        "exchange": None,
    }
    envelope.pop("evidence_hash")
    envelope["as_of"] = None
    envelope["market_status"] = "unknown"
    envelope["base_analysis"] = {
        "status": "rejected",
        "issues": [{"code": "schema_contract", "path": "$.instrument"}],
    }

    assert list(validator().iter_errors(envelope)) == []


def test_manifest_includes_canonical_orchestration_schema():
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8").splitlines()
    assert "include schemas/orchestration-v1.json" in manifest


def test_run_is_deterministic_and_records_six_fixed_roles(valid_report):
    first = ResearchOrchestrator().run(valid_report).thaw_envelope()
    second = ResearchOrchestrator().run(valid_report).thaw_envelope()

    assert first == second
    assert tuple(item["role"] for item in first["role_results"]) == ROLE_ORDER
    assert {item["input_hash"] for item in first["role_results"]} == {
        first["input_hash"]
    }
    assert len(first["run_id"]) == 64
    assert list(validator().iter_errors(first)) == []


def test_missing_domain_adapters_fail_closed_without_zero_fill(valid_report):
    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()
    roles = {item["role"]: item for item in envelope["role_results"]}

    assert roles["fundamentals_valuation"]["status"] == "insufficient_data"
    assert roles["technical_capital_flow"]["status"] == "pass"
    assert roles["news_policy"]["status"] == "insufficient_data"
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"] == {
        "status": "insufficient_data",
        "confidence": "insufficient",
        "directional_allowed": False,
        "summary": "Evidence is insufficient for directional A-share research.",
        "recovery_steps": [
            "Add a source-backed calculation using reported financial values.",
            "Install a first-party provenance-tagged news and policy adapter.",
        ],
    }
    assert "0" not in {
        issue["message"]
        for role in envelope["role_results"]
        for issue in role["issues"]
    }


def test_rejected_evidence_still_records_all_roles(valid_report):
    valid_report["instrument"]["code"] = "000001.SH"

    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()

    assert envelope["base_analysis"]["status"] == "rejected"
    assert len(envelope["role_results"]) == 6
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"]["status"] == "insufficient_data"
    assert "instrument_exchange" in {
        issue["code"] for issue in envelope["base_analysis"]["issues"]
    }
    assert "evidence_hash" not in envelope


def test_schema_rejection_uses_explicit_unresolved_instrument():
    envelope = ResearchOrchestrator().run({"schema_version": "1.0"}).thaw_envelope()

    assert envelope["instrument"] == {
        "resolved": False,
        "code": None,
        "name": None,
        "market": None,
        "exchange": None,
    }
    assert envelope["as_of"] is None
    assert envelope["market_status"] == "unknown"
    assert len(envelope["role_results"]) == 6
    assert list(validator().iter_errors(envelope)) == []


def test_result_and_input_snapshot_are_immutable(valid_report):
    original = deepcopy(valid_report)
    result = ResearchOrchestrator().run(valid_report)
    before = result.thaw_envelope()

    valid_report["instrument"]["name"] = "mutated"

    assert result.thaw_envelope() == before
    assert before["instrument"]["name"] == original["instrument"]["name"]
    with pytest.raises(TypeError):
        result.envelope["schema_version"] = "changed"


def test_run_never_constructs_external_clients(valid_report, monkeypatch):
    monkeypatch.setattr(
        "ashare_ai_agent.mirofish_client.MiroFishClient",
        lambda *args, **kwargs: pytest.fail("MiroFish client constructed"),
    )

    ResearchOrchestrator().run(valid_report)


def test_unexpected_gate_error_fails_closed_without_exception_text(
    valid_report, monkeypatch
):
    secret = "sk-" + "A" * 32

    def fail(*args, **kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr("ashare_ai_agent.evidence.EvidenceGate.validate", fail)

    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()
    rendered = json.dumps(envelope)

    assert envelope["base_analysis"] == {
        "status": "rejected",
        "issues": [{"code": "internal_error", "path": "$"}],
    }
    assert envelope["risk_veto"]["veto"] is True
    assert secret not in rendered
    assert len(envelope["role_results"]) == 6


def test_veto_reducer_allows_only_complete_noncritical_roles(valid_report):
    specialist_roles = [
        {
            "role": role,
            "status": "pass",
            "issues": [],
        }
        for role in ROLE_ORDER[:-1]
    ]

    allowed = derive_risk_veto(
        specialist_roles,
        validation_rounds=valid_report["validation_rounds"],
        execution=EXECUTION,
    )

    assert allowed == {
        "veto": False,
        "issue_ids": [],
        "reason": "All required local gates passed.",
    }


@pytest.mark.parametrize("failure_kind", ["role", "round", "execution"])
def test_veto_reducer_cannot_be_overridden(valid_report, failure_kind):
    specialist_roles = [
        {"role": role, "status": "pass", "issues": []}
        for role in ROLE_ORDER[:-1]
    ]
    rounds = deepcopy(valid_report["validation_rounds"])
    execution = dict(EXECUTION)
    if failure_kind == "role":
        specialist_roles[1]["status"] = "insufficient_data"
    elif failure_kind == "round":
        rounds[0]["status"] = "fail"
    else:
        execution["order_submission"] = True

    result = derive_risk_veto(
        specialist_roles,
        validation_rounds=rounds,
        execution=execution,
    )

    assert result["veto"] is True
    assert result["issue_ids"]


def test_snapshot_backed_run_records_one_hash_on_every_role(tmp_path):
    path = _snapshot_path(tmp_path)
    snapshot = json.loads(path.read_text(encoding="utf-8"))

    envelope = ResearchOrchestrator().load(path).thaw_envelope()

    assert envelope["snapshot_hash"] == snapshot["snapshot_hash"]
    assert {role["snapshot_hash"] for role in envelope["role_results"]} == {
        envelope["snapshot_hash"]
    }
    assert len(envelope["input_hash"]) == 64
    assert len(envelope["evidence_hash"]) == 64
    assert envelope["base_analysis"]["status"] == "rejected"
    assert "corporate_actions" in {
        issue["code"] for issue in envelope["base_analysis"]["issues"]
    }
    assert list(validator().iter_errors(envelope)) == []


def test_legacy_analysis_run_has_no_snapshot_lineage(valid_report):
    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()

    assert "snapshot_hash" not in envelope
    assert all("snapshot_hash" not in role for role in envelope["role_results"])


def test_snapshot_roles_remain_insufficient_for_unimplemented_domains(tmp_path):
    envelope = ResearchOrchestrator().load(_snapshot_path(tmp_path)).thaw_envelope()
    roles = {item["role"]: item for item in envelope["role_results"]}

    assert roles["fundamentals_valuation"]["status"] == "insufficient_data"
    assert roles["technical_capital_flow"]["status"] == "insufficient_data"
    assert roles["news_policy"]["status"] == "insufficient_data"


def test_classified_announcements_attach_news_lineage_but_keep_policy_veto(tmp_path):
    envelope = ResearchOrchestrator().load(
        _snapshot_path(tmp_path, events=True)
    ).thaw_envelope()
    roles = {item["role"]: item for item in envelope["role_results"]}
    news = roles["news_policy"]

    assert news["status"] == "insufficient_data"
    assert len(news["source_ids"]) == 1
    assert news["source_ids"][0].startswith("official-event-")
    assert [item["id"] for item in news["issues"]] == [
        "news.first_party_policy_missing"
    ]
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"]["status"] == "insufficient_data"
    assert envelope["final"]["directional_allowed"] is False


def test_complete_official_cross_check_passes_only_fundamentals_role(tmp_path):
    envelope = ResearchOrchestrator().load(
        _snapshot_path(tmp_path, financial=True)
    ).thaw_envelope()
    roles = {item["role"]: item for item in envelope["role_results"]}

    assert roles["fundamentals_valuation"]["status"] == "pass"
    assert len(roles["fundamentals_valuation"]["source_ids"]) == 2
    assert len(roles["fundamentals_valuation"]["calculation_ids"]) == 7
    assert roles["technical_capital_flow"]["status"] == "insufficient_data"
    assert roles["news_policy"]["status"] == "insufficient_data"
    assert roles["risk_auditor"]["status"] == "fail"
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"]["status"] == "insufficient_data"
    assert "tushare.moneyflow.603266.SH.2026-07-31" in roles[
        "technical_capital_flow"
    ]["source_ids"]
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"]["directional_allowed"] is False


@pytest.mark.parametrize(
    "path_kwargs",
    [
        {"cross_checked_fields": FINANCIAL_FIELDS[:-1]},
        {"delta_basic_eps": "0.01"},
        {"official_gaps": ("cross_check_mismatch",)},
    ],
)
def test_forged_official_cross_check_keeps_fundamentals_insufficient(
    tmp_path, path_kwargs
):
    envelope = ResearchOrchestrator().load(
        _snapshot_path(tmp_path, financial=True, **path_kwargs)
    ).thaw_envelope()
    roles = {item["role"]: item for item in envelope["role_results"]}

    assert roles["fundamentals_valuation"]["status"] == "insufficient_data"
    assert roles["fundamentals_valuation"]["calculation_ids"] == []
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"]["directional_allowed"] is False


def test_missing_one_projected_financial_calculation_fails_role(tmp_path):
    snapshot = json.loads(
        _snapshot_json(financial=True),
        parse_float=Decimal,
    )
    projected = SnapshotAnalysisAdapter().project(snapshot)
    analysis = projected.thaw_analysis()
    analysis["calculations"] = [
        item
        for item in analysis["calculations"]
        if item["id"] != "official_filing_cross_check.basic_eps"
    ]
    tampered = SnapshotAnalysisResult(
        snapshot=projected.snapshot,
        analysis=analysis,
        snapshot_hash=projected.snapshot_hash,
    )

    envelope = ResearchOrchestrator().run_snapshot(tampered).thaw_envelope()
    role = next(
        item
        for item in envelope["role_results"]
        if item["role"] == "fundamentals_valuation"
    )

    assert role["status"] == "insufficient_data"
    assert role["calculation_ids"] == []


def test_malformed_projected_financial_calculation_fails_role():
    snapshot = json.loads(
        _snapshot_json(financial=True),
        parse_float=Decimal,
    )
    projected = SnapshotAnalysisAdapter().project(snapshot)
    analysis = projected.thaw_analysis()
    calculation = next(
        item
        for item in analysis["calculations"]
        if item["id"] == "official_filing_cross_check.basic_eps"
    )
    calculation["expected"] = "not-a-number"
    tampered = SnapshotAnalysisResult(
        snapshot=projected.snapshot,
        analysis=analysis,
        snapshot_hash=projected.snapshot_hash,
    )

    envelope = ResearchOrchestrator().run_snapshot(tampered).thaw_envelope()
    role = next(
        item
        for item in envelope["role_results"]
        if item["role"] == "fundamentals_valuation"
    )

    assert role["status"] == "insufficient_data"
    assert role["calculation_ids"] == []
    assert envelope["risk_veto"]["veto"] is True


def test_fail_closed_snapshot_output_has_no_directional_buy_sell_text(tmp_path):
    envelope = ResearchOrchestrator().load(
        _snapshot_path(tmp_path, financial=True)
    ).thaw_envelope()
    text = json.dumps(
        {"final": envelope["final"], "roles": envelope["role_results"]},
        ensure_ascii=False,
    ).casefold()

    assert envelope["final"]["directional_allowed"] is False
    for forbidden in ("buy", "sell", "overweight", "underweight", "买入", "卖出"):
        assert forbidden not in text


def test_moneyflow_value_cannot_change_snapshot_backed_decision(tmp_path):
    first_path = tmp_path / "first.json"
    first_path.write_text(_snapshot_json(moneyflow="100"), encoding="utf-8")
    second_path = tmp_path / "second.json"
    second_path.write_text(_snapshot_json(moneyflow="999999999"), encoding="utf-8")

    first = ResearchOrchestrator().load(first_path).thaw_envelope()
    second = ResearchOrchestrator().load(second_path).thaw_envelope()

    assert first["snapshot_hash"] != second["snapshot_hash"]
    assert first["final"] == second["final"]
    assert first["risk_veto"]["veto"] is True
    assert second["risk_veto"]["veto"] is True


def test_load_rejects_unknown_schema_and_tampered_snapshot_hash(tmp_path):
    unknown = tmp_path / "unknown.json"
    unknown.write_text('{"schema_version":"future-v9"}', encoding="utf-8")
    with pytest.raises(ResearchInputError, match="unsupported"):
        ResearchOrchestrator().load(unknown)

    tampered = json.loads(_snapshot_json())
    tampered["market_status"] = "open"
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ResearchInputError, match="snapshot"):
        ResearchOrchestrator().load(path)
