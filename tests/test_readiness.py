import json

from ashare_ai_agent.readiness import inspect_config, inspect_simulation


def write_config(tmp_path, **overrides):
    values = {
        "FLASK_HOST": "127.0.0.1",
        "FLASK_PORT": "5001",
        "LLM_API_KEY": "provider-secret",
        "LLM_BASE_URL": "https://api.example.test/v1",
        "LLM_MODEL_NAME": "model-name",
        "ZEP_API_KEY": "zep-secret",
    }
    values.update(overrides)
    path = tmp_path / ".env"
    path.write_text(
        "\n".join(f"{key}={value}" for key, value in values.items()) + "\n",
        encoding="utf-8",
    )
    return path


def test_missing_config_is_not_checked_without_exposing_path_or_values(tmp_path):
    result = inspect_config(tmp_path / "missing.env")

    assert result["status"] == "not_ready"
    assert result["provider_connectivity_verified"] is False
    assert result["checks"]["config_file"] == "missing"
    assert "missing.env" not in json.dumps(result)


def test_valid_config_is_presence_only_and_does_not_mutate_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "outside-secret")
    path = write_config(tmp_path)

    result = inspect_config(path)

    assert result["status"] == "ready_presence_only"
    assert result["provider_connectivity_verified"] is False
    assert result["checks"]["LLM_API_KEY"] == "present"
    assert result["checks"]["ZEP_API_KEY"] == "present"
    assert "provider-secret" not in json.dumps(result)
    assert "zep-secret" not in json.dumps(result)


def test_missing_and_placeholder_fields_are_not_ready(tmp_path):
    path = write_config(tmp_path, LLM_API_KEY="replace_me", ZEP_API_KEY="")

    result = inspect_config(path)

    assert result["status"] == "not_ready"
    assert result["checks"]["LLM_API_KEY"] == "placeholder"
    assert result["checks"]["ZEP_API_KEY"] == "missing"
    assert "replace_me" not in json.dumps(result)


def test_non_https_llm_url_is_not_ready(tmp_path):
    result = inspect_config(write_config(tmp_path, LLM_BASE_URL="http://api.example.test/v1"))

    assert result["status"] == "not_ready"
    assert result["checks"]["LLM_BASE_URL"] == "unsafe_scheme"


def test_non_loopback_flask_host_is_not_ready(tmp_path):
    result = inspect_config(write_config(tmp_path, FLASK_HOST="0.0.0.0"))

    assert result["status"] == "not_ready"
    assert result["checks"]["FLASK_HOST"] == "not_loopback"


def test_simulation_readiness_is_not_ready_until_all_gates_pass():
    ready = inspect_simulation(
        {"runner_status": "completed"},
        {
            "project_id": "proj-1",
            "status": "graph_completed",
            "graph_id": "graph-1",
            "zep_batch_id": "batch-1",
        },
        project_id="proj-1",
    )
    incomplete = inspect_simulation(
        {"runner_status": "running"},
        {"project_id": "proj-1", "status": "graph_building"},
        project_id="proj-1",
    )

    assert ready["status"] == "ready"
    assert ready["checks"] == {
        "runner_terminal": True,
        "project_graph_completed": True,
        "project_identity_matches": True,
        "graph_id_present": True,
        "zep_batch_id_present": True,
    }
    assert incomplete["status"] == "not_ready"
    assert incomplete["checks"]["runner_terminal"] is False
    assert incomplete["checks"]["project_graph_completed"] is False
