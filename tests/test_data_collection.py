import hashlib
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from ashare_ai_agent.data_collection import DataCollector
from ashare_ai_agent.errors import ExitCode
from ashare_ai_agent.exchange_announcements import PdfDocument
from ashare_ai_agent.filing_extraction import FINANCIAL_FIELDS
from ashare_ai_agent.market_data import QuoteEvidence, QuoteSnapshot
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    CoverageProof,
    Observation,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 8, 1, 16, 0, tzinfo=SHANGHAI)
COLLECTION_PAGES = (
    "Test Company 股票代码 603266 2025年年度报告",
    """合并利润表
2025年度 2024年度
单位：元 币种：人民币
一、营业总收入 七、1 1,323,905,056.20 1,100,000,000.00
其中：营业收入 七、1 1,323,905,056.20 1,100,000,000.00
三、营业利润 119,314,351.47 100,000,000.00
四、利润总额 119,022,088.26 99,000,000.00
五、净利润 106,091,460.58 88,000,000.00
归属于母公司股东的净利润 106,091,460.58 88,000,000.00
八、每股收益
（一）基本每股收益 0.53 0.44""",
    "母公司利润表 2025年度",
)


def coverage(dataset_type, rows, *, start="2020-01-01", end="2026-08-01"):
    return CoverageProof(
        requested_start=start,
        requested_end=end,
        actual_start=start if rows else None,
        actual_end=end if rows else None,
        requested_code="603266.SH",
        returned_codes=("603266.SH",) if rows else (),
        row_count=rows,
        page_count=1,
        file_count=0,
        source_reported_total=rows,
        configured_limits={"rows": max(rows, 1)},
        complete=True,
        reason=None,
        truncated=False,
    )


def observation(dataset_type, item_id, effective, values, **changes):
    fields = {
        "observation_id": item_id,
        "instrument_code": "603266.SH",
        "exchange": "SH",
        "dataset_type": dataset_type,
        "effective_at": f"{effective.isoformat()}T15:00:00+08:00",
        "retrieved_at": "2026-08-01T13:00:00+08:00",
        "timezone": "Asia/Shanghai",
        "market_status": "closed",
        "provider": "Tushare Pro",
        "source_url": "https://api.tushare.pro",
        "endpoint": dataset_type,
        "source_kind": "licensed_vendor",
        "source_status": "ok",
        "raw_hash": hashlib.sha256(item_id.encode()).hexdigest(),
        "currency": "CNY",
        "unit": "mixed",
        "value_units": {},
        "adjustment_method": None,
        "report_version": None,
        "method_version": f"test-{dataset_type}-v1",
        "license_status": "personal_noncommercial",
        "external_transmission_allowed": False,
        "authorization_reference": None,
        "known_gaps": (),
        "evidence_class": "licensed_vendor_reported",
        "values": values,
    }
    fields.update(changes)
    return Observation(**fields)


def stock_basic_dataset():
    item = observation(
        "stock_basic",
        "stock-basic",
        date(2026, 8, 1),
        {"name": "Test Company", "ts_code": "603266.SH"},
        currency=None,
        unit="identity",
    )
    return CapturedDataset(
        "stock-basic", "stock_basic", True, (item,), coverage("stock_basic", 1)
    )


def daily_dataset(count):
    last = date(2026, 7, 31)
    items = []
    for offset in range(count):
        day = last - timedelta(days=offset)
        items.append(
            observation(
                "daily",
                f"daily-{day}",
                day,
                {
                    "trade_date": day.isoformat(),
                    "open": "22.1",
                    "high": "22.5",
                    "low": "22",
                    "close": "22.31",
                    "pre_close": "22.1",
                    "change": "0.21",
                    "pct_chg": "0.9502",
                    "vol": "1000",
                    "amount": "2231",
                },
                adjustment_method="unadjusted",
            )
        )
    return CapturedDataset(
        "daily", "daily", True, tuple(items), coverage("daily", count)
    )


def moneyflow_dataset(count):
    last = date(2026, 7, 31)
    items = tuple(
        observation(
            "moneyflow",
            f"moneyflow-{last - timedelta(days=offset)}",
            last - timedelta(days=offset),
            {
                "trade_date": (last - timedelta(days=offset)).isoformat(),
                "net_mf_vol": str(offset),
                "net_mf_amount": str(offset),
            },
            evidence_class="provider_derived",
            known_gaps=("provider_model_only",),
        )
        for offset in range(count)
    )
    return CapturedDataset(
        "moneyflow", "moneyflow", False, items, coverage("moneyflow", count)
    )


