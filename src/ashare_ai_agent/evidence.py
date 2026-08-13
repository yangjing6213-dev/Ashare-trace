"""Strict evidence validation and deterministic calculation replay."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from functools import lru_cache
from importlib import resources
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ashare_ai_agent.errors import AshareAgentError, ExitCode


ROUND_IDS = {
    "provenance_freshness",
    "cross_source_consistency",
    "risk_calculation_review",
}
RISK_EVIDENCE_IDS = {
    "risk.horizon",
    "risk.loss_tolerance",
    "risk.key_risks",
    "risk.invalidators",
    "risk.adverse_scenario",
}
ELIGIBLE_STATUSES = {"verified", "verified_with_limits"}
SHANGHAI_OFFSET = timedelta(hours=8)
SHANGHAI_TZ = timezone(SHANGHAI_OFFSET, "Asia/Shanghai")
QUOTE_SPREAD_LIMIT = Decimal("0.005")
# Supported precision for deterministic evidence arithmetic.
CALCULATION_DECIMAL_PRECISION = 80
SHARE_NAME_MARKERS = ("shares", "share_count", "股本", "股份")
CODE_PATTERNS = {
    "SH": re.compile(r"^(?:600|601|603|605|688|689)\d{3}\.SH$"),
    "SZ": re.compile(r"^(?:000|001|002|003|300|301)\d{3}\.SZ$"),
    "BJ": re.compile(r"^(?:43|83|87|88|92)\d{4}\.BJ$"),
}
HORIZON_PATTERN = re.compile(
    r"\d+(?:\.\d+)?(?:\s*[-–至到]\s*\d+(?:\.\d+)?)?\s*"
    r"(?:days?|weeks?|months?|years?|天|周|个月|月|年)",
    re.IGNORECASE,
)
LOSS_BOUND_PATTERN = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|CNY|元)|(?:CNY|人民币|¥|￥)\s*\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
ADVERSE_MAGNITUDE_PATTERN = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|CNY|RMB|元|人民币|倍)|"
    r"(?:CNY|RMB|人民币|¥|￥)\s*\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
ADVERSE_DIRECTION_PATTERN = re.compile(
    r"(?:\bloss(?:es)?\b|\blose\b|\bdeclin(?:e|es|ed)\b|\bfall(?:s|en)?\b|"
    r"\bdrop(?:s|ped)?\b|\bdrawdown\b|\bdownside\b|\bdecreas(?:e|es|ed)\b|"
    r"下跌|下降|损失|亏损|回撤|减少|下滑|恶化)",
    re.IGNORECASE,
)
INVALIDATOR_PATTERN = re.compile(
    r"(?:\bif\b|\bwhen\b|\bunless\b|\buntil\b|\binvalid(?:ate|ated|ation)?\b|"
    r"\binconsistent\b|\bfail(?:s|ed|ure)?\b|\bbreach(?:es|ed)?\b|"
    r"\bno longer\b|如果|若|当|一旦|失效|不成立|不一致|证伪|跌破|低于|高于)",
    re.IGNORECASE,
)
DIRECTIONAL_LANGUAGE_PATTERN = re.compile(
    r"(?:\b(?:(?:buy|sell)\s+(?:now|immediately)|"
    r"(?:now|immediately)\s+(?:buy|sell))\b|"
    r"\b(?:recommend|advise|should|must|please|need(?:s)?\s+to|ought\s+to|"
    r"now|immediately)\s+(?:(?:that\s+)?(?:you|investors?|holders?)\s+)?"
    r"(?:to\s+)?(?:(?:now|immediately)\s+)?"
    r"(?:(?:add(?:\s+to)?|reduce)\s+(?:(?:the|your|this)\s+)?position|"
    r"(?:take\s+(?:a\s+)?)?full\s+position|"
    r"clear\s+(?:(?:the|your|this)\s+)?position|(?:go\s+)?all[\s-]?in)\b|"
    r"^\s*(?:(?:add(?:\s+to)?|reduce)\s+(?:(?:the|your|this)\s+)?position|"
    r"(?:take\s+(?:a\s+)?)?full\s+position|"
    r"clear\s+(?:(?:the|your|this)\s+)?position|(?:go\s+)?all[\s-]?in)"
    r"(?:\s+(?:now|immediately))?\s*[.!?;]?\s*$|"
    r"(?:(?:\u5efa\u8bae|\u5e94\u5f53|\u5e94\u8be5|\u5fc5\u987b|"
    r"\u52a1\u5fc5|\u8bf7|\u5b9c|\u7acb\u5373|\u9a6c\u4e0a|"
    r"\u7acb\u523b|\u73b0\u5728)\s*){1,3}(?:\u5c31\s*)?"
    r"(?:(?:\u6295\u8d44\u8005|\u60a8|\u5927\u5bb6)\s*)?"
    r"(?:(?:\u5168\u4ed3|\u6ee1\u4ed3|\u5168\u90e8)\s*)?"
    r"(?:\u4e70\u5165|\u5356\u51fa|\u52a0\u4ed3|\u51cf\u4ed3|"
    r"\u6ee1\u4ed3|\u6e05\u4ed3|\u68ad\u54c8)|"
    r"(?:^|[\u3002\uff01\uff1f!?;\uff1b]\s*)"
    r"(?:\u5168\u4ed3\s*\u4e70\u5165|\u5168\u90e8\s*\u5356\u51fa|"
    r"\u52a0\u4ed3|\u51cf\u4ed3|\u6ee1\u4ed3|\u6e05\u4ed3|\u68ad\u54c8)"
    r"(?=\s*(?:$|[\u3002\uff01\uff1f!?;\uff1b])))",
    re.IGNORECASE,
)
RISK_PLACEHOLDERS = {
    "na",
    "none",
    "null",
    "tbd",
    "unknown",
    "无",
    "暂无",
    "未知",
    "待定",
}
UNIT_ALIASES = {
    "share": "shares",
    "shares": "shares",
    "股": "shares",
    "股份": "shares",
}


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    path: str
    message: str
    critical: bool


class EvidenceRejected(AshareAgentError):
    exit_code = ExitCode.EVIDENCE_REJECTED

    def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]):
        self.issues = tuple(issues)
        message = "; ".join(issue.message for issue in self.issues)
        super().__init__(message or "evidence rejected")


@dataclass(frozen=True, slots=True)
class EvidenceResult:
    report: Mapping[str, object]
    contract_valid: bool
    scenario_eligible: bool
    recalculated: Mapping[str, Decimal]
    warnings: tuple[ValidationIssue, ...]

    def thaw_report(self) -> dict:
        return _thaw(self.report)

    def thaw_recalculated(
        self, *, decimal_as_string: bool = False
    ) -> dict[str, Decimal | str]:
        return _thaw(self.recalculated, decimal_as_string=decimal_as_string)


def _issue(code: str, path: str, message: str, *, critical: bool = True) -> ValidationIssue:
    return ValidationIssue(code, path, message, critical)


def _json_path(parts) -> str:
    path = "$"
    for part in parts:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f".{part}"
    return path


@lru_cache(maxsize=1)
def _schema_validator() -> Draft202012Validator:
    schema_root = resources.files("ashare_ai_agent.schemas")
    analysis_schema = json.loads(
        schema_root.joinpath("analysis-v1.json").read_text(encoding="utf-8")
    )
    scenario_schema = json.loads(
        schema_root.joinpath("scenario-v1.json").read_text(encoding="utf-8")
    )
    registry = Registry().with_resource(
        scenario_schema["$id"], Resource.from_contents(scenario_schema)
    )
    return Draft202012Validator(analysis_schema, registry=registry)


def _parse_timestamp(
    value: str, path: str, issues: list[ValidationIssue]
) -> datetime | None:
    if not value.endswith("+08:00"):
        issues.append(
            _issue(
                "timestamp_timezone",
                path,
                f"{path} must be timezone-aware with offset +08:00",
            )
        )
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        issues.append(
            _issue("timestamp_format", path, f"{path} must be a valid ISO-8601 timestamp")
        )
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != SHANGHAI_OFFSET:
        issues.append(
            _issue(
                "timestamp_timezone",
                path,
                f"{path} must be timezone-aware with offset +08:00",
            )
        )
        return None
    return parsed


def _parse_date(
    value: str, path: str, issues: list[ValidationIssue]
) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        issues.append(
            _issue("date_format", path, f"{path} must be a valid calendar date")
        )
        return None


def _as_decimal(
    value: object, path: str, issues: list[ValidationIssue]
) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, OverflowError, TypeError, ValueError):
        issues.append(
            _issue(
                "numeric_conversion",
                path,
                f"{path} cannot be converted to a finite numeric value",
            )
        )
        return None


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: object, *, decimal_as_string: bool = False):
    if isinstance(value, Mapping):
        return {
            key: _thaw(item, decimal_as_string=decimal_as_string)
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return [
            _thaw(item, decimal_as_string=decimal_as_string) for item in value
        ]
    if decimal_as_string and isinstance(value, Decimal):
        return str(value)
    return value


def _normalize_provider(value: str) -> str:
    return " ".join(value.split()).casefold()


def _normalize_risk_text(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.casefold(), flags=re.UNICODE)


def _is_substantive_risk_text(value: str) -> bool:
    normalized = _normalize_risk_text(value)
    minimum_length = (
        4 if re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", normalized) else 6
    )
    return normalized not in RISK_PLACEHOLDERS and len(normalized) >= minimum_length


def _normalize_unit(value: str) -> str:
    normalized = " ".join(value.split()).casefold()
    return UNIT_ALIASES.get(normalized, normalized)


def _operation_unit(value: str) -> str:
    return "shares" if _normalize_unit(value) == "shares" else value.strip()


def _source_origin(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port or 443
    except ValueError:
        return None
    if parsed.scheme != "https" or not hostname:
        return None
    return f"https://{hostname.casefold().rstrip('.')}:{port}"


def _expected_calculation_unit(operation: str, units: list[str]) -> str | None:
    units = [_operation_unit(unit) for unit in units]
    if operation in {"add", "subtract"}:
        return units[0] if len(set(units)) == 1 else None
    if operation == "percent_change":
        return "%" if len(units) == 2 and units[0] == units[1] else None
    if operation == "multiply":
        if len(units) == 2 and sorted(units) == ["CNY/share", "shares"]:
            return "CNY"
        return "*".join(sorted(units))
    if len(units) == 2 and units[0] == units[1]:
        return "ratio"
    if len(units) == 2 and units == ["CNY", "shares"]:
        return "CNY/share"
    return "/".join(units)


def _relative_spread(values: list[Decimal]) -> Decimal:
    return (max(values) - min(values)) / min(values)


class EvidenceGate:
    """Validate evidence metadata and replay deterministic calculations.

    This validates the report contract and computations. It does not establish
    whether a source's reported content is truthful.
    """

    def __init__(self, *, now: Callable[[], datetime] | None = None):
        self._now = now or (lambda: datetime.now(SHANGHAI_TZ))

    def validate(self, report: dict, *, require_independent: bool) -> EvidenceResult:
        schema_issues = [
            _issue(
                "schema_contract",
                _json_path(error.absolute_path),
                error.message,
            )
            for error in sorted(
                _schema_validator().iter_errors(report),
                key=lambda error: (list(error.absolute_path), error.message),
            )
        ]
        if schema_issues:
            raise EvidenceRejected(schema_issues)

        issues: list[ValidationIssue] = []
        warnings: list[ValidationIssue] = []
        current_time = self._now().astimezone(SHANGHAI_TZ)

        self._validate_instrument(report, issues)
        as_of, source_effective_times = self._validate_times_and_sources(
            report, current_time, issues
        )
        not_independent = report["verification"]["not_independently_verified"]
        stale_research = bool(
            not not_independent
            and as_of is not None
            and (current_time.date() - as_of.date()).days > 7
        )
        if stale_research:
            warnings.append(
                _issue(
                    "evidence_freshness",
                    "$.as_of",
                    "as_of is more than seven Shanghai calendar days old",
                    critical=False,
                )
            )
        self._validate_trade_dates(
            report,
            current_time.date(),
            as_of.date() if as_of is not None else None,
            issues,
        )
        sources_by_id: dict[str, dict] = {}
        for source in report["sources"]:
            sources_by_id.setdefault(source["id"], source)
        price_checks_by_source: dict[str, dict] = {}
        for price_check in report["price_checks"]:
            price_checks_by_source.setdefault(price_check["source_id"], price_check)
        recalculated = self._recalculate(
            report["calculations"],
            sources_by_id,
            price_checks_by_source,
            report["trading_context"]["trade_date"],
            issues,
        )
        self._validate_prices(report, source_effective_times, issues)
        self._validate_risk(report, issues)
        expected_status = self._validate_rounds(
            report,
            sources_by_id,
            set(price_checks_by_source),
            issues,
            warnings,
        )
        self._validate_conclusion_and_actions(
            report,
            expected_status,
            issues,
            warnings,
            stale_research=stale_research,
        )

        if not_independent:
            independent_issue = _issue(
                "independent_verification",
                "$.verification.not_independently_verified",
                "the report declares that it was not independently verified",
                critical=require_independent,
            )
            (issues if require_independent else warnings).append(independent_issue)

        if issues:
            raise EvidenceRejected([*issues, *warnings])

        scenario_eligible = (
            report["conclusion"]["status"] in ELIGIBLE_STATUSES
            and report["trading_context"]["corporate_actions_status"] == "clear"
            and not report["trading_context"]["suspended"]
            and report["market_status"] not in {"suspended", "unknown"}
            and not stale_research
            and not not_independent
        )
        return EvidenceResult(
            report=_freeze(report),
            contract_valid=True,
            scenario_eligible=scenario_eligible,
            recalculated=_freeze(recalculated),
            warnings=tuple(warnings),
        )

    def load(self, path: Path, *, require_independent: bool) -> EvidenceResult:
        try:
            contents = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise EvidenceRejected(
                [_issue("io_error", "$", f"unable to read evidence file: {exc}")]
            ) from exc
        try:
            report = json.loads(
                contents,
                parse_float=Decimal,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"invalid JSON constant {value}")
                ),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise EvidenceRejected(
                [_issue("invalid_json", "$", f"invalid evidence JSON: {exc}")]
            ) from exc
        return self.validate(report, require_independent=require_independent)

    @staticmethod
    def _validate_instrument(report: dict, issues: list[ValidationIssue]) -> None:
        instrument = report["instrument"]
        exchange = instrument["exchange"]
        code = instrument["code"]
        if not CODE_PATTERNS[exchange].fullmatch(code):
            issues.append(
                _issue(
                    "instrument_exchange",
                    "$.instrument.code",
                    f"{code} is inconsistent with A-share exchange {exchange}",
                )
            )
        if not instrument["name"].strip():
            issues.append(
                _issue(
                    "instrument_name",
                    "$.instrument.name",
                    "instrument.name must be nonempty",
                )
            )

    @staticmethod
    def _validate_times_and_sources(
        report: dict, current_time: datetime, issues: list[ValidationIssue]
    ) -> tuple[datetime | None, dict[str, datetime]]:
        as_of = _parse_timestamp(report["as_of"], "$.as_of", issues)
        verified_at = _parse_timestamp(
            report["verification"]["verified_at"],
            "$.verification.verified_at",
            issues,
        )
        for timestamp, path in (
            (as_of, "$.as_of"),
            (verified_at, "$.verification.verified_at"),
        ):
            if timestamp is not None and timestamp > current_time:
                issues.append(
                    _issue(
                        "future_timestamp",
                        path,
                        f"{path} must not be later than the current Shanghai time",
                    )
                )
        if as_of is not None and verified_at is not None and as_of > verified_at:
            issues.append(
                _issue(
                    "verification_time",
                    "$.verification.verified_at",
                    "verification.verified_at must not precede as_of",
                )
            )

        seen_ids: set[str] = set()
        source_effective_times: dict[str, datetime] = {}
        usable_groups: set[str] = set()
        usable_sources = 0
        for index, source in enumerate(report["sources"]):
            path = f"$.sources[{index}]"
            source_id = source["id"]
            if source_id in seen_ids:
                issues.append(
                    _issue("source_id", f"{path}.id", f"duplicate source id {source_id}")
                )
            seen_ids.add(source_id)

            try:
                parsed_url = urlsplit(source["url"])
                has_host = bool(parsed_url.hostname)
                has_credentials = parsed_url.username is not None or parsed_url.password is not None
            except ValueError:
                parsed_url = None
                has_host = False
                has_credentials = False
            is_https = parsed_url is not None and parsed_url.scheme == "https" and has_host
            if not is_https:
                issues.append(
                    _issue(
                        "source_https",
                        f"{path}.url",
                        "source URL must use HTTPS and include a host",
                    )
                )
            if has_credentials:
                issues.append(
                    _issue(
                        "source_credentials",
                        f"{path}.url",
                        "source URL must not contain credentials",
                    )
                )

            effective_at = _parse_timestamp(
                source["effective_at"], f"{path}.effective_at", issues
            )
            retrieved_at = _parse_timestamp(
                source["retrieved_at"], f"{path}.retrieved_at", issues
            )
            if effective_at is not None:
                source_effective_times.setdefault(source_id, effective_at)
            for timestamp, timestamp_path in (
                (effective_at, f"{path}.effective_at"),
                (retrieved_at, f"{path}.retrieved_at"),
            ):
                if timestamp is not None and timestamp > current_time:
                    issues.append(
                        _issue(
                            "future_timestamp",
                            timestamp_path,
                            f"{timestamp_path} must not be later than the current Shanghai time",
                        )
                    )
            if as_of is not None and effective_at is not None and effective_at > as_of:
                issues.append(
                    _issue(
                        "source_effective_time",
                        f"{path}.effective_at",
                        "source effective_at must not be later than as_of",
                    )
                )
            if (
                verified_at is not None
                and retrieved_at is not None
                and retrieved_at > verified_at
            ):
                issues.append(
                    _issue(
                        "source_retrieval_time",
                        f"{path}.retrieved_at",
                        "source retrieved_at must not be later than verification.verified_at",
                    )
                )
            if (
                effective_at is not None
                and retrieved_at is not None
                and effective_at > retrieved_at
            ):
                issues.append(
                    _issue(
                        "source_time_order",
                        f"{path}.effective_at",
                        "source effective_at must not be later than retrieved_at",
                    )
                )
            if source["status"] == "ok" and is_https and not has_credentials:
                usable_sources += 1
                usable_groups.add(source["independent_group"])

        if usable_sources < 2 or len(usable_groups) < 2:
            issues.append(
                _issue(
                    "source_independence",
                    "$.sources",
                    "at least two independent status=ok HTTPS sources are required",
                )
            )
        return as_of, source_effective_times

    @staticmethod
    def _validate_trade_dates(
        report: dict,
        current_date: date,
        as_of_date: date | None,
        issues: list[ValidationIssue],
    ) -> None:
        dated_fields = [
            (
                report["trading_context"]["trade_date"],
                "$.trading_context.trade_date",
            ),
            *[
                (check["trade_date"], f"$.price_checks[{index}].trade_date")
                for index, check in enumerate(report["price_checks"])
            ],
        ]
        for value, path in dated_fields:
            parsed = _parse_date(value, path, issues)
            if parsed is not None and parsed > current_date:
                issues.append(
                    _issue(
                        "future_date",
                        path,
                        f"{path} must not be later than the current Shanghai date",
                    )
                )
            if parsed is not None and as_of_date is not None and parsed > as_of_date:
                issues.append(
                    _issue(
                        "trade_date_as_of",
                        path,
                        f"{path} must not be later than the as_of date",
                    )
                )

    @staticmethod
    def _validate_prices(
        report: dict,
        source_effective_times: dict[str, datetime],
        issues: list[ValidationIssue],
    ) -> None:
        sources_by_id: dict[str, dict] = {}
        for source in report["sources"]:
            sources_by_id.setdefault(source["id"], source)

        prices: list[Decimal] = []
        previous_closes: list[Decimal] = []
        quote_source_ids: set[str] = set()
        quote_groups: set[str] = set()
        quote_providers: set[str] = set()
        quote_origins: set[str] = set()
        quote_metadata: set[tuple[str, str, str]] = set()
        trade_date = report["trading_context"]["trade_date"]
        instrument_name = report["instrument"]["name"]

        for index, check in enumerate(report["price_checks"]):
            path = f"$.price_checks[{index}]"
            source_id = check["source_id"]
            source = sources_by_id.get(source_id)
            if source is None:
                issues.append(
                    _issue(
                        "price_source",
                        f"{path}.source_id",
                        f"price check references unknown source {source_id}",
                    )
                )
            else:
                quote_source_ids.add(source_id)
                quote_groups.add(source["independent_group"])
                quote_providers.add(_normalize_provider(source["provider"]))
                origin = _source_origin(source["url"])
                if origin is not None:
                    quote_origins.add(origin)
                quote_metadata.add(
                    (source["adjustment"], source["currency"], source["unit"])
                )
                if (
                    source["currency"].strip().casefold() != "cny"
                    or _normalize_unit(source["unit"]) != "cny/share"
                ):
                    issues.append(
                        _issue(
                            "quote_source_metadata",
                            f"{path}.source_id",
                            f"critical quote source {source_id} must use CNY and CNY/share metadata",
                        )
                    )
                if source["status"] != "ok":
                    issues.append(
                        _issue(
                            "quote_source_status",
                            f"{path}.source_id",
                            f"critical quote source {source_id} must have status=ok",
                        )
                    )
                effective_at = source_effective_times.get(source_id)
                if effective_at is not None:
                    try:
                        check_trade_date = date.fromisoformat(check["trade_date"])
                    except ValueError:
                        pass
                    else:
                        if effective_at.date() != check_trade_date:
                            issues.append(
                                _issue(
                                    "quote_effective_date",
                                    f"{path}.trade_date",
                                    f"price check trade_date must match source {source_id} effective date",
                                )
                            )
            if check["instrument_name"] != instrument_name:
                issues.append(
                    _issue(
                        "instrument_name",
                        f"{path}.instrument_name",
                        "price check instrument name must match report instrument",
                    )
                )
            if check["trade_date"] != trade_date:
                issues.append(
                    _issue(
                        "trade_date",
                        f"{path}.trade_date",
                        "price check trade_date must match trading_context.trade_date",
                    )
                )

            price = _as_decimal(check["price"], f"{path}.price", issues)
            previous_close = _as_decimal(
                check["previous_close"], f"{path}.previous_close", issues
            )
            if price is not None and (not price.is_finite() or price <= 0):
                issues.append(
                    _issue("price_value", f"{path}.price", "price must be finite and positive")
                )
            elif price is not None:
                prices.append(price)
            if previous_close is not None and (
                not previous_close.is_finite() or previous_close <= 0
            ):
                issues.append(
                    _issue(
                        "price_value",
                        f"{path}.previous_close",
                        "previous_close must be finite and positive",
                    )
                )
            elif previous_close is not None:
                previous_closes.append(previous_close)

        quote_source_count = len(quote_source_ids)
        if (
            quote_source_count < 2
            or len(quote_groups) != quote_source_count
            or len(quote_providers) != quote_source_count
            or len(quote_origins) != quote_source_count
        ):
            issues.append(
                _issue(
                    "source_independence",
                    "$.price_checks",
                    "critical quotes must use distinct groups, providers, and HTTPS origins",
                )
            )
        if len(quote_metadata) > 1:
            issues.append(
                _issue(
                    "source_metadata",
                    "$.price_checks",
                    "critical quote sources must use consistent adjustment, currency, and unit",
                )
            )
        if len(prices) >= 2 and _relative_spread(prices) > QUOTE_SPREAD_LIMIT:
            issues.append(
                _issue(
                    "price_spread",
                    "$.price_checks",
                    "relative price spread exceeds 0.5%",
                )
            )
        if (
            len(previous_closes) >= 2
            and _relative_spread(previous_closes) > QUOTE_SPREAD_LIMIT
        ):
            issues.append(
                _issue(
                    "previous_close_spread",
                    "$.price_checks",
                    "relative previous-close spread exceeds 0.5%",
                )
            )

    @staticmethod
    def _recalculate(
        calculations: list[dict],
        sources_by_id: dict[str, dict],
        price_checks_by_source: dict[str, dict],
        trade_date: str,
        issues: list[ValidationIssue],
    ) -> dict[str, Decimal]:
        recalculated: dict[str, Decimal] = {}
        seen_ids: set[str] = set()
        for calc_index, calculation in enumerate(calculations):
            path = f"$.calculations[{calc_index}]"
            calculation_id = calculation["id"]
            if calculation_id in seen_ids:
                issues.append(
                    _issue(
                        "calculation_id",
                        f"{path}.id",
                        f"duplicate calculation id {calculation_id}",
                    )
                )
            seen_ids.add(calculation_id)

            expected = _as_decimal(
                calculation["expected"], f"{path}.expected", issues
            )
            tolerance = _as_decimal(
                calculation["tolerance"], f"{path}.tolerance", issues
            )
            calculation_has_error = expected is None or tolerance is None
            if expected is not None and tolerance is not None and (
                not expected.is_finite() or not tolerance.is_finite()
            ):
                issues.append(
                    _issue(
                        "calculation_non_finite",
                        path,
                        "calculation expected value and tolerance must be finite",
                    )
                )
                calculation_has_error = True

            values: list[Decimal] = []
            units: list[str] = []
            referenced_source_ids: set[str] = set()
            source_fields: set[str] = set()
            for operand_index, operand in enumerate(calculation["operands"]):
                operand_path = f"{path}.operands[{operand_index}]"
                value = _as_decimal(
                    operand["value"], f"{operand_path}.value", issues
                )
                units.append(operand["unit"])
                if value is None:
                    calculation_has_error = True
                elif not value.is_finite():
                    issues.append(
                        _issue(
                            "calculation_non_finite",
                            f"{operand_path}.value",
                            "calculation operands must be finite",
                        )
                    )
                    calculation_has_error = True
                else:
                    values.append(value)
                is_share_count = _normalize_unit(operand["unit"]) == "shares" or any(
                    marker in operand["name"].casefold()
                    for marker in SHARE_NAME_MARKERS
                )
                if value is not None and is_share_count and value < 0:
                    issues.append(
                        _issue(
                            "negative_shares",
                            f"{operand_path}.value",
                            "share-count operands must not be negative",
                        )
                    )
                    calculation_has_error = True
                for source_id in operand["source_ids"]:
                    referenced_source_ids.add(source_id)
                    source = sources_by_id.get(source_id)
                    if source is None:
                        issues.append(
                            _issue(
                                "calculation_source",
                                f"{operand_path}.source_ids",
                                f"operand references unknown source id {source_id}",
                            )
                        )
                        calculation_has_error = True
                    else:
                        if source["status"] != "ok":
                            issues.append(
                                _issue(
                                    "calculation_source_status",
                                    f"{operand_path}.source_ids",
                                    f"calculation source {source_id} must have status=ok",
                                )
                            )
                            calculation_has_error = True
                        elif _normalize_unit(source["unit"]) != _normalize_unit(
                            operand["unit"]
                        ):
                            issues.append(
                                _issue(
                                    "calculation_source_unit",
                                    f"{operand_path}.unit",
                                    f"operand unit must match source {source_id} unit metadata",
                                )
                            )
                            calculation_has_error = True

                        source_field = operand["source_field"]
                        source_fields.add(source_field)
                        bound_value: Decimal | None = None
                        if source_field in {"price", "previous_close"}:
                            price_check = price_checks_by_source.get(source_id)
                            if price_check is None:
                                issues.append(
                                    _issue(
                                        "calculation_source_value",
                                        f"{operand_path}.source_ids",
                                        f"source {source_id} has no price check for {source_field}",
                                    )
                                )
                                calculation_has_error = True
                            else:
                                bound_value = _as_decimal(
                                    price_check[source_field],
                                    f"{operand_path}.source_ids",
                                    issues,
                                )
                        else:
                            if "reported_value" not in source:
                                issues.append(
                                    _issue(
                                        "calculation_source_value",
                                        f"{operand_path}.source_ids",
                                        f"source {source_id} has no reported_value",
                                    )
                                )
                                calculation_has_error = True
                            else:
                                bound_value = _as_decimal(
                                    source["reported_value"],
                                    f"{operand_path}.source_ids",
                                    issues,
                                )
                            if source.get("reported_period") != calculation["period"]:
                                issues.append(
                                    _issue(
                                        "calculation_source_period",
                                        f"{operand_path}.source_ids",
                                        f"source {source_id} reported_period must match calculation period",
                                    )
                                )
                                calculation_has_error = True

                        if bound_value is None:
                            calculation_has_error = True
                        elif not bound_value.is_finite():
                            issues.append(
                                _issue(
                                    "calculation_source_value",
                                    f"{operand_path}.source_ids",
                                    f"source {source_id} bound value must be finite",
                                )
                            )
                            calculation_has_error = True
                        elif (
                            value is not None
                            and value.is_finite()
                            and value != bound_value
                        ):
                            issues.append(
                                _issue(
                                    "calculation_source_value",
                                    f"{operand_path}.value",
                                    f"operand value must match source {source_id} {source_field}",
                                )
                            )
                            calculation_has_error = True
            expected_unit = _expected_calculation_unit(
                calculation["operation"], units
            )
            if expected_unit is None or _operation_unit(calculation["unit"]) != expected_unit:
                issues.append(
                    _issue(
                        "calculation_unit",
                        f"{path}.unit",
                        f"{calculation['operation']} requires output unit {expected_unit!r}",
                    )
                )
                calculation_has_error = True

            try:
                date.fromisoformat(calculation["period"])
            except ValueError:
                issues.append(
                    _issue(
                        "calculation_period",
                        f"{path}.period",
                        "calculation period must be a valid ISO calendar date",
                    )
                )
                calculation_has_error = True
            else:
                if source_fields != {"reported_value"} and calculation["period"] != trade_date:
                    issues.append(
                        _issue(
                            "calculation_period",
                            f"{path}.period",
                            "calculation period must match trading_context.trade_date",
                        )
                    )
                    calculation_has_error = True

            referenced_adjustments = {
                sources_by_id[source_id]["adjustment"]
                for source_id in referenced_source_ids
                if source_id in sources_by_id
            }
            if any(
                adjustment != calculation["adjustment"]
                for adjustment in referenced_adjustments
            ):
                issues.append(
                    _issue(
                        "calculation_adjustment",
                        f"{path}.adjustment",
                        "calculation adjustment must match every referenced source",
                    )
                )
                calculation_has_error = True

            if calculation_has_error:
                continue

            operation = calculation["operation"]
            actual: Decimal | None
            try:
                with localcontext() as decimal_context:
                    decimal_context.prec = CALCULATION_DECIMAL_PRECISION
                    if operation == "add":
                        actual = sum(values, Decimal(0))
                    elif operation == "subtract":
                        actual = values[0]
                        for value in values[1:]:
                            actual -= value
                    elif operation == "multiply":
                        actual = Decimal(1)
                        for value in values:
                            actual *= value
                    elif operation == "divide":
                        actual = values[0]
                        for operand_index, value in enumerate(values[1:], start=1):
                            if value == 0:
                                issues.append(
                                    _issue(
                                        "calculation_zero_denominator",
                                        f"{path}.operands[{operand_index}].value",
                                        "division denominator must not be zero",
                                    )
                                )
                                actual = None
                                break
                            actual /= value
                    else:
                        if len(values) != 2:
                            issues.append(
                                _issue(
                                    "calculation_operands",
                                    f"{path}.operands",
                                    "percent_change requires exactly [old, new] operands",
                                )
                            )
                            actual = None
                        elif values[0] == 0:
                            issues.append(
                                _issue(
                                    "calculation_zero_denominator",
                                    f"{path}.operands[0].value",
                                    "percent_change old value must not be zero",
                                )
                            )
                            actual = None
                        else:
                            actual = (
                                (values[1] - values[0])
                                / abs(values[0])
                                * Decimal(100)
                            )

                    if actual is None:
                        continue
                    if not actual.is_finite():
                        issues.append(
                            _issue(
                                "calculation_non_finite",
                                path,
                                "recalculated result is not finite",
                            )
                        )
                        continue
                    recalculated[calculation_id] = actual
                    if abs(actual - expected) > tolerance:
                        issues.append(
                            _issue(
                                "calculation_mismatch",
                                f"{path}.expected",
                                f"expected {expected}, recalculated {actual}, tolerance {tolerance}",
                            )
                        )
            except (InvalidOperation, OverflowError, TypeError, ValueError):
                issues.append(
                    _issue(
                        "numeric_conversion",
                        path,
                        "calculation could not be evaluated as finite numbers",
                    )
                )
                continue
        return recalculated

    @staticmethod
    def _validate_risk(report: dict, issues: list[ValidationIssue]) -> None:
        risk = report["risk"]
        if HORIZON_PATTERN.search(risk["horizon"]) is None:
            issues.append(
                _issue(
                    "risk_horizon",
                    "$.risk.horizon",
                    "risk.horizon must contain a numeric duration and time unit",
                )
            )
        if LOSS_BOUND_PATTERN.search(risk["loss_tolerance"]) is None:
            issues.append(
                _issue(
                    "risk_loss_tolerance",
                    "$.risk.loss_tolerance",
                    "risk.loss_tolerance must contain a numeric %, CNY, or yuan bound",
                )
            )
        normalized_key_risks = [
            _normalize_risk_text(value) for value in risk["key_risks"]
        ]
        if (
            len(set(normalized_key_risks)) != len(normalized_key_risks)
            or any(not _is_substantive_risk_text(value) for value in risk["key_risks"])
        ):
            issues.append(
                _issue(
                    "risk_key_risks",
                    "$.risk.key_risks",
                    "risk.key_risks must be unique, substantive, and non-placeholder",
                )
            )
        for index, invalidator in enumerate(risk["invalidators"]):
            if (
                not _is_substantive_risk_text(invalidator)
                or INVALIDATOR_PATTERN.search(invalidator) is None
            ):
                issues.append(
                    _issue(
                        "risk_invalidators",
                        f"$.risk.invalidators[{index}]",
                        "each risk invalidator must state a substantive condition or invalidation trigger",
                    )
                )
        adverse_scenario = risk["adverse_scenario"]
        if (
            ADVERSE_MAGNITUDE_PATTERN.search(adverse_scenario) is None
            or ADVERSE_DIRECTION_PATTERN.search(adverse_scenario) is None
        ):
            issues.append(
                _issue(
                    "risk_adverse_scenario",
                    "$.risk.adverse_scenario",
                    "risk.adverse_scenario must contain an adverse direction and numeric magnitude with a supported unit",
                )
            )

    @staticmethod
    def _validate_rounds(
        report: dict,
        sources_by_id: dict[str, dict],
        price_check_source_ids: set[str],
        issues: list[ValidationIssue],
        warnings: list[ValidationIssue],
    ) -> str:
        rounds = report["validation_rounds"]
        counts = {round_id: 0 for round_id in ROUND_IDS}
        source_ids = set(sources_by_id)
        calculation_ids = {calculation["id"] for calculation in report["calculations"]}
        known_evidence = source_ids | calculation_ids | RISK_EVIDENCE_IDS
        statuses: list[str] = []
        for index, validation_round in enumerate(rounds):
            round_id = validation_round["id"]
            counts[round_id] += 1
            statuses.append(validation_round["status"])
            unknown_evidence = set(validation_round["evidence"]) - known_evidence
            if unknown_evidence:
                issues.append(
                    _issue(
                        "validation_evidence",
                        f"$.validation_rounds[{index}].evidence",
                        "validation evidence references unknown ids: "
                        + ", ".join(sorted(unknown_evidence)),
                    )
                )
            evidence = set(validation_round["evidence"])
            cited_source_ids = evidence & source_ids
            if any(
                sources_by_id[source_id]["status"] != "ok"
                for source_id in cited_source_ids
            ):
                issues.append(
                    _issue(
                        "validation_evidence_status",
                        f"$.validation_rounds[{index}].evidence",
                        "validation source evidence must have status=ok",
                    )
                )
            if round_id == "provenance_freshness" and not evidence <= source_ids:
                issues.append(
                    _issue(
                        "validation_evidence_category",
                        f"$.validation_rounds[{index}].evidence",
                        "provenance_freshness evidence must contain only source ids",
                    )
                )
            elif round_id == "cross_source_consistency" and (
                not evidence <= source_ids
                or not price_check_source_ids <= evidence
            ):
                issues.append(
                    _issue(
                        "validation_evidence_category",
                        f"$.validation_rounds[{index}].evidence",
                        "cross_source_consistency evidence must include every price-check source id",
                    )
                )
            elif round_id == "risk_calculation_review" and (
                not evidence & calculation_ids or not RISK_EVIDENCE_IDS <= evidence
            ):
                issues.append(
                    _issue(
                        "validation_evidence_category",
                        f"$.validation_rounds[{index}].evidence",
                        "risk_calculation_review evidence must include a calculation and every required risk component",
                    )
                )
            if validation_round["status"] == "warn":
                warnings.append(
                    _issue(
                        "validation_round_warning",
                        f"$.validation_rounds[{index}]",
                        f"validation round {round_id} completed with a warning",
                        critical=False,
                    )
                )
        if len(rounds) != 3 or any(count != 1 for count in counts.values()):
            issues.append(
                _issue(
                    "validation_rounds",
                    "$.validation_rounds",
                    "the three required validation round ids must appear exactly once",
                )
            )
        if "fail" in statuses or len(rounds) != 3 or any(
            count != 1 for count in counts.values()
        ):
            return "insufficient_data"
        if "warn" in statuses:
            return "verified_with_limits"
        return "verified"

    @staticmethod
    def _validate_conclusion_and_actions(
        report: dict,
        expected_status: str,
        issues: list[ValidationIssue],
        warnings: list[ValidationIssue],
        *,
        stale_research: bool,
    ) -> None:
        conclusion = report["conclusion"]
        not_independent = report["verification"]["not_independently_verified"]
        corporate_actions = report["trading_context"]["corporate_actions_status"]
        suspended = (
            report["trading_context"]["suspended"]
            or report["market_status"] == "suspended"
        )
        if stale_research:
            expected_status = "insufficient_data"
            if conclusion["status"] != "insufficient_data":
                issues.append(
                    _issue(
                        "evidence_freshness_conclusion",
                        "$.conclusion.status",
                        "research older than seven calendar days requires conclusion.status=insufficient_data",
                    )
                )
        if report["market_status"] == "unknown":
            expected_status = "insufficient_data"
            if conclusion["status"] != "insufficient_data":
                issues.append(
                    _issue(
                        "market_status_conclusion",
                        "$.conclusion.status",
                        "unknown market status requires conclusion.status=insufficient_data",
                    )
                )
        if suspended:
            expected_status = "insufficient_data"
            if conclusion["status"] != "insufficient_data":
                issues.append(
                    _issue(
                        "suspension_conclusion",
                        "$.conclusion.status",
                        "suspended reports require conclusion.status=insufficient_data",
                    )
                )
        if corporate_actions == "unresolved":
            issues.append(
                _issue(
                    "corporate_actions",
                    "$.trading_context.corporate_actions_status",
                    "unresolved corporate actions are a critical evidence gap",
                )
            )
            expected_status = "insufficient_data"
            if conclusion["status"] != "insufficient_data":
                issues.append(
                    _issue(
                        "corporate_actions_conclusion",
                        "$.conclusion.status",
                        "unresolved corporate actions require conclusion.status=insufficient_data",
                    )
                )

        if report["known_gaps"]:
            expected_status = "insufficient_data"
            if conclusion["status"] != "insufficient_data":
                issues.append(
                    _issue(
                        "known_gaps",
                        "$.known_gaps",
                        "known_gaps require conclusion.status=insufficient_data",
                    )
                )

        if conclusion["status"] != expected_status:
            issues.append(
                _issue(
                    "conclusion_status",
                    "$.conclusion.status",
                    f"conclusion.status must be {expected_status}",
                )
            )
        if expected_status == "verified_with_limits" and conclusion["confidence"] == "high":
            issues.append(
                _issue(
                    "conclusion_confidence",
                    "$.conclusion.confidence",
                    "warning rounds cannot produce high confidence",
                )
            )
        if not_independent and (
            conclusion["status"], conclusion["confidence"]
        ) not in {
            ("verified_with_limits", "medium"),
            ("insufficient_data", "low"),
        }:
            issues.append(
                _issue(
                    "independent_conclusion",
                    "$.conclusion",
                    "non-independently-verified reports require verified_with_limits/medium or insufficient_data/low",
                )
            )
        if (
            expected_status == "insufficient_data"
            and conclusion["confidence"]
            != ("low" if not_independent else "insufficient")
        ):
            issues.append(
                _issue(
                    "conclusion_confidence",
                    "$.conclusion.confidence",
                    "insufficient_data requires confidence=low when not independently verified, otherwise confidence=insufficient",
                )
            )
        if conclusion["confidence"] != "high" and not conclusion.get(
            "confidence_reason", ""
        ).strip():
            issues.append(
                _issue(
                    "conclusion_confidence_reason",
                    "$.conclusion.confidence_reason",
                    "non-high confidence requires a nonempty confidence_reason",
                )
            )
        if expected_status == "insufficient_data" or conclusion["confidence"] in {
            "low",
            "insufficient",
        }:
            directional_fields = [
                ("$.conclusion.summary", conclusion["summary"]),
                *(
                    (f"$.opinions[{index}]", opinion)
                    for index, opinion in enumerate(report["opinions"])
                ),
            ]
            for path, text in directional_fields:
                if DIRECTIONAL_LANGUAGE_PATTERN.search(text):
                    issues.append(
                        _issue(
                            "directional_language",
                            path,
                            f"{path} contains prohibited directional trading language",
                        )
                    )
