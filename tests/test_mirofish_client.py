import json
from pathlib import Path

import httpx
import pytest

from ashare_ai_agent.errors import AshareAgentError, ExitCode
from ashare_ai_agent.mirofish_client import (
    DEFAULT_BASE_URL,
    MAX_SEED_BYTES,
    PINNED_MIROFISH_COMMIT,
    EndpointPolicyError,
    MiroFishClient,
    MiroFishNetworkError,
    MiroFishUpstreamError,
)


def json_response(data, status_code=200, headers=None):
    return httpx.Response(status_code, json=data, headers=headers)


def client_for(handler, **kwargs):
    return MiroFishClient(
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def request_json(request):
    return json.loads(request.content.decode("utf-8"))


def no_network(request):
    raise AssertionError(f"unexpected network request: {request.method} {request.url}")


MAX_RESPONSE_BYTES = 1024 * 1024


class ChunkStream(httpx.SyncByteStream):
    def __init__(self, *chunks):
        self.chunks = chunks
        self.chunks_yielded = 0

    def __iter__(self):
        for chunk in self.chunks:
            self.chunks_yielded += 1
            yield chunk


def invoke_response_endpoint(client, endpoint):
    if endpoint == "health":
        return client.health()
    return client.graph_project("proj_1")


def test_pinned_constants_are_exact():
    assert DEFAULT_BASE_URL == "http://127.0.0.1:5001"
    assert PINNED_MIROFISH_COMMIT == "60757b3c825d577a1d7a86ab1ba6d5c21f51c261"
    assert MAX_SEED_BYTES == 1024 * 1024


@pytest.mark.parametrize(
    "base_url",
    [
        DEFAULT_BASE_URL,
        "http://localhost:5001",
        "http://[::1]:5001",
        "https://example.test",
    ],
)
def test_allowed_base_urls(base_url):
    kwargs = {"allow_remote": True} if base_url == "https://example.test" else {}
    with client_for(no_network, base_url=base_url, **kwargs) as client:
        assert client.base_url == base_url


def test_remote_https_requires_explicit_allow_flag():
    with pytest.raises(EndpointPolicyError) as exc_info:
        client_for(no_network, base_url="https://example.test")

    assert exc_info.value.exit_code == ExitCode.ENDPOINT_POLICY_OR_NETWORK
    assert isinstance(exc_info.value, AshareAgentError)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://example.test",
        "http://example.test:5001",
    ],
)
def test_remote_plain_http_is_rejected_even_when_allowed(base_url):
    with pytest.raises(EndpointPolicyError):
        client_for(no_network, base_url=base_url, allow_remote=True)


@pytest.mark.parametrize(
    "base_url",
    [
        "localhost:5001",
        "ftp://localhost",
        "http://user:password@localhost:5001",
        "http://localhost:5001/api",
        "http://localhost:5001/?debug=1",
        "http://localhost:5001?",
        "http://localhost:5001/#frag",
        "http://localhost:5001#",
        "http://localhost:5001//",
        "http://localhost:5001 ",
    ],
)
def test_base_url_rejects_unsafe_components(base_url):
    with pytest.raises(EndpointPolicyError):
        client_for(no_network, base_url=base_url, allow_remote=True)


@pytest.mark.parametrize(
    ("base_url", "allow_remote"),
    [
        (" http://localhost:5001", False),
        ("http://localhost:5001\t", False),
        ("\thttp://localhost:5001", False),
        ("http://local\thost:5001", False),
        ("http://local\nhost:5001", False),
        ("https://example.test\x00", True),
        ("https://example .test", True),
    ],
)
def test_base_url_rejects_whitespace_controls_and_invalid_hosts(
    base_url, allow_remote
):
    with pytest.raises(EndpointPolicyError):
        client_for(
            no_network,
            base_url=base_url,
            allow_remote=allow_remote,
        )


@pytest.mark.parametrize(
    "base_url",
    [
        "https://exa%20mple.test",
        "https://evil\\host.test",
        "https://exa|mple.test",
        "https://exa<mple.test",
        "https://exa>mple.test",
        "https://-bad.example",
        "https://bad-.example",
        "https://bad..example",
        "https://bad_host.example",
        "https://example.test.",
        "https://999.999.999.999",
        f"https://{'a' * 64}.example",
        "https://" + ".".join(["a" * 63] * 4),
    ],
)
def test_base_url_rejects_invalid_ip_and_dns_host_syntax(base_url):
    with pytest.raises(EndpointPolicyError):
        client_for(no_network, base_url=base_url, allow_remote=True)


@pytest.mark.parametrize(
    "base_url",
    [
        "https://alpha-1.example.test",
        "https://192.0.2.1:5443",
        "https://[2001:db8::1]:5443",
    ],
)
def test_base_url_accepts_valid_remote_dns_ipv4_and_ipv6_hosts(base_url):
    with client_for(
        no_network,
        base_url=base_url,
        allow_remote=True,
    ) as client:
        assert client.base_url == base_url


