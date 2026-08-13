import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from ashare_ai_agent.errors import ExitCode
from ashare_ai_agent.source_contract import SourceFailure
from ashare_ai_agent.tushare_client import TushareHttpClient


SHANGHAI = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 8, 1, 13, 0, tzinfo=SHANGHAI)


def response(fields, items, *, code=0, msg=None, headers=None):
    return httpx.Response(
        200,
        headers=headers or {"content-type": "application/json"},
        json={"code": code, "msg": msg, "data": {"fields": fields, "items": items}},
    )


def stock_basic_response(request):
    return response(
        [
            "ts_code",
            "symbol",
            "name",
            "area",
            "industry",
            "market",
            "exchange",
            "list_date",
        ],
        [["603266.SH", "603266", "Test Company", "上海", "软件", "主板", "SSE", "20170101"]],
    )


def daily_response(request, **changes):
    row = {
        "ts_code": "603266.SH",
        "trade_date": "20260731",
        "open": "22.10",
        "high": "22.50",
        "low": "22.00",
        "close": "22.31",
        "pre_close": "22.10",
        "change": "0.21",
        "pct_chg": "0.9502",
        "vol": "1000",
        "amount": "2231",
    }
    row.update(changes)
    fields = list(row)
    return response(fields, [[row[field] for field in fields]])


def income_response(request):
    fields = [
        "ts_code",
        "ann_date",
        "f_ann_date",
        "end_date",
        "report_type",
        "comp_type",
        "update_flag",
        "basic_eps",
        "total_revenue",
        "revenue",
        "operate_profit",
        "total_profit",
        "n_income",
        "n_income_attr_p",
    ]
    base = [
        "603266.SH",
        "20260331",
        "20260331",
        "20251231",
        "1",
        "1",
        None,
        "1.20",
        "1000",
        "900",
        "200",
        "190",
        "150",
        "140",
    ]
    first = [*base]
    first[6] = "0"
    second = [*base]
    second[2] = "20260401"
    second[6] = "1"
    second[7] = "1.21"
    return response(fields, [first, second])


def moneyflow_response(request):
    fields = [
        "ts_code",
        "trade_date",
        "buy_sm_vol",
        "buy_sm_amount",
        "sell_sm_vol",
        "sell_sm_amount",
        "buy_md_vol",
        "buy_md_amount",
        "sell_md_vol",
        "sell_md_amount",
        "buy_lg_vol",
        "buy_lg_amount",
        "sell_lg_vol",
        "sell_lg_amount",
        "buy_elg_vol",
        "buy_elg_amount",
        "sell_elg_vol",
        "sell_elg_amount",
        "net_mf_vol",
        "net_mf_amount",
    ]
    return response(
        fields,
        [["603266.SH", "20260731", *[str(value) for value in range(1, 19)]]],
    )


def make_client(monkeypatch, handler, **kwargs):
    monkeypatch.setenv("TUSHARE_TOKEN", "local-test-token")
    return TushareHttpClient(
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
        **kwargs,
    )


def test_stock_basic_uses_fixed_https_and_never_exposes_token(monkeypatch):
    canary = "tushare-canary-" + "A" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return stock_basic_response(request)

    with TushareHttpClient(
        transport=httpx.MockTransport(handler), now=lambda: NOW
    ) as client:
        dataset = client.stock_basic("603266.SH")

    assert seen["url"] == "https://api.tushare.pro"
    assert seen["body"]["api_name"] == "stock_basic"
    assert seen["body"]["token"] == canary
    assert dataset.observations[0].instrument_code == "603266.SH"
    assert canary not in repr(dataset)
    assert canary not in repr(client)


def test_missing_token_fails_before_network(monkeypatch):
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    transport = httpx.MockTransport(
        lambda request: pytest.fail("network must not be called")
    )
    with pytest.raises(SourceFailure) as exc_info:
        TushareHttpClient(transport=transport)
    assert exc_info.value.code == "permission_denied"
    assert exc_info.value.exit_code == ExitCode.EVIDENCE_REJECTED


def test_source_check_uses_recent_window_on_non_trading_day(monkeypatch):
    monkeypatch.setenv("TUSHARE_TOKEN", "local-test-token")
    sunday = datetime(2026, 8, 2, 10, 0, tzinfo=SHANGHAI)
    calls = []
    client = TushareHttpClient(
        transport=httpx.MockTransport(
            lambda request: pytest.fail("stubbed probes must not use network")
        ),
        now=lambda: sunday,
    )
    monkeypatch.setattr(
        client,
        "stock_basic",
        lambda code: calls.append(("stock_basic", code)) or "stock",
    )
    monkeypatch.setattr(
        client,
        "daily",
        lambda code, start, end: calls.append(("daily", code, start, end))
        or "daily",
    )
    monkeypatch.setattr(
        client,
        "income",
        lambda code, start, end: calls.append(("income", code, start, end))
        or "income",
    )
    monkeypatch.setattr(
        client,
        "moneyflow",
        lambda code, start, end: calls.append(("moneyflow", code, start, end))
        or "moneyflow",
    )

    with client:
        result = client.source_check()

    assert result == ("stock", "daily", "income", "moneyflow")
    assert calls == [
        ("stock_basic", "600519.SH"),
        ("daily", "600519.SH", date(2026, 7, 19), date(2026, 8, 2)),
        ("income", "600519.SH", date(2025, 8, 2), date(2026, 8, 2)),
        ("moneyflow", "600519.SH", date(2026, 7, 19), date(2026, 8, 2)),
    ]


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"code": -2001, "msg": "permission denied", "data": None}, "permission_denied"),
        ({"code": 0, "data": {"fields": "bad", "items": []}}, "source_error"),
        (
            {
                "code": 0,
                "data": {"fields": ["ts_code"], "items": [["603266.SH", "extra"]]},
            },
            "source_error",
        ),
        ({"code": 0, "data": {"fields": ["ts_code"], "items": []}}, "unavailable"),
    ],
)
def test_business_and_shape_failures_are_typed_and_redacted(
    monkeypatch, payload, expected
):
    canary = "tushare-canary-" + "B" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, headers={"content-type": "application/json"}, json=payload
        )
    )
    with pytest.raises(SourceFailure) as exc_info:
        TushareHttpClient(transport=transport, now=lambda: NOW).stock_basic(
            "603266.SH"
        )
    assert exc_info.value.code == expected
    assert canary not in str(exc_info.value)


