import hashlib
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from ashare_ai_agent.market_data import (
    InstrumentIdentityError,
    ProviderQuoteFailure,
    QuoteProviderError,
    QuoteSnapshot,
    fetch_sina_quote,
    fetch_tencent_quote,
    quote_evidence_to_dict,
    reconcile_quotes,
    resolve_instrument,
)


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


@pytest.mark.parametrize(
    ("code", "exchange", "provider_prefix", "provider_symbol"),
    [
        ("603266.SH", "SH", "sh", "sh603266"),
        ("000001.SZ", "SZ", "sz", "sz000001"),
        ("920001.BJ", "BJ", "bj", "bj920001"),
    ],
)
def test_resolve_supported_a_share_stock_identity(
    code, exchange, provider_prefix, provider_symbol
):
    instrument = resolve_instrument(code)

    assert instrument.code == code
    assert instrument.ticker == code[:6]
    assert instrument.exchange == exchange
    assert instrument.provider_prefix == provider_prefix
    assert instrument.provider_symbol == provider_symbol
    assert not hasattr(instrument, "__dict__")
    with pytest.raises(FrozenInstanceError):
        instrument.exchange = "SZ"


@pytest.mark.parametrize(
    "code",
    [
        "603266",
        "603266.sh",
        "603266.SZ",
        "000001.SH",
        "920001.SH",
        "430001.BJ",
        "830001.BJ",
        "400001.BJ",
        "800001.BJ",
        "510300.SH",
        "159915.SZ",
        "999999.BJ",
        " 603266.SH",
        "603266.SH ",
    ],
)
def test_resolve_rejects_ambiguous_or_non_stock_identity(code):
    with pytest.raises(InstrumentIdentityError):
        resolve_instrument(code)


def test_quote_snapshot_is_immutable_and_carries_auditable_units():
    effective_at = datetime(2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ)
    retrieved_at = datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ)

    snapshot = QuoteSnapshot(
        source_id="tencent_quote",
        provider="Tencent Finance",
        independent_group="tencent",
        url="https://qt.gtimg.cn/q=sh603266",
        code="603266.SH",
        name="天龙股份",
        exchange="SH",
        price=Decimal("22.31"),
        previous_close=Decimal("22.10"),
        effective_at=effective_at,
        retrieved_at=retrieved_at,
        trade_date=date(2026, 8, 1),
        source_status="ok",
        issues=(),
    )

    assert snapshot.currency == "CNY"
    assert snapshot.unit == "CNY/share"
    assert snapshot.adjustment == "none"
    assert snapshot.price == Decimal("22.31")
    assert snapshot.previous_close == Decimal("22.10")
    assert snapshot.effective_at.tzinfo == SHANGHAI_TZ
    assert snapshot.retrieved_at.tzinfo == SHANGHAI_TZ
    assert snapshot.trade_date == date(2026, 8, 1)
    assert snapshot.source_status == "ok"
    assert snapshot.issues == ()
    assert not hasattr(snapshot, "__dict__")
    with pytest.raises(FrozenInstanceError):
        snapshot.price = Decimal("0")


@pytest.mark.parametrize(
    ("changes", "error_type"),
    [
        ({"price": 22.31}, TypeError),
        ({"previous_close": 22.10}, TypeError),
        ({"effective_at": datetime(2026, 8, 1, 15, 0)}, ValueError),
        (
            {"retrieved_at": datetime(2026, 8, 1, 7, 0, tzinfo=timezone.utc)},
            ValueError,
        ),
        ({"issues": []}, TypeError),
    ],
)
def test_quote_snapshot_rejects_non_auditable_value_types(changes, error_type):
    snapshot = QuoteSnapshot(
        source_id="tencent_quote",
        provider="Tencent Finance",
        independent_group="tencent",
        url="https://qt.gtimg.cn/q=sh603266",
        code="603266.SH",
        name="天龙股份",
        exchange="SH",
        price=Decimal("22.31"),
        previous_close=Decimal("22.10"),
        effective_at=datetime(2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ),
        retrieved_at=datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ),
        trade_date=date(2026, 8, 1),
        source_status="ok",
        issues=(),
    )

    with pytest.raises(error_type):
        replace(snapshot, **changes)