def test_client_configuration_disables_redirects_and_environment():
    custom_timeout = httpx.Timeout(connect=1, read=2, write=3, pool=4)

    with client_for(no_network, timeout=custom_timeout) as client:
        assert client.follow_redirects is False
        assert client.trust_env is False
        assert client._client.follow_redirects is False
        assert client._client.trust_env is False
        assert client._client.timeout == custom_timeout


def test_explicit_none_uses_default_bounded_timeout():
    with client_for(no_network, timeout=None) as client:
        timeout = client._client.timeout
        assert timeout.connect == 5
        assert timeout.read == 30
        assert timeout.write == 30
        assert timeout.pool == 30


@pytest.mark.parametrize("field", ["connect", "read", "write", "pool"])
@pytest.mark.parametrize("bad_value", [None, 0, -1, float("nan"), float("inf")])
def test_timeout_rejects_missing_nonfinite_or_nonpositive_dimension(
    field, bad_value
):
    values = {"connect": 1, "read": 1, "write": 1, "pool": 1}
    values[field] = bad_value

    with pytest.raises(
        ValueError,
        match="timeout connect, read, write, and pool must be finite and positive",
    ):
        client_for(no_network, timeout=httpx.Timeout(**values))


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_scalar_timeout_rejects_nonfinite_or_nonpositive_values(timeout):
    with pytest.raises(ValueError):
        client_for(no_network, timeout=timeout)


def test_per_request_deadline_caps_each_configured_timeout_dimension():
    configured = httpx.Timeout(connect=1, read=3, write=4, pool=5)

    def handler(request):
        assert request.extensions["timeout"] == {
            "connect": 1,
            "read": 2,
            "write": 2,
            "pool": 2,
        }
        return json_response({"status": "ok", "service": "MiroFish Backend"})

    with client_for(handler, timeout=configured) as client:
        client.health(timeout=2)


def test_close_and_context_manager_close_underlying_client():
    client = client_for(no_network)
    assert client.is_closed is False
    client.close()
    assert client.is_closed is True

    with client_for(no_network) as managed:
        assert managed.is_closed is False
    assert managed.is_closed is True


def test_health_uses_special_unwrapped_liveness_response():
    expected = {"status": "ok", "service": "MiroFish Backend"}

    def handler(request):
        assert request.method == "GET"
        assert request.url == httpx.URL(f"{DEFAULT_BASE_URL}/health")
        return json_response(expected)

    with client_for(handler) as client:
        assert client.health() == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "failed", "service": "MiroFish Backend"},
        {"status": "ok"},
        {"status": "ok", "service": ""},
        {"success": True, "data": {"status": "ok"}},
        ["ok"],
    ],
)
def test_health_rejects_non_live_or_invalid_objects(payload):
    with client_for(lambda request: json_response(payload)) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.health()

    assert exc_info.value.status_code == 200


def test_health_rejects_invalid_json():
    response = httpx.Response(
        200,
        content=b"not-json",
        headers={"content-type": "text/plain"},
    )
    with client_for(lambda request: response) as client:
        with pytest.raises(MiroFishUpstreamError):
            client.health()


@pytest.mark.parametrize("endpoint", ["api", "health"])
def test_content_length_over_limit_is_rejected_before_stream_read(endpoint):
    secret = b"sk-never-read-secret"
    stream = ChunkStream(secret)

    def handler(request):
        return httpx.Response(
            200,
            headers={"content-length": str(MAX_RESPONSE_BYTES + 1)},
            stream=stream,
        )

    with client_for(handler) as client:
        with pytest.raises(MiroFishUpstreamError, match="response body exceeds") as exc_info:
            invoke_response_endpoint(client, endpoint)

    assert stream.chunks_yielded == 0
    assert secret.decode() not in str(exc_info.value)


@pytest.mark.parametrize("endpoint", ["api", "health"])
def test_chunked_response_over_limit_is_rejected_before_json_parsing(endpoint):
    stream = ChunkStream(b"x" * MAX_RESPONSE_BYTES, b"secret-overflow-byte")

    def handler(request):
        return httpx.Response(200, stream=stream)

    with client_for(handler) as client:
        with pytest.raises(MiroFishUpstreamError, match="response body exceeds") as exc_info:
            invoke_response_endpoint(client, endpoint)

    assert stream.chunks_yielded == 2
    assert "secret-overflow-byte" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("endpoint", "payload", "expected"),
    [
        (
            "api",
            {"success": True, "data": {"project_id": "proj_1"}},
            {"project_id": "proj_1"},
        ),
        (
            "health",
            {"status": "ok", "service": "MiroFish Backend"},
            {"status": "ok", "service": "MiroFish Backend"},
        ),
    ],
)
def test_response_exactly_at_limit_is_allowed(endpoint, payload, expected):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    body += b" " * (MAX_RESPONSE_BYTES - len(body))

    with client_for(lambda request: httpx.Response(200, content=body)) as client:
        assert invoke_response_endpoint(client, endpoint) == expected


