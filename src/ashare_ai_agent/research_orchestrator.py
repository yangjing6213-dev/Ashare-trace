"""Deterministic, research-only six-role A-share orchestration."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from pathlib import Path
from types import MappingProxyType

from jsonschema import Draft202012Validator

from ashare_ai_agent.data_snapshot import validate_snapshot
from ashare_ai_agent.errors import AshareAgentError, ExitCode
from ashare_ai_agent.evidence import (
    CODE_PATTERNS,
    ROUND_IDS,
    EvidenceGate,
    EvidenceRejected,
)
from ashare_ai_agent.filing_extraction import FINANCIAL_FIELDS
from ashare_ai_agent.snapshot_analysis import (
    SnapshotAnalysisAdapter,
    SnapshotAnalysisResult,
)

ROLE_ORDER = (
    "data_verifier",
    "fundamentals_valuation",
    "technical_capital_flow",
    "news_policy",
    "risk_auditor",
    "core_adviser",
)
EXECUTION = MappingProxyType(
    {
        "mode": "research_only",
        "broker_connected": False,
        "order_submission": False,
    }
)
SHANGHAI_OFFSET = timedelta(hours=8)
MARKET_STATUSES = {"open", "closed", "call_auction", "suspended", "unknown"}


class ResearchInputError(AshareAgentError):
    exit_code = ExitCode.USAGE_OR_SCHEMA


@dataclass(frozen=True, slots=True)
class ResearchResult:
    envelope: Mapping[str, object]

    def thaw_envelope(self) -> dict:
        return _thaw(self.envelope)


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: object):
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _canonicalize(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): _canonicalize(item)
            for key, item in sorted(value.items(), key=lambda item: str(item[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonicalize(item) for item in value]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite Decimal")
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite float")
        return str(Decimal(str(value)))
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise TypeError(f"unsupported canonical value: {type(value).__name__}")


def _canonical_json(value: object) -> str:
    return json.dumps(
        _canonicalize(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _bounded_path(value: object) -> str:
    path = value if isinstance(value, str) and value.startswith("$") else "$"
    return path[:256]


def _public_issue(
    issue_id: str,
    message: str,
    recovery_step: str,
    *,
    severity: str = "critical",
) -> dict:
    return {
        "id": issue_id[:128],
        "severity": severity,
        "message": message,
        "recovery_step": recovery_step,
    }


def _role_result(
    role: str,
    status: str,
    input_hash: str,
    *,
    snapshot_hash: str | None = None,
    source_ids: Sequence[str] = (),
    calculation_ids: Sequence[str] = (),
    issues: Sequence[dict] = (),
) -> dict:
    result = {
        "role": role,
        "status": status,
        "input_hash": input_hash,
        "source_ids": _unique(list(source_ids)),
        "calculation_ids": _unique(list(calculation_ids)),
        "issues": [dict(issue) for issue in issues],
    }
    if snapshot_hash is not None:
        result["snapshot_hash"] = snapshot_hash
    result["output_hash"] = _hash(result)
    return result


def _report_items(report: object, key: str) -> list[dict]:
    if not isinstance(report, Mapping):
        return []
    values = report.get(key)
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, Mapping)]


def _item_ids(items: Sequence[Mapping[str, object]]) -> list[str]:
    return _unique(
        [
            value
            for item in items
            if isinstance((value := item.get("id")), str) and value.strip()
        ]
    )


def _calculation_source_ids(calculations: Sequence[Mapping[str, object]]) -> list[str]:
    source_ids: list[str] = []
    for calculation in calculations:
        operands = calculation.get("operands")
        if not isinstance(operands, list):
            continue
        for operand in operands:
            if not isinstance(operand, Mapping):
                continue
            values = operand.get("source_ids")
            if isinstance(values, list):
                source_ids.extend(
                    value for value in values if isinstance(value, str) and value.strip()
                )
    return _unique(source_ids)


def _matching_calculations(
    report: object, *, fields: set[str], require_all: bool
) -> list[Mapping[str, object]]:
    matches: list[Mapping[str, object]] = []
    for calculation in _report_items(report, "calculations"):
        operands = calculation.get("operands")
        if not isinstance(operands, list) or not operands:
            continue
        source_fields = [
            operand.get("source_field")
            for operand in operands
            if isinstance(operand, Mapping)
        ]
        if len(source_fields) != len(operands):
            continue
        if (require_all and all(field in fields for field in source_fields)) or (
            not require_all and any(field in fields for field in source_fields)
        ):
            matches.append(calculation)
    return matches


def _safe_instrument(report: object) -> dict:
    unresolved = {
        "resolved": False,
        "code": None,
        "name": None,
        "market": None,
        "exchange": None,
    }
    if not isinstance(report, Mapping) or not isinstance(
        instrument := report.get("instrument"), Mapping
    ):
        return unresolved
    code = instrument.get("code")
    name = instrument.get("name")
    market = instrument.get("market")
    exchange = instrument.get("exchange")
    if (
        isinstance(code, str)
        and isinstance(name, str)
        and name.strip()
        and market == "A_SHARE"
        and exchange in CODE_PATTERNS
        and CODE_PATTERNS[exchange].fullmatch(code)
    ):
        return {
            "resolved": True,
            "code": code,
            "name": name,
            "market": market,
            "exchange": exchange,
        }
    return unresolved


def _safe_as_of(report: object) -> str | None:
    if not isinstance(report, Mapping) or not isinstance(
        value := report.get("as_of"), str
    ):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != SHANGHAI_OFFSET:
        return None
    return value[:64]


def _market_status(report: object) -> str:
    if isinstance(report, Mapping) and report.get("market_status") in MARKET_STATUSES:
        return str(report["market_status"])
    return "unknown"


def _snapshot_observations(snapshot: Mapping[str, object]) -> list[Mapping[str, object]]:
    values = snapshot.get("observations")
    if not isinstance(values, (list, tuple)):
        return []
    return [item for item in values if isinstance(item, Mapping)]


def _snapshot_observation_ids(
    observations: Sequence[Mapping[str, object]],
) -> list[str]:
    return _unique(
        [
            value[:128]
            for item in observations
            if isinstance((value := item.get("observation_id")), str)
            and value.strip()
        ]
    )


def _snapshot_domain_roles(
    snapshot: Mapping[str, object],
    *,
    analysis: Mapping[str, object],
    input_hash: str,
    snapshot_hash: str,
) -> tuple[dict, dict, dict]:
    observations = _snapshot_observations(snapshot)
    fundamental_items = [
        item
        for item in observations
        if item.get("dataset_type") in {"income", "official_filing_extraction"}
    ]
    exact_filings = [
        item
        for item in fundamental_items
        if item.get("dataset_type") == "official_filing_extraction"
        and item.get("evidence_class") == "first_party_reported"
        and item.get("source_kind") == "first_party_exchange"
        and item.get("source_status") == "ok"
        and not item.get("known_gaps")
    ]
    complete_items: list[Mapping[str, object]] = []
    financial_calculations: list[Mapping[str, object]] = []
    if len(exact_filings) == 1:
        filing = exact_filings[0]
        values = filing.get("values")
        vendor_id = (
            values.get("matched_tushare_observation_id")
            if isinstance(values, Mapping)
            else None
        )
        vendors = [
            item
            for item in fundamental_items
            if item.get("dataset_type") == "income"
            and item.get("observation_id") == vendor_id
            and item.get("source_status") == "ok"
            and item.get("evidence_class") == "licensed_vendor_reported"
            and item.get("instrument_code") == filing.get("instrument_code")
            and item.get("exchange") == filing.get("exchange")
            and item.get("report_version") == filing.get("report_version")
        ]
        deltas_match = False
        if (
            isinstance(values, Mapping)
            and values.get("cross_check_status") == "matched"
            and tuple(values.get("cross_checked_fields", ())) == FINANCIAL_FIELDS
            and len(vendors) == 1
        ):
            try:
                deltas_match = all(
                    Decimal(str(values[f"delta_{field}"])) == 0
                    for field in FINANCIAL_FIELDS
                )
            except (KeyError, ArithmeticError, ValueError):
                deltas_match = False
        related_ids = {
            str(filing.get("observation_id")),
            str(vendor_id),
        }
        conflicts = snapshot.get("conflicts")
        gaps = snapshot.get("gaps")
        related_conflict = isinstance(conflicts, (list, tuple)) and any(
            isinstance(item, Mapping)
            and not item.get("resolved")
            and related_ids.intersection(
                value
                for value in item.get("observation_ids", ())
                if isinstance(value, str)
            )
            for item in conflicts
        )
        critical_gap = isinstance(gaps, (list, tuple)) and any(
            isinstance(item, Mapping)
            and item.get("dataset_type") == "official_filing_extraction"
            and item.get("critical")
            for item in gaps
        )
        expected_ids = {
            f"official_filing_cross_check.{field}" for field in FINANCIAL_FIELDS
        }
        candidates = _matching_calculations(
            analysis, fields={"reported_value"}, require_all=True
        )
        financial_calculations = [
            item for item in candidates if item.get("id") in expected_ids
        ]
        try:
            calculations_match = (
                len(financial_calculations) == len(FINANCIAL_FIELDS)
                and {item.get("id") for item in financial_calculations}
                == expected_ids
                and all(
                    item.get("operation") == "subtract"
                    and Decimal(str(item.get("expected"))) == 0
                    and Decimal(str(item.get("tolerance"))) == 0
                    and isinstance(values, Mapping)
                    and item.get("period") == values.get("fiscal_period")
                    for item in financial_calculations
                )
            )
        except (ArithmeticError, TypeError, ValueError):
            calculations_match = False
        if (
            deltas_match
            and not related_conflict
            and not critical_gap
            and calculations_match
        ):
            complete_items = [filing, vendors[0]]
    if complete_items:
        fundamental_status = "pass"
        fundamental_issues: list[dict] = []
    else:
        fundamental_status = "insufficient_data"
        fundamental_issues = [
            _public_issue(
                "fundamentals.official_filing_extraction_missing",
                "Exact values extracted from official filings are unavailable.",
                "Extract exact reported values from validated first-party filings.",
            )
        ]
    fundamental_role = _role_result(
        "fundamentals_valuation",
        fundamental_status,
        input_hash,
        snapshot_hash=snapshot_hash,
        source_ids=_snapshot_observation_ids(complete_items or fundamental_items),
        calculation_ids=_item_ids(financial_calculations) if complete_items else (),
        issues=fundamental_issues,
    )

    technical_items = [
        item
        for item in observations
        if item.get("dataset_type") in {"daily", "moneyflow", "current_quote"}
    ]
    historical_groups = {
        item.get("provider")
        for item in technical_items
        if item.get("dataset_type") == "daily"
        and item.get("source_status") == "ok"
        and item.get("evidence_class")
        in {"first_party_reported", "licensed_vendor_reported"}
    }
    reproducible_moneyflow = any(
        item.get("dataset_type") == "moneyflow"
        and item.get("source_status") == "ok"
        and item.get("evidence_class") != "provider_derived"
        for item in technical_items
    )
    technical_issues: list[dict] = []
    if len(historical_groups) < 2:
        technical_issues.append(
            _public_issue(
                "technical.historical_independent_source_missing",
                "Historical prices lack a second independently audited source.",
                "Add a second independently audited historical price source.",
            )
        )
    if not reproducible_moneyflow:
        technical_issues.append(
            _public_issue(
                "technical.moneyflow_reproduction_missing",
                "Capital-flow evidence is provider-derived and not independently reproduced.",
                "Add independently reproducible capital-flow evidence.",
            )
        )
    technical_role = _role_result(
        "technical_capital_flow",
        "insufficient_data" if technical_issues else "pass",
        input_hash,
        snapshot_hash=snapshot_hash,
        source_ids=_snapshot_observation_ids(technical_items),
        issues=technical_issues,
    )

    news_items = [
        item
        for item in observations
        if item.get("dataset_type") == "official_announcement_event"
    ]
    coverage = snapshot.get("coverage")
    gaps = snapshot.get("gaps")
    event_complete = isinstance(coverage, (list, tuple)) and any(
        isinstance(item, Mapping)
        and item.get("dataset_id") == "official_announcement_events"
        and item.get("complete") is True
        for item in coverage
    )
    event_gap = isinstance(gaps, (list, tuple)) and any(
        isinstance(item, Mapping)
        and item.get("dataset_type") == "official_announcement_event"
        for item in gaps
    )
    if event_complete and not event_gap:
        news_issue = _public_issue(
            "news.first_party_policy_missing",
            "First-party company disclosures are classified, but policy evidence and content interpretation are unavailable.",
            "Add a first-party policy adapter and provenance-tagged content interpretation.",
        )
    else:
        news_issue = _public_issue(
            "news.announcement_classification_missing",
            "Complete first-party announcement classification is unavailable.",
            "Recover complete first-party announcement metadata and classification.",
        )
    news_role = _role_result(
        "news_policy",
        "insufficient_data",
        input_hash,
        snapshot_hash=snapshot_hash,
        source_ids=_snapshot_observation_ids(news_items),
        issues=[news_issue],
    )
    return fundamental_role, technical_role, news_role


def derive_risk_veto(
    role_results: Sequence[Mapping[str, object]],
    *,
    validation_rounds: object,
    execution: Mapping[str, object],
) -> dict:
    issue_ids: list[str] = []
    roles = [item.get("role") for item in role_results]
    if roles != list(ROLE_ORDER[:-1]):
        issue_ids.append("orchestration.required_roles")
    for item in role_results:
        critical_ids = [
            str(issue.get("id"))
            for issue in item.get("issues", [])
            if isinstance(issue, Mapping)
            and issue.get("severity") == "critical"
            and isinstance(issue.get("id"), str)
        ]
        issue_ids.extend(critical_ids)
        if item.get("status") in {"fail", "insufficient_data"} and not critical_ids:
            issue_ids.append(f"orchestration.required_role.{item.get('role', 'unknown')}")

    rounds = validation_rounds if isinstance(validation_rounds, list) else []
    round_ids = [
        item.get("id") for item in rounds if isinstance(item, Mapping)
    ]
    if (
        len(rounds) != 3
        or set(round_ids) != ROUND_IDS
        or any(
            not isinstance(item, Mapping) or item.get("status") == "fail"
            for item in rounds
        )
    ):
        issue_ids.append("orchestration.validation_rounds")
    if dict(execution) != dict(EXECUTION):
        issue_ids.append("orchestration.execution_controls")

    issue_ids = _unique(issue_ids)
    veto = bool(issue_ids)
    return {
        "veto": veto,
        "issue_ids": issue_ids,
        "reason": (
            "One or more required local research gates failed."
            if veto
            else "All required local gates passed."
        ),
    }


@lru_cache(maxsize=1)
def _envelope_validator() -> Draft202012Validator:
    schema = json.loads(
        resources.files("ashare_ai_agent.schemas")
        .joinpath("orchestration-v1.json")
        .read_text(encoding="utf-8")
    )
    return Draft202012Validator(schema)


class ResearchOrchestrator:
    """Run six deterministic local roles and return one immutable audit envelope."""

    def run(self, report: object) -> ResearchResult:
        return self._run(report)

    def run_snapshot(self, projected: SnapshotAnalysisResult) -> ResearchResult:
        if not isinstance(projected, SnapshotAnalysisResult):
            raise ResearchInputError("snapshot projection result is required")
        validated = validate_snapshot(projected.snapshot)
        if validated.snapshot_hash != projected.snapshot_hash:
            raise ResearchInputError("snapshot lineage hash mismatch")
        return self._run(
            projected.thaw_analysis(),
            source_snapshot=validated.snapshot,
            snapshot_hash=validated.snapshot_hash,
        )

    def _run(
        self,
        report: object,
        *,
        source_snapshot: Mapping[str, object] | None = None,
        snapshot_hash: str | None = None,
    ) -> ResearchResult:
        if (source_snapshot is None) != (snapshot_hash is None):
            raise ResearchInputError("snapshot lineage must be complete")
        snapshot = deepcopy(report)
        input_hash = _hash(snapshot)
        run_material = f"orchestration-v1:{input_hash}"
        if snapshot_hash is not None:
            run_material += f":{snapshot_hash}"
        run_id = hashlib.sha256(run_material.encode("ascii")).hexdigest()
        evidence = None
        rejected_issues: list[dict] = []
        data_issues: list[dict] = []
        try:
            evidence = EvidenceGate().validate(snapshot, require_independent=True)
        except EvidenceRejected as error:
            for item in error.issues:
                rejected_issues.append(
                    {"code": item.code[:128], "path": _bounded_path(item.path)}
                )
                data_issues.append(
                    _public_issue(
                        f"data.{item.code}",
                        "Base evidence did not pass a required validation gate.",
                        "Correct the rejected evidence field and rerun research.",
                        severity="critical" if item.critical else "warning",
                    )
                )
        except Exception:  # noqa: BLE001 - fail closed without exposing internals
            rejected_issues = [{"code": "internal_error", "path": "$"}]
            data_issues = [
                _public_issue(
                    "data.internal_error",
                    "Base evidence validation failed safely.",
                    "Review the local input and rerun research.",
                )
            ]

        has_structured_projection = source_snapshot is not None
        sources = (
            _report_items(snapshot, "sources")
            if evidence or has_structured_projection
            else []
        )
        calculations = (
            _report_items(snapshot, "calculations")
            if evidence or has_structured_projection
            else []
        )
        all_source_ids = (
            _snapshot_observation_ids(_snapshot_observations(source_snapshot))
            if source_snapshot is not None
            else _item_ids(sources)
        )
        all_calculation_ids = _item_ids(calculations)
        if evidence:
            warning_issues = [
                _public_issue(
                    f"data.{warning.code}",
                    "Evidence validation completed with a warning.",
                    "Review the cited evidence field before reuse.",
                    severity="warning",
                )
                for warning in evidence.warnings
            ]
            data_role = _role_result(
                "data_verifier",
                "warn" if warning_issues else "pass",
                input_hash,
                snapshot_hash=snapshot_hash,
                source_ids=all_source_ids,
                calculation_ids=all_calculation_ids,
                issues=warning_issues,
            )
        else:
            data_role = _role_result(
                "data_verifier",
                "fail",
                input_hash,
                snapshot_hash=snapshot_hash,
                source_ids=all_source_ids,
                calculation_ids=all_calculation_ids,
                issues=data_issues,
            )

        if source_snapshot is not None and snapshot_hash is not None:
            fundamental_role, technical_role, news_role = _snapshot_domain_roles(
                source_snapshot,
                analysis=snapshot,
                input_hash=input_hash,
                snapshot_hash=snapshot_hash,
            )
        elif evidence:
            fundamental_calculations = _matching_calculations(
                snapshot, fields={"reported_value"}, require_all=True
            )
            if fundamental_calculations:
                fundamental_issues: list[dict] = []
                fundamental_status = "pass"
            else:
                fundamental_issues = [
                    _public_issue(
                        "fundamentals.missing_traceable_calculation",
                        "Traceable fundamental or valuation calculations are missing.",
                        "Add a source-backed calculation using reported financial values.",
                    )
                ]
                fundamental_status = "insufficient_data"
            fundamental_role = _role_result(
                "fundamentals_valuation",
                fundamental_status,
                input_hash,
                snapshot_hash=snapshot_hash,
                source_ids=_calculation_source_ids(fundamental_calculations),
                calculation_ids=_item_ids(fundamental_calculations),
                issues=fundamental_issues,
            )

            technical_calculations = _matching_calculations(
                snapshot,
                fields={"price", "previous_close"},
                require_all=False,
            )
            if technical_calculations:
                technical_issues: list[dict] = []
                technical_status = "pass"
            else:
                technical_issues = [
                    _public_issue(
                        "technical.missing_traceable_calculation",
                        "Traceable price or volume calculations are missing.",
                        "Add a source-backed price or volume calculation.",
                    )
                ]
                technical_status = "insufficient_data"
            technical_role = _role_result(
                "technical_capital_flow",
                technical_status,
                input_hash,
                snapshot_hash=snapshot_hash,
                source_ids=_calculation_source_ids(technical_calculations),
                calculation_ids=_item_ids(technical_calculations),
                issues=technical_issues,
            )
        else:
            fundamental_role = _role_result(
                "fundamentals_valuation",
                "insufficient_data",
                input_hash,
                snapshot_hash=snapshot_hash,
                issues=[
                    _public_issue(
                        "fundamentals.validated_evidence_required",
                        "Validated base evidence is required for fundamental research.",
                        "Correct the base evidence and rerun research.",
                    )
                ],
            )
            technical_role = _role_result(
                "technical_capital_flow",
                "insufficient_data",
                input_hash,
                snapshot_hash=snapshot_hash,
                issues=[
                    _public_issue(
                        "technical.validated_evidence_required",
                        "Validated base evidence is required for technical research.",
                        "Correct the base evidence and rerun research.",
                    )
                ],
            )

        if source_snapshot is None:
            news_role = _role_result(
                "news_policy",
                "insufficient_data",
                input_hash,
                snapshot_hash=snapshot_hash,
                issues=[
                    _public_issue(
                        "news.first_party_adapter_missing",
                        "A first-party provenance-tagged news and policy adapter is not installed.",
                        "Install a first-party provenance-tagged news and policy adapter.",
                    )
                ],
            )

        preliminary_roles = [
            data_role,
            fundamental_role,
            technical_role,
            news_role,
        ]
        preliminary_critical = [
            issue
            for role in preliminary_roles
            for issue in role["issues"]
            if issue["severity"] == "critical"
        ]
        execution = (
            snapshot.get("execution", {})
            if isinstance(snapshot, Mapping)
            and isinstance(snapshot.get("execution"), Mapping)
            else {}
        )
        rounds = snapshot.get("validation_rounds", []) if isinstance(snapshot, Mapping) else []
        preliminary_veto = derive_risk_veto(
            [
                *preliminary_roles,
                _role_result(
                    "risk_auditor",
                    "pass",
                    input_hash,
                    snapshot_hash=snapshot_hash,
                ),
            ],
            validation_rounds=rounds,
            execution=execution,
        )
        risk_role = _role_result(
            "risk_auditor",
            "fail" if preliminary_veto["veto"] else "pass",
            input_hash,
            snapshot_hash=snapshot_hash,
            source_ids=all_source_ids,
            calculation_ids=all_calculation_ids,
            issues=preliminary_critical,
        )
        specialist_roles = [*preliminary_roles, risk_role]
        risk_veto = derive_risk_veto(
            specialist_roles,
            validation_rounds=rounds,
            execution=execution,
        )

        recovery_steps = _unique(
            [
                issue["recovery_step"]
                for role in specialist_roles
                for issue in role["issues"]
                if issue["severity"] == "critical"
            ]
        )
        if risk_veto["veto"]:
            final = {
                "status": "insufficient_data",
                "confidence": "insufficient" if evidence else "low",
                "directional_allowed": False,
                "summary": "Evidence is insufficient for directional A-share research.",
                "recovery_steps": recovery_steps,
            }
            core_status = "insufficient_data"
        else:
            conclusion = snapshot["conclusion"]
            final = {
                "status": conclusion["status"],
                "confidence": conclusion["confidence"],
                "directional_allowed": conclusion["confidence"] in {"high", "medium"},
                "summary": conclusion["summary"],
                "recovery_steps": recovery_steps,
            }
            core_status = "warn" if final["status"] == "verified_with_limits" else "pass"
        core_role = _role_result(
            "core_adviser",
            core_status,
            input_hash,
            snapshot_hash=snapshot_hash,
            source_ids=all_source_ids,
            calculation_ids=all_calculation_ids,
            issues=risk_role["issues"],
        )

        envelope = {
            "schema_version": "1.0",
            "run_id": run_id,
            "instrument": _safe_instrument(snapshot),
            "as_of": _safe_as_of(snapshot),
            "timezone": "Asia/Shanghai",
            "market_status": _market_status(snapshot),
            "input_hash": input_hash,
            "role_results": [*specialist_roles, core_role],
            "risk_veto": risk_veto,
            "final": final,
            "base_analysis": {
                "status": "validated" if evidence else "rejected",
                "issues": rejected_issues,
            },
            "execution": dict(EXECUTION),
        }
        if snapshot_hash is not None:
            envelope["snapshot_hash"] = snapshot_hash
            envelope["evidence_hash"] = _hash(snapshot)
            if {
                role.get("snapshot_hash") for role in envelope["role_results"]
            } != {snapshot_hash}:
                raise RuntimeError("internal snapshot lineage validation failed")
        elif evidence:
            envelope["evidence_hash"] = _hash(evidence.thaw_report())

        errors = list(_envelope_validator().iter_errors(envelope))
        if errors:
            raise RuntimeError("internal orchestration envelope validation failed")
        return ResearchResult(_freeze(envelope))

    def load(self, path: Path) -> ResearchResult:
        try:
            contents = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise ResearchInputError("unable to read research input") from error
        try:
            report = json.loads(
                contents,
                parse_float=Decimal,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"invalid JSON constant {value}")
                ),
            )
        except (json.JSONDecodeError, ValueError) as error:
            raise ResearchInputError("invalid research JSON") from error
        version = report.get("schema_version") if isinstance(report, Mapping) else None
        if version == "1.0":
            return self.run(report)
        if version == "data-snapshot-v1":
            try:
                projected = SnapshotAnalysisAdapter().project(report)
                return self.run_snapshot(projected)
            except ValueError as error:
                raise ResearchInputError("invalid data snapshot input") from error
        raise ResearchInputError("unsupported research schema version")