def tencent_payload(
    *,
    symbol="sh603266",
    ticker="603266",
    name="天龙股份",
    price="22.31",
    previous_close="22.10",
    timestamp="20260801150000",
):
    fields = [""] * 31
    fields[0] = "1"
    fields[1] = name
    fields[2] = ticker
    fields[3] = price
    fields[4] = previous_close
    fields[30] = timestamp
    return f'v_{symbol}="{"~".join(fields)}";'.encode("gb18030")


def sina_payload(
    *,
    symbol="sh603266",
    name="天龙股份",
    price="22.31",
    previous_close="22.10",
    trade_date="2026-08-01",
    trade_time="15:00:00",
):
    fields = [""] * 33
    fields[0] = name
    fields[2] = previous_close
    fields[3] = price
    fields[30] = trade_date
    fields[31] = trade_time
    fields[32] = "00"
    return f'var hq_str_{symbol}="{",".join(fields)}";'.encode("gb18030")


def test_fetch_tencent_quote_uses_fixed_https_and_parses_gb18030():
    retrieved_at = datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ)

    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == "https://qt.gtimg.cn/q=sh603266"
        assert request.headers["user-agent"] == "ashare-ai-agent/0.1"
        return httpx.Response(200, content=tencent_payload())

    snapshot = fetch_tencent_quote(
        "603266.SH",
        transport=httpx.MockTransport(handler),
        now=lambda: retrieved_at,
    )

    assert snapshot.provider == "Tencent Finance"
    assert snapshot.independent_group == "tencent"
    assert snapshot.url == "https://qt.gtimg.cn/q=sh603266"
    assert snapshot.code == "603266.SH"
    assert snapshot.name == "天龙股份"
    assert snapshot.price == Decimal("22.31")
    assert snapshot.previous_close == Decimal("22.10")
    assert snapshot.effective_at == datetime(
        2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ
    )
    assert snapshot.retrieved_at == retrieved_at
    assert snapshot.trade_date == date(2026, 8, 1)


def test_fetch_sina_quote_uses_fixed_https_and_parses_gb18030():
    retrieved_at = datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ)

    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == "https://hq.sinajs.cn/list=sh603266"
        assert request.headers["referer"] == "https://finance.sina.com.cn/"
        return httpx.Response(200, content=sina_payload())

    snapshot = fetch_sina_quote(
        "603266.SH",
        transport=httpx.MockTransport(handler),
        now=lambda: retrieved_at,
    )

    assert snapshot.provider == "Sina Finance"
    assert snapshot.independent_group == "sina"
    assert snapshot.url == "https://hq.sinajs.cn/list=sh603266"
    assert snapshot.code == "603266.SH"
    assert snapshot.name == "天龙股份"
    assert snapshot.price == Decimal("22.31")
    assert snapshot.previous_close == Decimal("22.10")
    assert snapshot.effective_at == datetime(
        2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ
    )


@pytest.mark.parametrize(
    ("fetcher", "payload"),
    [
        (fetch_tencent_quote, tencent_payload(price="0")),
        (fetch_tencent_quote, tencent_payload(price="")),
        (fetch_tencent_quote, tencent_payload(previous_close="-1")),
        (fetch_sina_quote, sina_payload(price="0")),
        (fetch_sina_quote, sina_payload(price="")),
        (fetch_sina_quote, sina_payload(previous_close="-1")),
    ],
)
def test_quote_providers_reject_missing_or_nonpositive_prices(fetcher, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload))

    with pytest.raises(QuoteProviderError) as exc_info:
        fetcher(
            "603266.SH",
            transport=transport,
            now=lambda: datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ),
        )

    assert exc_info.value.code == "invalid_price"