def test_generate_ontology_sends_exact_multipart_request(tmp_path):
    seed = tmp_path / "evidence.md"
    seed.write_text("# Verified evidence\n", encoding="utf-8")
    result_data = {
        "project_id": "proj_1",
        "project_name": "A-share scenario",
        "ontology": {
            "entity_types": [{"name": "Issuer"}],
            "edge_types": [{"name": "SUPPLIES"}],
        },
        "analysis_summary": "Ontology generated.",
        "files": [{"filename": "evidence.md", "size": seed.stat().st_size}],
        "total_text_length": 20,
    }

    def handler(request):
        assert request.method == "POST"
        assert request.url.path == "/api/graph/ontology/generate"
        content_type = request.headers["content-type"]
        assert content_type.startswith("multipart/form-data; boundary=")
        body = request.content
        assert b'name="files"; filename="evidence.md"' in body
        assert b"# Verified evidence" in body
        assert b'name="simulation_requirement"' in body
        assert "模拟产业链冲击".encode() in body
        assert b'name="project_name"' in body
        assert b"A-share scenario" in body
        assert b'name="additional_context"' in body
        assert b"Research only" in body
        return json_response({"success": True, "data": result_data})

    with client_for(handler) as client:
        result = client.generate_ontology(
            seed,
            "模拟产业链冲击",
            project_name="A-share scenario",
            additional_context="Research only",
        )

    assert result == result_data


def test_optional_display_names_may_be_blank(tmp_path):
    seed = tmp_path / "seed.txt"
    seed.write_text("verified evidence", encoding="utf-8")
    requests = []

    def handler(request):
        requests.append(request)
        return json_response({"success": True, "data": {"accepted": True}})

    with client_for(handler) as client:
        client.generate_ontology(seed, "Bounded scenario", project_name="")
        client.build_graph("proj_1", graph_name="")

    assert b'name="project_name"\r\n\r\n\r\n' in requests[0].content
    assert request_json(requests[1])["graph_name"] == ""


@pytest.mark.parametrize("suffix", [".csv", ".docx", ".json", ""])
def test_generate_ontology_rejects_unsupported_extensions(tmp_path, suffix):
    seed = tmp_path / f"seed{suffix}"
    seed.write_bytes(b"safe")
    with client_for(no_network) as client:
        with pytest.raises(ValueError):
            client.generate_ontology(seed, "Run a bounded scenario")


@pytest.mark.parametrize("requirement", ["", " ", "\n\t"])
def test_generate_ontology_rejects_blank_requirement(tmp_path, requirement):
    seed = tmp_path / "seed.md"
    seed.write_bytes(b"safe")
    with client_for(no_network) as client:
        with pytest.raises(ValueError):
            client.generate_ontology(seed, requirement)


def test_generate_ontology_rejects_missing_or_non_file_path(tmp_path):
    missing = tmp_path / "missing.md"
    directory = tmp_path / "directory.md"
    directory.mkdir()
    with client_for(no_network) as client:
        with pytest.raises(FileNotFoundError):
            client.generate_ontology(missing, "Run a bounded scenario")
        with pytest.raises(ValueError):
            client.generate_ontology(directory, "Run a bounded scenario")


def test_generate_ontology_rejects_seed_over_one_mibibyte(tmp_path):
    seed = tmp_path / "seed.pdf"
    seed.write_bytes(b"x" * (MAX_SEED_BYTES + 1))
    with client_for(no_network) as client:
        with pytest.raises(ValueError):
            client.generate_ontology(seed, "Run a bounded scenario")


@pytest.mark.parametrize(
    ("arguments", "error_type"),
    [
        ((Path("seed.md"), 1), TypeError),
        ((Path("seed.md"), "requirement", 1), TypeError),
        ((Path("seed.md"), "requirement", "project", 1), TypeError),
    ],
)
def test_generate_ontology_validates_text_parameter_types(
    tmp_path, arguments, error_type
):
    seed = tmp_path / "seed.md"
    seed.write_bytes(b"safe")
    values = list(arguments)
    values[0] = seed
    with client_for(no_network) as client:
        with pytest.raises(error_type):
            client.generate_ontology(*values)


