"""Deterministic construction and validation of data-snapshot-v1."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from pathlib import Path
from types import MappingProxyType

from jsonschema import Draft202012Validator

from ashare_ai_agent.market_data import QuoteEvidence, ResolvedInstrument
from ashare_ai_agent.source_contract import (
    FAILURE_CODES,
    CapturedDataset,
    Conflict,
    CoverageProof,
    Gap,
    Observation,
)


_SHANGHAI_OFFSET = timedelta(hours=8)
_EXECUTION = {
    "mode": "research_only",
    "broker_connected": False,
    "order_submission": False,
}


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def thaw(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw(item) for item in value]
    return value


def _json_safe(value: object) -> object:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("snapshot values must be finite")
        return format(value.normalize(), "f")
    if isinstance(value, float):
        raise ValueError("floating-point snapshot values are prohibited")
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("snapshot object keys must be strings")
            result[key] = _json_safe(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise ValueError(f"unsupported snapshot value type: {type(value).__name__}")


def _canonical(value: Mapping[str, object]) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _snapshot_hash(snapshot: Mapping[str, object]) -> str:
    body = dict(snapshot)
    body.pop("snapshot_hash", None)
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads(
        resources.files("ashare_ai_agent.schemas")
        .joinpath("data-snapshot-v1.json")
        .read_text(encoding="utf-8")
    )
    return Draft202012Validator(schema)


def _validate_schema(snapshot: dict[str, object]) -> None:
    errors = sorted(
        _validator().iter_errors(snapshot),
        key=lambda error: (list(error.absolute_path), error.message),
    )
    if errors:
        path = "$" + "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}"
            for part in errors[0].absolute_path
        )
        raise ValueError(f"invalid data-snapshot-v1 at {path}: {errors[0].message}")


@dataclass(frozen=True, slots=True)
class SnapshotResult:
    snapshot: Mapping[str, object]
    canonical_json: str
    snapshot_hash: str

    def thaw_snapshot(self) -> dict[str, object]:
        return thaw(self.snapshot)


def validate_snapshot(snapshot: Mapping[str, object]) -> SnapshotResult:
    payload = _json_safe(snapshot)
    if not isinstance(payload, dict):
        raise ValueError("snapshot must be an object")
    _validate_schema(payload)
    expected = _snapshot_hash(payload)
    if payload["snapshot_hash"] != expected:
        raise ValueError("snapshot_hash does not match canonical snapshot body")
    canonical_json = _canonical(payload)
    return SnapshotResult(_freeze(payload), canonical_json, expected)


def load_snapshot(path: Path) -> SnapshotResult:
    try:
        text = Path(path).read_text(encoding="utf-8")
        payload = json.loads(
            text,
            parse_float=lambda value: (_ for _ in ()).throw(
                ValueError("floating-point snapshot values are prohibited")
            ),
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError(f"invalid JSON constant {value}")
            ),
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("unable to load data snapshot") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("snapshot must be an object")
    return validate_snapshot(payload)


def _observation(item: Observation) -> dict[str, object]:
    return {
        "observation_id": item.observation_id,
        "instrument_code": item.instrument_code,
        "exchange": item.exchange,
        "dataset_type": item.dataset_type,
        "effective_at": item.effective_at,
        "retrieved_at": item.retrieved_at,
        "timezone": item.timezone,
        "market_status": item.market_status,
        "provider": item.provider,
        "source_url": item.source_url,
        "endpoint": item.endpoint,
        "source_kind": item.source_kind,
        "source_status": item.source_status,
        "raw_hash": item.raw_hash,
        "currency": item.currency,
        "unit": item.unit,
        "value_units": _json_safe(item.value_units),
        "adjustment_method": item.adjustment_method,
        "report_version": _json_safe(item.report_version),
        "method_version": item.method_version,
        "license_status": item.license_status,
        "external_transmission_allowed": item.external_transmission_allowed,
        "authorization_reference": item.authorization_reference,
        "known_gaps": list(item.known_gaps),
        "evidence_class": item.evidence_class,
        "values": _json_safe(item.values),
    }


def _quote_observation(item: object) -> dict[str, object]:
    raw_hash = getattr(item, "raw_hash", None)
    if not isinstance(raw_hash, str) or len(raw_hash) != 64:
        raise ValueError("snapshot-backed quote requires raw_hash")
    return {
        "observation_id": item.source_id,
        "instrument_code": item.code,
        "exchange": item.exchange,
        "dataset_type": "current_quote",
        "effective_at": item.effective_at.isoformat(),
        "retrieved_at": item.retrieved_at.isoformat(),
        "timezone": "Asia/Shanghai",
        "market_status": "closed",
        "provider": item.provider,
        "source_url": item.url,
        "endpoint": "quote",
        "source_kind": "public_secondary",
        "source_status": item.source_status,
        "raw_hash": raw_hash,
        "currency": item.currency,
        "unit": item.unit,
        "value_units": {"price": item.unit, "previous_close": item.unit},
        "adjustment_method": item.adjustment,
        "report_version": None,
        "method_version": "public-quote-v1",
        "license_status": "review_required",
        "external_transmission_allowed": False,
        "authorization_reference": None,
        "known_gaps": list(item.issues),
        "evidence_class": "public_secondary",
        "values": {
            "name": item.name,
            "trade_date": item.trade_date.isoformat(),
            "price": _json_safe(item.price),
            "previous_close": _json_safe(item.previous_close),
            "independent_group": item.independent_group,
        },
    }


def _coverage(dataset_id: str, item: CoverageProof) -> dict[str, object]:
    return {
        "dataset_id": dataset_id,
        "requested_start": item.requested_start,
        "requested_end": item.requested_end,
        "actual_start": item.actual_start,
        "actual_end": item.actual_end,
        "requested_code": item.requested_code,
        "returned_codes": list(item.returned_codes),
        "row_count": item.row_count,
        "page_count": item.page_count,
        "file_count": item.file_count,
        "source_reported_total": item.source_reported_total,
        "configured_limits": dict(item.configured_limits),
        "complete": item.complete,
        "reason": item.reason,
        "truncated": item.truncated,
    }


def _conflict(item: Conflict) -> dict[str, object]:
    if item.severity not in {"critical", "warning"}:
        raise ValueError("conflict severity must be critical or warning")
    return {
        "conflict_id": item.conflict_id,
        "conflict_type": item.conflict_type,
        "severity": item.severity,
        "observation_ids": list(item.observation_ids),
        "candidate_values": list(item.candidate_values),
        "attempted_resolution": item.attempted_resolution,
        "rationale": item.rationale,
        "resolved": item.resolved,
    }


def _gap(item: Gap) -> dict[str, object]:
    return {
        "gap_id": item.gap_id,
        "dataset_type": item.dataset_type,
        "code": item.code,
        "critical": item.critical,
        "reason": item.reason,
        "recovery_step": item.recovery_step,
    }


def _daily_conflicts(observation: dict[str, object]) -> list[dict[str, object]]:
    values = observation["values"]
    if not isinstance(values, Mapping):
        return []
    required = ("open", "high", "low", "close", "pre_close", "change", "pct_chg")
    if any(values.get(field) is None for field in required):
        return []
    try:
        numbers = {field: Decimal(str(values[field])) for field in required}
        valid = (
            numbers["low"] <= min(numbers["open"], numbers["close"])
            and numbers["high"] >= max(numbers["open"], numbers["close"])
            and numbers["pre_close"] > 0
            and numbers["change"] == numbers["close"] - numbers["pre_close"]
            and abs(
                numbers["pct_chg"]
                - numbers["change"] / numbers["pre_close"] * 100
            )
            <= Decimal("0.0001")
        )
    except Exception:
        valid = False
    if valid:
        return []
    return [
        {
            "conflict_id": f"{observation['observation_id']}.daily_calculation",
            "conflict_type": "daily_calculation",
            "severity": "critical",
            "observation_ids": [observation["observation_id"]],
            "candidate_values": [str(values.get(field)) for field in required],
            "attempted_resolution": "Decimal recalculation",
            "rationale": "daily OHLC or change fields are internally inconsistent",
            "resolved": False,
        }
    ]


class DataSnapshotBuilder:
    def build(
        self,
        *,
        instrument: ResolvedInstrument,
        name: str,
        as_of: date,
        cutoff_at: datetime,
        market_status: str,
        datasets: tuple[CapturedDataset, ...],
        quote_evidence: QuoteEvidence,
    ) -> SnapshotResult:
        if not isinstance(instrument, ResolvedInstrument) or not name.strip():
            raise ValueError("resolved instrument and name are required")
        if (
            not isinstance(cutoff_at, datetime)
            or cutoff_at.tzinfo is None
            or cutoff_at.utcoffset() != _SHANGHAI_OFFSET
        ):
            raise ValueError("cutoff_at must use Asia/Shanghai")
        if not isinstance(datasets, tuple):
            raise ValueError("datasets must be an immutable tuple")

        observations: list[dict[str, object]] = []
        coverage: list[dict[str, object]] = []
        conflicts: list[dict[str, object]] = []
        gaps: list[dict[str, object]] = []
        seen_observations: dict[str, dict[str, object]] = {}
        for dataset in datasets:
            coverage.append(_coverage(dataset.dataset_id, dataset.coverage))
            conflicts.extend(_conflict(item) for item in dataset.conflicts)
            gaps.extend(_gap(item) for item in dataset.gaps)
            for source_item in dataset.observations:
                item = _observation(source_item)
                observations.append(item)
                if (
                    item["instrument_code"] != instrument.code
                    or item["exchange"] != instrument.exchange
                ):
                    conflicts.append(
                        {
                            "conflict_id": f"{item['observation_id']}.identity",
                            "conflict_type": "instrument_identity",
                            "severity": "critical",
                            "observation_ids": [item["observation_id"]],
                            "candidate_values": [
                                str(item["instrument_code"]),
                                instrument.code,
                            ],
                            "attempted_resolution": "exact code and exchange comparison",
                            "rationale": "observation identity differs from resolved instrument",
                            "resolved": False,
                        }
                    )
                previous = seen_observations.get(str(item["observation_id"]))
                if previous is not None and previous != item:
                    conflicts.append(
                        {
                            "conflict_id": f"{item['observation_id']}.duplicate",
                            "conflict_type": "duplicate_observation",
                            "severity": "critical",
                            "observation_ids": [item["observation_id"]],
                            "candidate_values": [
                                _canonical(previous),
                                _canonical(item),
                            ],
                            "attempted_resolution": "retain both candidates",
                            "rationale": "one observation id has conflicting values",
                            "resolved": False,
                        }
                    )
                seen_observations[str(item["observation_id"])] = item
                if item["dataset_type"] == "daily":
                    conflicts.extend(_daily_conflicts(item))
                values = item["values"]
                if isinstance(values, Mapping):
                    for field, value in values.items():
                        if value is None and not any(
                            gap["dataset_type"] == item["dataset_type"]
                            and gap["code"] in {"unavailable", "not_disclosed"}
                            for gap in gaps
                        ):
                            gaps.append(
                                {
                                    "gap_id": f"{item['observation_id']}.{field}.missing",
                                    "dataset_type": item["dataset_type"],
                                    "code": "unavailable",
                                    "critical": dataset.critical,
                                    "reason": f"{field} is unavailable",
                                    "recovery_step": "retry or obtain first-party evidence",
                                }
                            )

        quote_items = [_quote_observation(item) for item in quote_evidence.observations]
        observations.extend(quote_items)
        quote_dates = [item["values"]["trade_date"] for item in quote_items]
        coverage.append(
            {
                "dataset_id": "current_quote",
                "requested_start": as_of.isoformat(),
                "requested_end": as_of.isoformat(),
                "actual_start": min(quote_dates) if quote_dates else None,
                "actual_end": max(quote_dates) if quote_dates else None,
                "requested_code": instrument.code,
                "returned_codes": [instrument.code] if quote_items else [],
                "row_count": len(quote_items),
                "page_count": 1,
                "file_count": 0,
                "source_reported_total": len(quote_items),
                "configured_limits": {"sources": 2},
                "complete": quote_evidence.status == "verified" and len(quote_items) == 2,
                "reason": (
                    None
                    if quote_evidence.status == "verified" and len(quote_items) == 2
                    else "independent quote verification failed"
                ),
                "truncated": False,
            }
        )
        for failure in quote_evidence.failures:
            code = failure.code if failure.code in FAILURE_CODES else "unavailable"
            gaps.append(
                {
                    "gap_id": f"current_quote.{failure.independent_group}.{code}",
                    "dataset_type": "current_quote",
                    "code": code,
                    "critical": True,
                    "reason": "independent quote provider failed",
                    "recovery_step": "retry the fixed quote provider",
                }
            )
        for issue in quote_evidence.issues:
            conflicts.append(
                {
                    "conflict_id": f"current_quote.{issue.code}",
                    "conflict_type": issue.code,
                    "severity": "critical" if issue.critical else "warning",
                    "observation_ids": [item["observation_id"] for item in quote_items],
                    "candidate_values": [],
                    "attempted_resolution": "fixed independent-source comparison",
                    "rationale": issue.message,
                    "resolved": False,
                }
            )
        if quote_evidence.status != "verified" and not quote_evidence.failures:
            gaps.append(
                {
                    "gap_id": "current_quote.verification",
                    "dataset_type": "current_quote",
                    "code": "source_error",
                    "critical": True,
                    "reason": "independent quote verification did not pass",
                    "recovery_step": "resolve quote source failures or conflicts",
                }
            )

        observations.sort(
            key=lambda item: (
                str(item["dataset_type"]),
                str(item["effective_at"]),
                str(item["observation_id"]),
            )
        )
        coverage.sort(key=lambda item: str(item["dataset_id"]))
        conflicts = sorted(
            {str(item["conflict_id"]): item for item in conflicts}.values(),
            key=lambda item: str(item["conflict_id"]),
        )
        gaps = sorted(
            {str(item["gap_id"]): item for item in gaps}.values(),
            key=lambda item: str(item["gap_id"]),
        )
        critical_gap = any(item["critical"] for item in gaps)
        critical_conflict = any(
            item["severity"] == "critical" and not item["resolved"]
            for item in conflicts
        )
        any_warning = bool(gaps or conflicts)
        collection_status = (
            "insufficient_data"
            if critical_gap or critical_conflict
            else "partial"
            if any(dataset.gaps for dataset in datasets)
            else "complete"
        )
        evidence_ids = [str(item["observation_id"]) for item in observations]
        snapshot: dict[str, object] = {
            "schema_version": "data-snapshot-v1",
            "instrument": {
                "code": instrument.code,
                "ticker": instrument.ticker,
                "name": name,
                "market": "A_SHARE",
                "exchange": instrument.exchange,
            },
            "as_of": as_of.isoformat(),
            "cutoff_at": cutoff_at.isoformat(),
            "timezone": "Asia/Shanghai",
            "market_status": market_status,
            "collection_status": collection_status,
            "observations": observations,
            "coverage": coverage,
            "conflicts": conflicts,
            "gaps": gaps,
            "validation_rounds": [
                {
                    "id": "provenance_freshness",
                    "status": "fail" if critical_gap else "warn" if gaps else "pass",
                    "evidence": evidence_ids,
                },
                {
                    "id": "cross_source_consistency",
                    "status": (
                        "fail"
                        if critical_conflict
                        else "warn"
                        if conflicts
                        else "pass"
                    ),
                    "evidence": evidence_ids,
                },
                {
                    "id": "risk_calculation_review",
                    "status": (
                        "fail"
                        if critical_gap or critical_conflict
                        else "warn"
                        if any_warning
                        else "pass"
                    ),
                    "evidence": evidence_ids,
                },
            ],
            "execution": dict(_EXECUTION),
        }
        snapshot["snapshot_hash"] = _snapshot_hash(snapshot)
        _validate_schema(snapshot)
        canonical_json = _canonical(snapshot)
        return SnapshotResult(
            snapshot=_freeze(snapshot),
            canonical_json=canonical_json,
            snapshot_hash=str(snapshot["snapshot_hash"]),
        )