@pytest.mark.parametrize(
    ("fetcher", "payload"),
    [
        (fetch_tencent_quote, b'v_sh603266="broken";'),
        (fetch_sina_quote, b'var hq_str_sh603266="broken";'),
        (fetch_tencent_quote, tencent_payload(symbol="sz603266")),
        (fetch_tencent_quote, tencent_payload(ticker="000001")),
        (fetch_sina_quote, sina_payload(symbol="sz603266")),
    ],
)
def test_quote_providers_reject_malformed_or_wrong_symbol_payloads(fetcher, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload))

    with pytest.raises(QuoteProviderError) as exc_info:
        fetcher(
            "603266.SH",
            transport=transport,
            now=lambda: datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ),
        )

    assert exc_info.value.code in {"malformed_payload", "symbol_mismatch"}


@pytest.mark.parametrize(
    ("fetcher", "payload"),
    [
        (fetch_tencent_quote, tencent_payload(timestamp="")),
        (fetch_tencent_quote, tencent_payload(timestamp="bad")),
        (fetch_sina_quote, sina_payload(trade_date="")),
        (fetch_sina_quote, sina_payload(trade_time="bad")),
    ],
)
def test_quote_providers_reject_missing_or_invalid_timestamps(fetcher, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload))

    with pytest.raises(QuoteProviderError) as exc_info:
        fetcher(
            "603266.SH",
            transport=transport,
            now=lambda: datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ),
        )

    assert exc_info.value.code == "invalid_timestamp"


@pytest.mark.parametrize(
    ("fetcher", "payload"),
    [
        (fetch_tencent_quote, tencent_payload(timestamp="20260801150102")),
        (
            fetch_sina_quote,
            sina_payload(trade_date="2026-08-01", trade_time="15:01:02"),
        ),
    ],
)
def test_quote_providers_reject_future_timestamps(fetcher, payload):
    retrieved_at = datetime(2026, 8, 1, 15, 1, 1, tzinfo=SHANGHAI_TZ)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload))

    with pytest.raises(QuoteProviderError) as exc_info:
        fetcher("603266.SH", transport=transport, now=lambda: retrieved_at)

    assert exc_info.value.code == "future_timestamp"


@pytest.mark.parametrize("fetcher", [fetch_tencent_quote, fetch_sina_quote])
def test_quote_providers_reject_responses_larger_than_64_kib(fetcher):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"x" * (64 * 1024 + 1))
    )

    with pytest.raises(QuoteProviderError) as exc_info:
        fetcher("603266.SH", transport=transport)

    assert exc_info.value.code == "response_too_large"


@pytest.mark.parametrize("status_code", [302, 404, 500])
def test_quote_provider_rejects_redirects_and_non_success_status(status_code):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status_code,
            headers={"location": "https://evil.invalid/quote"},
        )

    with pytest.raises(QuoteProviderError) as exc_info:
        fetch_tencent_quote(
            "603266.SH",
            transport=httpx.MockTransport(handler),
        )

    assert exc_info.value.code == "http_status"
    assert len(requests) == 1


def test_quote_provider_maps_timeout_without_leaking_request_details():
    def handler(request):
        raise httpx.ReadTimeout("secret query material", request=request)

    with pytest.raises(QuoteProviderError) as exc_info:
        fetch_tencent_quote(
            "603266.SH",
            transport=httpx.MockTransport(handler),
        )

    assert exc_info.value.code == "timeout"
    assert "secret query material" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("fetcher", "payload"),
    [
        (fetch_tencent_quote, tencent_payload(name="天\x00龙股份")),
        (fetch_sina_quote, sina_payload(name="天\x1b龙股份")),
    ],
)
def test_quote_providers_reject_control_characters(fetcher, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload))

    with pytest.raises(QuoteProviderError) as exc_info:
        fetcher("603266.SH", transport=transport)

    assert exc_info.value.code == "control_characters"