PROTOCOL_CASES = [
    (
        "build_graph",
        ("proj_1",),
        {},
        "POST",
        "/api/graph/build",
        {
            "project_id": "proj_1",
            "chunk_size": 500,
            "chunk_overlap": 50,
            "force": False,
        },
        {
            "project_id": "proj_1",
            "task_id": "task_graph_1",
            "graph_id": "mirofish_1",
            "message": "Graph build started",
        },
    ),
    (
        "graph_task",
        ("task_graph_1",),
        {},
        "GET",
        "/api/graph/task/task_graph_1",
        None,
        {
            "task_id": "task_graph_1",
            "task_type": "graph_build",
            "status": "completed",
            "progress": 100,
            "message": "Graph complete",
            "result": {"graph_id": "mirofish_1"},
            "error": None,
        },
    ),
    (
        "graph_project",
        ("proj_1",),
        {},
        "GET",
        "/api/graph/project/proj_1",
        None,
        {
            "project_id": "proj_1",
            "name": "Scenario project",
            "status": "graph_completed",
            "graph_id": "mirofish_1",
            "graph_build_task_id": "task_graph_1",
        },
    ),
    (
        "create_simulation",
        ("proj_1",),
        {},
        "POST",
        "/api/simulation/create",
        {
            "project_id": "proj_1",
            "enable_twitter": True,
            "enable_reddit": True,
        },
        {
            "simulation_id": "sim_1",
            "project_id": "proj_1",
            "graph_id": "mirofish_1",
            "status": "created",
            "enable_twitter": True,
            "enable_reddit": True,
            "created_at": "2026-07-29T10:00:00",
        },
    ),
    (
        "prepare_simulation",
        ("sim_1",),
        {},
        "POST",
        "/api/simulation/prepare",
        {
            "simulation_id": "sim_1",
            "use_llm_for_profiles": True,
            "parallel_profile_count": 5,
            "force_regenerate": False,
        },
        {
            "simulation_id": "sim_1",
            "task_id": "task_prepare_1",
            "status": "preparing",
            "message": "Preparation started",
            "already_prepared": False,
        },
    ),
    (
        "prepare_status",
        (),
        {"task_id": "task_prepare_1"},
        "POST",
        "/api/simulation/prepare/status",
        {"task_id": "task_prepare_1"},
        {
            "task_id": "task_prepare_1",
            "status": "completed",
            "progress": 100,
            "message": "Prepared",
            "result": {"simulation_id": "sim_1"},
        },
    ),
    (
        "start_simulation",
        ("sim_1",),
        {},
        "POST",
        "/api/simulation/start",
        {
            "simulation_id": "sim_1",
            "platform": "parallel",
            "max_rounds": 5,
            "enable_graph_memory_update": False,
            "force": False,
        },
        {
            "simulation_id": "sim_1",
            "runner_status": "running",
            "process_pid": 1234,
            "twitter_running": True,
            "reddit_running": True,
            "started_at": "2026-07-29T10:10:00",
            "graph_memory_update_enabled": False,
            "force_restarted": False,
        },
    ),
    (
        "run_status",
        ("sim_1",),
        {},
        "GET",
        "/api/simulation/sim_1/run-status",
        None,
        {
            "simulation_id": "sim_1",
            "runner_status": "completed",
            "current_round": 5,
            "total_rounds": 5,
            "progress_percent": 100,
            "simulated_hours": 5,
            "total_simulation_hours": 5,
            "twitter_running": False,
            "reddit_running": False,
            "twitter_actions_count": 10,
            "reddit_actions_count": 12,
            "total_actions_count": 22,
            "started_at": "2026-07-29T10:10:00",
            "updated_at": "2026-07-29T10:20:00",
        },
    ),
    (
        "generate_report",
        ("sim_1",),
        {},
        "POST",
        "/api/report/generate",
        {"simulation_id": "sim_1", "force_regenerate": False},
        {
            "simulation_id": "sim_1",
            "task_id": "task_report_1",
            "status": "generating",
            "message": "Report generation started",
        },
    ),
    (
        "report_status",
        (),
        {"simulation_id": "sim_1"},
        "POST",
        "/api/report/generate/status",
        {"simulation_id": "sim_1"},
        {
            "simulation_id": "sim_1",
            "report_id": "report_1",
            "status": "completed",
            "progress": 100,
            "message": "Report generated",
            "already_completed": True,
        },
    ),
    (
        "get_report",
        ("report_1",),
        {},
        "GET",
        "/api/report/report_1",
        None,
        {
            "report_id": "report_1",
            "simulation_id": "sim_1",
            "status": "completed",
            "outline": {"sections": ["Summary"]},
            "markdown_content": "# Synthetic scenario",
            "created_at": "2026-07-29T10:20:00",
            "completed_at": "2026-07-29T10:30:00",
        },
    ),
    (
        "get_report_by_simulation",
        ("sim_1",),
        {},
        "GET",
        "/api/report/by-simulation/sim_1",
        None,
        {
            "report_id": "report_1",
            "simulation_id": "sim_1",
            "status": "completed",
            "outline": {"sections": ["Summary"]},
            "markdown_content": "# Synthetic scenario",
            "created_at": "2026-07-29T10:20:00",
            "completed_at": "2026-07-29T10:30:00",
        },
    ),
]


