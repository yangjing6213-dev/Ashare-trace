"""Bounded, resumable orchestration for optional MiroFish scenarios."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from ashare_ai_agent.evidence import EvidenceResult
from ashare_ai_agent.mirofish_client import (
    EndpointPolicyError,
    MiroFishNetworkError,
    MiroFishUpstreamError,
    PINNED_MIROFISH_COMMIT,
)
from ashare_ai_agent.scenario_contract import (
    ScenarioIssue,
    ScenarioRejected,
    normalize_scenario,
    thaw_scenario,
)
from ashare_ai_agent.scenario_seed import build_seed


MANIFEST_SCHEMA_VERSION = "1.1"
MANIFEST_NAME = "run-manifest.json"
SEED_NAME = "scenario-seed.md"
_PROGRESS_STAGES = (
    "seeded",
    "ontology_generated",
    "graph_building",
    "graph_ready",
    "simulation_created",
    "preparing",
    "ready",
    "running",
    "reporting",
    "completed",
)
_TERMINAL_STAGES = {
    "degraded",
    "rejected",
}
_WORKING_STAGES = {*_PROGRESS_STAGES, *_TERMINAL_STAGES}
_WORK_POSTS = {
    "generate_ontology",
    "build_graph",
    "create_simulation",
    "prepare_simulation",
    "start_simulation",
    "generate_report",
}
_POST_PROGRESS_STAGE = {
    "generate_ontology": "ontology_generated",
    "build_graph": "graph_building",
    "create_simulation": "simulation_created",
    "prepare_simulation": "preparing",
    "start_simulation": "running",
    "generate_report": "reporting",
}
_POST_PREDECESSOR_STAGE = {
    "generate_ontology": "seeded",
    "build_graph": "ontology_generated",
    "create_simulation": "graph_ready",
    "prepare_simulation": "simulation_created",
    "start_simulation": "ready",
    "generate_report": "running",
}
_POST_REQUIRED_STAGE = {
    **_POST_PROGRESS_STAGE,
    "generate_report": "completed",
}
_ID_FIELDS = (
    "project_id",
    "graph_task_id",
    "graph_id",
    "simulation_id",
    "prepare_task_id",
    "report_task_id",
    "report_id",
)
_SECRET = re.compile(
    r"(?:sk-[A-Za-z0-9._-]+|github_pat_[A-Za-z0-9_]+|ghp_[A-Za-z0-9]{36}|"
    r"AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|"
    r"bearer\s+\S+|"
    r"""["']?(?:access[_ -]?key(?:[_ -]?id)?|api[_ -]?key|password|token|secret)"""
    r"""["']?\s*[:=]\s*["']?\S+|"""
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)",
    re.IGNORECASE,
)
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_CREDENTIAL_ID = re.compile(
    r"(?:^sk-|^ghp_[A-Za-z0-9]{36}$|github_pat_|^AKIA[0-9A-Z]{16}$|"
    r"^ASIA[0-9A-Z]{16}$|^AIza[0-9A-Za-z_-]{35}$|"
    r"bearer|api[-_.]?key|access[-_.]?key|access[-_.]?token|secret[-_.]?key)",
    re.IGNORECASE,
)
_CAMEL_CASE_BOUNDARY = re.compile(
    r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"
)
_FIELD_SEPARATOR = re.compile(r"[^A-Za-z0-9]+")
_SENSITIVE_FIELD = re.compile(
    r"(?:[^_]+_)*"
    r"(?:access_token|access_key_id|access_key|api_key|private_key|"
    r"secret_access_key|secret_key|credential|password|token|secret)"
    r"s?(?:_?(?:id|value|material|blob|data|text|content|contents))?\Z",
    re.IGNORECASE,
)


class RunStatus(str, Enum):
    NOT_REQUESTED = "not_requested"
    COMPLETED = "completed"
    DEGRADED = "degraded"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class OrchestrationResult:
    status: RunStatus
    report: dict
    manifest_path: Path


class _DeadlineExceeded(MiroFishNetworkError):
    pass


class _AmbiguousSubmission(MiroFishUpstreamError):
    pass


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_message(error: BaseException) -> str:
    if not isinstance(error, (MiroFishNetworkError, MiroFishUpstreamError, ScenarioRejected)):
        return "The scenario run failed unexpectedly; inspect the local service and resume safely."
    message = re.split(r"\btraceback\b", str(error), maxsplit=1, flags=re.IGNORECASE)[0]
    message = _SECRET.sub("[REDACTED]", message)
    message = " ".join(message.split())
    return (message or "The scenario run failed.")[:512]


def _error_code(error: BaseException) -> str:
    if isinstance(error, _DeadlineExceeded):
        return "deadline_exceeded"
    if isinstance(error, EndpointPolicyError):
        return "endpoint_policy"
    if isinstance(error, MiroFishNetworkError):
        return "mirofish_network"
    if isinstance(error, ScenarioRejected):
        return "scenario_rejected"
    if isinstance(error, _AmbiguousSubmission):
        return "ambiguous_post"
    if isinstance(error, MiroFishUpstreamError):
        if error.status_code == 409:
            return "stage_gate_conflict"
        return "mirofish_upstream"
    return "unexpected_error"


