"""Closed, immutable contracts shared by auditable data sources."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from types import MappingProxyType

from ashare_ai_agent.errors import AshareAgentError, ExitCode


FAILURE_CODES = frozenset(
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
LICENSE_STATUSES = frozenset(
    {
        "personal_noncommercial",
        "commercial_authorized",
        "review_required",
        "prohibited",
    }
)
EVIDENCE_CLASSES = frozenset(
    {
        "first_party_reported",
        "licensed_vendor_reported",
        "public_secondary",
        "provider_derived",
        "calculated",
        "synthesized_scenario",
    }
)
COLLECTION_STATUSES = frozenset({"complete", "partial", "insufficient_data"})

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_SHANGHAI_OFFSET = timedelta(hours=8)


def _require_tuple(name: str, value: object) -> None:
    if not isinstance(value, tuple):
        raise ValueError(f"{name} must be an immutable tuple")


def _require_count(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _parse_shanghai_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("timestamp must be valid ISO-8601 in Asia/Shanghai") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != _SHANGHAI_OFFSET:
        raise ValueError("timestamp must use Asia/Shanghai offset +08:00")
    return parsed


def _freeze(value: object) -> object:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Decimal values must be finite")
        return format(value.normalize(), "f")
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


class SourceFailure(AshareAgentError):
    def __init__(self, source: str, code: str, *, transport_failure: bool):
        if code not in FAILURE_CODES:
            raise ValueError("unsupported source failure code")
        self.source = source
        self.code = code
        self.transport_failure = transport_failure
        self.exit_code = (
            ExitCode.ENDPOINT_POLICY_OR_NETWORK
            if transport_failure
            else ExitCode.EVIDENCE_REJECTED
        )
        super().__init__(f"{source} failed with {code}")

    def to_public_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "code": self.code,
            "transport_failure": self.transport_failure,
        }


@dataclass(frozen=True, slots=True)
class CoverageProof:
    requested_start: str
    requested_end: str
    actual_start: str | None
    actual_end: str | None
    requested_code: str
    returned_codes: tuple[str, ...]
    row_count: int
    page_count: int
    file_count: int
    source_reported_total: int | None
    configured_limits: Mapping[str, int]
    complete: bool
    reason: str | None
    truncated: bool

    def __post_init__(self) -> None:
        _require_tuple("returned_codes", self.returned_codes)
        if len(set(self.returned_codes)) != len(self.returned_codes):
            raise ValueError("returned_codes must not contain duplicates")
        for name in ("row_count", "page_count", "file_count"):
            _require_count(name, getattr(self, name))
        if self.source_reported_total is not None:
            _require_count("source_reported_total", self.source_reported_total)
        limits = dict(self.configured_limits)
        for name, value in limits.items():
            if not isinstance(name, str) or not name:
                raise ValueError("configured_limits keys must be nonempty strings")
            _require_count(f"configured_limits.{name}", value)
        if self.complete and self.truncated:
            raise ValueError("complete coverage cannot be truncated")
        if self.complete and self.reason is not None:
            raise ValueError("complete coverage cannot have a reason")
        object.__setattr__(self, "configured_limits", MappingProxyType(limits))


@dataclass(frozen=True, slots=True)
class Observation:
    observation_id: str
    instrument_code: str
    exchange: str
    dataset_type: str
    effective_at: str
    retrieved_at: str
    timezone: str
    market_status: str
    provider: str
    source_url: str
    endpoint: str
    source_kind: str
    source_status: str
    raw_hash: str
    currency: str | None
    unit: str
    value_units: Mapping[str, str]
    adjustment_method: str | None
    report_version: Mapping[str, object] | None
    method_version: str
    license_status: str
    external_transmission_allowed: bool
    authorization_reference: str | None
    known_gaps: tuple[str, ...]
    evidence_class: str
    values: Mapping[str, object]

    def __post_init__(self) -> None:
        if self.timezone != "Asia/Shanghai":
            raise ValueError("timezone must be Asia/Shanghai")
        _parse_shanghai_timestamp(self.effective_at)
        _parse_shanghai_timestamp(self.retrieved_at)
        if _SHA256.fullmatch(self.raw_hash) is None:
            raise ValueError("raw_hash must be a lowercase SHA-256")
        if self.license_status not in LICENSE_STATUSES:
            raise ValueError("unsupported license_status")
        if self.evidence_class not in EVIDENCE_CLASSES:
            raise ValueError("unsupported evidence_class")
        _require_tuple("known_gaps", self.known_gaps)
        if self.external_transmission_allowed and (
            self.license_status != "commercial_authorized"
            or not (self.authorization_reference or "").strip()
        ):
            raise ValueError(
                "external transmission requires commercial_authorized license "
                "and authorization_reference"
            )
        object.__setattr__(self, "value_units", _freeze(self.value_units))
        if self.report_version is not None:
            object.__setattr__(self, "report_version", _freeze(self.report_version))
        object.__setattr__(self, "values", _freeze(self.values))


@dataclass(frozen=True, slots=True)
class Conflict:
    conflict_id: str
    conflict_type: str
    severity: str
    observation_ids: tuple[str, ...]
    candidate_values: tuple[str, ...]
    attempted_resolution: str
    rationale: str
    resolved: bool

    def __post_init__(self) -> None:
        _require_tuple("observation_ids", self.observation_ids)
        _require_tuple("candidate_values", self.candidate_values)


@dataclass(frozen=True, slots=True)
class Gap:
    gap_id: str
    dataset_type: str
    code: str
    critical: bool
    reason: str
    recovery_step: str

    def __post_init__(self) -> None:
        if self.code not in FAILURE_CODES:
            raise ValueError("unsupported gap code")


@dataclass(frozen=True, slots=True)
class CapturedDataset:
    dataset_id: str
    dataset_type: str
    critical: bool
    observations: tuple[Observation, ...]
    coverage: CoverageProof
    conflicts: tuple[Conflict, ...] = ()
    gaps: tuple[Gap, ...] = ()

    def __post_init__(self) -> None:
        _require_tuple("observations", self.observations)
        _require_tuple("conflicts", self.conflicts)
        _require_tuple("gaps", self.gaps)
