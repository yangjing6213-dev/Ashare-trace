import ipaddress
import json
import math
import re
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from .errors import AshareAgentError, ExitCode


DEFAULT_BASE_URL = "http://127.0.0.1:5001"
PINNED_MIROFISH_COMMIT = "60757b3c825d577a1d7a86ab1ba6d5c21f51c261"
MAX_SEED_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024

_DEFAULT_TIMEOUT = httpx.Timeout(connect=5, read=30, write=30, pool=30)
_SAFE_ID = re.compile(r"[A-Za-z0-9_.-]+\Z")
_CREDENTIAL_ID = re.compile(
    r"(?:\Ask-|bearer|api[-_.]?key|access[-_.]?token|secret[-_.]?key)",
    re.IGNORECASE,
)
_DNS_LABEL = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z"
)
_MAX_UPSTREAM_MESSAGE = 512


class EndpointPolicyError(AshareAgentError):
    exit_code = ExitCode.ENDPOINT_POLICY_OR_NETWORK


class MiroFishNetworkError(AshareAgentError):
    exit_code = ExitCode.ENDPOINT_POLICY_OR_NETWORK


class MiroFishUpstreamError(AshareAgentError):
    exit_code = ExitCode.MIROFISH_UPSTREAM

    def __init__(self, message, *, status_code=None):
        self.status_code = status_code if isinstance(status_code, int) else None
        status = (
            f" (HTTP {self.status_code})" if self.status_code is not None else ""
        )
        super().__init__(f"MiroFish upstream error{status}: {message}")


