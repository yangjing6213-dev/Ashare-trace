"""Auditable, research-only A-share market-data value objects."""

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
import re
from typing import Callable
from zoneinfo import ZoneInfo

import httpx


_STOCK_PATTERNS = {
    "SH": re.compile(r"^(?:600|601|603|605|688|689)\d{3}$"),
    "SZ": re.compile(r"^(?:000|001|002|003|300|301)\d{3}$"),
    "BJ": re.compile(r"^92\d{4}$"),
}
_CANONICAL_CODE = re.compile(r"^(?P<ticker>\d{6})\.(?P<exchange>SH|SZ|BJ)$")
_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_MAX_RESPONSE_BYTES = 64 * 1024
_TIMEOUT = httpx.Timeout(5.0, connect=3.0)
_USER_AGENT = "ashare-ai-agent/0.1"
_QUOTE_SPREAD_LIMIT = Decimal("0.005")


class InstrumentIdentityError(ValueError):
    """Raised when a code is not an unambiguous supported A-share stock."""


class QuoteProviderError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ProviderQuoteFailure:
    provider: str
    independent_group: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class QuoteIssue:
    code: str
    message: str
    critical: bool = True


@dataclass(frozen=True, slots=True)
class ResolvedInstrument:
    code: str
    ticker: str
    exchange: str
    provider_prefix: str
    provider_symbol: str


@dataclass(frozen=True, slots=True)
class QuoteSnapshot:
    source_id: str
    provider: str
    independent_group: str
    url: str
    code: str
    name: str
    exchange: str
    price: Decimal
    previous_close: Decimal
    effective_at: datetime
    retrieved_at: datetime
    trade_date: date
    source_status: str
    issues: tuple[str, ...]
    currency: str = "CNY"
    unit: str = "CNY/share"
    adjustment: str = "none"
    raw_hash: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.price, Decimal) or not isinstance(
            self.previous_close, Decimal
        ):
            raise TypeError("quote prices must use Decimal")
        for timestamp in (self.effective_at, self.retrieved_at):
            if (
                not isinstance(timestamp, datetime)
                or timestamp.tzinfo is None
                or timestamp.utcoffset() is None
                or getattr(timestamp.tzinfo, "key", None) != "Asia/Shanghai"
            ):
                raise ValueError("quote timestamps must use Asia/Shanghai")
        if not isinstance(self.issues, tuple):
            raise TypeError("quote issues must be an immutable tuple")


@dataclass(frozen=True, slots=True)
class QuoteEvidence:
    status: str
    code: str
    exchange: str
    name: str | None
    cutoff: datetime
    timezone: str
    observations: tuple[QuoteSnapshot, ...]
    failures: tuple[ProviderQuoteFailure, ...]
    price_relative_difference: Decimal | None
    previous_close_relative_difference: Decimal | None
    issues: tuple[QuoteIssue, ...]
    summary: str
    research_only: bool = True


def resolve_instrument(code: str) -> ResolvedInstrument:
    if not isinstance(code, str):
        raise InstrumentIdentityError("A-share stock code must be a string")
    match = _CANONICAL_CODE.fullmatch(code)
    if match is None:
        raise InstrumentIdentityError("unsupported or ambiguous A-share stock code")
    ticker = match.group("ticker")
    exchange = match.group("exchange")
    if _STOCK_PATTERNS[exchange].fullmatch(ticker) is None:
        raise InstrumentIdentityError("unsupported or mismatched A-share stock code")
    provider_prefix = exchange.casefold()
    return ResolvedInstrument(
        code=code,
        ticker=ticker,
        exchange=exchange,
        provider_prefix=provider_prefix,
        provider_symbol=f"{provider_prefix}{ticker}",
    )


def _response_bytes(
    url: str,
    headers: dict[str, str],
    transport: httpx.BaseTransport | None,
) -> bytes:
    try:
        with httpx.Client(
            headers=headers,
            timeout=_TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        ) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise QuoteProviderError(
                        "http_status", "quote provider returned a non-success status"
                    )
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                        raise QuoteProviderError(
                            "response_too_large", "quote response exceeds 64 KiB"
                        )
                    body.extend(chunk)
                return bytes(body)
    except httpx.TimeoutException as error:
        raise QuoteProviderError("timeout", "quote provider timed out") from error
    except httpx.HTTPError as error:
        raise QuoteProviderError("network_error", "quote provider request failed") from error


def _decode_payload(body: bytes) -> str:
    try:
        text = body.decode("gb18030").strip()
    except UnicodeDecodeError as error:
        raise QuoteProviderError("encoding", "quote response is not GB18030") from error
    if any(ord(char) < 32 or 0x7F <= ord(char) <= 0x9F for char in text):
        raise QuoteProviderError(
            "control_characters", "quote response contains control characters"
        )
    return text