@pytest.mark.parametrize(
    (
        "method_name",
        "args",
        "kwargs",
        "http_method",
        "path",
        "payload",
        "response_data",
    ),
    PROTOCOL_CASES,
)
def test_endpoint_protocols_are_exact(
    method_name,
    args,
    kwargs,
    http_method,
    path,
    payload,
    response_data,
):
    def handler(request):
        assert request.method == http_method
        assert request.url.path == path
        assert request.url.query == b""
        if payload is None:
            assert request.content == b""
        else:
            assert request.headers["content-type"] == "application/json"
            assert request_json(request) == payload
        return json_response({"success": True, "data": response_data})

    with client_for(handler) as client:
        result = getattr(client, method_name)(*args, **kwargs)

    assert result == response_data


def test_optional_protocol_fields_are_included_only_when_supplied():
    expected_requests = [
        (
            "/api/graph/build",
            {
                "project_id": "proj_1",
                "graph_name": "Pinned graph",
                "chunk_size": 300,
                "chunk_overlap": 25,
                "force": True,
            },
        ),
        (
            "/api/simulation/create",
            {
                "project_id": "proj_1",
                "graph_id": "mirofish_1",
                "enable_twitter": False,
                "enable_reddit": True,
            },
        ),
        (
            "/api/simulation/prepare",
            {
                "simulation_id": "sim_1",
                "entity_types": ["Issuer", "Supplier"],
                "use_llm_for_profiles": False,
                "parallel_profile_count": 2,
                "force_regenerate": True,
            },
        ),
        (
            "/api/simulation/prepare/status",
            {"task_id": "task_prepare_1", "simulation_id": "sim_1"},
        ),
        (
            "/api/report/generate/status",
            {"task_id": "task_report_1", "simulation_id": "sim_1"},
        ),
    ]
    index = 0

    def handler(request):
        nonlocal index
        path, payload = expected_requests[index]
        index += 1
        assert request.url.path == path
        assert request_json(request) == payload
        return json_response(
            {"success": True, "data": {"request_number": index}}
        )

    with client_for(handler) as client:
        client.build_graph(
            "proj_1",
            graph_name="Pinned graph",
            chunk_size=300,
            chunk_overlap=25,
            force=True,
        )
        client.create_simulation(
            "proj_1",
            graph_id="mirofish_1",
            enable_twitter=False,
        )
        client.prepare_simulation(
            "sim_1",
            entity_types=["Issuer", "Supplier"],
            use_llm_for_profiles=False,
            parallel_profile_count=2,
            force_regenerate=True,
        )
        client.prepare_status(
            task_id="task_prepare_1", simulation_id="sim_1"
        )
        client.report_status(
            task_id="task_report_1", simulation_id="sim_1"
        )

    assert index == len(expected_requests)


ID_CALLS = [
    lambda client, value: client.build_graph(value),
    lambda client, value: client.graph_task(value),
    lambda client, value: client.graph_project(value),
    lambda client, value: client.create_simulation(value),
    lambda client, value: client.create_simulation("proj_1", graph_id=value),
    lambda client, value: client.prepare_simulation(value),
    lambda client, value: client.prepare_status(task_id=value),
    lambda client, value: client.prepare_status(simulation_id=value),
    lambda client, value: client.start_simulation(value),
    lambda client, value: client.run_status(value),
    lambda client, value: client.generate_report(value),
    lambda client, value: client.report_status(task_id=value),
    lambda client, value: client.report_status(simulation_id=value),
    lambda client, value: client.get_report(value),
    lambda client, value: client.get_report_by_simulation(value),
]


@pytest.mark.parametrize(
    "invalid_id",
    [
        "",
        " ",
        ".",
        "..",
        "a/b",
        "a\\b",
        "a b",
        "a?b",
        "a#b",
        "sk-secret-value",
        "api_key-secret",
    ],
)
@pytest.mark.parametrize("call", ID_CALLS)
def test_all_id_parameters_reject_unsafe_values(call, invalid_id):
    with client_for(no_network) as client:
        with pytest.raises((TypeError, ValueError)):
            call(client, invalid_id)


@pytest.mark.parametrize("call", ID_CALLS)
def test_all_id_parameters_reject_non_strings(call):
    with client_for(no_network) as client:
        with pytest.raises(TypeError):
            call(client, 123)


def test_safe_path_ids_are_preserved_and_url_encoded_as_segments():
    def handler(request):
        assert request.url.path == "/api/graph/task/Az_09-.task"
        return json_response(
            {
                "success": True,
                "data": {
                    "task_id": "Az_09-.task",
                    "status": "completed",
                },
            }
        )

    with client_for(handler) as client:
        assert client.graph_task("Az_09-.task")["status"] == "completed"


