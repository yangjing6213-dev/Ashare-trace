"""Side-effect-free MiroFish configuration and simulation readiness checks."""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit


_CONFIG_FIELDS = (
    "FLASK_HOST",
    "FLASK_PORT",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL_NAME",
    "ZEP_API_KEY",
)
_PLACEHOLDERS = frozenset(
    {
        "replace_me",
        "your_api_key_here",
        "your_zep_api_key_here",
        "your_base_url_here",
        "your_model_name_here",
        "your_api_key",
        "your_zep_key_here",
    }
)
_LOOPBACK_NAMES = frozenset({"localhost", "localhost.localdomain"})


def _parse_dotenv(path: Path) -> tuple[dict[str, str], set[str]]:
    values: dict[str, str] = {}
    duplicates: set[str] = set()
    text = path.read_text(encoding="utf-8")
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ValueError(f"malformed config line {line_number}")
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in _CONFIG_FIELDS:
            continue
        if key in values:
            duplicates.add(key)
        values[key] = value.strip().strip('"').strip("'")
    return values, duplicates


def _field_status(values: Mapping[str, str], field: str) -> str:
    value = values.get(field)
    if value is None or not value.strip():
        return "missing"
    if value.casefold() in _PLACEHOLDERS:
        return "placeholder"
    return "present"


def _is_loopback(value: str) -> bool:
    if value.casefold() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def inspect_config(path: Path | str | None) -> dict[str, object]:
    """Inspect explicit local config presence without returning any values."""

    if path is None:
        return {
            "status": "not_checked",
            "reason": "config_file_not_supplied",
            "provider_connectivity_verified": False,
        }
    config_path = Path(path)
    if not config_path.is_file():
        return {
            "status": "not_ready",
            "provider_connectivity_verified": False,
            "checks": {"config_file": "missing"},
            "issues": ["config_file_missing"],
        }
    try:
        values, duplicates = _parse_dotenv(config_path)
    except (OSError, UnicodeError, ValueError):
        return {
            "status": "not_ready",
            "provider_connectivity_verified": False,
            "checks": {"config_file": "unreadable"},
            "issues": ["config_file_unreadable"],
        }

    checks: dict[str, str] = {
        field: _field_status(values, field) for field in _CONFIG_FIELDS
    }
    issues: list[str] = []
    if duplicates:
        issues.append("duplicate_config_field")
        for field in duplicates:
            checks[field] = "duplicate"

    if checks["FLASK_HOST"] == "present" and not _is_loopback(
        values["FLASK_HOST"]
    ):
        checks["FLASK_HOST"] = "not_loopback"
        issues.append("flask_host_not_loopback")
    if checks["FLASK_PORT"] == "present":
        try:
            port = int(values["FLASK_PORT"])
        except ValueError:
            port = 0
        if not 1 <= port <= 65535:
            checks["FLASK_PORT"] = "invalid"
            issues.append("flask_port_invalid")
    if checks["LLM_BASE_URL"] == "present":
        parsed = urlsplit(values["LLM_BASE_URL"])
        if (
            parsed.scheme.casefold() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            checks["LLM_BASE_URL"] = "unsafe_scheme"
            issues.append("llm_base_url_not_https")
        else:
            checks["LLM_BASE_URL"] = "https"

    for field, status in checks.items():
        if field != "config_file" and status not in {
            "present",
            "https",
        }:
            issues.append(f"{field.casefold()}_{status}")

    return {
        "status": "ready_presence_only" if not issues else "not_ready",
        "provider_connectivity_verified": False,
        "checks": checks,
        "issues": sorted(set(issues)),
    }


def inspect_simulation(
    run_payload: Mapping | None,
    project_payload: Mapping | None,
    *,
    project_id: str,
) -> dict[str, object]:
    """Evaluate read-only sidecar state against the report-readiness gates."""

    run = run_payload if isinstance(run_payload, Mapping) else {}
    project = project_payload if isinstance(project_payload, Mapping) else {}
    runner_status = run.get("runner_status", run.get("status"))
    checks = {
        "runner_terminal": runner_status in {"completed", "stopped"},
        "project_graph_completed": project.get("status") == "graph_completed",
        "project_identity_matches": project.get("project_id") == project_id,
        "graph_id_present": isinstance(project.get("graph_id"), str)
        and bool(project["graph_id"].strip()),
        "zep_batch_id_present": isinstance(project.get("zep_batch_id"), str)
        and bool(project["zep_batch_id"].strip()),
    }
    return {
        "status": "ready" if all(checks.values()) else "not_ready",
        "checks": checks,
    }


__all__ = ["inspect_config", "inspect_simulation"]