def _is_valid_host(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass

    if not host.isascii() or len(host) > 253:
        return False
    if "." in host and re.fullmatch(r"[0-9.]+", host):
        return False
    return all(_DNS_LABEL.fullmatch(label) for label in host.split("."))


def _validated_base_url(base_url, allow_remote):
    if not isinstance(allow_remote, bool):
        raise TypeError("allow_remote must be a boolean")
    if not isinstance(base_url, str) or not base_url.strip():
        raise EndpointPolicyError("MiroFish base URL must be a nonblank string")
    if base_url != base_url.strip():
        raise EndpointPolicyError("MiroFish base URL must not contain outer whitespace")
    if any(ord(character) < 32 or ord(character) == 127 for character in base_url):
        raise EndpointPolicyError("MiroFish base URL must not contain control characters")

    try:
        parsed = urlsplit(base_url)
        host = parsed.hostname
        parsed.port
        httpx.URL(base_url)
    except (ValueError, httpx.InvalidURL):
        raise EndpointPolicyError("MiroFish base URL is invalid") from None

    scheme = parsed.scheme.casefold()
    if scheme not in {"http", "https"}:
        raise EndpointPolicyError("MiroFish base URL must use HTTP or HTTPS")
    if not parsed.netloc or not host:
        raise EndpointPolicyError("MiroFish base URL must include a host")
    if any(character.isspace() for character in host):
        raise EndpointPolicyError("MiroFish base URL host must not contain spaces")
    if not _is_valid_host(host):
        raise EndpointPolicyError("MiroFish base URL host is invalid")
    if parsed.username is not None or parsed.password is not None:
        raise EndpointPolicyError("MiroFish base URL must not contain credentials")
    if "?" in base_url or "#" in base_url:
        raise EndpointPolicyError("MiroFish base URL must not contain query or fragment")
    if parsed.path not in {"", "/"}:
        raise EndpointPolicyError("MiroFish base URL must not contain a path")

    host = host.casefold()
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if scheme == "http" and not loopback:
        raise EndpointPolicyError("Plain HTTP is allowed only for loopback MiroFish")
    if not loopback and not allow_remote:
        raise EndpointPolicyError("Remote MiroFish requires allow_remote=True")
    return base_url.rstrip("/")


def _text(value, name):
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    return value


def _nonblank_text(value, name):
    value = _text(value, name)
    if not value.strip():
        raise ValueError(f"{name} must not be blank")
    return value


def _boolean(value, name):
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a boolean")
    return value


def _positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _identifier(value, name):
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if (
        value in {".", ".."}
        or not _SAFE_ID.fullmatch(value)
        or _CREDENTIAL_ID.search(value)
    ):
        raise ValueError(f"{name} is not a safe MiroFish identifier")
    return value


def _path_identifier(value, name):
    return quote(_identifier(value, name), safe="._-")


def _validated_timeout(timeout):
    resolved = _DEFAULT_TIMEOUT if timeout is None else timeout
    if not isinstance(resolved, httpx.Timeout):
        resolved = httpx.Timeout(resolved)
    for value in (
        resolved.connect,
        resolved.read,
        resolved.write,
        resolved.pool,
    ):
        if value is None or not math.isfinite(value) or value <= 0:
            raise ValueError(
                "timeout connect, read, write, and pool must be finite and positive"
            )
    return resolved


def _bounded_timeout(configured, timeout):
    if timeout is None:
        return configured
    requested = _validated_timeout(timeout)
    return httpx.Timeout(
        connect=min(configured.connect, requested.connect),
        read=min(configured.read, requested.read),
        write=min(configured.write, requested.write),
        pool=min(configured.pool, requested.pool),
    )


def _read_response_body(response):
    content_length = response.headers.get("content-length")
    try:
        declared_size = int(content_length) if content_length is not None else None
    except ValueError:
        declared_size = None
    if declared_size is not None and declared_size > MAX_RESPONSE_BYTES:
        raise MiroFishUpstreamError(
            "MiroFish response body exceeds the one MiB limit",
            status_code=response.status_code,
        )

    body = bytearray()
    for chunk in response.iter_bytes():
        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
            raise MiroFishUpstreamError(
                "MiroFish response body exceeds the one MiB limit",
                status_code=response.status_code,
            )
        body.extend(chunk)
    return bytes(body)


def _sanitize_upstream_message(message):
    if not isinstance(message, str):
        return "MiroFish returned an invalid response"

    traceback_start = re.search(r"\btraceback\b", message, re.IGNORECASE)
    if traceback_start:
        message = message[: traceback_start.start()]
    message = re.sub(
        r"\bauthorization\s*:\s*[^;\r\n]+",
        "[REDACTED]",
        message,
        flags=re.IGNORECASE,
    )
    message = re.sub(
        r"\b([A-Za-z][A-Za-z0-9+.-]*://)[^\s/?#]*@",
        r"\1[REDACTED]@",
        message,
        flags=re.IGNORECASE,
    )
    message = re.sub(
        r"\bsk-[A-Za-z0-9._-]{6,}",
        "[REDACTED]",
        message,
        flags=re.IGNORECASE,
    )
    message = re.sub(
        r"\bbearer\s+[A-Za-z0-9._~+/=-]{3,}",
        "[REDACTED]",
        message,
        flags=re.IGNORECASE,
    )
    message = re.sub(
        r"(?<![A-Za-z0-9_.-])(?P<quote>[\"']?)(?:(?=[A-Za-z0-9_.-]*(?:password|token|secret|authorization|api[_.-]?key))[A-Za-z0-9_.-]+|[A-Za-z0-9_.-]*api +key[A-Za-z0-9_.-]*)(?P=quote)\s*[:=]\s*(?:\"(?:\\.|[^\"\\\r\n])*\"|'(?:\\.|[^'\\\r\n])*'|[^\s,;]+)",
        "[REDACTED]",
        message,
        flags=re.IGNORECASE,
    )
    message = " ".join(message.split())
    if not message:
        message = "MiroFish request failed"
    if len(message) > _MAX_UPSTREAM_MESSAGE:
        message = message[: _MAX_UPSTREAM_MESSAGE - 1] + "…"
    return message


def _response_message(payload, default):
    if isinstance(payload, dict):
        for field in ("error", "message"):
            if isinstance(payload.get(field), str):
                return _sanitize_upstream_message(payload[field])
    return default


class MiroFishClient:
    def __init__(
        self,
        base_url=DEFAULT_BASE_URL,
        *,
        allow_remote=False,
        transport=None,
        timeout=None,
    ):
        self.base_url = _validated_base_url(base_url, allow_remote)
        self.follow_redirects = False
        self.trust_env = False
        self._timeout = _validated_timeout(timeout)
        try:
            self._client = httpx.Client(
                base_url=self.base_url,
                follow_redirects=self.follow_redirects,
                trust_env=self.trust_env,
                transport=transport,
                timeout=self._timeout,
            )
        except httpx.InvalidURL:
            raise EndpointPolicyError("MiroFish base URL is invalid") from None

    @property
    def is_closed(self):
        return self._client.is_closed

    def close(self):
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False

    def _request(self, method, path, **kwargs):
        timeout = _bounded_timeout(self._timeout, kwargs.pop("timeout", None))
        try:
            with self._client.stream(
                method,
                path,
                timeout=timeout,
                **kwargs,
            ) as response:
                status_code = response.status_code
                body = _read_response_body(response)
        except httpx.RequestError:
            raise MiroFishNetworkError("Unable to reach MiroFish") from None

        try:
            payload = json.loads(body)
        except ValueError:
            payload = None

        if not 200 <= status_code < 300:
            message = _response_message(payload, "MiroFish request failed")
            raise MiroFishUpstreamError(
                message,
                status_code=status_code,
            )
        if not isinstance(payload, dict):
            raise MiroFishUpstreamError(
                "MiroFish returned invalid JSON",
                status_code=status_code,
            )
        if payload.get("success") is not True:
            message = _response_message(
                payload,
                "MiroFish returned an invalid response envelope",
            )
            raise MiroFishUpstreamError(
                message,
                status_code=status_code,
            )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise MiroFishUpstreamError(
                "MiroFish returned invalid response data",
                status_code=status_code,
            )
        return data

    def health(self, *, timeout=None):
        timeout = _bounded_timeout(self._timeout, timeout)
        try:
            with self._client.stream("GET", "/health", timeout=timeout) as response:
                status_code = response.status_code
                body = _read_response_body(response)
        except httpx.RequestError:
            raise MiroFishNetworkError("Unable to reach MiroFish") from None

        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        if not 200 <= status_code < 300:
            raise MiroFishUpstreamError(
                _response_message(payload, "MiroFish health check failed"),
                status_code=status_code,
            )
        if (
            not isinstance(payload, dict)
            or payload.get("status") != "ok"
            or not isinstance(payload.get("service"), str)
            or not payload["service"].strip()
        ):
            raise MiroFishUpstreamError(
                "MiroFish health check returned an invalid liveness response",
                status_code=status_code,
            )
        return payload

    def generate_ontology(
        self,
        seed_path,
        simulation_requirement,
        project_name="Unnamed Project",
        additional_context="",
        *,
        timeout=None,
    ):
        simulation_requirement = _nonblank_text(
            simulation_requirement,
            "simulation_requirement",
        )
        project_name = _text(project_name, "project_name")
        if not isinstance(additional_context, str):
            raise TypeError("additional_context must be a string")

        seed = Path(seed_path)
        if not seed.exists():
            raise FileNotFoundError(seed)
        if not seed.is_file():
            raise ValueError("seed_path must point to a file")
        if seed.suffix.casefold() not in {".md", ".txt", ".pdf"}:
            raise ValueError("seed_path must be a .md, .txt, or .pdf file")
        if seed.stat().st_size > MAX_SEED_BYTES:
            raise ValueError("seed file exceeds the one MiB limit")

        content_types = {
            ".md": "text/markdown",
            ".txt": "text/plain",
            ".pdf": "application/pdf",
        }
        with seed.open("rb") as seed_file:
            return self._request(
                "POST",
                "/api/graph/ontology/generate",
                data={
                    "simulation_requirement": simulation_requirement,
                    "project_name": project_name,
                    "additional_context": additional_context,
                },
                files={
                    "files": (
                        seed.name,
                        seed_file,
                        content_types[seed.suffix.casefold()],
                    )
                },
                timeout=timeout,
            )

    def build_graph(
        self,
        project_id,
        graph_name=None,
        chunk_size=500,
        chunk_overlap=50,
        force=False,
        *,
        timeout=None,
    ):
        project_id = _identifier(project_id, "project_id")
        chunk_size = _positive_integer(chunk_size, "chunk_size")
        if isinstance(chunk_overlap, bool) or not isinstance(chunk_overlap, int):
            raise TypeError("chunk_overlap must be an integer")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be nonnegative and less than chunk_size")
        force = _boolean(force, "force")
        payload = {
            "project_id": project_id,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "force": force,
        }
        if graph_name is not None:
            payload["graph_name"] = _text(graph_name, "graph_name")
        return self._request(
            "POST", "/api/graph/build", json=payload, timeout=timeout
        )

    def graph_task(self, task_id, *, timeout=None):
        task_id = _path_identifier(task_id, "task_id")
        return self._request(
            "GET", f"/api/graph/task/{task_id}", timeout=timeout
        )

    def graph_project(self, project_id, *, timeout=None):
        project_id = _path_identifier(project_id, "project_id")
        return self._request(
            "GET", f"/api/graph/project/{project_id}", timeout=timeout
        )

    def create_simulation(
        self,
        project_id,
        graph_id=None,
        enable_twitter=True,
        enable_reddit=True,
        *,
        timeout=None,
    ):
        payload = {
            "project_id": _identifier(project_id, "project_id"),
            "enable_twitter": _boolean(enable_twitter, "enable_twitter"),
            "enable_reddit": _boolean(enable_reddit, "enable_reddit"),
        }
        if graph_id is not None:
            payload["graph_id"] = _identifier(graph_id, "graph_id")
        return self._request(
            "POST", "/api/simulation/create", json=payload, timeout=timeout
        )

    def prepare_simulation(
        self,
        simulation_id,
        entity_types=None,
        use_llm_for_profiles=True,
        parallel_profile_count=5,
        force_regenerate=False,
        *,
        timeout=None,
    ):
        payload = {
            "simulation_id": _identifier(simulation_id, "simulation_id"),
            "use_llm_for_profiles": _boolean(
                use_llm_for_profiles,
                "use_llm_for_profiles",
            ),
            "parallel_profile_count": _positive_integer(
                parallel_profile_count,
                "parallel_profile_count",
            ),
            "force_regenerate": _boolean(
                force_regenerate,
                "force_regenerate",
            ),
        }
        if entity_types is not None:
            if not isinstance(entity_types, list):
                raise TypeError("entity_types must be a list")
            checked_types = []
            for entity_type in entity_types:
                checked_types.append(_nonblank_text(entity_type, "entity_type"))
            payload["entity_types"] = checked_types
        return self._request(
            "POST", "/api/simulation/prepare", json=payload, timeout=timeout
        )

    def prepare_status(self, task_id=None, simulation_id=None, *, timeout=None):
        payload = {}
        if task_id is not None:
            payload["task_id"] = _identifier(task_id, "task_id")
        if simulation_id is not None:
            payload["simulation_id"] = _identifier(
                simulation_id,
                "simulation_id",
            )
        if not payload:
            raise ValueError("task_id or simulation_id is required")
        return self._request(
            "POST",
            "/api/simulation/prepare/status",
            json=payload,
            timeout=timeout,
        )

    def start_simulation(
        self,
        simulation_id,
        platform="parallel",
        max_rounds=5,
        enable_graph_memory_update=False,
        force=False,
        *,
        timeout=None,
    ):
        if not isinstance(platform, str):
            raise TypeError("platform must be a string")
        if platform not in {"twitter", "reddit", "parallel"}:
            raise ValueError("platform must be twitter, reddit, or parallel")
        max_rounds = _positive_integer(max_rounds, "max_rounds")
        if max_rounds > 20:
            raise ValueError("max_rounds must not exceed 20")
        payload = {
            "simulation_id": _identifier(simulation_id, "simulation_id"),
            "platform": platform,
            "max_rounds": max_rounds,
            "enable_graph_memory_update": _boolean(
                enable_graph_memory_update,
                "enable_graph_memory_update",
            ),
            "force": _boolean(force, "force"),
        }
        return self._request(
            "POST", "/api/simulation/start", json=payload, timeout=timeout
        )

    def run_status(self, simulation_id, *, timeout=None):
        simulation_id = _path_identifier(simulation_id, "simulation_id")
        return self._request(
            "GET",
            f"/api/simulation/{simulation_id}/run-status",
            timeout=timeout,
        )

    def generate_report(
        self, simulation_id, force_regenerate=False, *, timeout=None
    ):
        payload = {
            "simulation_id": _identifier(simulation_id, "simulation_id"),
            "force_regenerate": _boolean(
                force_regenerate,
                "force_regenerate",
            ),
        }
        return self._request(
            "POST", "/api/report/generate", json=payload, timeout=timeout
        )

    def report_status(self, task_id=None, simulation_id=None, *, timeout=None):
        payload = {}
        if task_id is not None:
            payload["task_id"] = _identifier(task_id, "task_id")
        if simulation_id is not None:
            payload["simulation_id"] = _identifier(
                simulation_id,
                "simulation_id",
            )
        if not payload:
            raise ValueError("task_id or simulation_id is required")
        return self._request(
            "POST",
            "/api/report/generate/status",
            json=payload,
            timeout=timeout,
        )

    def get_report(self, report_id, *, timeout=None):
        report_id = _path_identifier(report_id, "report_id")
        return self._request(
            "GET", f"/api/report/{report_id}", timeout=timeout
        )

    def get_report_by_simulation(self, simulation_id, *, timeout=None):
        simulation_id = _path_identifier(simulation_id, "simulation_id")
        return self._request(
            "GET",
            f"/api/report/by-simulation/{simulation_id}",
            timeout=timeout,
        )