def make_snapshot(
    *,
    provider="Tencent Finance",
    independent_group="tencent",
    price="22.31",
    previous_close="22.10",
    code="603266.SH",
    name="天龙股份",
    exchange="SH",
    effective_at=None,
    retrieved_at=None,
    trade_date=None,
):
    effective_at = effective_at or datetime(
        2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ
    )
    retrieved_at = retrieved_at or datetime(
        2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ
    )
    return QuoteSnapshot(
        source_id=f"{independent_group}_quote",
        provider=provider,
        independent_group=independent_group,
        url=(
            "https://qt.gtimg.cn/q=sh603266"
            if independent_group == "tencent"
            else "https://hq.sinajs.cn/list=sh603266"
        ),
        code=code,
        name=name,
        exchange=exchange,
        price=Decimal(price),
        previous_close=Decimal(previous_close),
        effective_at=effective_at,
        retrieved_at=retrieved_at,
        trade_date=trade_date or effective_at.date(),
        source_status="ok",
        issues=(),
    )


def independent_snapshots(**sina_overrides):
    return (
        make_snapshot(),
        make_snapshot(
            provider="Sina Finance",
            independent_group="sina",
            **sina_overrides,
        ),
    )


def test_reconcile_two_independent_quotes_returns_factual_verified_evidence():
    snapshots = independent_snapshots(price="22.32", previous_close="22.10")
    cutoff = datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ)

    result = reconcile_quotes(
        "603266.SH",
        snapshots,
        cutoff=cutoff,
        max_age=timedelta(minutes=5),
    )

    assert result.status == "verified"
    assert result.code == "603266.SH"
    assert result.exchange == "SH"
    assert result.name == "天龙股份"
    assert result.cutoff == cutoff
    assert result.timezone == "Asia/Shanghai"
    assert result.observations[0] is snapshots[0]
    assert result.observations[1] is snapshots[1]
    assert result.price_relative_difference == Decimal("0.01") / Decimal("22.31")
    assert result.previous_close_relative_difference == Decimal("0")
    assert result.issues == ()
    assert result.research_only is True
    assert "investment" not in result.summary.casefold()
    with pytest.raises(FrozenInstanceError):
        result.status = "insufficient_data"