def test_rolling_budget_delays_request_fifty_one(monkeypatch):
    clock = [0.0]
    sleeps = []

    def monotonic():
        return clock[0]

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    with make_client(
        monkeypatch,
        stock_basic_response,
        monotonic=monotonic,
        sleep=sleep,
    ) as client:
        for _ in range(51):
            client.stock_basic("603266.SH")
    assert sleeps == [60.0]


@pytest.mark.parametrize("status", [302, 429, 500])
def test_http_failures_are_not_retried(monkeypatch, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, headers={"location": "https://evil.invalid"})

    with make_client(monkeypatch, handler) as client:
        with pytest.raises(SourceFailure):
            client.stock_basic("603266.SH")
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("headers", "content", "expected"),
    [
        ({"content-type": "text/html"}, b"<html></html>", "source_error"),
        (
            {
                "content-type": "application/json",
                "content-length": str(8 * 1024 * 1024 + 1),
            },
            b"{}",
            "truncated",
        ),
        (
            {"content-type": "application/json"},
            b"x" * (8 * 1024 * 1024 + 1),
            "truncated",
        ),
    ],
    ids=("html", "declared-too-large", "streamed-too-large"),
)
def test_response_mime_and_size_are_bounded(monkeypatch, headers, content, expected):
    with make_client(
        monkeypatch,
        lambda request: httpx.Response(200, headers=headers, content=content),
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.stock_basic("603266.SH")
    assert exc_info.value.code == expected


def test_daily_normalizes_decimals_and_recalculates_change(monkeypatch):
    with make_client(monkeypatch, daily_response) as client:
        dataset = client.daily(
            "603266.SH", date(2026, 7, 1), date(2026, 7, 31)
        )

    item = dataset.observations[0]
    assert item.values["close"] == "22.31"
    assert item.values["pct_chg"] == "0.9502"
    assert item.value_units["close"] == "CNY/share"
    assert item.value_units["vol"] == "lot"
    assert item.known_gaps == ("no_audited_historical_second_source",)
    assert dataset.coverage.complete is True


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"ts_code": "000001.SZ"}, "identity_mismatch"),
        ({"low": "22.40"}, "source_error"),
        ({"change": "0.22"}, "source_error"),
        ({"pct_chg": "9.9999"}, "source_error"),
    ],
)
def test_daily_rejects_identity_ohlc_and_calculation_conflicts(
    monkeypatch, changes, expected
):
    with make_client(
        monkeypatch, lambda request: daily_response(request, **changes)
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.daily("603266.SH", date(2026, 7, 1), date(2026, 7, 31))
    assert exc_info.value.code == expected


def test_income_retains_every_version_for_one_period(monkeypatch):
    with make_client(monkeypatch, income_response) as client:
        dataset = client.income(
            "603266.SH", date(2025, 1, 1), date(2026, 7, 31)
        )

    assert len(dataset.observations) == 2
    assert {item.report_version["update_flag"] for item in dataset.observations} == {
        "0",
        "1",
    }
    assert {item.values["basic_eps"] for item in dataset.observations} == {
        "1.2",
        "1.21",
    }


def test_moneyflow_is_provider_derived_with_fixed_units(monkeypatch):
    with make_client(monkeypatch, moneyflow_response) as client:
        dataset = client.moneyflow(
            "603266.SH", date(2026, 7, 1), date(2026, 7, 31)
        )

    item = dataset.observations[0]
    assert item.evidence_class == "provider_derived"
    assert item.known_gaps == ("provider_model_only",)
    assert item.values["trade_date"] == item.effective_at[:10]
    assert item.value_units["buy_sm_vol"] == "lot"
    assert item.value_units["buy_sm_amount"] == "CNY ten_thousand"


def test_timeout_maps_to_transport_failure_without_leaking_details(monkeypatch):
    canary = "tushare-canary-" + "C" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)

    def handler(request):
        raise httpx.ReadTimeout(f"request contained {canary}", request=request)

    with TushareHttpClient(
        transport=httpx.MockTransport(handler), now=lambda: NOW
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.stock_basic("603266.SH")
    assert exc_info.value.code == "unavailable"
    assert exc_info.value.transport_failure is True
    assert canary not in str(exc_info.value)