def income_dataset(count):
    items = []
    year = 2025
    quarter = 4
    for index in range(count):
        month_day = {4: (12, 31), 3: (9, 30), 2: (6, 30), 1: (3, 31)}[quarter]
        end_date = date(year, *month_day)
        filing_date = min(date(2026, 8, 1), end_date + timedelta(days=90))
        version = {
            "ann_date": filing_date.isoformat(),
            "f_ann_date": filing_date.isoformat(),
            "end_date": end_date.isoformat(),
            "report_type": "1",
            "comp_type": "1",
            "update_flag": "1",
        }
        items.append(
            observation(
                "income",
                f"income-{index}",
                filing_date,
                {
                    "basic_eps": "0.53",
                    "total_revenue": "1323905056.20",
                    "revenue": "1323905056.20",
                    "operate_profit": "119314351.47",
                    "total_profit": "119022088.26",
                    "n_income": "106091460.58",
                    "n_income_attr_p": "106091460.58",
                },
                report_version=version,
                known_gaps=("official_filing_extraction_missing",),
                value_units={
                    "basic_eps": "CNY/share",
                    "total_revenue": "CNY",
                    "revenue": "CNY",
                    "operate_profit": "CNY",
                    "total_profit": "CNY",
                    "n_income": "CNY",
                    "n_income_attr_p": "CNY",
                },
            )
        )
        quarter -= 1
        if quarter == 0:
            year -= 1
            quarter = 4
    return CapturedDataset(
        "income", "income", True, tuple(items), coverage("income", count)
    )


def announcement_dataset(*, annual):
    items = []
    if annual:
        for year in range(2021, 2026):
            published = date(year + 1, 3, 31)
            items.append(
                observation(
                    "announcement_metadata",
                    f"annual-{year}",
                    published,
                    {
                        "issuer_name": "Test Company",
                        "title": f"{year}年年度报告",
                        "published_date": published.isoformat(),
                        "category": "定期报告",
                        "pdf_url": f"https://static.sse.com.cn/annual-{year}.pdf",
                        "body_available": False,
                        "old_codes": (),
                    },
                    provider="Shanghai Stock Exchange",
                    source_url="https://query.sse.com.cn/announcements",
                    endpoint="sse_announcements",
                    source_kind="first_party_exchange",
                    currency=None,
                    unit="document_metadata",
                    evidence_class="first_party_reported",
                    license_status="review_required",
                )
            )
    else:
        for index in range(22):
            published = date(2026, 7, 31) - timedelta(days=index)
            items.append(
                observation(
                    "announcement_metadata",
                    f"ordinary-{index:02d}",
                    published,
                    {
                        "issuer_name": "Test Company",
                        "title": f"Announcement {index}",
                        "published_date": published.isoformat(),
                        "category": "ordinary",
                        "pdf_url": f"https://static.sse.com.cn/ordinary-{index}.pdf",
                        "body_available": False,
                        "old_codes": (),
                    },
                    provider="Shanghai Stock Exchange",
                    source_url="https://query.sse.com.cn/announcements",
                    endpoint="sse_announcements",
                    source_kind="first_party_exchange",
                    currency=None,
                    unit="document_metadata",
                    evidence_class="first_party_reported",
                    license_status="review_required",
                )
            )
    return CapturedDataset(
        "announcements",
        "announcement_metadata",
        True,
        tuple(items),
        coverage("announcement_metadata", len(items)),
    )


def quotes(cutoff=NOW, *, effective_at=None):
    effective_at = effective_at or cutoff.replace(hour=15, minute=0)

    def item(source_id, provider, group, price, raw_hash):
        return QuoteSnapshot(
            source_id=source_id,
            provider=provider,
            independent_group=group,
            url=(
                "https://qt.gtimg.cn/q=sh603266"
                if group == "tencent"
                else "https://hq.sinajs.cn/list=sh603266"
            ),
            code="603266.SH",
            name="Test Company",
            exchange="SH",
            price=Decimal(price),
            previous_close=Decimal("22.10"),
            effective_at=effective_at,
            retrieved_at=effective_at + timedelta(seconds=1),
            trade_date=effective_at.date(),
            source_status="ok",
            issues=(),
            raw_hash=raw_hash,
        )

    return QuoteEvidence(
        status="verified",
        code="603266.SH",
        exchange="SH",
        name="Test Company",
        cutoff=cutoff,
        timezone="Asia/Shanghai",
        observations=(
            item("tencent_quote", "Tencent Finance", "tencent", "22.31", "b" * 64),
            item("sina_quote", "Sina Finance", "sina", "22.32", "c" * 64),
        ),
        failures=(),
        price_relative_difference=Decimal("0.000448"),
        previous_close_relative_difference=Decimal("0"),
        issues=(),
        summary="verified",
    )