@pytest.mark.parametrize(
    ("kwargs", "error_type"),
    [
        ({"graph_name": 1}, TypeError),
        ({"chunk_size": True}, TypeError),
        ({"chunk_size": 0}, ValueError),
        ({"chunk_size": -1}, ValueError),
        ({"chunk_size": 1.5}, TypeError),
        ({"chunk_overlap": True}, TypeError),
        ({"chunk_overlap": -1}, ValueError),
        ({"chunk_overlap": 500}, ValueError),
        ({"chunk_overlap": 501}, ValueError),
        ({"chunk_overlap": 1.5}, TypeError),
        ({"force": 1}, TypeError),
        ({"force": "false"}, TypeError),
    ],
)
def test_build_graph_validates_parameters(kwargs, error_type):
    with client_for(no_network) as client:
        with pytest.raises(error_type):
            client.build_graph("proj_1", **kwargs)


@pytest.mark.parametrize("field", ["enable_twitter", "enable_reddit"])
@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_create_simulation_requires_exact_booleans(field, value):
    with client_for(no_network) as client:
        with pytest.raises(TypeError):
            client.create_simulation("proj_1", **{field: value})


@pytest.mark.parametrize(
    ("kwargs", "error_type"),
    [
        ({"entity_types": "Issuer"}, TypeError),
        ({"entity_types": ("Issuer",)}, TypeError),
        ({"entity_types": [""]}, ValueError),
        ({"entity_types": [" "]}, ValueError),
        ({"entity_types": [1]}, TypeError),
        ({"use_llm_for_profiles": 1}, TypeError),
        ({"force_regenerate": 0}, TypeError),
        ({"parallel_profile_count": True}, TypeError),
        ({"parallel_profile_count": 0}, ValueError),
        ({"parallel_profile_count": -1}, ValueError),
        ({"parallel_profile_count": 1.5}, TypeError),
        ({"parallel_profile_count": "5"}, TypeError),
    ],
)
def test_prepare_simulation_validates_parameters(kwargs, error_type):
    with client_for(no_network) as client:
        with pytest.raises(error_type):
            client.prepare_simulation("sim_1", **kwargs)


@pytest.mark.parametrize("method_name", ["prepare_status", "report_status"])
def test_status_methods_require_at_least_one_identifier(method_name):
    with client_for(no_network) as client:
        with pytest.raises(ValueError):
            getattr(client, method_name)()


@pytest.mark.parametrize(
    ("kwargs", "error_type"),
    [
        ({"platform": ""}, ValueError),
        ({"platform": "both"}, ValueError),
        ({"platform": 1}, TypeError),
        ({"max_rounds": True}, TypeError),
        ({"max_rounds": 0}, ValueError),
        ({"max_rounds": 21}, ValueError),
        ({"max_rounds": -1}, ValueError),
        ({"max_rounds": 5.0}, TypeError),
        ({"max_rounds": "5"}, TypeError),
        ({"enable_graph_memory_update": 0}, TypeError),
        ({"force": 1}, TypeError),
    ],
)
def test_start_simulation_validates_parameters(kwargs, error_type):
    with client_for(no_network) as client:
        with pytest.raises(error_type):
            client.start_simulation("sim_1", **kwargs)


def test_generate_report_requires_exact_boolean():
    with client_for(no_network) as client:
        with pytest.raises(TypeError):
            client.generate_report("sim_1", force_regenerate=1)


@pytest.mark.parametrize("exception_type", [httpx.ConnectError, httpx.ReadTimeout])
def test_network_and_timeout_errors_map_to_exit_four(exception_type):
    def handler(request):
        raise exception_type("Bearer secret-token", request=request)

    with client_for(handler) as client:
        with pytest.raises(MiroFishNetworkError) as exc_info:
            client.health()

    assert exc_info.value.exit_code == ExitCode.ENDPOINT_POLICY_OR_NETWORK
    assert isinstance(exc_info.value, AshareAgentError)
    assert "secret-token" not in str(exc_info.value)


@pytest.mark.parametrize("status_code", [400, 404, 500])
def test_http_errors_preserve_status_code(status_code):
    response = {
        "success": False,
        "error": f"Documented upstream failure {status_code}",
    }
    with client_for(
        lambda request: json_response(response, status_code=status_code)
    ) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_project("proj_1")

    assert exc_info.value.exit_code == ExitCode.MIROFISH_UPSTREAM
    assert exc_info.value.status_code == status_code
    assert isinstance(exc_info.value, AshareAgentError)