def _status(payload: Mapping, *names: str) -> str:
    for name in names:
        value = payload.get(name)
        if isinstance(value, str):
            return value.casefold()
    return ""


def _find_identifier(payload: object, name: str) -> str | None:
    if not isinstance(payload, Mapping):
        return None
    if name in payload and payload[name] is not None:
        value = payload[name]
        if not (
            isinstance(value, str)
            and _SAFE_ID.fullmatch(value)
            and not _CREDENTIAL_ID.search(value)
        ):
            raise MiroFishUpstreamError(
                "MiroFish returned an invalid persistent identifier"
            )
        return value
    result = payload.get("result")
    if isinstance(result, Mapping):
        found = _find_identifier(result, name)
        if found:
            return found
    for collection_name in ("graphs", "reports", "data"):
        collection = payload.get(collection_name)
        if isinstance(collection, (list, tuple)):
            for item in collection:
                found = _find_identifier(item, name)
                if found:
                    return found
    return None


def _manifest_value_is_nonempty(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value)
    if isinstance(value, (Mapping, list, tuple)):
        return bool(value)
    return True


def _normalize_manifest_field_name(field_name: str) -> str:
    field_name = _CAMEL_CASE_BOUNDARY.sub("_", field_name)
    return _FIELD_SEPARATOR.sub("_", field_name).strip("_").casefold()


def _contains_manifest_secret(value: object, field_name: str = "") -> bool:
    normalized_field_name = _normalize_manifest_field_name(field_name)
    if (
        field_name
        and _SENSITIVE_FIELD.fullmatch(normalized_field_name)
        and _manifest_value_is_nonempty(value)
    ):
        if isinstance(value, bool) and normalized_field_name in {
            "is_secret",
            "has_password",
        }:
            return False
        return True
    if isinstance(value, str):
        return bool(_SECRET.search(value))
    if isinstance(value, Mapping):
        return any(
            _contains_manifest_secret(str(name))
            or _contains_manifest_secret(item, str(name))
            for name, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_manifest_secret(item) for item in value)
    return False