class FakeTushare:
    def __init__(self, *, daily=260, moneyflow=60, income=20):
        self.counts = {"daily": daily, "moneyflow": moneyflow, "income": income}
        self.calls = []
        self.closed = False

    def stock_basic(self, code):
        self.calls.append(("stock_basic", code))
        return stock_basic_dataset()

    def daily(self, code, start, end):
        self.calls.append(("daily", code, start, end))
        return daily_dataset(self.counts["daily"])

    def moneyflow(self, code, start, end):
        self.calls.append(("moneyflow", code, start, end))
        return moneyflow_dataset(self.counts["moneyflow"])

    def income(self, code, start, end):
        self.calls.append(("income", code, start, end))
        return income_dataset(self.counts["income"])

    def source_check(self):
        return (stock_basic_dataset(),)

    def close(self):
        self.closed = True


class FakeAnnouncements:
    def __init__(self):
        self.calls = []
        self.closed = False

    def collect_sse(self, code, *, start, end, annual_only=False):
        self.calls.append(("sse", code, start, end, annual_only))
        return announcement_dataset(annual=annual_only)

    def download_pdf(self, record, *, remaining_bytes):
        body = f"%PDF-1.7\n{record.announcement_id}\n%%EOF\n".encode()
        return PdfDocument(
            announcement_id=record.announcement_id,
            final_url=record.pdf_url,
            mime_type="application/pdf",
            size_bytes=len(body),
            sha256=hashlib.sha256(body).hexdigest(),
            body=body,
        )

    def close(self):
        self.closed = True


def configured_collector(tmp_path, *, now=lambda: NOW, tushare=None):
    tushare = tushare or FakeTushare()
    announcements = FakeAnnouncements()
    collector = DataCollector(
        tushare=tushare,
        announcements=announcements,
        quote_collector=lambda code, **kwargs: quotes(kwargs.get("cutoff", NOW)),
        now=now,
        cache_root=tmp_path / ".ashare-agent" / "cache",
    )
    return collector, tushare, announcements


def test_collect_uses_only_fixed_approved_windows_and_counts(tmp_path):
    collector, tushare, announcements = configured_collector(tmp_path)
    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))

    assert tushare.calls == [
        ("stock_basic", "603266.SH"),
        ("daily", "603266.SH", date(2025, 2, 1), date(2026, 8, 1)),
        ("moneyflow", "603266.SH", date(2026, 3, 28), date(2026, 8, 1)),
        ("income", "603266.SH", date(2018, 1, 1), date(2026, 8, 1)),
    ]
    assert announcements.calls == [
        ("sse", "603266.SH", date(2025, 8, 1), date(2026, 8, 1), False),
        ("sse", "603266.SH", date(2020, 1, 1), date(2026, 8, 1), True),
    ]
    snapshot = result.snapshot.snapshot
    assert len([item for item in snapshot["observations"] if item["dataset_type"] == "daily"]) == 260
    assert len([item for item in snapshot["observations"] if item["dataset_type"] == "moneyflow"]) == 60
    assert len({item["report_version"]["end_date"] for item in snapshot["observations"] if item["dataset_type"] == "income"}) == 20
    filing_metadata = [
        item
        for item in snapshot["observations"]
        if item["dataset_type"] == "announcement_metadata"
    ]
    classified_events = [
        item
        for item in snapshot["observations"]
        if item["dataset_type"] == "official_announcement_event"
    ]
    assert len(filing_metadata) == 25
    assert len(classified_events) == 27
    assert {
        item["values"]["source_observation_id"] for item in classified_events
    } == {f"ordinary-{index:02d}" for index in range(22)} | {
        f"annual-{year}" for year in range(2021, 2026)
    }
    assert result.completed_trade_date == date(2026, 7, 31)