def _positive_decimal(value: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise QuoteProviderError("invalid_price", "quote price is invalid") from error
    if not parsed.is_finite() or parsed <= 0:
        raise QuoteProviderError("invalid_price", "quote price is invalid")
    return parsed


def _retrieval_time(now: Callable[[], datetime] | None) -> datetime:
    value = now() if now is not None else datetime.now(_SHANGHAI_TZ)
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise QuoteProviderError("invalid_timestamp", "retrieval time is invalid")
    return value.astimezone(_SHANGHAI_TZ)


def _effective_time(value: str, pattern: str, retrieved_at: datetime) -> datetime:
    try:
        effective_at = datetime.strptime(value, pattern).replace(tzinfo=_SHANGHAI_TZ)
    except ValueError as error:
        raise QuoteProviderError("invalid_timestamp", "quote timestamp is invalid") from error
    if effective_at > retrieved_at:
        raise QuoteProviderError("future_timestamp", "quote timestamp is in the future")
    return effective_at


def fetch_tencent_quote(
    code: str,
    *,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] | None = None,
) -> QuoteSnapshot:
    instrument = resolve_instrument(code)
    url = f"https://qt.gtimg.cn/q={instrument.provider_symbol}"
    raw_body = _response_bytes(
        url,
        {
            "User-Agent": _USER_AGENT,
            "Referer": "https://stockapp.finance.qq.com/",
        },
        transport,
    )
    body = _decode_payload(raw_body)
    match = re.fullmatch(r'v_(?P<symbol>[a-z0-9]+)="(?P<fields>[^"]*)";?', body)
    if match is None:
        raise QuoteProviderError("malformed_payload", "Tencent quote payload is invalid")
    if match.group("symbol") != instrument.provider_symbol:
        raise QuoteProviderError("symbol_mismatch", "Tencent quote symbol mismatch")
    fields = match.group("fields").split("~")
    if len(fields) <= 30:
        raise QuoteProviderError("malformed_payload", "Tencent quote fields are incomplete")
    if fields[2] != instrument.ticker:
        raise QuoteProviderError("symbol_mismatch", "Tencent quote ticker mismatch")
    name = fields[1].strip()
    if not name:
        raise QuoteProviderError("malformed_payload", "Tencent quote name is missing")
    retrieved_at = _retrieval_time(now)
    effective_at = _effective_time(fields[30], "%Y%m%d%H%M%S", retrieved_at)
    return QuoteSnapshot(
        source_id="tencent_quote",
        provider="Tencent Finance",
        independent_group="tencent",
        url=url,
        code=instrument.code,
        name=name,
        exchange=instrument.exchange,
        price=_positive_decimal(fields[3]),
        previous_close=_positive_decimal(fields[4]),
        effective_at=effective_at,
        retrieved_at=retrieved_at,
        trade_date=effective_at.date(),
        source_status="ok",
        issues=(),
        raw_hash=hashlib.sha256(raw_body).hexdigest(),
    )


def fetch_sina_quote(
    code: str,
    *,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] | None = None,
) -> QuoteSnapshot:
    instrument = resolve_instrument(code)
    url = f"https://hq.sinajs.cn/list={instrument.provider_symbol}"
    raw_body = _response_bytes(
        url,
        {
            "User-Agent": _USER_AGENT,
            "Referer": "https://finance.sina.com.cn/",
        },
        transport,
    )
    body = _decode_payload(raw_body)
    match = re.fullmatch(
        r'var hq_str_(?P<symbol>[a-z0-9]+)="(?P<fields>[^"]*)";?', body
    )
    if match is None:
        raise QuoteProviderError("malformed_payload", "Sina quote payload is invalid")
    if match.group("symbol") != instrument.provider_symbol:
        raise QuoteProviderError("symbol_mismatch", "Sina quote symbol mismatch")
    fields = match.group("fields").split(",")
    if len(fields) <= 31:
        raise QuoteProviderError("malformed_payload", "Sina quote fields are incomplete")
    name = fields[0].strip()
    if not name:
        raise QuoteProviderError("malformed_payload", "Sina quote name is missing")
    retrieved_at = _retrieval_time(now)
    effective_at = _effective_time(
        f"{fields[30]} {fields[31]}", "%Y-%m-%d %H:%M:%S", retrieved_at
    )
    return QuoteSnapshot(
        source_id="sina_quote",
        provider="Sina Finance",
        independent_group="sina",
        url=url,
        code=instrument.code,
        name=name,
        exchange=instrument.exchange,
        price=_positive_decimal(fields[3]),
        previous_close=_positive_decimal(fields[2]),
        effective_at=effective_at,
        retrieved_at=retrieved_at,
        trade_date=effective_at.date(),
        source_status="ok",
        issues=(),
        raw_hash=hashlib.sha256(raw_body).hexdigest(),
    )


