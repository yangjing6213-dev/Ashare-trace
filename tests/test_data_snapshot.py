import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from importlib import resources
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from ashare_ai_agent.data_snapshot import DataSnapshotBuilder, load_snapshot
from ashare_ai_agent.market_data import QuoteEvidence, resolve_instrument
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    CoverageProof,
    Gap,
    Observation,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")
CUTOFF = datetime(2026, 8, 1, 15, 30, tzinfo=SHANGHAI)


def daily_observation(**changes):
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
        "value_units": {
            "open": "CNY/share",
            "high": "CNY/share",
            "low": "CNY/share",
            "close": "CNY/share",
            "pre_close": "CNY/share",
            "change": "CNY/share",
            "pct_chg": "%",
            "vol": "lot",
            "amount": "CNY thousand",
        },
        "adjustment_method": "unadjusted",
        "report_version": None,
        "method_version": "tushare-daily-v1",
        "license_status": "personal_noncommercial",
        "external_transmission_allowed": False,
        "authorization_reference": None,
        "known_gaps": ("no_audited_historical_second_source",),
        "evidence_class": "licensed_vendor_reported",
        "values": {
            "trade_date": "2026-07-31",
            "open": Decimal("22.10"),
            "high": Decimal("22.50"),
            "low": Decimal("22.00"),
            "close": Decimal("22.31"),
            "pre_close": Decimal("22.10"),
            "change": Decimal("0.21"),
            "pct_chg": Decimal("0.9502"),
            "vol": Decimal("1000"),
            "amount": Decimal("2231"),
        },
    }
    values.update(changes)
    return Observation(**values)


def dataset(item=None, *, gaps=()):
    item = item or daily_observation()
    return CapturedDataset(
        dataset_id="tushare.daily.603266.SH",
        dataset_type="daily",
        critical=True,
        observations=(item,),
        coverage=CoverageProof(
            requested_start="2025-02-01",
            requested_end="2026-08-01",
            actual_start="2026-07-31",
            actual_end="2026-07-31",
            requested_code="603266.SH",
            returned_codes=("603266.SH",),
            row_count=1,
            page_count=1,
            file_count=0,
            source_reported_total=1,
            configured_limits={"rows": 400},
            complete=not gaps,
            reason=None if not gaps else "missing daily close",
            truncated=False,
        ),
        gaps=gaps,
    )


def quote(source_id, provider, group, price, raw_hash):
    return SimpleNamespace(
        source_id=source_id,
        provider=provider,
        independent_group=group,
        url=(
            "https://qt.gtimg.cn/q=sh603266"
            if source_id == "tencent_quote"
            else "https://hq.sinajs.cn/list=sh603266"
        ),
        code="603266.SH",
        name="Test Company",
        exchange="SH",
        price=Decimal(price),
        previous_close=Decimal("22.10"),
        effective_at=datetime(2026, 8, 1, 15, 0, tzinfo=SHANGHAI),
        retrieved_at=datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI),
        trade_date=date(2026, 8, 1),
        source_status="ok",
        issues=(),
        currency="CNY",
        unit="CNY/share",
        adjustment="none",
        raw_hash=raw_hash,
    )


def quote_evidence():
    return QuoteEvidence(
        status="verified",
        code="603266.SH",
        exchange="SH",
        name="Test Company",
        cutoff=CUTOFF,
        timezone="Asia/Shanghai",
        observations=(
            quote("tencent_quote", "Tencent Finance", "tencent", "22.31", "b" * 64),
            quote("sina_quote", "Sina Finance", "sina", "22.32", "c" * 64),
        ),
        failures=(),
        price_relative_difference=Decimal("0.000448"),
        previous_close_relative_difference=Decimal("0"),
        issues=(),
        summary="verified",
    )


@pytest.fixture
def captured_inputs():
    return {
        "instrument": resolve_instrument("603266.SH"),
        "name": "Test Company",
        "as_of": date(2026, 8, 1),
        "cutoff_at": CUTOFF,
        "market_status": "closed",
        "datasets": (dataset(),),
        "quote_evidence": quote_evidence(),
    }


def test_snapshot_schema_is_packaged_byte_identically():
    root = Path(__file__).resolve().parents[1] / "schemas" / "data-snapshot-v1.json"
    packaged = resources.files("ashare_ai_agent.schemas").joinpath(
        "data-snapshot-v1.json"
    )
    assert root.read_bytes() == packaged.read_bytes()


def test_same_captured_input_produces_same_snapshot_hash(captured_inputs):
    first = DataSnapshotBuilder().build(**captured_inputs)
    second = DataSnapshotBuilder().build(**captured_inputs)
    assert first.snapshot_hash == second.snapshot_hash
    assert first.canonical_json == second.canonical_json
    assert first.snapshot["snapshot_hash"] == first.snapshot_hash
    assert first.snapshot["execution"] == {
        "mode": "research_only",
        "broker_connected": False,
        "order_submission": False,
    }


def test_retrieval_time_is_hash_material(captured_inputs):
    first = DataSnapshotBuilder().build(**captured_inputs)
    changed = dict(captured_inputs)
    changed["datasets"] = (
        dataset(
            replace(
                captured_inputs["datasets"][0].observations[0],
                retrieved_at="2026-08-01T13:00:01+08:00",
            )
        ),
    )
    second = DataSnapshotBuilder().build(**changed)
    assert first.snapshot_hash != second.snapshot_hash


def test_quote_observations_keep_raw_hash_and_stable_source_ids(captured_inputs):
    result = DataSnapshotBuilder().build(**captured_inputs)
    quotes = [
        item
        for item in result.snapshot["observations"]
        if item["dataset_type"] == "current_quote"
    ]
    assert {item["observation_id"] for item in quotes} == {
        "tencent_quote",
        "sina_quote",
    }
    assert all(len(item["raw_hash"]) == 64 for item in quotes)
    assert all(item["evidence_class"] == "public_secondary" for item in quotes)
    assert all(item["license_status"] == "review_required" for item in quotes)


def test_missing_value_remains_null_and_creates_critical_gap(captured_inputs):
    changed = dict(captured_inputs)
    item = daily_observation(
        values={
            **dict(daily_observation().values),
            "close": None,
        }
    )
    gap = Gap(
        gap_id="daily.close.missing",
        dataset_type="daily",
        code="unavailable",
        critical=True,
        reason="daily close is missing",
        recovery_step="retry Tushare daily",
    )
    changed["datasets"] = (dataset(item, gaps=(gap,)),)
    result = DataSnapshotBuilder().build(**changed)
    daily = next(
        item
        for item in result.snapshot["observations"]
        if item["dataset_type"] == "daily"
    )
    assert daily["values"]["close"] is None
    assert result.snapshot["collection_status"] == "insufficient_data"
    assert any(item["code"] == "unavailable" for item in result.snapshot["gaps"])
    assert '"close":0' not in result.canonical_json


def test_snapshot_mappings_and_sequences_are_recursively_immutable(captured_inputs):
    result = DataSnapshotBuilder().build(**captured_inputs)
    with pytest.raises(TypeError):
        result.snapshot["instrument"]["name"] = "changed"
    with pytest.raises(TypeError):
        result.snapshot["observations"][0]["values"]["close"] = "0"
    assert isinstance(result.snapshot["observations"], tuple)


def test_load_snapshot_rejects_hash_mismatch(captured_inputs, tmp_path):
    result = DataSnapshotBuilder().build(**captured_inputs)
    payload = result.thaw_snapshot()
    payload["instrument"]["name"] = "Changed"
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="snapshot_hash"):
        load_snapshot(path)
