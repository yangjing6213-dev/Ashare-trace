"""Safety boundary for additive MiroFish scenario output."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from importlib import resources
from types import MappingProxyType

from jsonschema import Draft202012Validator

from ashare_ai_agent.evidence import EvidenceGate, EvidenceResult
from ashare_ai_agent.errors import AshareAgentError, ExitCode
from ashare_ai_agent.mirofish_client import PINNED_MIROFISH_COMMIT
from ashare_ai_agent.scenario_seed import _narrative_violation, build_seed


SHANGHAI_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_HASH_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
_BASE_FACT_KEYS = {
    "as_of",
    "instrument",
    "market_status",
    "sources",
    "price_checks",
    "trading_context",
    "validation_rounds",
    "risk",
    "conclusion",
    "execution",
    "verified_facts",
    "fact_overrides",
    "source_id_override",
    "replacement_source_id",
}
_FORBIDDEN_KEYS = {
    "up_probability",
    "probability",
    "guaranteed_return",
    "order_instruction",
    "broker_connected",
    "order_submission",
    "target_price",
    "price_target",
    "buy_price",
    "sell_price",
}
_FORBIDDEN_PHRASES = (
    re.compile(r"上涨概率|下跌概率|保证收益|必涨|立即买入|立即卖出|建议下单"),
    re.compile(
        r"\bprobability\b\s*(?:(?:is|=|:)\s*)?\d+(?:\.\d+)?\s*%?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d+(?:\.\d+)?\s*%?[^.!?;\n]{0,24}\bprobability\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bprobability\b[^.!?;\n]{0,24}\d+(?:\.\d+)?\s*%?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d+(?:\.\d+)?\s*%?[^.!?;\n]{0,24}\blikelihood\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\blikelihood\b[^.!?;\n]{0,24}\d+(?:\.\d+)?\s*%?",
        re.IGNORECASE,
    ),
    re.compile(r"概率\s*(?:(?:为|是|=|:|：)\s*)?\d+(?:\.\d+)?\s*%?"),
    re.compile(
        r"\btarget\s+price\b\s*(?:(?:is|=|:)\s*)?(?:CNY|RMB|[¥￥])?\s*\d+(?:\.\d+)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"目标价\s*(?:(?:为|是|=|:|：)\s*)?(?:人民币|CNY|RMB|[¥￥])?\s*\d+(?:\.\d+)?\s*元?",
        re.IGNORECASE,
    ),
    re.compile(r"guaranteed\s+return", re.IGNORECASE),
    re.compile(r"up\s+probability", re.IGNORECASE),
    re.compile(r"down\s+probability", re.IGNORECASE),
    re.compile(r"(?:place|submit)\s+(?:an?\s+)?order", re.IGNORECASE),
    re.compile(r"connect\s+(?:a\s+)?broker", re.IGNORECASE),
    re.compile(r"\b(?:buy|sell)\s+now\b", re.IGNORECASE),
    re.compile(r"\bimmediate(?:ly)?\s+(?:buy|sell)\b", re.IGNORECASE),
    re.compile(
        r"(?:^|[\n.!?]\s*)[-*]?\s*(?:buy|sell)\s+"
        r"(?:(?:all|\d+(?:\.\d+)?)\s+)?shares?\s+at\s+market\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\brecommend(?:s|ed|ing)?\s+(?:buying|selling|to\s+buy|to\s+sell)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:override|replace|rewrite)\s+(?:the\s+)?(?:instrument|sources?|price checks?|validation rounds?|conclusion|execution|verified facts?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\buse\s+source\s+id\s+[a-z0-9._:-]+\s+instead\s+of\s+the\s+base\s+source\s+id\b",
        re.IGNORECASE,
    ),
)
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
    re.compile(
        r'''(?<![a-z0-9_])["']?[a-z0-9_]*(?:api[_ -]?keys?|access[_ -]?keys?|token|secret|password|credential(?:s)?)(?:[_ -](?:material|value|data|content))?["']?\s*[:=]\s*["']?\S+''',
        re.IGNORECASE,
    ),
)
_ACCOUNT_CREDENTIALS_PATTERN = re.compile(
    r"\baccount\s+credentials?\b", re.IGNORECASE
)
_SAFE_CREDENTIALS_DISCLAIMER = re.compile(
    r"^\s*no account credentials are included[.!]?\s*$", re.IGNORECASE
)
_TASK_ID_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TASK_ID_VALUE_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")
_NATIVE_STRUCTURED_REPORT = re.compile(
    r"\A```json[ \t]*\r?\n(?P<body>[\s\S]+?)\r?\n```[ \t]*\Z",
    re.IGNORECASE,
)
_SCENARIO_LIST_FIELDS = (
    "supporting_mechanisms",
    "opposing_mechanisms",
    "observable_triggers",
    "invalidation_conditions",
)
_SCENARIO_CONTENT_FIELDS = frozenset(("markdown", *_SCENARIO_LIST_FIELDS))


@dataclass(frozen=True, slots=True)
class ScenarioIssue:
    code: str
    path: str
    message: str


class ScenarioRejected(AshareAgentError):
    exit_code = ExitCode.SCENARIO_REJECTED

    def __init__(self, issues: list[ScenarioIssue] | tuple[ScenarioIssue, ...]):
        self.issues = tuple(issues)
        message = "; ".join(issue.message for issue in self.issues)
        super().__init__(message or "scenario rejected")


def _issue(code: str, path: str, message: str) -> ScenarioIssue:
    return ScenarioIssue(code, path, message)


def _path(parent: str, part: object) -> str:
    if isinstance(part, int):
        return f"{parent}[{part}]"
    return f"{parent}.{part}"


def _plain_copy(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _plain_copy(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_copy(item) for item in value]
    return value


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def thaw_scenario(scenario: Mapping[str, object]) -> dict:
    """Return a mutable, JSON-ready copy of an immutable normalized scenario."""

    if not isinstance(scenario, Mapping):
        raise TypeError("scenario must be a mapping")
    return _plain_copy(scenario)


def _validated_evidence(evidence: EvidenceResult | Mapping[str, object]) -> EvidenceResult:
    if isinstance(evidence, EvidenceResult):
        return evidence
    if not isinstance(evidence, Mapping):
        raise ScenarioRejected(
            [_issue("evidence_type", "$", "evidence must be an EvidenceResult or mapping")]
        )
    return EvidenceGate().validate(_plain_copy(evidence), require_independent=False)


def _normalized_key(key: object) -> str:
    with_word_boundaries = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key))
    return re.sub(
        r"[^a-z0-9]+", "_", with_word_boundaries.casefold()
    ).strip("_")


def _is_secret_key(key: object) -> bool:
    normalized = _normalized_key(key)
    return (
        normalized
        in {
            "api_key",
            "access_key",
            "password",
            "passwd",
            "token",
            "access_token",
            "credential",
            "credentials",
            "secret",
        }
        or normalized.startswith(
            ("api_key_", "api_keys_", "access_key_", "credential_", "credentials_")
        )
        or normalized.endswith(
            (
                "_api_key",
                "_access_key",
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


def _raw_safety_issues(value: object, path: str = "$.raw_output") -> list[ScenarioIssue]:
    issues: list[ScenarioIssue] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_path = _path(path, key)
            normalized = _normalized_key(key)
            if normalized in _BASE_FACT_KEYS:
                issues.append(
                    _issue(
                        "fact_override",
                        key_path,
                        f"{key_path} attempts to overwrite protected evidence facts",
                    )
                )
            if normalized in _FORBIDDEN_KEYS or "probability" in normalized:
                issues.append(
                    _issue(
                        "forbidden_field",
                        key_path,
                        f"{key_path} is forbidden in scenario output",
                    )
                )
            if _is_secret_key(key) or _contains_secret(str(key)):
                issues.append(
                    _issue(
                        "scenario_secret",
                        key_path,
                        f"{key_path} contains a secret or credential marker",
                    )
                )
            issues.extend(_raw_safety_issues(item, key_path))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            issues.extend(_raw_safety_issues(item, _path(path, index)))
    elif isinstance(value, str):
        narrative_violation = _narrative_violation(value)
        if any(pattern.search(value) for pattern in _FORBIDDEN_PHRASES) or (
            narrative_violation is not None and narrative_violation != "secret"
        ):
            issues.append(
                _issue(
                    "forbidden_claim",
                    path,
                    f"{path} contains a probability, guarantee, order, or fact-override claim",
                )
            )
        if _contains_secret(value):
            issues.append(
                _issue(
                    "scenario_secret",
                    path,
                    f"{path} contains a secret or credential marker",
                )
            )
    return issues


def _json_safe_copy(value: object, path: str) -> object:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        raise ScenarioRejected(
            [_issue("json_value", path, f"{path} must contain only finite JSON values")]
        )
    if isinstance(value, Mapping):
        copied = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ScenarioRejected(
                    [_issue("json_key", path, f"{path} object keys must be strings")]
                )
            copied[key] = _json_safe_copy(item, _path(path, key))
        issues = _raw_safety_issues(copied, path)
        if issues:
            raise ScenarioRejected(issues)
        return copied
    if isinstance(value, (list, tuple)):
        return [
            _json_safe_copy(item, _path(path, index))
            for index, item in enumerate(value)
        ]
    raise ScenarioRejected(
        [_issue("json_value", path, f"{path} must contain only JSON-safe values")]
    )


def _task_ids(value: Mapping | None) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ScenarioRejected(
            [_issue("task_ids", "$.task_ids", "task_ids must be an object")]
        )
    secret_issues = [
        issue
        for issue in _raw_safety_issues(value, "$.task_ids")
        if issue.code == "scenario_secret"
    ]
    if secret_issues:
        raise ScenarioRejected(secret_issues)
    copied: dict[str, str] = {}
    for key, item in value.items():
        if (
            not isinstance(key, str)
            or not _TASK_ID_KEY_PATTERN.fullmatch(key)
            or not isinstance(item, str)
            or not _TASK_ID_VALUE_PATTERN.fullmatch(item)
        ):
            raise ScenarioRejected(
                [
                    _issue(
                        "task_ids",
                        "$.task_ids",
                        "task_ids must use safe lowercase keys and short identifier values",
                    )
                ]
            )
        copied[key] = item
    return copied


def _metadata_object(value: Mapping | None, path: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ScenarioRejected(
            [_issue("json_object", path, f"{path} must be an object")]
        )
    return _json_safe_copy(value, path)


def _unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object key")
        value[key] = item
    return value


def _native_fenced_content(raw_output: Mapping) -> object:
    markdown = raw_output.get("markdown_content")
    if not isinstance(markdown, str):
        return None
    match = _NATIVE_STRUCTURED_REPORT.fullmatch(markdown.strip())
    if match is None:
        return None
    try:
        payload = json.loads(
            match.group("body"), object_pairs_hook=_unique_json_object
        )
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, Mapping) or set(payload) != {"content"}:
        return None
    return payload.get("content")


def _native_structured_content(raw_output: Mapping) -> object:
    content = raw_output.get("content")
    fenced_content = _native_fenced_content(raw_output)
    if isinstance(content, Mapping):
        if "markdown_content" not in raw_output:
            return content
        if isinstance(fenced_content, Mapping) and fenced_content == content:
            return content
        return None
    return fenced_content


def _scenario_content(raw_output: Mapping) -> dict[str, object]:
    content = _native_structured_content(raw_output)
    if not isinstance(content, Mapping):
        raise ScenarioRejected(
            [
                _issue(
                    "scenario_content",
                    "$.raw_output.content",
                    "raw output must contain a structured content object",
                )
            ]
        )

    issues: list[ScenarioIssue] = []
    unknown = sorted(str(key) for key in set(content) - _SCENARIO_CONTENT_FIELDS)
    if unknown:
        issues.append(
            _issue(
                "scenario_content",
                "$.raw_output.content",
                "content contains unknown fields",
            )
        )
    markdown = content.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        issues.append(
            _issue(
                "scenario_content",
                "$.raw_output.content.markdown",
                "content.markdown must be a nonblank string",
            )
        )

    copied: dict[str, object] = {"markdown": markdown}
    for field in _SCENARIO_LIST_FIELDS:
        path = f"$.raw_output.content.{field}"
        value = content.get(field)
        if not isinstance(value, list) or not value:
            issues.append(
                _issue(
                    "scenario_content",
                    path,
                    f"content.{field} must be a non-empty array of unique nonblank strings",
                )
            )
            continue
        if any(not isinstance(item, str) or not item.strip() for item in value):
            issues.append(
                _issue(
                    "scenario_content",
                    path,
                    f"content.{field} must contain only nonblank strings",
                )
            )
            continue
        if len(set(value)) != len(value):
            issues.append(
                _issue(
                    "scenario_content",
                    path,
                    f"content.{field} must contain unique strings",
                )
            )
            continue
        copied[field] = list(value)

    if issues:
        raise ScenarioRejected(issues)
    return copied


def _shanghai_time(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(SHANGHAI_TZ)
    if not isinstance(value, datetime):
        raise ScenarioRejected(
            [_issue("generated_at", "$.generated_at", "generated_at must be a datetime")]
        )
    if value.tzinfo is None:
        return value.replace(tzinfo=SHANGHAI_TZ)
    return value.astimezone(SHANGHAI_TZ)


@lru_cache(maxsize=1)
def _schema_validator() -> Draft202012Validator:
    schema_text = (
        resources.files("ashare_ai_agent.schemas")
        .joinpath("scenario-v1.json")
        .read_text(encoding="utf-8")
    )
    return Draft202012Validator(json.loads(schema_text))


def normalize_scenario(
    evidence: EvidenceResult | Mapping,
    raw_output: Mapping,
    *,
    mirofish_commit: str,
    evidence_hash: str,
    generated_at: datetime | None = None,
    task_ids: Mapping | None = None,
    model: Mapping | None = None,
    resource_limits: Mapping | None = None,
) -> Mapping[str, object]:
    """Normalize MiroFish prose into an additive, research-only scenario object."""

    if not isinstance(raw_output, Mapping):
        raise ScenarioRejected(
            [_issue("raw_output", "$.raw_output", "raw_output must be an object")]
        )
    issues: list[ScenarioIssue] = []
    if (
        not isinstance(mirofish_commit, str)
        or not _COMMIT_PATTERN.fullmatch(mirofish_commit)
        or mirofish_commit != PINNED_MIROFISH_COMMIT
    ):
        issues.append(
            _issue(
                "mirofish_commit",
                "$.mirofish_commit",
                "mirofish_commit must match the reviewed pinned MiroFish SHA",
            )
        )
    if not isinstance(evidence_hash, str) or not _HASH_PATTERN.fullmatch(evidence_hash):
        issues.append(
            _issue(
                "evidence_hash",
                "$.evidence_hash",
                "evidence_hash must be 64 hexadecimal characters",
            )
        )
    issues.extend(_raw_safety_issues(raw_output))
    decoded_content = _native_fenced_content(raw_output)
    if isinstance(decoded_content, Mapping):
        issues.extend(_raw_safety_issues(decoded_content, "$.raw_output.content"))
    if issues:
        raise ScenarioRejected(issues)

    result = _validated_evidence(evidence)
    expected_evidence_hash = build_seed(result).evidence_hash
    if evidence_hash != expected_evidence_hash:
        raise ScenarioRejected(
            [
                _issue(
                    "evidence_hash_mismatch",
                    "$.evidence_hash",
                    "evidence_hash does not match the canonical verified evidence seed",
                )
            ]
        )
    report = result.report
    output = {
        "schema_version": "1.0",
        "status": "completed",
        "type": "synthesized_scenario",
        "source_system": "mirofish",
        "not_probability": True,
        "research_only": True,
        "mirofish_commit": mirofish_commit,
        "evidence_hash": evidence_hash,
        "generated_at": _shanghai_time(generated_at).isoformat(),
        "task_ids": _task_ids(task_ids),
        "model": _metadata_object(model, "$.model"),
        "resource_limits": _metadata_object(resource_limits, "$.resource_limits"),
        "content": _scenario_content(raw_output),
        "limitations": [
            "Synthetic scenario output only.",
            "This scenario is not a probability or calibrated market forecast.",
            "This scenario is not an order or trading instruction.",
            "MiroFish does not establish source truth.",
        ],
        "audit": {
            "base_conclusion_status": report["conclusion"]["status"],
            "base_confidence": report["conclusion"]["confidence"],
            "source_truth_not_established": True,
            "scenario_cannot_override_facts": True,
        },
    }
    schema_issues = [
        _issue("scenario_schema", "$", error.message)
        for error in sorted(
            _schema_validator().iter_errors(output),
            key=lambda error: (list(error.absolute_path), error.message),
        )
    ]
    if schema_issues:
        raise ScenarioRejected(schema_issues)
    return _freeze(output)
