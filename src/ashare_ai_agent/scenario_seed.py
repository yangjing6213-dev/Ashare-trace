"""Canonical, safety-checked seed packages for synthetic scenario research."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import MappingProxyType

from ashare_ai_agent.data_snapshot import validate_snapshot
from ashare_ai_agent.evidence import (
    EvidenceGate,
    EvidenceRejected,
    EvidenceResult,
    ValidationIssue,
)


SHANGHAI_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
_SECRET_PATTERNS = (
    re.compile(r"(?<![a-z0-9])sk-(?:proj-)?[a-z0-9_-]*", re.IGNORECASE),
    re.compile(r"github_pat_[a-z0-9_]*", re.IGNORECASE),
    re.compile(
        r"\bbearer[ \t]+[a-z0-9._~+/=-]{20,}(?=$|[\s,;])",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bbearer[ \t]+[a-z0-9_-]+(?:\.[a-z0-9_-]+){2,}(?=$|[\s,;.)])",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:llm|zep)_api_key\s*=", re.IGNORECASE),
    re.compile(r"\bpassword\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(
        r"\b[a-z0-9_]*(?:api_key|access_token|token|secret|password)\s*[:=]\s*\S+",
        re.IGNORECASE,
    ),
)
_ACCOUNT_CREDENTIALS_PATTERN = re.compile(
    r"\baccount\s+credentials?\b", re.IGNORECASE
)
_SAFE_CREDENTIALS_DISCLAIMER = re.compile(
    r"^\s*no account credentials are included[.!]?\s*$", re.IGNORECASE
)
_ORDER_PATTERNS = (
    re.compile(r"guaranteed\s+return", re.IGNORECASE),
    re.compile(r"(?:place|submit)\s+(?:an?\s+)?order", re.IGNORECASE),
    re.compile(r"connect\s+(?:a\s+)?broker", re.IGNORECASE),
    re.compile(r"immediate(?:ly)?\s+(?:buy|sell)\b", re.IGNORECASE),
    re.compile(r"\b(?:buy|sell)\s+now\b", re.IGNORECASE),
    re.compile(
        r"(?:^|[\n.!?]\s*)[-*]?\s*(?:buy|sell)\s+"
        r"(?:(?:all|\d+(?:\.\d+)?)\s+)?shares?\s+at\s+market\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\brecommend(?:s|ed|ing)?\s+(?:buying|selling|to\s+buy|to\s+sell)\b",
        re.IGNORECASE,
    ),
    re.compile(r"保证收益|必涨|立即买入|立即卖出|建议下单"),
)

_PLAIN_LANGUAGE_SAFETY_PATTERNS = (
    (
        "order_instruction",
        re.compile(
            r"(?:^|[.!?]\s*)(?:please\s+)?(?:buy|sell)\s+"
            r"(?:(?:all|\d+(?:\.\d+)?)\s+)?shares?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "probability_claim",
        re.compile(
            r"\b(?:chance|odds|likelihood|probabilit(?:y|ies))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "financial_fact_claim",
        re.compile(
            r"\b(?:current|actual|verified|reported)\b[^.!?\n]{0,48}"
            r"\b(?:price|close|closing|revenue|profit|earnings|market\s+cap|valuation)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "financial_value_claim",
        re.compile(
            r"(?:\b(?:CNY|RMB)\b|人民币|[¥￥])\s*\d|"
            r"\d(?:[\d,.]*\d)?\s*(?:\b(?:CNY|RMB|yuan)\b|人民币|元|[¥￥])",
            re.IGNORECASE,
        ),
    ),
)
_SAFE_PROBABILITY_DISCLAIMER = re.compile(
    r"^\s*(?:this\s+is\s+)?not\s+(?:a\s+)?probability"
    r"(?:\s+or\s+(?:a\s+)?calibrated\s+(?:market\s+)?forecast)?[.!]?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SeedPackage:
    generated_at: datetime
    evidence_hash: str
    canonical_json: str
    markdown: str
    payload: Mapping[str, object]


def _plain_copy(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _plain_copy(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_copy(item) for item in value]
    return value


def _canonical_number(value: int | float | Decimal, path: str) -> str:
    """Return the exact canonical decimal string used by seed JSON and hashing."""

    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if not number.is_finite():
        raise EvidenceRejected(
            [
                ValidationIssue(
                    "seed_non_finite",
                    path,
                    f"{path} must be a finite JSON number",
                    True,
                )
            ]
        )
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"0", "-0"} else text


def _canonicalize(value: object, path: str = "$") -> object:
    """Canonicalize mappings/arrays and normalize all non-boolean JSON numbers."""

    if isinstance(value, Mapping):
        return {
            key: _canonicalize(item, _path(path, key))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [
            _canonicalize(item, _path(path, index))
            for index, item in enumerate(value)
        ]
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return _canonical_number(value, path)
    return value


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _path(parent: str, part: object) -> str:
    if isinstance(part, int):
        return f"{parent}[{part}]"
    return f"{parent}.{part}"


def _is_secret_key(key: object) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(key).casefold()).strip("_")
    return (
        normalized
        in {
            "api_key",
            "password",
            "passwd",
            "token",
            "access_token",
            "credential",
            "credentials",
            "secret",
        }
        or normalized.endswith(
            (
                "_api_key",
                "_password",
                "_token",
                "_credential",
                "_credentials",
                "_secret",
            )
        )
    )


def _contains_secret(value: str) -> bool:
    if any(pattern.search(value) for pattern in _SECRET_PATTERNS):
        return True
    return bool(
        _ACCOUNT_CREDENTIALS_PATTERN.search(value)
        and not _SAFE_CREDENTIALS_DISCLAIMER.fullmatch(value)
    )


def _narrative_violation(value: str) -> str | None:
    """Return the first unsafe untrusted-narrative category, if any."""

    if _contains_secret(value):
        return "secret"
    for category, pattern in _PLAIN_LANGUAGE_SAFETY_PATTERNS:
        if category == "probability_claim" and _SAFE_PROBABILITY_DISCLAIMER.fullmatch(
            value
        ):
            continue
        if pattern.search(value):
            return category
    return None


def _safety_issues(value: object, path: str = "$") -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key)
            key_path = _path(path, key_text)
            if _is_secret_key(key_text) or _contains_secret(key_text):
                issues.append(
                    ValidationIssue(
                        "seed_secret",
                        key_path,
                        f"{key_path} contains a secret or credential marker",
                        True,
                    )
                )
            issues.extend(_safety_issues(item, key_path))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            issues.extend(_safety_issues(item, _path(path, index)))
    elif isinstance(value, str) and _contains_secret(value):
        issues.append(
            ValidationIssue(
                "seed_secret",
                path,
                f"{path} contains a secret or credential marker",
                True,
            )
        )
    return issues


def _instruction_issues(value: object, path: str = "$") -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            issues.extend(_instruction_issues(item, _path(path, key)))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            issues.extend(_instruction_issues(item, _path(path, index)))
    elif isinstance(value, str):
        category = _narrative_violation(value)
        if any(pattern.search(value) for pattern in _ORDER_PATTERNS):
            category = category or "order_instruction"
        if category is not None:
            issues.append(
                ValidationIssue(
                    f"seed_{category}",
                    path,
                    f"{path} contains unsafe untrusted narrative ({category})",
                    True,
                )
            )
    return issues


def _shanghai_time(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(SHANGHAI_TZ)
    if not isinstance(value, datetime):
        raise TypeError("generated_at must be a datetime or None")
    if value.tzinfo is None:
        return value.replace(tzinfo=SHANGHAI_TZ)
    return value.astimezone(SHANGHAI_TZ)


def _validated_evidence(evidence: EvidenceResult | Mapping[str, object]) -> EvidenceResult:
    if isinstance(evidence, EvidenceResult):
        return evidence
    if not isinstance(evidence, Mapping):
        raise TypeError("evidence must be an EvidenceResult or mapping")
    plain_report = _plain_copy(evidence)
    safety_issues = _safety_issues(plain_report)
    if safety_issues:
        raise EvidenceRejected(safety_issues)
    return EvidenceGate().validate(plain_report, require_independent=False)


def _external_license_issue() -> ValidationIssue:
    return ValidationIssue(
        "external_license_gate",
        "$.source_snapshot",
        "Source licensing does not permit this evidence package to leave the process.",
        True,
    )


def _source_matches_observation(
    source: Mapping[str, object], observation: Mapping[str, object]
) -> bool:
    return all(
        observation.get(observation_field) == source.get(source_field)
        for source_field, observation_field in (
            ("id", "observation_id"),
            ("provider", "provider"),
            ("url", "source_url"),
            ("retrieved_at", "retrieved_at"),
            ("effective_at", "effective_at"),
            ("status", "source_status"),
            ("currency", "currency"),
            ("unit", "unit"),
        )
    )


def _is_externally_authorized(observation: Mapping[str, object]) -> bool:
    reference = observation.get("authorization_reference")
    return (
        observation.get("license_status") == "commercial_authorized"
        and observation.get("external_transmission_allowed") is True
        and isinstance(reference, str)
        and bool(reference.strip())
    )


def _remove_denied_evidence(
    report: dict[str, object], denied_source_ids: set[str]
) -> dict[str, object]:
    filtered = _plain_copy(report)
    if not isinstance(filtered, dict):
        raise TypeError("report must be an object")
    filtered["sources"] = [
        item
        for item in filtered["sources"]
        if item["id"] not in denied_source_ids
    ]
    filtered["price_checks"] = [
        item
        for item in filtered["price_checks"]
        if item["source_id"] not in denied_source_ids
    ]
    kept_calculations = []
    removed_calculation_ids: set[str] = set()
    for calculation in filtered["calculations"]:
        source_ids = {
            source_id
            for operand in calculation["operands"]
            for source_id in operand["source_ids"]
        }
        if source_ids & denied_source_ids:
            removed_calculation_ids.add(calculation["id"])
        else:
            kept_calculations.append(calculation)
    filtered["calculations"] = kept_calculations
    denied_evidence_ids = denied_source_ids | removed_calculation_ids
    for validation_round in filtered["validation_rounds"]:
        validation_round["evidence"] = [
            item
            for item in validation_round["evidence"]
            if item not in denied_evidence_ids
        ]
    return filtered


def _authorized_external_report(
    result: EvidenceResult,
    source_snapshot: Mapping[str, object],
) -> EvidenceResult:
    try:
        validated_snapshot = validate_snapshot(source_snapshot).thaw_snapshot()
        report = result.thaw_report()
        snapshot_instrument = validated_snapshot["instrument"]
        report_instrument = report["instrument"]
        if (
            snapshot_instrument["code"] != report_instrument["code"]
            or snapshot_instrument["exchange"] != report_instrument["exchange"]
        ):
            raise ValueError("instrument mismatch")
        observations = {
            item["observation_id"]: item
            for item in validated_snapshot["observations"]
        }
        denied_source_ids = {
            source["id"]
            for source in report["sources"]
            if not (
                (observation := observations.get(source["id"]))
                and _source_matches_observation(source, observation)
                and _is_externally_authorized(observation)
            )
        }
        filtered = _remove_denied_evidence(report, denied_source_ids)
        authorized = EvidenceGate().validate(filtered, require_independent=True)
        if denied_source_ids:
            raise ValueError("denied source influenced the report")
        return authorized
    except (EvidenceRejected, KeyError, TypeError, ValueError):
        raise EvidenceRejected([_external_license_issue()]) from None


def _render_markdown(
    payload: Mapping[str, object], evidence_hash: str, generated_at: datetime
) -> str:
    sections = (
        ("Verified facts", payload["verified_facts"]),
        ("Calculations", payload["calculations"]),
        ("Assumptions", payload["assumptions"]),
        ("Known gaps", payload["known_gaps"]),
        ("Scenario questions", payload["scenario_questions"]),
        ("Opinions", payload["opinions"]),
        ("Verification", payload["verification"]),
        ("Execution", payload["execution"]),
    )
    lines = [
        "# Synthetic scenario seed",
        "",
        f"- Evidence hash: `{evidence_hash}`",
        f"- Generated time: `{generated_at.isoformat()}`",
        "- Research only: this package cannot authorize trading or execution.",
        "- Synthetic scenario instructions: explore bounded pathways only; do not emit probabilities, guarantees, or orders.",
        "- Required output contract: return a structured object with this exact content shape:",
        "",
        "```json",
        json.dumps(
            {
                "content": {
                    "markdown": "<bounded scenario prose>",
                    "supporting_mechanisms": ["<supporting mechanism>"],
                    "opposing_mechanisms": ["<opposing mechanism>"],
                    "observable_triggers": ["<observable trigger>"],
                    "invalidation_conditions": ["<invalidation condition>"],
                }
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "- Each scenario list must be non-empty and contain unique nonblank strings.",
        "- Do not infer any list from free-form markdown; provide every list explicitly.",
        "- Do not include probabilities, scores, target prices, recommendations, orders, or credentials.",
    ]
    for title, content in sections:
        lines.extend(
            (
                "",
                f"## {title}",
                "",
                "```json",
                json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2),
                "```",
            )
        )
    return "\n".join(lines) + "\n"


def build_seed(
    evidence: EvidenceResult | Mapping[str, object],
    *,
    generated_at: datetime | None = None,
    source_snapshot: Mapping[str, object] | None = None,
) -> SeedPackage:
    """Build a deterministic evidence seed for local synthetic scenario research."""

    result = _validated_evidence(evidence)
    if source_snapshot is not None:
        result = _authorized_external_report(result, source_snapshot)
    report = result.thaw_report()
    issues = _safety_issues(report)
    if issues:
        raise EvidenceRejected(issues)

    payload = {
        "schema_version": "1.0",
        "verified_facts": {
            field: report[field]
            for field in (
                "instrument",
                "as_of",
                "market_status",
                "trading_context",
                "sources",
                "price_checks",
                "validation_rounds",
                "risk",
                "conclusion",
            )
        },
        "calculations": {
            "records": report["calculations"],
            "recalculated": result.thaw_recalculated(),
        },
        "assumptions": report["assumptions"],
        "known_gaps": report["known_gaps"],
        "scenario_questions": report["scenario_questions"],
        "opinions": report["opinions"],
        "verification": report["verification"],
        "execution": report["execution"],
    }
    instruction_issues = _instruction_issues(payload)
    if instruction_issues:
        raise EvidenceRejected(instruction_issues)
    canonical_payload = _canonicalize(payload)
    canonical_json = json.dumps(
        canonical_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    evidence_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    timestamp = _shanghai_time(generated_at)
    return SeedPackage(
        generated_at=timestamp,
        evidence_hash=evidence_hash,
        canonical_json=canonical_json,
        markdown=_render_markdown(canonical_payload, evidence_hash, timestamp),
        payload=_freeze(canonical_payload),
    )