def test_reconcile_accepts_exact_half_percent_boundary():
    result = reconcile_quotes(
        "603266.SH",
        (
            make_snapshot(price="100.00"),
            make_snapshot(
                provider="Sina Finance",
                independent_group="sina",
                price="100.50",
            ),
        ),
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    assert result.price_relative_difference == Decimal("0.005")
    assert result.status == "verified"


def test_quote_evidence_json_preserves_sources_without_average_price():
    result = reconcile_quotes(
        "603266.SH",
        independent_snapshots(),
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    payload = quote_evidence_to_dict(result)

    assert payload["status"] == "verified"
    assert payload["cutoff"] == "2026-08-01T15:02:00+08:00"
    assert payload["timezone"] == "Asia/Shanghai"
    assert len(payload["observations"]) == 2
    assert payload["observations"][0]["price"] == "22.31"
    assert payload["observations"][0]["currency"] == "CNY"
    assert payload["observations"][0]["unit"] == "CNY/share"
    assert payload["observations"][0]["adjustment"] == "none"
    assert "price" not in payload
    serialized = str(payload).casefold()
    for prohibited in ("buy", "sell", "recommendation", "target price"):
        assert prohibited not in serialized


@pytest.mark.parametrize(
    ("overrides", "issue_code"),
    [
        ({"price": "22.50"}, "price_conflict"),
        ({"previous_close": "22.30"}, "previous_close_conflict"),
        ({"name": "另一家公司"}, "name_conflict"),
        ({"code": "600000.SH"}, "code_conflict"),
        ({"exchange": "SZ"}, "exchange_conflict"),
        (
            {
                "effective_at": datetime(
                    2026, 7, 31, 15, 0, tzinfo=SHANGHAI_TZ
                ),
                "trade_date": date(2026, 7, 31),
            },
            "trade_date_conflict",
        ),
    ],
)
def test_reconcile_conflicts_return_insufficient_data(overrides, issue_code):
    result = reconcile_quotes(
        "603266.SH",
        independent_snapshots(**overrides),
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(days=2),
    )

    assert result.status == "insufficient_data"
    assert issue_code in {issue.code for issue in result.issues}


def test_reconcile_rejects_stale_current_quote_but_allows_bounded_last_close():
    effective_at = datetime(2026, 7, 31, 15, 0, tzinfo=SHANGHAI_TZ)
    snapshots = (
        make_snapshot(
            effective_at=effective_at,
            retrieved_at=effective_at + timedelta(seconds=1),
            trade_date=date(2026, 7, 31),
        ),
        make_snapshot(
            provider="Sina Finance",
            independent_group="sina",
            effective_at=effective_at,
            retrieved_at=effective_at + timedelta(seconds=1),
            trade_date=date(2026, 7, 31),
        ),
    )
    cutoff = datetime(2026, 8, 3, 9, 0, tzinfo=SHANGHAI_TZ)

    current = reconcile_quotes(
        "603266.SH", snapshots, cutoff=cutoff, max_age=timedelta(minutes=5)
    )
    last_close = reconcile_quotes(
        "603266.SH", snapshots, cutoff=cutoff, max_age=timedelta(days=4)
    )

    assert current.status == "insufficient_data"
    assert "stale_source" in {issue.code for issue in current.issues}
    assert last_close.status == "verified"


def test_reconcile_closed_market_requires_expected_completed_trade_date():
    cutoff = datetime(2026, 8, 2, 3, 30, tzinfo=SHANGHAI_TZ)
    completed_trade_date = date(2026, 7, 31)
    snapshots = (
        make_snapshot(
            effective_at=datetime(2026, 7, 31, 16, 14, 44, tzinfo=SHANGHAI_TZ),
            retrieved_at=cutoff - timedelta(seconds=2),
            trade_date=completed_trade_date,
        ),
        make_snapshot(
            provider="Sina Finance",
            independent_group="sina",
            effective_at=datetime(2026, 7, 31, 15, 0, 3, tzinfo=SHANGHAI_TZ),
            retrieved_at=cutoff - timedelta(seconds=1),
            trade_date=completed_trade_date,
        ),
    )

    matching = reconcile_quotes(
        "603266.SH",
        snapshots,
        cutoff=cutoff,
        max_age=timedelta(minutes=15),
        expected_trade_date=completed_trade_date,
    )
    outdated = reconcile_quotes(
        "603266.SH",
        snapshots,
        cutoff=cutoff,
        max_age=timedelta(minutes=15),
        expected_trade_date=date(2026, 7, 30),
    )

    assert matching.status == "verified"
    assert outdated.status == "insufficient_data"
    assert "stale_source" in {issue.code for issue in outdated.issues}


def test_reconcile_rejects_future_effective_time():
    cutoff = datetime(2026, 8, 1, 15, 0, tzinfo=SHANGHAI_TZ)
    future = cutoff + timedelta(seconds=1)

    result = reconcile_quotes(
        "603266.SH",
        independent_snapshots(
            effective_at=future,
            retrieved_at=future,
            trade_date=future.date(),
        ),
        cutoff=cutoff,
        max_age=timedelta(minutes=5),
    )

    assert result.status == "insufficient_data"
    assert "future_timestamp" in {issue.code for issue in result.issues}


def test_reconcile_rejects_effective_time_after_retrieval():
    effective_at = datetime(2026, 8, 1, 15, 0, 2, tzinfo=SHANGHAI_TZ)
    retrieved_at = datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ)
    snapshots = independent_snapshots(
        effective_at=effective_at,
        retrieved_at=retrieved_at,
    )

    result = reconcile_quotes(
        "603266.SH",
        snapshots,
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    assert result.status == "insufficient_data"
    assert "timestamp_order_conflict" in {issue.code for issue in result.issues}
    assert result.observations == snapshots


def test_reconcile_requires_distinct_independent_groups():
    duplicate_group = (
        make_snapshot(),
        make_snapshot(provider="Tencent mirror"),
    )

    result = reconcile_quotes(
        "603266.SH",
        duplicate_group,
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    assert result.status == "insufficient_data"
    assert "duplicate_independent_group" in {
        issue.code for issue in result.issues
    }


def test_reconcile_requires_fixed_quote_source_identities():
    forged = (
        replace(
            make_snapshot(),
            source_id="alpha_quote",
            provider="Alpha",
            independent_group="alpha",
            url="http://evil.invalid/alpha",
        ),
        replace(
            make_snapshot(provider="Sina Finance", independent_group="sina"),
            source_id="beta_quote",
            provider="Beta",
            independent_group="beta",
            url="http://evil.invalid/beta",
        ),
    )

    result = reconcile_quotes(
        "603266.SH",
        forged,
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    assert result.status == "insufficient_data"
    assert "source_identity_mismatch" in {issue.code for issue in result.issues}
    assert result.observations == forged


def test_reconcile_one_source_outage_returns_insufficient_data():
    result = reconcile_quotes(
        "603266.SH",
        (
            make_snapshot(),
            ProviderQuoteFailure(
                provider="Sina Finance",
                independent_group="sina",
                code="timeout",
                message="quote provider timed out",
            ),
        ),
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    assert result.status == "insufficient_data"
    assert len(result.observations) == 1
    assert {issue.code for issue in result.issues} >= {
        "provider_failure",
        "independent_source_count",
    }


def test_reconcile_both_source_outage_returns_insufficient_data():
    failures = tuple(
        ProviderQuoteFailure(
            provider=provider,
            independent_group=group,
            code="timeout",
            message="quote provider timed out",
        )
        for provider, group in (
            ("Tencent Finance", "tencent"),
            ("Sina Finance", "sina"),
        )
    )

    result = reconcile_quotes(
        "603266.SH",
        failures,
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    assert result.status == "insufficient_data"
    assert result.observations == ()
    assert len([issue for issue in result.issues if issue.code == "provider_failure"]) == 2


def test_quote_evidence_json_omits_untrusted_provider_failure_messages():
    secret = "sk-proj-abcdefghijklmnop"
    result = reconcile_quotes(
        "603266.SH",
        (
            ProviderQuoteFailure(
                provider="Tencent Finance",
                independent_group="tencent",
                code="timeout",
                message=f"provider failed {secret}",
            ),
            ProviderQuoteFailure(
                provider="Sina Finance",
                independent_group="sina",
                code="timeout",
                message="provider timed out",
            ),
        ),
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=SHANGHAI_TZ),
        max_age=timedelta(minutes=5),
    )

    payload = quote_evidence_to_dict(result)

    assert secret not in str(payload)
    assert all("message" not in failure for failure in payload["provider_failures"])


@pytest.mark.parametrize(
    ("fetcher", "payload"),
    [
        (fetch_tencent_quote, tencent_payload()),
        (fetch_sina_quote, sina_payload()),
    ],
)
def test_quote_snapshot_hashes_accepted_response_bytes(fetcher, payload):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=payload)
    )

    quote = fetcher(
        "603266.SH",
        transport=transport,
        now=lambda: datetime(2026, 8, 1, 15, 0, 1, tzinfo=SHANGHAI_TZ),
    )

    assert quote.raw_hash == hashlib.sha256(payload).hexdigest()