def test_closed_weekend_uses_last_completed_trade_cutoff(tmp_path):
    completed_trade_date = date(2026, 7, 31)
    effective_at = datetime(2026, 7, 31, 15, 0, tzinfo=SHANGHAI)

    def quote_collector(code, **kwargs):
        assert code == "603266.SH"
        assert kwargs == {
            "expected_trade_date": completed_trade_date,
        }
        return quotes(NOW, effective_at=effective_at)

    collector, _, _ = configured_collector(tmp_path)
    collector._quote_collector = quote_collector
    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))

    assert result.snapshot.snapshot["cutoff_at"] == NOW.isoformat()
    assert result.snapshot.snapshot["market_status"] == "closed"
    assert "current_quote.future_timestamp" not in {
        item["conflict_id"] for item in result.snapshot.snapshot["conflicts"]
    }


def test_active_current_session_uses_quote_evidence_cutoff(tmp_path):
    open_now = datetime(2026, 8, 3, 10, 0, tzinfo=SHANGHAI)
    quote_cutoff = open_now + timedelta(seconds=1)

    def quote_collector(code, **kwargs):
        assert code == "603266.SH"
        assert "cutoff" not in kwargs
        return quotes(quote_cutoff, effective_at=open_now)

    collector, _, _ = configured_collector(tmp_path, now=lambda: open_now)
    collector._quote_collector = quote_collector
    with collector:
        result = collector.collect("603266.SH", open_now.date())

    assert result.snapshot.snapshot["cutoff_at"] == quote_cutoff.isoformat()
    assert result.snapshot.snapshot["market_status"] == "open"


def test_open_current_trade_day_is_not_completed(tmp_path):
    open_now = datetime(2026, 8, 3, 10, 0, tzinfo=SHANGHAI)
    tushare = FakeTushare()
    original_daily = tushare.daily

    def daily_with_open_day(code, start, end):
        result = original_daily(code, start, end)
        current = replace(
            result.observations[0],
            observation_id="daily-2026-08-03",
            effective_at="2026-08-03T10:00:00+08:00",
            values={**dict(result.observations[0].values), "trade_date": "2026-08-03"},
        )
        return replace(result, observations=(current, *result.observations))

    tushare.daily = daily_with_open_day
    collector, _, _ = configured_collector(tmp_path, now=lambda: open_now, tushare=tushare)
    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 3))
    assert result.completed_trade_date == date(2026, 7, 31)


@pytest.mark.parametrize(
    ("dataset_name", "rows", "limit"),
    [("daily", 401, 400), ("moneyflow", 101, 100), ("income", 201, 200)],
)
def test_source_row_limit_forces_truncated_and_exit_three(
    tmp_path, dataset_name, rows, limit
):
    counts = {"daily": 260, "moneyflow": 60, "income": 20}
    counts[dataset_name] = rows
    collector, _, _ = configured_collector(tmp_path, tushare=FakeTushare(**counts))
    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))
    assert result.snapshot.snapshot["collection_status"] == "insufficient_data"
    assert result.exit_code == ExitCode.EVIDENCE_REJECTED
    proof = next(
        item
        for item in result.snapshot.snapshot["coverage"]
        if item["dataset_id"] == dataset_name
    )
    assert proof["configured_limits"]["rows"] == limit
    assert proof["truncated"] is True


def test_future_as_of_is_rejected_before_source_access(tmp_path):
    collector, tushare, _ = configured_collector(tmp_path)
    with collector:
        with pytest.raises(ValueError, match="future"):
            collector.collect("603266.SH", date(2026, 8, 2))
    assert tushare.calls == []


def test_validated_pdfs_are_cached_by_hash_without_leaking_cache_path(tmp_path):
    collector, _, _ = configured_collector(tmp_path)
    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))
    cached = list((tmp_path / ".ashare-agent" / "cache" / "pdfs").glob("*.pdf"))
    assert len(cached) == 25
    assert all(path.stem == hashlib.sha256(path.read_bytes()).hexdigest() for path in cached)
    assert str(tmp_path) not in result.snapshot.canonical_json
    announcements = [
        item
        for item in result.snapshot.snapshot["observations"]
        if item["dataset_type"] == "announcement_metadata"
    ]
    assert len(announcements) == 25
    assert all(item["values"]["body_available"] is True for item in announcements)