def test_generate_report_409_preserves_conflict_for_orchestrator_recovery():
    safe_message = "Simulation or graph ingestion is still active"

    def handler(request):
        assert request.method == "POST"
        assert request.url.path == "/api/report/generate"
        assert request_json(request) == {
            "simulation_id": "sim_1",
            "force_regenerate": False,
        }
        return json_response(
            {"success": False, "error": safe_message},
            status_code=409,
        )

    with client_for(handler) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.generate_report("sim_1")

    assert exc_info.value.status_code == 409
    assert safe_message in str(exc_info.value)


def test_task_404_retains_status_for_orchestrator_recovery():
    with client_for(
        lambda request: json_response(
            {"success": False, "error": "Task not found"},
            status_code=404,
        )
    ) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_task("task_missing")

    assert exc_info.value.status_code == 404


def test_redirect_is_not_followed_and_is_an_upstream_error():
    requests = []

    def handler(request):
        requests.append(request.url)
        return httpx.Response(
            302,
            json={"success": False, "error": "Moved"},
            headers={"location": "https://evil.example/collect"},
        )

    with client_for(handler) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_project("proj_1")

    assert exc_info.value.status_code == 302
    assert requests == [httpx.URL(f"{DEFAULT_BASE_URL}/api/graph/project/proj_1")]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not-json"),
        json_response([]),
        json_response({}),
        json_response({"success": 1, "data": {"project_id": "proj_1"}}),
        json_response({"success": True}),
        json_response({"success": True, "data": []}),
        json_response({"success": False, "error": "Failed"}),
    ],
)
def test_invalid_json_envelopes_and_data_are_upstream_errors(response):
    with client_for(lambda request: response) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_project("proj_1")

    assert exc_info.value.status_code == 200


def test_upstream_errors_remove_tracebacks_and_redact_credentials():
    secret = "sk-" "abcdefghijklmnopqrstuvwxyz123456"
    bearer = "Bearer abcdefghijklmnopqrstuvwxyz"
    api_key = "api_key=very-secret-value"
    response = {
        "success": False,
        "error": (
            f"Provider rejected {secret}; {bearer}; {api_key}\n"
            "Traceback (most recent call last):\n"
            "  File '/srv/app.py', line 1, in handler\n"
        ),
        "traceback": "another private traceback",
    }
    with client_for(
        lambda request: json_response(response, status_code=500)
    ) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.generate_report("sim_1")

    message = str(exc_info.value)
    assert exc_info.value.status_code == 500
    assert "Traceback" not in message
    assert "/srv/app.py" not in message
    assert secret not in message
    assert bearer not in message
    assert "api_key" not in message
    assert "very-secret-value" not in message
    assert "[REDACTED]" in message


def test_upstream_errors_remove_inline_tracebacks_and_environment_api_keys():
    response = {
        "success": False,
        "error": (
            "Provider failed; OPENAI_API_KEY=environment-secret; "
            "Traceback: File '/private/service.py', line 9"
        ),
    }
    with client_for(
        lambda request: json_response(response, status_code=500)
    ) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.generate_report("sim_1")

    message = str(exc_info.value)
    assert "OPENAI_API_KEY" not in message
    assert "environment-secret" not in message
    assert "Traceback" not in message
    assert "/private/service.py" not in message


def test_http_error_redacts_common_credentials_and_generic_uri_userinfo():
    credential_uri = "postgresql://alice:p%40ss@db.example/private"
    public_uri = "postgresql://db.example/public"
    mailto_uri = "mailto:analyst@example.test"
    response = {
        "success": False,
        "error": (
            f"Request to {credential_uri} failed; see {public_uri} and "
            f"{mailto_uri}; password=hunter2; token=opaque-token; "
            "client_secret=client-secret; "
            "Authorization: Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ==; "
            "Authorization: Bearer bearer-secret; "
            "refresh_token=refresh-value; id_token=id-value; "
            "db_password=db-value; consumer_secret=consumer-value; "
            "service.api_key=api-value; "
            "Authorization: ApiKey arbitrary-auth-value; "
            "Authorization: Digest username=\"u\", nonce=\"secret-nonce\", "
            "response=\"secret-response\"; safe tail; "
            "{\"refresh_token\": \"json-refresh-secret\"}; "
            "{'db_password': 'json-db-password'}; "
            r'{"refresh_token": "double-prefix\"double-secret-suffix"}; '
            "escaped double tail; "
            r"{'db_password': 'single-prefix\'single-secret-suffix'}; "
            "escaped single tail; "
            "api key=space-api-secret; "
            "status=visible-value"
        ),
    }
    with client_for(
        lambda request: json_response(response, status_code=500)
    ) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_project("proj_1")

    message = str(exc_info.value)
    for secret in (
        "alice",
        "p%40ss",
        "hunter2",
        "opaque-token",
        "client-secret",
        "QWxhZGRpbjpvcGVuIHNlc2FtZQ==",
        "bearer-secret",
        "refresh-value",
        "id-value",
        "db-value",
        "consumer-value",
        "api-value",
        "ApiKey",
        "arbitrary-auth-value",
        "username=",
        "nonce=",
        "response=",
        "secret-nonce",
        "secret-response",
        "json-refresh-secret",
        "json-db-password",
        "double-prefix",
        "double-secret-suffix",
        "single-prefix",
        "single-secret-suffix",
        "space-api-secret",
    ):
        assert secret not in message
    assert "db.example/private" in message
    assert public_uri in message
    assert mailto_uri in message
    assert "safe tail" in message
    assert "escaped double tail" in message
    assert "escaped single tail" in message
    assert "status=visible-value" in message