class MiroFishOrchestrator:
    """Run the fixed MiroFish workflow without weakening verified evidence."""

    def __init__(
        self,
        client,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _utc_now,
    ):
        self._client = client
        self._sleep = sleep
        self._monotonic = monotonic
        self._now = now

    def run(
        self,
        evidence_result: EvidenceResult,
        output_dir: Path | str,
        *,
        execute: bool = False,
        confirm_external_data: bool = False,
        require_scenario: bool = False,
        resume: Path | None = None,
        max_rounds: int = 5,
        timeout_seconds: float = 1800,
        poll_interval: float = 5,
        retries: int = 2,
        source_snapshot: Mapping[str, object] | None = None,
    ) -> OrchestrationResult:
        seed = build_seed(
            evidence_result,
            source_snapshot=source_snapshot,
        )
        if execute and confirm_external_data is not True:
            raise EndpointPolicyError(
                "execute requires confirm_external_data=True before evidence "
                "can be sent to MiroFish or its external services"
            )

        output_path = Path(output_dir)
        manifest_path = (
            Path(resume) if resume is not None else output_path / MANIFEST_NAME
        )
        if not execute and resume is None:
            return self._run(
                evidence_result,
                seed,
                output_path,
                execute=False,
                require_scenario=require_scenario,
                resume=resume,
                max_rounds=max_rounds,
                timeout_seconds=timeout_seconds,
                poll_interval=poll_interval,
                retries=retries,
            )

        with self._manifest_lock(manifest_path):
            return self._run(
                evidence_result,
                seed,
                output_path,
                execute=execute,
                require_scenario=require_scenario,
                resume=resume,
                max_rounds=max_rounds,
                timeout_seconds=timeout_seconds,
                poll_interval=poll_interval,
                retries=retries,
            )

    def _run(
        self,
        evidence_result: EvidenceResult,
        seed,
        output_dir: Path | str,
        *,
        execute: bool,
        require_scenario: bool,
        resume: Path | None,
        max_rounds: int,
        timeout_seconds: float,
        poll_interval: float,
        retries: int,
    ) -> OrchestrationResult:
        limits = self._resource_limits(
            max_rounds=max_rounds,
            timeout_seconds=timeout_seconds,
            poll_interval=poll_interval,
            retries=retries,
        )
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        seed_path = output_path / SEED_NAME
        self._atomic_write_text(seed_path, seed.markdown)
        manifest_path = Path(resume) if resume is not None else output_path / MANIFEST_NAME
        base_report = (
            evidence_result.thaw_report()
            if isinstance(evidence_result, EvidenceResult)
            else deepcopy(dict(evidence_result))
        )

        if resume is None:
            manifest = self._new_manifest(seed.evidence_hash, limits)
            self._stage(manifest, manifest_path, "seeded")
        else:
            manifest = self._load_manifest(manifest_path)
            self._validate_resume(manifest, seed.evidence_hash)
            self._record_attempt(manifest, manifest_path, limits, resume=True)

        if not execute:
            return OrchestrationResult(RunStatus.NOT_REQUESTED, base_report, manifest_path)

        try:
            self._ensure_external_eligibility(evidence_result)
            deadline = self._monotonic() + timeout_seconds
            raw_report = self._execute(
                evidence_result,
                seed_path,
                manifest,
                manifest_path,
                deadline,
                limits,
            )
            task_ids = {
                name.removesuffix("_id"): value
                for name, value in ((field, manifest.get(field)) for field in _ID_FIELDS)
                if isinstance(value, str) and value
            }
            scenario = normalize_scenario(
                evidence_result,
                raw_report,
                mirofish_commit=PINNED_MIROFISH_COMMIT,
                evidence_hash=seed.evidence_hash,
                generated_at=seed.generated_at,
                task_ids=task_ids,
                model={},
                resource_limits=manifest["resource_limits"],
            )
            result_report = deepcopy(base_report)
            result_report["scenario"] = thaw_scenario(scenario)
            self._stage(manifest, manifest_path, "completed")
            return OrchestrationResult(RunStatus.COMPLETED, result_report, manifest_path)
        except ScenarioRejected as error:
            self._fail_manifest(manifest, manifest_path, "rejected", error)
            if require_scenario:
                raise
            return OrchestrationResult(RunStatus.REJECTED, base_report, manifest_path)
        except (MiroFishNetworkError, MiroFishUpstreamError, EndpointPolicyError) as error:
            self._fail_manifest(manifest, manifest_path, "degraded", error)
            if require_scenario:
                raise
            return OrchestrationResult(RunStatus.DEGRADED, base_report, manifest_path)
        except (ConnectionError, TimeoutError, OSError) as error:
            mapped = MiroFishNetworkError("Unable to reach MiroFish")
            self._fail_manifest(manifest, manifest_path, "degraded", mapped)
            if require_scenario:
                raise mapped from error
            return OrchestrationResult(RunStatus.DEGRADED, base_report, manifest_path)
        except Exception as error:
            self._fail_manifest(manifest, manifest_path, "degraded", error)
            if require_scenario:
                raise MiroFishUpstreamError("MiroFish orchestration failed") from error
            return OrchestrationResult(RunStatus.DEGRADED, base_report, manifest_path)

    @staticmethod
    @contextmanager
    def _manifest_lock(manifest_path: Path):
        lock_path = manifest_path.with_name(manifest_path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = None
        acquired = False
        try:
            try:
                descriptor = os.open(
                    lock_path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                raise EndpointPolicyError(
                    "MiroFish run manifest is already locked by another writer"
                ) from None
            acquired = True
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                descriptor = None
                stream.write(f"pid={os.getpid()}\n")
            yield
        finally:
            if descriptor is not None:
                os.close(descriptor)
            if acquired:
                try:
                    lock_path.unlink()
                except FileNotFoundError:
                    pass

    @staticmethod
    def _atomic_write_text(path: Path, contents: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(contents)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _resource_limits(*, max_rounds, timeout_seconds, poll_interval, retries) -> dict:
        if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
            raise TypeError("max_rounds must be an integer")
        if not 1 <= max_rounds <= 20:
            raise ValueError("max_rounds must be between 1 and 20")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise TypeError("timeout_seconds must be numeric")
        if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 1800:
            raise ValueError("timeout_seconds must be finite, positive, and at most 1800")
        if isinstance(poll_interval, bool) or not isinstance(poll_interval, (int, float)):
            raise TypeError("poll_interval must be numeric")
        if not math.isfinite(poll_interval) or poll_interval < 0:
            raise ValueError("poll_interval must be finite and nonnegative")
        if isinstance(retries, bool) or not isinstance(retries, int):
            raise TypeError("retries must be an integer")
        if retries < 0:
            raise ValueError("retries must be nonnegative")
        return {
            "max_rounds": max_rounds,
            "timeout_seconds": timeout_seconds,
            "poll_interval_seconds": poll_interval,
            "retries": retries,
        }

    def _new_manifest(self, evidence_hash: str, limits: dict) -> dict:
        created = self._timestamp()
        return {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "evidence_hash": evidence_hash,
            "mirofish_commit": PINNED_MIROFISH_COMMIT,
            "resource_limits": limits,
            "stage": "seeded",
            **{field: None for field in _ID_FIELDS},
            "timestamps": {"created_at": created},
            "submissions": {},
            "attempts": [
                {
                    "requested_resource_limits": deepcopy(limits),
                    "started_at": created,
                    "resume": False,
                }
            ],
            "error_code": None,
            "message": None,
            "recovery_advice": None,
        }

    def _timestamp(self) -> str:
        value = self._now()
        if not isinstance(value, datetime):
            raise TypeError("now must return a datetime")
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()

    def _stage(self, manifest: dict, path: Path, stage: str, **ids) -> None:
        timestamp = self._timestamp()
        self._set_stage(manifest, stage, timestamp, ids)
        self._write_manifest(path, manifest)

    @staticmethod
    def _set_stage(manifest, stage, timestamp, ids):
        if stage not in _WORKING_STAGES:
            raise ValueError(f"unknown stage {stage}")
        for name, value in ids.items():
            if name in _ID_FIELDS and value is not None:
                if not (
                    isinstance(value, str)
                    and _SAFE_ID.fullmatch(value)
                    and not _CREDENTIAL_ID.search(value)
                ):
                    raise MiroFishUpstreamError(
                        "MiroFish returned an invalid persistent identifier"
                    )
                manifest[name] = value
        if stage not in _TERMINAL_STAGES:
            manifest["timestamps"].pop("degraded", None)
            manifest["timestamps"].pop("rejected", None)
        manifest["stage"] = stage
        manifest["timestamps"][stage] = timestamp
        manifest["timestamps"]["updated_at"] = timestamp
        manifest["error_code"] = None
        manifest["message"] = None
        manifest["recovery_advice"] = None

    def _record_attempt(self, manifest, path, limits, *, resume):
        manifest["attempts"].append(
            {
                "requested_resource_limits": deepcopy(limits),
                "started_at": self._timestamp(),
                "resume": resume,
            }
        )
        self._touch_manifest(manifest, path)

    def _touch_manifest(self, manifest, path):
        manifest["timestamps"]["updated_at"] = self._timestamp()
        self._write_manifest(path, manifest)

    def _persist_ids(self, manifest, path, **ids):
        for name, value in ids.items():
            if name in _ID_FIELDS and value is not None:
                if not (
                    isinstance(value, str)
                    and _SAFE_ID.fullmatch(value)
                    and not _CREDENTIAL_ID.search(value)
                ):
                    raise MiroFishUpstreamError(
                        "MiroFish returned an invalid persistent identifier"
                    )
                manifest[name] = value
        self._touch_manifest(manifest, path)

    def _start_submission(self, manifest, path, name):
        manifest["submissions"][name] = {
            "status": "started",
            "started_at": self._timestamp(),
        }
        self._touch_manifest(manifest, path)

    def _complete_transition(self, manifest, path, name, stage, **ids):
        timestamp = self._timestamp()
        submission = manifest["submissions"][name]
        submission["status"] = "completed"
        submission["completed_at"] = timestamp
        self._set_stage(manifest, stage, timestamp, ids)
        self._write_manifest(path, manifest)

    @staticmethod
    def _submission_status(manifest, name):
        submission = manifest["submissions"].get(name)
        return submission.get("status") if isinstance(submission, Mapping) else None

    def _fail_manifest(self, manifest: dict, path: Path, stage: str, error: BaseException) -> None:
        timestamp = self._timestamp()
        manifest["stage"] = stage
        manifest.setdefault("timestamps", {})[stage] = timestamp
        manifest["timestamps"]["updated_at"] = timestamp
        manifest["error_code"] = _error_code(error)
        manifest["message"] = _safe_message(error)
        manifest["recovery_advice"] = (
            "Keep the verified base report; fix the recorded cause and resume from this manifest."
        )
        self._write_manifest(path, manifest)

    @staticmethod
    def _write_manifest(path: Path, manifest: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)

    @staticmethod
    def _load_manifest(path: Path) -> dict:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ScenarioRejected(
                [ScenarioIssue("manifest_invalid", "$.manifest", "resume manifest is not valid UTF-8 JSON")]
            ) from error
        if not isinstance(value, dict):
            raise ScenarioRejected(
                [ScenarioIssue("manifest_invalid", "$.manifest", "resume manifest must be an object")]
            )
        return value

    @staticmethod
    def _validate_resume(manifest: dict, evidence_hash: str) -> None:
        issues = []
        if _contains_manifest_secret(manifest):
            issues.append(
                ScenarioIssue(
                    "manifest_secret",
                    "$.manifest",
                    "resume manifest contains credential-like material",
                )
            )
        if manifest.get("schema_version") != MANIFEST_SCHEMA_VERSION:
            issues.append(ScenarioIssue("manifest_schema", "$.schema_version", "resume manifest schema does not match"))
        if manifest.get("evidence_hash") != evidence_hash:
            issues.append(ScenarioIssue("manifest_evidence", "$.evidence_hash", "resume evidence hash does not match"))
        if manifest.get("mirofish_commit") != PINNED_MIROFISH_COMMIT:
            issues.append(ScenarioIssue("manifest_commit", "$.mirofish_commit", "resume MiroFish commit does not match"))
        if manifest.get("stage") not in _WORKING_STAGES:
            issues.append(ScenarioIssue("manifest_stage", "$.stage", "resume manifest stage is invalid"))

        timestamps = manifest.get("timestamps")
        progress = []
        if not isinstance(timestamps, Mapping):
            issues.append(ScenarioIssue("manifest_timestamps", "$.timestamps", "resume timestamps must be an object"))
        else:
            allowed_times = {"created_at", "updated_at", *_WORKING_STAGES}
            if "created_at" not in timestamps or "updated_at" not in timestamps:
                issues.append(ScenarioIssue("manifest_timestamp", "$.timestamps", "resume timestamps require created_at and updated_at"))
            for name, value in timestamps.items():
                if name not in allowed_times or not MiroFishOrchestrator._valid_timestamp(value):
                    issues.append(ScenarioIssue("manifest_timestamp", f"$.timestamps.{name}", "resume timestamps must contain timezone-aware ISO-8601 values"))
            progress = [stage for stage in _PROGRESS_STAGES if stage in timestamps]
            if not progress or tuple(progress) != _PROGRESS_STAGES[: len(progress)]:
                issues.append(ScenarioIssue("manifest_progress", "$.timestamps", "resume progress timestamps must be a continuous prefix"))
            terminal_times = [stage for stage in _TERMINAL_STAGES if stage in timestamps]
            active_stage = manifest.get("stage")
            if active_stage in _TERMINAL_STAGES:
                if terminal_times != [active_stage]:
                    issues.append(ScenarioIssue("manifest_terminal", "$.stage", "terminal stage must have exactly its own timestamp"))
            elif terminal_times or not progress or active_stage != progress[-1]:
                issues.append(ScenarioIssue("manifest_active_stage", "$.stage", "active stage must equal the last progress timestamp"))

        identifiers = {}
        for field in _ID_FIELDS:
            value = manifest.get(field)
            identifiers[field] = value
            if field not in manifest or value is not None and (
                not isinstance(value, str)
                or not _SAFE_ID.fullmatch(value)
                or _CREDENTIAL_ID.search(value)
            ):
                issues.append(ScenarioIssue("manifest_identifier", f"$.{field}", f"{field} is not a safe persistent identifier"))

        if progress:
            last = _PROGRESS_STAGES.index(progress[-1])
            if last >= _PROGRESS_STAGES.index("ontology_generated") and not identifiers["project_id"]:
                issues.append(ScenarioIssue("manifest_prerequisite", "$.project_id", "project_id is required by the recorded stage"))
            if last >= _PROGRESS_STAGES.index("graph_building") and not (
                identifiers["graph_task_id"] or identifiers["graph_id"]
            ):
                issues.append(ScenarioIssue("manifest_prerequisite", "$.graph_task_id", "graph task or graph id is required by the recorded stage"))
            if last >= _PROGRESS_STAGES.index("graph_ready") and not identifiers["graph_id"]:
                issues.append(ScenarioIssue("manifest_prerequisite", "$.graph_id", "graph_id is required by the recorded stage"))
            if last >= _PROGRESS_STAGES.index("simulation_created") and not identifiers["simulation_id"]:
                issues.append(ScenarioIssue("manifest_prerequisite", "$.simulation_id", "simulation_id is required by the recorded stage"))

        if not MiroFishOrchestrator._valid_limits(manifest.get("resource_limits")):
            issues.append(ScenarioIssue("manifest_limits", "$.resource_limits", "resume resource limits are invalid"))

        submissions = manifest.get("submissions")
        audited_submissions = {}
        if not isinstance(submissions, Mapping):
            issues.append(ScenarioIssue("manifest_submissions", "$.submissions", "resume submissions must be an object"))
        else:
            for name, submission in submissions.items():
                valid = (
                    name in _WORK_POSTS
                    and isinstance(submission, Mapping)
                    and submission.get("status") in {"started", "completed"}
                    and MiroFishOrchestrator._valid_timestamp(submission.get("started_at"))
                )
                if valid and submission.get("status") == "completed":
                    valid = MiroFishOrchestrator._valid_timestamp(submission.get("completed_at"))
                if not valid:
                    issues.append(ScenarioIssue("manifest_submission", f"$.submissions.{name}", "resume submission audit is invalid"))
                else:
                    audited_submissions[name] = submission["status"]

        if progress:
            current_stage = progress[-1]
            current_index = _PROGRESS_STAGES.index(current_stage)
            for name in _WORK_POSTS:
                status = audited_submissions.get(name)
                progress_index = _PROGRESS_STAGES.index(
                    _POST_PROGRESS_STAGE[name]
                )
                required_index = _PROGRESS_STAGES.index(
                    _POST_REQUIRED_STAGE[name]
                )
                if current_index >= required_index and status != "completed":
                    issues.append(ScenarioIssue("manifest_submission_progress", f"$.submissions.{name}", f"{name} must be completed by the recorded stage"))
                if name == "generate_report" and current_stage == "reporting" and status not in {"started", "completed"}:
                    issues.append(ScenarioIssue("manifest_submission_progress", f"$.submissions.{name}", f"{name} must be started or completed by the recorded stage"))
                if status == "completed" and current_index < progress_index:
                    issues.append(ScenarioIssue("manifest_submission_future", f"$.submissions.{name}", f"{name} completed before its atomic progress stage"))
                if status == "started":
                    allowed = {_POST_PREDECESSOR_STAGE[name]}
                    if name == "generate_report":
                        allowed.add("reporting")
                    if current_stage not in allowed:
                        issues.append(ScenarioIssue("manifest_submission_started", f"$.submissions.{name}", f"{name} started at an incoherent stage"))

        attempts = manifest.get("attempts")
        if not isinstance(attempts, list) or not attempts:
            issues.append(ScenarioIssue("manifest_attempts", "$.attempts", "resume attempts must be a nonempty array"))
        else:
            for index, attempt in enumerate(attempts):
                if not (
                    isinstance(attempt, Mapping)
                    and isinstance(attempt.get("resume"), bool)
                    and MiroFishOrchestrator._valid_timestamp(attempt.get("started_at"))
                    and MiroFishOrchestrator._valid_limits(attempt.get("requested_resource_limits"))
                ):
                    issues.append(ScenarioIssue("manifest_attempt", f"$.attempts[{index}]", "resume attempt audit is invalid"))

        if issues:
            raise ScenarioRejected(issues)

    @staticmethod
    def _valid_timestamp(value):
        if not isinstance(value, str):
            return False
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return False
        return parsed.tzinfo is not None and parsed.utcoffset() is not None

    @staticmethod
    def _valid_limits(value):
        if not isinstance(value, Mapping):
            return False
        try:
            MiroFishOrchestrator._resource_limits(
                max_rounds=value.get("max_rounds"),
                timeout_seconds=value.get("timeout_seconds"),
                poll_interval=value.get("poll_interval_seconds"),
                retries=value.get("retries"),
            )
        except (TypeError, ValueError):
            return False
        return True

    @staticmethod
    def _ensure_external_eligibility(evidence: EvidenceResult) -> None:
        eligible = (
            isinstance(evidence, EvidenceResult)
            and evidence.contract_valid is True
            and evidence.scenario_eligible is True
            and evidence.report.get("verification", {}).get("not_independently_verified") is False
        )
        if not eligible:
            raise ScenarioRejected(
                [ScenarioIssue(
                    "external_evidence_gate",
                    "$.evidence",
                    "external scenario execution requires independently validated, scenario-eligible evidence",
                )]
            )

    def _check_deadline(self, deadline: float) -> None:
        if self._monotonic() >= deadline:
            raise _DeadlineExceeded("The bounded MiroFish deadline was exceeded")

    def _request_timeout(self, deadline: float) -> float:
        remaining = deadline - self._monotonic()
        if remaining <= 0:
            raise _DeadlineExceeded("The bounded MiroFish deadline was exceeded")
        return remaining

    def _read(self, method: str, deadline: float, retries: int, *args, **kwargs):
        for attempt in range(retries + 1):
            request_kwargs = {
                **kwargs,
                "timeout": self._request_timeout(deadline),
            }
            try:
                result = getattr(self._client, method)(*args, **request_kwargs)
                self._check_deadline(deadline)
                return result
            except (ConnectionError, TimeoutError, OSError) as error:
                failure = MiroFishNetworkError("Unable to reach MiroFish")
                if attempt == retries:
                    raise failure from error
            except MiroFishNetworkError:
                if attempt == retries:
                    raise
            except MiroFishUpstreamError as error:
                if error.status_code is not None and error.status_code < 500:
                    raise
                if attempt == retries:
                    raise

    def _post(self, method: str, deadline: float, *args, **kwargs):
        request_kwargs = {
            **kwargs,
            "timeout": self._request_timeout(deadline),
        }
        try:
            result = getattr(self._client, method)(*args, **request_kwargs)
            self._check_deadline(deadline)
            return result
        except (ConnectionError, TimeoutError, OSError) as error:
            raise MiroFishNetworkError("Unable to reach MiroFish") from error

    def _pause(self, deadline: float, interval: float) -> None:
        self._check_deadline(deadline)
        self._sleep(min(interval, max(0.0, deadline - self._monotonic())))
        self._check_deadline(deadline)

    def _execute(self, evidence, seed_path, manifest, manifest_path, deadline, limits):
        retries = limits["retries"]
        interval = limits["poll_interval_seconds"]
        timestamps = manifest["timestamps"]

        if not manifest.get("project_id"):
            if self._submission_status(manifest, "generate_ontology"):
                raise _AmbiguousSubmission(
                    "ontology submission outcome is ambiguous; recover the project id manually"
                )
            self._read("health", deadline, retries)
            report = evidence.report
            questions = report.get("scenario_questions", ())
            requirement = (
                questions
                if isinstance(questions, str)
                else "\n".join(str(item) for item in questions)
            ) or "Explore bounded synthetic pathways."
            code = str(report.get("instrument", {}).get("code", "A-share"))
            self._start_submission(manifest, manifest_path, "generate_ontology")
            ontology = self._post(
                "generate_ontology",
                deadline,
                seed_path,
                requirement,
                project_name=f"{code} scenario",
                additional_context="Research only; no probabilities, orders, or fact overrides.",
            )
            project_id = _find_identifier(ontology, "project_id")
            if not project_id:
                raise MiroFishUpstreamError("ontology response omitted project_id")
            self._complete_transition(
                manifest,
                manifest_path,
                "generate_ontology",
                "ontology_generated",
                project_id=project_id,
            )

        if "graph_building" not in timestamps:
            graph_submission = self._submission_status(manifest, "build_graph")
            if graph_submission == "started":
                graph_id = self._poll_graph(manifest, deadline, interval, retries)
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "build_graph",
                    "graph_building",
                    graph_id=graph_id,
                )
            elif graph_submission == "completed" and (
                manifest.get("graph_id") or manifest.get("graph_task_id")
            ):
                self._stage(manifest, manifest_path, "graph_building")
            else:
                self._start_submission(manifest, manifest_path, "build_graph")
                graph = self._post("build_graph", deadline, manifest["project_id"])
                graph_task_id = _find_identifier(graph, "task_id")
                graph_id = _find_identifier(graph, "graph_id")
                if not graph_task_id and not graph_id:
                    raise MiroFishUpstreamError("graph build response omitted persistent identifiers")
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "build_graph",
                    "graph_building",
                    graph_task_id=graph_task_id,
                    graph_id=graph_id,
                )

        if "graph_ready" not in timestamps:
            graph_id = self._poll_graph(manifest, deadline, interval, retries)
            self._stage(manifest, manifest_path, "graph_ready", graph_id=graph_id)

        if not manifest.get("simulation_id"):
            if self._submission_status(manifest, "create_simulation"):
                raise _AmbiguousSubmission(
                    "simulation creation outcome is ambiguous; recover the simulation id manually"
                )
            self._start_submission(manifest, manifest_path, "create_simulation")
            simulation = self._post(
                "create_simulation",
                deadline,
                manifest["project_id"],
                graph_id=manifest["graph_id"],
            )
            simulation_id = _find_identifier(simulation, "simulation_id")
            if not simulation_id:
                raise MiroFishUpstreamError("simulation response omitted simulation_id")
            self._complete_transition(
                manifest,
                manifest_path,
                "create_simulation",
                "simulation_created",
                simulation_id=simulation_id,
            )

        prepared = "ready" in timestamps or "running" in timestamps or "reporting" in timestamps
        if not prepared and "preparing" not in timestamps:
            prepare_submission = self._submission_status(manifest, "prepare_simulation")
            if prepare_submission == "started":
                self._poll_prepare(
                    manifest, deadline, interval, retries, force_simulation=True
                )
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "prepare_simulation",
                    "preparing",
                )
                self._stage(manifest, manifest_path, "ready")
                prepared = True
            elif prepare_submission == "completed":
                self._stage(manifest, manifest_path, "preparing")
            else:
                self._start_submission(manifest, manifest_path, "prepare_simulation")
                preparation = self._post(
                    "prepare_simulation", deadline, manifest["simulation_id"]
                )
                prepare_task_id = _find_identifier(preparation, "task_id")
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "prepare_simulation",
                    "preparing",
                    prepare_task_id=prepare_task_id,
                )
        if not prepared:
            self._poll_prepare(manifest, deadline, interval, retries)
            self._stage(manifest, manifest_path, "ready")

        if "running" not in timestamps:
            start_submission = self._submission_status(manifest, "start_simulation")
            if start_submission == "started":
                self._recover_started_simulation(manifest, deadline, retries)
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "start_simulation",
                    "running",
                )
            elif start_submission != "completed":
                manifest["resource_limits"]["max_rounds"] = limits["max_rounds"]
                self._touch_manifest(manifest, manifest_path)
                self._start_submission(manifest, manifest_path, "start_simulation")
                self._post(
                    "start_simulation",
                    deadline,
                    manifest["simulation_id"],
                    max_rounds=manifest["resource_limits"]["max_rounds"],
                )
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "start_simulation",
                    "running",
                )

        if "reporting" not in timestamps:
            self._poll_run(manifest, deadline, interval, retries)
            report_submission = self._submission_status(manifest, "generate_report")
            if report_submission in {"started", "completed"}:
                self._stage(manifest, manifest_path, "reporting")
            else:
                self._assert_report_readiness(manifest, deadline, retries)
                self._start_submission(manifest, manifest_path, "generate_report")
                report_job = self._post(
                    "generate_report", deadline, manifest["simulation_id"]
                )
                report_task_id = _find_identifier(report_job, "task_id")
                report_id = _find_identifier(report_job, "report_id")
                self._complete_transition(
                    manifest,
                    manifest_path,
                    "generate_report",
                    "reporting",
                    report_task_id=report_task_id,
                    report_id=report_id,
                )

        raw_report = self._poll_report(
            manifest, manifest_path, deadline, interval, retries
        )
        if self._submission_status(manifest, "generate_report") == "started":
            self._complete_transition(
                manifest,
                manifest_path,
                "generate_report",
                "reporting",
                report_id=_find_identifier(raw_report, "report_id"),
            )
        report_id = _find_identifier(raw_report, "report_id")
        if report_id and report_id != manifest.get("report_id"):
            self._persist_ids(manifest, manifest_path, report_id=report_id)
        return raw_report

    def _poll_graph(self, manifest, deadline, interval, retries):
        while True:
            if manifest.get("graph_task_id"):
                try:
                    payload = self._read(
                        "graph_task", deadline, retries, manifest["graph_task_id"]
                    )
                except MiroFishUpstreamError as error:
                    if error.status_code != 404:
                        raise
                    payload = self._read(
                        "graph_project", deadline, retries, manifest["project_id"]
                    )
            else:
                payload = self._read("graph_project", deadline, retries, manifest["project_id"])
            status = _status(payload, "status")
            graph_id = _find_identifier(payload, "graph_id")
            if status in {"completed", "ready", "graph_completed"} and graph_id:
                return graph_id
            if status == "failed":
                raise MiroFishUpstreamError("graph build failed")
            if status not in {"pending", "queued", "building", "processing", "running"}:
                raise MiroFishUpstreamError("graph build returned an invalid status")
            self._pause(deadline, interval)

    def _poll_prepare(
        self, manifest, deadline, interval, retries, *, force_simulation=False
    ):
        use_task = bool(manifest.get("prepare_task_id")) and not force_simulation
        while True:
            try:
                kwargs = (
                    {"task_id": manifest["prepare_task_id"]}
                    if use_task
                    else {"simulation_id": manifest["simulation_id"]}
                )
                payload = self._read("prepare_status", deadline, retries, **kwargs)
            except MiroFishUpstreamError as error:
                if error.status_code != 404 or not use_task:
                    raise
                use_task = False
                continue
            status = _status(payload, "status")
            if status in {"ready", "completed"}:
                return
            if status == "failed":
                raise MiroFishUpstreamError("simulation preparation failed")
            self._pause(deadline, interval)

    def _recover_started_simulation(self, manifest, deadline, retries):
        payload = self._read(
            "run_status", deadline, retries, manifest["simulation_id"]
        )
        status = _status(payload, "runner_status", "status")
        if status in {"starting", "running", "completed", "stopped"}:
            return
        if status == "failed":
            raise MiroFishUpstreamError("simulation run failed")
        if status == "idle":
            raise _AmbiguousSubmission(
                "simulation start outcome is ambiguous; idle is not proof of no submission"
            )
        raise MiroFishUpstreamError("simulation run returned an invalid status")

    def _poll_run(self, manifest, deadline, interval, retries):
        while True:
            payload = self._read("run_status", deadline, retries, manifest["simulation_id"])
            status = _status(payload, "runner_status", "status")
            if status in {"completed", "stopped"}:
                return
            if status == "failed":
                raise MiroFishUpstreamError("simulation run failed")
            self._pause(deadline, interval)

    def _assert_report_readiness(self, manifest, deadline, retries):
        run_payload = self._read(
            "run_status", deadline, retries, manifest["simulation_id"]
        )
        runner_status = _status(run_payload, "runner_status", "status")
        if runner_status not in {"completed", "stopped"}:
            raise MiroFishUpstreamError(
                "report readiness requires a terminal completed or stopped simulation",
                status_code=409,
            )

        project = self._read(
            "graph_project", deadline, retries, manifest["project_id"]
        )
        if project.get("project_id") != manifest["project_id"]:
            raise MiroFishUpstreamError(
                "report readiness project identifier does not match the run manifest",
                status_code=409,
            )
        if _status(project, "status") != "graph_completed":
            raise MiroFishUpstreamError(
                "report readiness requires project status graph_completed",
                status_code=409,
            )
        if project.get("graph_id") != manifest["graph_id"]:
            raise MiroFishUpstreamError(
                "report readiness graph identifier does not match the run manifest",
                status_code=409,
            )
        zep_batch_id = project.get("zep_batch_id")
        if not isinstance(zep_batch_id, str) or not zep_batch_id.strip():
            raise MiroFishUpstreamError(
                "report readiness cannot confirm completed Zep ingestion",
                status_code=409,
            )

    def _poll_report(self, manifest, manifest_path, deadline, interval, retries):
        if manifest.get("report_id"):
            return self._poll_report_content(
                manifest, manifest_path, deadline, interval, retries
            )
        use_task = bool(manifest.get("report_task_id"))
        while True:
            try:
                kwargs = (
                    {"task_id": manifest["report_task_id"]}
                    if use_task
                    else {"simulation_id": manifest["simulation_id"]}
                )
                payload = self._read("report_status", deadline, retries, **kwargs)
            except MiroFishUpstreamError as error:
                if use_task and error.status_code == 404:
                    return self._poll_report_content(
                        manifest, manifest_path, deadline, interval, retries
                    )
                if not use_task and error.status_code in {400, 404}:
                    self._pause(deadline, interval)
                    continue
                raise
            status = _status(payload, "status")
            report_id = _find_identifier(payload, "report_id")
            if status == "completed":
                if report_id:
                    self._persist_ids(manifest, manifest_path, report_id=report_id)
                return self._poll_report_content(
                    manifest, manifest_path, deadline, interval, retries
                )
            if status == "failed":
                raise MiroFishUpstreamError("report generation failed")
            self._pause(deadline, interval)

    def _poll_report_content(
        self, manifest, manifest_path, deadline, interval, retries
    ):
        while True:
            report_id = manifest.get("report_id")
            if report_id:
                try:
                    return self._read("get_report", deadline, retries, report_id)
                except MiroFishUpstreamError as error:
                    if error.status_code != 404:
                        raise
            try:
                recovered = self._read(
                    "get_report_by_simulation",
                    deadline,
                    retries,
                    manifest["simulation_id"],
                )
            except MiroFishUpstreamError as error:
                if error.status_code not in {400, 404}:
                    raise
                self._pause(deadline, interval)
                continue
            recovered_id = _find_identifier(recovered, "report_id")
            if recovered_id and recovered_id != report_id:
                self._persist_ids(manifest, manifest_path, report_id=recovered_id)
            return recovered


def validate_resume_manifest(
    evidence_result: EvidenceResult, manifest_path: Path | str
) -> dict:
    """Validate a resume manifest without contacting or mutating MiroFish."""
    seed = build_seed(evidence_result)
    manifest = MiroFishOrchestrator._load_manifest(Path(manifest_path))
    MiroFishOrchestrator._validate_resume(manifest, seed.evidence_hash)
    return deepcopy(manifest)