def test_collect_adds_exact_official_filing_cross_check_to_snapshot(tmp_path):
    collector, _, _ = configured_collector(tmp_path)
    collector._filing_page_reader = lambda path: COLLECTION_PAGES

    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))

    official = [
        item
        for item in result.snapshot.snapshot["observations"]
        if item["dataset_type"] == "official_filing_extraction"
    ]
    assert len(official) == 1
    assert official[0]["instrument_code"] == "603266.SH"
    assert official[0]["exchange"] == "SH"
    assert official[0]["values"]["fiscal_period"] == "2025-12-31"
    assert official[0]["values"]["cross_check_status"] == "matched"
    assert official[0]["retrieved_at"] == NOW.isoformat()
    assert official[0]["values"]["freshness_days_at_cutoff"] == 123
    assert tuple(official[0]["values"]["cross_checked_fields"]) == FINANCIAL_FIELDS
    assert str(tmp_path) not in result.snapshot.canonical_json


def _retarget_dataset(dataset, code, exchange):
    hosts = {
        "SH": "static.sse.com.cn",
        "SZ": "disc.static.szse.cn",
        "BJ": "www.bse.cn",
    }
    provider = {
        "SH": "Shanghai Stock Exchange",
        "SZ": "Shenzhen Stock Exchange",
        "BJ": "Beijing Stock Exchange",
    }[exchange]
    observations = []
    for item in dataset.observations:
        values = dict(item.values)
        if item.dataset_type == "stock_basic":
            values["ts_code"] = code
        if item.dataset_type == "announcement_metadata":
            values["pdf_url"] = (
                f"https://{hosts[exchange]}/{item.observation_id}.pdf"
            )
        observations.append(
            replace(
                item,
                instrument_code=code,
                exchange=exchange,
                provider=(provider if item.dataset_type == "announcement_metadata" else item.provider),
                values=values,
            )
        )
    return replace(
        dataset,
        observations=tuple(observations),
        coverage=replace(
            dataset.coverage,
            requested_code=code,
            returned_codes=(code,) if observations else (),
        ),
    )


class RoutedTushare(FakeTushare):
    def __init__(self, code, exchange):
        super().__init__()
        self.code = code
        self.exchange = exchange

    def stock_basic(self, code):
        return _retarget_dataset(super().stock_basic(code), self.code, self.exchange)

    def daily(self, code, start, end):
        return _retarget_dataset(super().daily(code, start, end), self.code, self.exchange)

    def moneyflow(self, code, start, end):
        return _retarget_dataset(
            super().moneyflow(code, start, end), self.code, self.exchange
        )

    def income(self, code, start, end):
        return _retarget_dataset(super().income(code, start, end), self.code, self.exchange)


class RoutedAnnouncements(FakeAnnouncements):
    def _collect(self, route, code, *, start, end, annual_only):
        self.calls.append((route, code, start, end, annual_only))
        return _retarget_dataset(
            announcement_dataset(annual=annual_only), code, code.rsplit(".", 1)[1]
        )

    def collect_sse(self, code, *, start, end, annual_only=False):
        return self._collect("sse", code, start=start, end=end, annual_only=annual_only)

    def collect_szse(self, code, *, start, end, annual_only=False):
        return self._collect("szse", code, start=start, end=end, annual_only=annual_only)

    def collect_bse(self, code, *, start, end, annual_only=False):
        return self._collect("bse", code, start=start, end=end, annual_only=annual_only)


def _routed_quotes(code, exchange, cutoff):
    evidence = quotes(cutoff)
    observations = tuple(
        replace(item, code=code, exchange=exchange) for item in evidence.observations
    )
    return replace(evidence, code=code, exchange=exchange, observations=observations)


@pytest.mark.parametrize(
    ("code", "exchange", "route"),
    [
        ("603266.SH", "SH", "sse"),
        ("000858.SZ", "SZ", "szse"),
        ("920670.BJ", "BJ", "bse"),
    ],
)
def test_official_filing_cross_check_uses_all_three_exchange_routes(
    tmp_path, code, exchange, route
):
    tushare = RoutedTushare(code, exchange)
    announcements = RoutedAnnouncements()
    pages = tuple(
        page.replace("603266", code.split(".", 1)[0]) for page in COLLECTION_PAGES
    )
    collector = DataCollector(
        tushare=tushare,
        announcements=announcements,
        quote_collector=lambda requested, **kwargs: _routed_quotes(
            code, exchange, kwargs.get("cutoff", NOW)
        ),
        filing_page_reader=lambda path: pages,
        now=lambda: NOW,
        cache_root=tmp_path / code / "cache",
    )

    with collector:
        result = collector.collect(code, date(2026, 8, 1))

    official = [
        item
        for item in result.snapshot.snapshot["observations"]
        if item["dataset_type"] == "official_filing_extraction"
        and item["source_status"] == "ok"
    ]
    assert len(official) == 1
    assert official[0]["instrument_code"] == code
    assert official[0]["exchange"] == exchange
    assert official[0]["values"]["cross_check_status"] == "matched"
    assert [call[0] for call in announcements.calls] == [route, route]