def test_failed_envelope_redacts_common_credentials_and_generic_uri_userinfo():
    credential_uri = "redis://cache-user:cache-password@cache.example/0"
    public_uri = "redis://cache.example/1"
    mailto_uri = "mailto:analyst@example.test"
    response = {
        "success": False,
        "error": (
            f"Request to {credential_uri} failed; see {public_uri} and "
            f"{mailto_uri}; password=hunter2; token=opaque-token; "
            "client_secret=client-secret; "
            "Authorization: Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ==; "
            "Authorization: Bearer bearer-secret; "
            "token_cache=cache-token-value; password_hash=hash-value; "
            "mysecret=secret-value; oauth.authorization=oauth-value; "
            "x-api-key=edge-api-value; "
            "Authorization: Custom custom-auth-value; "
            "Authorization: Digest realm='r', nonce='envelope-nonce', "
            "response='envelope-response'; safe tail; "
            "{'refresh_token': 'envelope-refresh-secret'}; "
            "{\"db_password\": \"envelope-db-password\"}; "
            r'{"db_password": "envelope-double-prefix\"envelope-double-suffix"}; '
            "envelope double tail; "
            r"{'refresh_token': 'envelope-single-prefix\'envelope-single-suffix'}; "
            "envelope single tail; "
            "api key : envelope-api-secret; "
            "status=visible-value"
        ),
    }
    with client_for(lambda request: json_response(response)) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_project("proj_1")

    message = str(exc_info.value)
    for secret in (
        "cache-user",
        "cache-password",
        "hunter2",
        "opaque-token",
        "client-secret",
        "QWxhZGRpbjpvcGVuIHNlc2FtZQ==",
        "bearer-secret",
        "cache-token-value",
        "hash-value",
        "secret-value",
        "oauth-value",
        "edge-api-value",
        "Custom",
        "custom-auth-value",
        "realm=",
        "nonce=",
        "response=",
        "envelope-nonce",
        "envelope-response",
        "envelope-refresh-secret",
        "envelope-db-password",
        "envelope-double-prefix",
        "envelope-double-suffix",
        "envelope-single-prefix",
        "envelope-single-suffix",
        "envelope-api-secret",
    ):
        assert secret not in message
    assert "cache.example/0" in message
    assert public_uri in message
    assert mailto_uri in message
    assert "safe tail" in message
    assert "envelope double tail" in message
    assert "envelope single tail" in message
    assert "status=visible-value" in message


def test_upstream_messages_are_truncated():
    response = {"success": False, "error": "x" * 5000}
    with client_for(lambda request: json_response(response)) as client:
        with pytest.raises(MiroFishUpstreamError) as exc_info:
            client.graph_project("proj_1")

    assert len(str(exc_info.value)) < 700


TERMINAL_STATUS_CASES = [
    ("graph_task", ("task_1",), "completed"),
    ("graph_task", ("task_1",), "failed"),
    ("prepare_status", (), "ready"),
    ("prepare_status", (), "completed"),
    ("prepare_status", (), "failed"),
    ("prepare_status", (), "not_started"),
    ("run_status", ("sim_1",), "idle"),
    ("run_status", ("sim_1",), "starting"),
    ("run_status", ("sim_1",), "running"),
    ("run_status", ("sim_1",), "stopped"),
    ("run_status", ("sim_1",), "completed"),
    ("run_status", ("sim_1",), "failed"),
    ("report_status", (), "completed"),
    ("report_status", (), "failed"),
]


@pytest.mark.parametrize(("method_name", "args", "status"), TERMINAL_STATUS_CASES)
def test_terminal_statuses_pass_through_unchanged(method_name, args, status):
    data = {
        "status": status,
        "runner_status": status,
        "task_id": "task_1",
        "simulation_id": "sim_1",
        "progress": 100,
        "message": "Terminal state",
    }
    with client_for(
        lambda request: json_response({"success": True, "data": data})
    ) as client:
        kwargs = {}
        if method_name == "prepare_status":
            kwargs = {"simulation_id": "sim_1"}
        elif method_name == "report_status":
            kwargs = {"task_id": "task_1"}
        result = getattr(client, method_name)(*args, **kwargs)

    assert result == data
    assert result.get("status") == status
    assert result.get("runner_status") == status