def _relative_spread(first: Decimal, second: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 28
        return (max(first, second) - min(first, second)) / min(first, second)


def reconcile_quotes(
    code: str,
    results: tuple[QuoteSnapshot | ProviderQuoteFailure, ...],
    *,
    cutoff: datetime,
    max_age: timedelta,
    expected_trade_date: date | None = None,
) -> QuoteEvidence:
    instrument = resolve_instrument(code)
    if (
        not isinstance(cutoff, datetime)
        or cutoff.tzinfo is None
        or cutoff.utcoffset() is None
        or getattr(cutoff.tzinfo, "key", None) != "Asia/Shanghai"
    ):
        raise ValueError("quote cutoff must use Asia/Shanghai")
    if not isinstance(max_age, timedelta) or max_age <= timedelta(0):
        raise ValueError("quote max_age must be a positive duration")
    if expected_trade_date is not None and not isinstance(expected_trade_date, date):
        raise TypeError("expected_trade_date must be a date")
    if not isinstance(results, tuple) or any(
        not isinstance(item, (QuoteSnapshot, ProviderQuoteFailure))
        for item in results
    ):
        raise TypeError("quote results must be an immutable tuple")

    observations = tuple(
        item for item in results if isinstance(item, QuoteSnapshot)
    )
    failures = tuple(
        item for item in results if isinstance(item, ProviderQuoteFailure)
    )
    issues = [
        QuoteIssue(
            "provider_failure",
            f"{failure.provider} failed with {failure.code}",
        )
        for failure in failures
    ]

    if len(observations) != 2:
        issues.append(
            QuoteIssue(
                "independent_source_count",
                "exactly two successful quote sources are required",
            )
        )
    groups = {snapshot.independent_group for snapshot in observations}
    if len(observations) == 2 and len(groups) != 2:
        issues.append(
            QuoteIssue(
                "duplicate_independent_group",
                "quote sources must use distinct independent groups",
            )
        )
    expected_sources = {
        "tencent_quote": (
            "Tencent Finance",
            "tencent",
            f"https://qt.gtimg.cn/q={instrument.provider_symbol}",
        ),
        "sina_quote": (
            "Sina Finance",
            "sina",
            f"https://hq.sinajs.cn/list={instrument.provider_symbol}",
        ),
    }
    actual_sources = {
        snapshot.source_id: (
            snapshot.provider,
            snapshot.independent_group,
            snapshot.url,
        )
        for snapshot in observations
    }
    if len(observations) == 2 and actual_sources != expected_sources:
        issues.append(
            QuoteIssue(
                "source_identity_mismatch",
                "quote sources do not match the fixed Tencent and Sina identities",
            )
        )

    for snapshot in observations:
        if snapshot.code != instrument.code:
            issues.append(QuoteIssue("code_conflict", "quote code does not match"))
        if snapshot.exchange != instrument.exchange:
            issues.append(
                QuoteIssue("exchange_conflict", "quote exchange does not match")
            )
        if snapshot.source_status != "ok" or snapshot.issues:
            issues.append(
                QuoteIssue("source_status", "quote source is not cleanly successful")
            )
        if (
            snapshot.currency != "CNY"
            or snapshot.unit != "CNY/share"
            or snapshot.adjustment != "none"
        ):
            issues.append(
                QuoteIssue("quote_metadata", "quote units or adjustment conflict")
            )
        if snapshot.trade_date != snapshot.effective_at.date():
            issues.append(
                QuoteIssue(
                    "timestamp_date_conflict",
                    "quote trade date does not match its effective timestamp",
                )
            )
        if snapshot.effective_at > snapshot.retrieved_at:
            issues.append(
                QuoteIssue(
                    "timestamp_order_conflict",
                    "quote effective timestamp exceeds its retrieval timestamp",
                )
            )
        if snapshot.effective_at > cutoff or snapshot.retrieved_at > cutoff:
            issues.append(
                QuoteIssue("future_timestamp", "quote timestamp exceeds the cutoff")
            )
        elif (
            expected_trade_date is not None
            and snapshot.trade_date != expected_trade_date
        ):
            issues.append(
                QuoteIssue("stale_source", "quote is not from the completed trade date")
            )
        elif expected_trade_date is None and cutoff - snapshot.effective_at > max_age:
            issues.append(QuoteIssue("stale_source", "quote source is stale"))

    price_difference = None
    previous_close_difference = None
    name = observations[0].name if observations else None
    if len(observations) == 2:
        first, second = observations
        if first.name != second.name:
            issues.append(QuoteIssue("name_conflict", "quote names do not match"))
            name = None
        if first.trade_date != second.trade_date:
            issues.append(
                QuoteIssue("trade_date_conflict", "quote trade dates do not match")
            )
        if any(
            not value.is_finite() or value <= 0
            for snapshot in observations
            for value in (snapshot.price, snapshot.previous_close)
        ):
            issues.append(QuoteIssue("invalid_price", "quote prices must be positive"))
        else:
            price_difference = _relative_spread(first.price, second.price)
            previous_close_difference = _relative_spread(
                first.previous_close, second.previous_close
            )
            if price_difference > _QUOTE_SPREAD_LIMIT:
                issues.append(
                    QuoteIssue(
                        "price_conflict", "relative quote price spread exceeds 0.5%"
                    )
                )
            if previous_close_difference > _QUOTE_SPREAD_LIMIT:
                issues.append(
                    QuoteIssue(
                        "previous_close_conflict",
                        "relative previous-close spread exceeds 0.5%",
                    )
                )

    status = "verified" if not issues else "insufficient_data"
    summary = (
        "Two independent quote sources passed factual evidence checks."
        if status == "verified"
        else "Quote evidence failed one or more critical verification gates."
    )
    return QuoteEvidence(
        status=status,
        code=instrument.code,
        exchange=instrument.exchange,
        name=name,
        cutoff=cutoff,
        timezone="Asia/Shanghai",
        observations=observations,
        failures=failures,
        price_relative_difference=price_difference,
        previous_close_relative_difference=previous_close_difference,
        issues=tuple(issues),
        summary=summary,
    )


def quote_evidence_to_dict(evidence: QuoteEvidence) -> dict[str, object]:
    return {
        "status": evidence.status,
        "code": evidence.code,
        "exchange": evidence.exchange,
        "name": evidence.name,
        "cutoff": evidence.cutoff.isoformat(),
        "timezone": evidence.timezone,
        "research_only": evidence.research_only,
        "observations": [
            {
                "source_id": snapshot.source_id,
                "provider": snapshot.provider,
                "independent_group": snapshot.independent_group,
                "url": snapshot.url,
                "code": snapshot.code,
                "name": snapshot.name,
                "exchange": snapshot.exchange,
                "price": str(snapshot.price),
                "previous_close": str(snapshot.previous_close),
                "effective_at": snapshot.effective_at.isoformat(),
                "retrieved_at": snapshot.retrieved_at.isoformat(),
                "trade_date": snapshot.trade_date.isoformat(),
                "currency": snapshot.currency,
                "unit": snapshot.unit,
                "adjustment": snapshot.adjustment,
                "source_status": snapshot.source_status,
                "issues": list(snapshot.issues),
            }
            for snapshot in evidence.observations
        ],
        "provider_failures": [
            {
                "provider": failure.provider,
                "independent_group": failure.independent_group,
                "code": failure.code,
            }
            for failure in evidence.failures
        ],
        "checks": {
            "price_relative_difference": (
                str(evidence.price_relative_difference)
                if evidence.price_relative_difference is not None
                else None
            ),
            "previous_close_relative_difference": (
                str(evidence.previous_close_relative_difference)
                if evidence.previous_close_relative_difference is not None
                else None
            ),
            "relative_difference_limit": str(_QUOTE_SPREAD_LIMIT),
        },
        "issues": [
            {
                "code": issue.code,
                "message": issue.message,
                "critical": issue.critical,
            }
            for issue in evidence.issues
        ],
        "summary": evidence.summary,
    }


def collect_quote_evidence(
    code: str,
    *,
    cutoff: datetime | None = None,
    max_age: timedelta = timedelta(minutes=15),
    expected_trade_date: date | None = None,
) -> QuoteEvidence:
    resolve_instrument(code)
    results: list[QuoteSnapshot | ProviderQuoteFailure] = []
    for provider, independent_group, fetcher in (
        ("Tencent Finance", "tencent", fetch_tencent_quote),
        ("Sina Finance", "sina", fetch_sina_quote),
    ):
        try:
            results.append(fetcher(code))
        except QuoteProviderError as error:
            results.append(
                ProviderQuoteFailure(
                    provider=provider,
                    independent_group=independent_group,
                    code=error.code,
                    message=str(error),
                )
            )
    return reconcile_quotes(
        code,
        tuple(results),
        cutoff=cutoff or datetime.now(_SHANGHAI_TZ),
        max_age=max_age,
        expected_trade_date=expected_trade_date,
    )