def test_duplicate_latest_annual_reports_keep_collection_insufficient(tmp_path):
    collector, _, announcements = configured_collector(tmp_path)
    collector._filing_page_reader = lambda path: COLLECTION_PAGES
    original = announcements.collect_sse

    def collect_sse(code, *, start, end, annual_only=False):
        dataset = original(code, start=start, end=end, annual_only=annual_only)
        if not annual_only:
            return dataset
        latest = next(
            item for item in dataset.observations if "2025" in str(item.values["title"])
        )
        duplicate = replace(
            latest,
            observation_id="annual-2025-correction",
            effective_at="2026-04-01T15:00:00+08:00",
            values={**dict(latest.values), "published_date": "2026-04-01"},
        )
        return replace(
            dataset,
            observations=(*dataset.observations, duplicate),
            coverage=replace(
                dataset.coverage,
                row_count=len(dataset.observations) + 1,
                source_reported_total=len(dataset.observations) + 1,
            ),
        )

    announcements.collect_sse = collect_sse

    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))

    assert result.snapshot.snapshot["collection_status"] == "insufficient_data"
    assert not any(
        item["dataset_type"] == "official_filing_extraction"
        and item["source_status"] == "ok"
        for item in result.snapshot.snapshot["observations"]
    )
    assert any(
        item["dataset_type"] == "official_filing_extraction"
        and item["code"] == "version_conflict"
        for item in result.snapshot.snapshot["gaps"]
    )


def test_identical_annual_report_from_two_queries_is_one_version(tmp_path):
    collector, _, announcements = configured_collector(tmp_path)
    collector._filing_page_reader = lambda path: COLLECTION_PAGES
    original = announcements.collect_sse

    def collect_sse(code, *, start, end, annual_only=False):
        dataset = original(code, start=start, end=end, annual_only=annual_only)
        if annual_only:
            return dataset
        latest = announcement_dataset(annual=True).observations[-1]
        duplicate = replace(
            latest,
            observation_id="ordinary-copy-of-annual-2025",
            source_url="https://query.sse.com.cn/ordinary-query",
            values={**dict(latest.values), "issuer_name": None},
        )
        return replace(
            dataset,
            observations=(*dataset.observations, duplicate),
            coverage=replace(
                dataset.coverage,
                row_count=dataset.coverage.row_count + 1,
                source_reported_total=(dataset.coverage.source_reported_total or 0)
                + 1,
            ),
        )

    announcements.collect_sse = collect_sse

    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))

    official = [
        item
        for item in result.snapshot.snapshot["observations"]
        if item["dataset_type"] == "official_filing_extraction"
        and item["source_status"] == "ok"
    ]
    assert len(official) == 1
    assert official[0]["values"]["cross_check_status"] == "matched"


def test_later_english_annual_report_does_not_replace_chinese_filing(tmp_path):
    collector, _, announcements = configured_collector(tmp_path)
    collector._filing_page_reader = lambda path: COLLECTION_PAGES
    original = announcements.collect_sse

    def collect_sse(code, *, start, end, annual_only=False):
        dataset = original(code, start=start, end=end, annual_only=annual_only)
        if not annual_only:
            return dataset
        latest = dataset.observations[-1]
        english = replace(
            latest,
            observation_id="annual-2025-english",
            effective_at="2026-05-01T15:00:00+08:00",
            values={
                **dict(latest.values),
                "title": "2025年度报告（英文版）",
                "published_date": "2026-05-01",
                "pdf_url": "https://static.sse.com.cn/annual-2025-en.pdf",
            },
        )
        return replace(
            dataset,
            observations=(*dataset.observations, english),
            coverage=replace(
                dataset.coverage,
                row_count=dataset.coverage.row_count + 1,
                source_reported_total=(dataset.coverage.source_reported_total or 0)
                + 1,
            ),
        )

    announcements.collect_sse = collect_sse

    with collector:
        result = collector.collect("603266.SH", date(2026, 8, 1))

    official = [
        item
        for item in result.snapshot.snapshot["observations"]
        if item["dataset_type"] == "official_filing_extraction"
        and item["source_status"] == "ok"
    ]
    assert len(official) == 1
