import copy
import json
import threading
from collections import Counter
from pathlib import Path

import pytest

from ashare_ai_agent.evidence import EvidenceGate, EvidenceRejected, EvidenceResult
from ashare_ai_agent.errors import ExitCode
from ashare_ai_agent.mirofish_client import (
    EndpointPolicyError,
    MiroFishNetworkError,
    MiroFishUpstreamError,
    PINNED_MIROFISH_COMMIT,
)
from ashare_ai_agent.orchestrator import (
    MANIFEST_NAME,
    SEED_NAME,
    MiroFishOrchestrator,
    RunStatus,
)
from ashare_ai_agent.scenario_contract import ScenarioRejected
from ashare_ai_agent.scenario_seed import build_seed


WORK_POSTS = {
    "generate_ontology",
    "build_graph",
    "create_simulation",
    "prepare_simulation",
    "start_simulation",
    "generate_report",
}


def structured_report(markdown="A bounded synthetic pathway.", report_id="report_1"):
    content = {
        "markdown": markdown,
        "supporting_mechanisms": ["Demand remains resilient."],
        "opposing_mechanisms": ["Input costs rise."],
        "observable_triggers": ["A filed report confirms demand."],
        "invalidation_conditions": ["The cited demand evidence reverses."],
    }
    return {
        "report_id": report_id,
        "markdown_content": "```json\n"
        + json.dumps({"content": content}, ensure_ascii=False)
        + "\n```",
    }


@pytest.fixture
def valid_evidence_result(valid_report):
    return EvidenceGate().validate(valid_report, require_independent=True)


class FakeClient:
    def __init__(self, *, fail_at=None, run_status="completed"):
        self.fail_at = fail_at
        self.runner_status = run_status
        self.calls = []
        self.transient = Counter()
        self.missing = set()

    def _call(self, name, result):
        self.calls.append(name)
        if self.transient[name]:
            self.transient[name] -= 1
            raise MiroFishNetworkError("temporary outage")
        if name in self.missing and name not in {"prepare_status", "report_status"}:
            raise MiroFishUpstreamError("task not found", status_code=404)
        if self.fail_at == name:
            raise MiroFishNetworkError("unavailable")
        return result

    def health(self, *args, **kwargs):
        return self._call("health", {"status": "ok", "service": "MiroFish Backend"})

    def generate_ontology(self, *args, **kwargs):
        self.ontology_args = (args, kwargs)
        return self._call("generate_ontology", {"project_id": "proj_1"})

    def build_graph(self, *args, **kwargs):
        return self._call("build_graph", {"task_id": "graph_task_1"})

    def graph_task(self, *args, **kwargs):
        return self._call(
            "graph_task",
            {"status": "completed", "result": {"graph_id": "graph_1"}},
        )

    def graph_project(self, *args, **kwargs):
        return self._call(
            "graph_project",
            {
                "project_id": "proj_1",
                "status": "graph_completed",
                "graph_id": "graph_1",
                "zep_batch_id": "batch_1",
            },
        )

    def create_simulation(self, *args, **kwargs):
        return self._call("create_simulation", {"simulation_id": "sim_1"})

    def prepare_simulation(self, *args, **kwargs):
        return self._call("prepare_simulation", {"task_id": "prepare_task_1"})

    def prepare_status(self, *args, **kwargs):
        if "prepare_status" in self.missing and kwargs.get("task_id"):
            self.calls.append("prepare_status")
            raise MiroFishUpstreamError("task not found", status_code=404)
        return self._call("prepare_status", {"status": "ready", "simulation_id": "sim_1"})

    def start_simulation(self, *args, **kwargs):
        return self._call("start_simulation", {"runner_status": "running"})

    def run_status(self, *args, **kwargs):
        return self._call("run_status", {"runner_status": self.runner_status})

    def generate_report(self, *args, **kwargs):
        return self._call("generate_report", {"task_id": "report_task_1"})

    def report_status(self, *args, **kwargs):
        if "report_status" in self.missing and kwargs.get("task_id"):
            self.calls.append("report_status")
            raise MiroFishUpstreamError("task not found", status_code=404)
        return self._call("report_status", {"status": "completed", "report_id": "report_1"})

    def get_report(self, *args, **kwargs):
        return self._call("get_report", structured_report())

    def get_report_by_simulation(self, *args, **kwargs):
        return self._call(
            "get_report_by_simulation",
            structured_report("A recovered synthetic pathway."),
        )


def orchestrator(client, clock=None):
    clock = clock or [0.0]

    def monotonic():
        return clock[0]

    def sleep(seconds):
        clock[0] += seconds

    class ConfirmedTestOrchestrator(MiroFishOrchestrator):
        def run(self, *args, **kwargs):
            if kwargs.get("execute") is True:
                kwargs.setdefault("confirm_external_data", True)
            return super().run(*args, **kwargs)

    return ConfirmedTestOrchestrator(
        client, sleep=sleep, monotonic=monotonic
    )


def test_dry_run_never_accesses_client_and_writes_seed_manifest(valid_evidence_result, tmp_path):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client attribute accessed: {name}")

    result = orchestrator(ExplodingClient()).run(valid_evidence_result, tmp_path)
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.NOT_REQUESTED
    assert result.report == valid_evidence_result.thaw_report()
    assert (tmp_path / "scenario-seed.md").exists()
    assert manifest["stage"] == "seeded"
    assert manifest["mirofish_commit"] == PINNED_MIROFISH_COMMIT
    assert manifest["evidence_hash"]
    assert manifest["error_code"] is None


def test_execute_requires_library_level_external_data_consent_before_client_access(
    valid_evidence_result, tmp_path
):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client attribute accessed: {name}")

    with pytest.raises(EndpointPolicyError, match="confirm_external_data"):
        MiroFishOrchestrator(ExplodingClient()).run(
            valid_evidence_result,
            tmp_path,
            execute=True,
        )


def test_user_confirmation_cannot_override_snapshot_license(
    valid_evidence_result, tmp_path
):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client accessed: {name}")

    with pytest.raises(EvidenceRejected) as rejected:
        MiroFishOrchestrator(ExplodingClient()).run(
            valid_evidence_result,
            tmp_path,
            execute=True,
            confirm_external_data=True,
            source_snapshot={},
        )

    assert [issue.code for issue in rejected.value.issues] == [
        "external_license_gate"
    ]
    assert not any(tmp_path.iterdir())


def test_seed_is_published_with_same_directory_atomic_replace(
    valid_evidence_result, tmp_path, monkeypatch
):
    replacements = []
    original_replace = Path.replace

    def recording_replace(source, destination):
        replacements.append((source, Path(destination)))
        return original_replace(source, destination)

    monkeypatch.setattr(Path, "replace", recording_replace)

    orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)

    seed_path = tmp_path / SEED_NAME
    seed_replacements = [
        (source, destination)
        for source, destination in replacements
        if destination == seed_path
    ]
    assert len(seed_replacements) == 1
    temporary, destination = seed_replacements[0]
    assert temporary.parent == destination.parent
    assert temporary != destination
    assert not temporary.exists()
    assert destination.is_file()


def test_existing_manifest_lock_refuses_execute_without_client_access(
    valid_evidence_result, tmp_path
):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client attribute accessed: {name}")

    lock_path = tmp_path / f"{MANIFEST_NAME}.lock"
    lock_path.write_text("owned by another process\n", encoding="utf-8")

    with pytest.raises(EndpointPolicyError, match="already locked"):
        orchestrator(ExplodingClient()).run(
            valid_evidence_result,
            tmp_path,
            execute=True,
            confirm_external_data=True,
        )

    assert lock_path.read_text(encoding="utf-8") == "owned by another process\n"


def test_resume_uses_manifest_lock_before_rewriting_even_without_execute(
    valid_evidence_result, tmp_path
):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client attribute accessed: {name}")

    initial = orchestrator(ExplodingClient()).run(
        valid_evidence_result,
        tmp_path,
    )
    manifest_before = initial.manifest_path.read_bytes()
    lock_path = initial.manifest_path.with_name(
        initial.manifest_path.name + ".lock"
    )
    lock_path.write_text("owned by another process\n", encoding="utf-8")

    with pytest.raises(EndpointPolicyError, match="already locked"):
        orchestrator(ExplodingClient()).run(
            valid_evidence_result,
            tmp_path,
            resume=initial.manifest_path,
        )

    assert initial.manifest_path.read_bytes() == manifest_before
    assert lock_path.read_text(encoding="utf-8") == "owned by another process\n"


def test_manifest_lock_is_released_when_execution_degrades(
    valid_evidence_result, tmp_path
):
    result = orchestrator(FakeClient(fail_at="health")).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        confirm_external_data=True,
    )

    assert result.status is RunStatus.DEGRADED
    assert not (tmp_path / f"{MANIFEST_NAME}.lock").exists()


def test_concurrent_execute_has_one_writer_and_second_never_accesses_client(
    valid_evidence_result, tmp_path
):
    entered = threading.Event()
    release = threading.Event()
    first_result = []

    class BlockingClient(FakeClient):
        def health(self, *args, **kwargs):
            entered.set()
            assert release.wait(timeout=5)
            return super().health(*args, **kwargs)

    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"second client attribute accessed: {name}")

    def run_first():
        first_result.append(
            orchestrator(BlockingClient()).run(
                valid_evidence_result,
                tmp_path,
                execute=True,
                confirm_external_data=True,
                poll_interval=0,
            )
        )

    worker = threading.Thread(target=run_first)
    worker.start()
    assert entered.wait(timeout=5)
    try:
        with pytest.raises(EndpointPolicyError, match="already locked"):
            orchestrator(ExplodingClient()).run(
                valid_evidence_result,
                tmp_path,
                execute=True,
                confirm_external_data=True,
            )
    finally:
        release.set()
        worker.join(timeout=5)

    assert not worker.is_alive()
    assert first_result[0].status is RunStatus.COMPLETED
    assert not (tmp_path / f"{MANIFEST_NAME}.lock").exists()


def test_happy_path_is_additive_and_persists_auditable_manifest(valid_evidence_result, tmp_path):
    client = FakeClient()
    original = valid_evidence_result.thaw_report()
    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        poll_interval=0,
        max_rounds=7,
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.COMPLETED
    assert result.report["conclusion"] == original["conclusion"]
    assert result.report["scenario"]["type"] == "synthesized_scenario"
    assert result.report["scenario"]["not_probability"] is True
    assert result.report["scenario"]["research_only"] is True
    assert result.report["scenario"]["content"]["markdown"] == "A bounded synthetic pathway."
    assert client.ontology_args[0][1] == "How would a bounded demand shock propagate?"
    assert manifest["stage"] == "completed"
    assert manifest["resource_limits"]["max_rounds"] == 7
    assert manifest["project_id"] == "proj_1"
    assert manifest["graph_task_id"] == "graph_task_1"
    assert manifest["graph_id"] == "graph_1"
    assert manifest["simulation_id"] == "sim_1"
    assert manifest["prepare_task_id"] == "prepare_task_1"
    assert manifest["report_task_id"] == "report_task_1"
    assert manifest["report_id"] == "report_1"
    assert set(manifest["timestamps"]) >= {
        "seeded", "ontology_generated", "graph_building", "graph_ready",
        "simulation_created", "preparing", "ready", "running", "reporting", "completed",
    }


@pytest.mark.parametrize(
    "stage",
    [
        "health", "generate_ontology", "build_graph", "graph_task",
        "create_simulation", "prepare_simulation", "prepare_status",
        "start_simulation", "run_status", "generate_report", "report_status", "get_report",
    ],
)
def test_each_stage_failure_degrades_and_never_retries_work_posts(
    valid_evidence_result, tmp_path, stage
):
    client = FakeClient(fail_at=stage)
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.DEGRADED
    assert result.report["conclusion"] == valid_evidence_result.thaw_report()["conclusion"]
    assert "scenario" not in result.report
    assert manifest["stage"] == "degraded"
    assert manifest["error_code"]
    assert manifest["recovery_advice"]
    for method in WORK_POSTS:
        assert client.calls.count(method) <= 1


def test_status_calls_retry_but_work_posts_do_not(valid_evidence_result, tmp_path):
    client = FakeClient()
    client.transient["graph_task"] = 2
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=2
    )

    assert result.status is RunStatus.COMPLETED
    assert client.calls.count("graph_task") == 3
    assert all(client.calls.count(method) == 1 for method in WORK_POSTS)


def test_deadline_is_total_and_idle_is_not_success(valid_evidence_result, tmp_path):
    client = FakeClient(run_status="idle")
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, timeout_seconds=2, poll_interval=1, retries=0
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.DEGRADED
    assert result.report == valid_evidence_result.thaw_report()
    assert manifest["error_code"] == "deadline_exceeded"
    assert "generate_report" not in client.calls


def test_expired_deadline_never_accesses_client(valid_evidence_result, tmp_path):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client accessed: {name}")

    now = [-1.0]

    def advancing_monotonic():
        now[0] += 1.0
        return now[0]

    result = MiroFishOrchestrator(
        ExplodingClient(),
        sleep=lambda _: None,
        monotonic=advancing_monotonic,
    ).run(
        valid_evidence_result,
            tmp_path,
            execute=True,
            confirm_external_data=True,
            timeout_seconds=1,
        retries=0,
    )

    assert result.status is RunStatus.DEGRADED
    assert json.loads(result.manifest_path.read_text(encoding="utf-8"))[
        "error_code"
    ] == "deadline_exceeded"


def test_stopped_is_report_gate_but_failed_is_terminal(valid_evidence_result, tmp_path):
    stopped = FakeClient(run_status="stopped")
    assert orchestrator(stopped).run(
        valid_evidence_result, tmp_path / "stopped", execute=True, poll_interval=0
    ).status is RunStatus.COMPLETED
    failed = FakeClient(run_status="failed")
    result = orchestrator(failed).run(
        valid_evidence_result, tmp_path / "failed", execute=True, poll_interval=0
    )
    assert result.status is RunStatus.DEGRADED
    assert result.report == valid_evidence_result.thaw_report()
    assert "generate_report" not in failed.calls


@pytest.mark.parametrize(
    ("failure", "expected_fragment"),
    [
        ("runner_changed", "terminal"),
        ("graph_changed", "graph_completed"),
        ("graph_id_changed", "graph identifier"),
        ("zep_batch_missing", "zep ingestion"),
    ],
)
def test_report_submission_rechecks_terminal_graph_and_zep_readiness(
    valid_evidence_result, tmp_path, failure, expected_fragment
):
    class ReadinessChanged(FakeClient):
        def __init__(self):
            super().__init__()
            self.run_reads = 0

        def run_status(self, *args, **kwargs):
            self.run_reads += 1
            status = (
                "running"
                if failure == "runner_changed" and self.run_reads > 1
                else "completed"
            )
            return self._call("run_status", {"runner_status": status})

        def graph_project(self, *args, **kwargs):
            payload = {
                "project_id": "proj_1",
                "status": "graph_completed",
                "graph_id": "graph_1",
                "zep_batch_id": "batch_1",
            }
            if failure == "graph_changed":
                payload["status"] = "graph_building"
            elif failure == "graph_id_changed":
                payload["graph_id"] = "graph_other"
            elif failure == "zep_batch_missing":
                payload["zep_batch_id"] = None
            return self._call("graph_project", payload)

    client = ReadinessChanged()
    base = valid_evidence_result.thaw_report()

    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        poll_interval=0,
        retries=0,
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.DEGRADED
    assert result.report == base
    assert "generate_report" not in client.calls
    assert manifest["error_code"] == "stage_gate_conflict"
    assert expected_fragment in manifest["message"].casefold()


def test_report_readiness_failure_is_hard_when_scenario_is_required(
    valid_evidence_result, tmp_path
):
    class MissingZepBatch(FakeClient):
        def graph_project(self, *args, **kwargs):
            return self._call(
                "graph_project",
                {
                    "project_id": "proj_1",
                    "status": "graph_completed",
                    "graph_id": "graph_1",
                    "zep_batch_id": None,
                },
            )

    client = MissingZepBatch()

    with pytest.raises(MiroFishUpstreamError) as exc_info:
        orchestrator(client).run(
            valid_evidence_result,
            tmp_path,
            execute=True,
            require_scenario=True,
            poll_interval=0,
            retries=0,
        )

    assert exc_info.value.status_code == 409
    assert "generate_report" not in client.calls


def test_task_404s_recover_by_persistent_resource_ids(valid_evidence_result, tmp_path):
    client = FakeClient()
    client.missing.update({"graph_task", "prepare_status", "report_status"})
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )

    assert result.status is RunStatus.COMPLETED
    assert "graph_project" in client.calls
    assert client.calls.count("prepare_status") == 2
    assert "get_report_by_simulation" in client.calls


def test_409_is_gate_failure_and_not_retried(valid_evidence_result, tmp_path):
    class ConflictClient(FakeClient):
        def generate_report(self, *args, **kwargs):
            self.calls.append("generate_report")
            raise MiroFishUpstreamError("runner still active", status_code=409)

    client = ConflictClient()
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=5
    )
    assert result.status is RunStatus.DEGRADED
    assert client.calls.count("generate_report") == 1


def test_require_scenario_raises_typed_root_cause(valid_evidence_result, tmp_path):
    with pytest.raises(MiroFishNetworkError):
        orchestrator(FakeClient(fail_at="health")).run(
            valid_evidence_result, tmp_path / "network", execute=True,
            require_scenario=True, retries=0,
        )

    class UpstreamClient(FakeClient):
        def health(self, *args, **kwargs):
            raise MiroFishUpstreamError("bad upstream", status_code=500)

    with pytest.raises(MiroFishUpstreamError):
        orchestrator(UpstreamClient()).run(
            valid_evidence_result, tmp_path / "upstream", execute=True,
            require_scenario=True, retries=0,
        )

    class UnsafeReport(FakeClient):
        def get_report(self, *args, **kwargs):
            return {"markdown_content": "Buy now"}

    with pytest.raises(ScenarioRejected):
        orchestrator(UnsafeReport()).run(
            valid_evidence_result, tmp_path / "unsafe", execute=True,
            require_scenario=True, poll_interval=0,
        )


def test_execute_rejects_non_independent_or_ineligible_evidence_before_client_access(
    valid_evidence_result, tmp_path
):
    report = valid_evidence_result.thaw_report()
    ineligible = EvidenceResult(
        report=valid_evidence_result.report,
        contract_valid=True,
        scenario_eligible=False,
        recalculated=valid_evidence_result.recalculated,
        warnings=(),
    )

    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(name)

    result = orchestrator(ExplodingClient()).run(ineligible, tmp_path, execute=True)
    assert result.status is RunStatus.REJECTED
    assert result.report["conclusion"] == report["conclusion"]


def test_execute_rejects_mapping_before_client_access(valid_evidence_result, tmp_path):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(name)

    result = orchestrator(ExplodingClient()).run(
        valid_evidence_result.thaw_report(), tmp_path, execute=True
    )
    assert result.status is RunStatus.REJECTED


def test_resume_uses_ids_and_never_repeats_successful_posts(valid_evidence_result, tmp_path):
    first = FakeClient(fail_at="prepare_status")
    failed = orchestrator(first).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    second = FakeClient()
    resumed = orchestrator(second).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        resume=failed.manifest_path,
        poll_interval=0,
    )

    assert resumed.status is RunStatus.COMPLETED
    assert not ({"generate_ontology", "build_graph", "create_simulation", "prepare_simulation"} & set(second.calls))
    assert second.calls.count("start_simulation") == 1


@pytest.mark.parametrize("field", ["evidence_hash", "mirofish_commit"])
def test_resume_manifest_identity_mismatch_is_rejected(
    valid_evidence_result, tmp_path, field
):
    result = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    manifest[field] = "f" * (64 if field == "evidence_hash" else 40)
    result.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ScenarioRejected):
        orchestrator(FakeClient()).run(
            valid_evidence_result, tmp_path, execute=True,
            require_scenario=True, resume=result.manifest_path,
        )


def test_unknown_errors_are_sanitized_in_manifest(valid_evidence_result, tmp_path):
    secret = "sk-super-secret-value"

    class BrokenClient(FakeClient):
        def health(self, *args, **kwargs):
            raise RuntimeError(f"{secret}\nTraceback: C:/private/service.py")

    result = orchestrator(BrokenClient()).run(
        valid_evidence_result, tmp_path, execute=True, retries=0
    )
    text = result.manifest_path.read_text(encoding="utf-8")
    assert result.status is RunStatus.DEGRADED
    assert secret not in text
    assert "Traceback" not in text
    assert "scenario seed" not in text.casefold()


@pytest.mark.parametrize(
    "error",
    [
        MiroFishNetworkError(
            "github_pat_TOPSECRET lowercase traceback: C:/private/network.py"
        ),
        MiroFishUpstreamError(
            "github_pat_TOPSECRET lowercase traceback: C:/private/upstream.py",
            status_code=500,
        ),
    ],
)
def test_typed_error_manifest_message_redacts_github_token_and_lowercase_traceback(
    valid_evidence_result, tmp_path, error
):
    class SecretFailure(FakeClient):
        def health(self, *args, **kwargs):
            raise error

    result = orchestrator(SecretFailure()).run(
        valid_evidence_result, tmp_path, execute=True, retries=0
    )
    manifest_text = result.manifest_path.read_text(encoding="utf-8")

    assert result.status is RunStatus.DEGRADED
    assert "github_pat_TOPSECRET" not in manifest_text
    assert "traceback" not in manifest_text.casefold()
    assert "C:/private" not in manifest_text


def test_graph_id_without_completion_status_never_crosses_graph_gate(
    valid_evidence_result, tmp_path
):
    class MissingGraphStatus(FakeClient):
        def graph_task(self, *args, **kwargs):
            return self._call("graph_task", {"graph_id": "graph_1"})

    client = MissingGraphStatus()
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )

    assert result.status is RunStatus.DEGRADED
    assert "create_simulation" not in client.calls
    assert json.loads(result.manifest_path.read_text(encoding="utf-8"))[
        "error_code"
    ] == "mirofish_upstream"


RESUME_STAGES = [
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
]
STAGE_POST = {
    "ontology_generated": "generate_ontology",
    "graph_building": "build_graph",
    "simulation_created": "create_simulation",
    "preparing": "prepare_simulation",
    "running": "start_simulation",
    "reporting": "generate_report",
}
POST_PROGRESS = {
    "generate_ontology": "ontology_generated",
    "build_graph": "graph_building",
    "create_simulation": "simulation_created",
    "prepare_simulation": "preparing",
    "start_simulation": "running",
    "generate_report": "reporting",
}


def write_coherent_resume(result, stage):
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    index = RESUME_STAGES.index(stage)
    completed = set(RESUME_STAGES[: index + 1])
    manifest["stage"] = stage
    for completed_stage in completed:
        manifest["timestamps"][completed_stage] = "2026-07-29T00:00:00+00:00"
    if "ontology_generated" in completed:
        manifest["project_id"] = "proj_1"
    if "graph_building" in completed:
        manifest["graph_task_id"] = "graph_task_1"
    if "graph_ready" in completed:
        manifest["graph_id"] = "graph_1"
    if "simulation_created" in completed:
        manifest["simulation_id"] = "sim_1"
    if "preparing" in completed:
        manifest["prepare_task_id"] = "prepare_task_1"
    if "reporting" in completed:
        manifest["report_task_id"] = "report_task_1"
    if "completed" in completed:
        manifest["report_id"] = "report_1"
    for post, progress_stage in POST_PROGRESS.items():
        if progress_stage in completed:
            manifest["submissions"][post] = {
                "status": "completed",
                "started_at": "2026-07-29T00:00:00+00:00",
                "completed_at": "2026-07-29T00:00:01+00:00",
            }
    result.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return result.manifest_path, completed


@pytest.mark.parametrize("resume_stage", [None, "running"])
def test_each_execute_and_resume_client_call_receives_remaining_deadline_timeout(
    valid_evidence_result, tmp_path, resume_stage
):
    clock = [0.0]

    class DeadlineRecordingClient:
        def __init__(self):
            self.delegate = FakeClient()
            self.calls = self.delegate.calls
            self.observed = []

        def __getattr__(self, name):
            target = getattr(self.delegate, name)

            def call(*args, **kwargs):
                timeout = kwargs.pop("timeout", None)
                remaining = 1.0 - clock[0]
                self.observed.append((name, timeout, remaining))
                clock[0] += 0.05
                return target(*args, **kwargs)

            return call

    manifest_path = None
    if resume_stage is not None:
        dry = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
        manifest_path, _ = write_coherent_resume(dry, resume_stage)

    client = DeadlineRecordingClient()
    result = orchestrator(client, clock).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        resume=manifest_path,
        timeout_seconds=1,
        poll_interval=0,
        retries=0,
    )

    assert result.status is RunStatus.COMPLETED
    assert client.observed
    assert all(
        timeout is not None and 0 < timeout <= min(1.0, remaining)
        for _, timeout, remaining in client.observed
    )


@pytest.mark.parametrize("resume_stage", RESUME_STAGES)
def test_resume_from_each_coherent_stage_skips_completed_work_posts(
    valid_evidence_result, tmp_path, resume_stage
):
    dry = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    manifest_path, completed = write_coherent_resume(dry, resume_stage)
    client = FakeClient()

    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        resume=manifest_path,
        poll_interval=0,
    )
    final_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.COMPLETED
    for stage, post in STAGE_POST.items():
        if stage in completed:
            assert post not in client.calls
    assert final_manifest["stage"] == "completed"
    assert all(final_manifest[field] for field in (
        "project_id", "graph_task_id", "graph_id", "simulation_id",
        "prepare_task_id", "report_task_id", "report_id",
    ))


@pytest.mark.parametrize(
    ("failed_stage", "downstream"),
    [
        ("graph_task", "create_simulation"),
        ("prepare_status", "start_simulation"),
        ("report_status", "get_report"),
    ],
)
def test_terminal_failed_status_never_crosses_gate(
    valid_evidence_result, tmp_path, failed_stage, downstream
):
    class TerminalFailure(FakeClient):
        def graph_task(self, *args, **kwargs):
            if failed_stage == "graph_task":
                return self._call("graph_task", {"status": "failed"})
            return super().graph_task(*args, **kwargs)

        def prepare_status(self, *args, **kwargs):
            if failed_stage == "prepare_status":
                return self._call("prepare_status", {"status": "failed"})
            return super().prepare_status(*args, **kwargs)

        def report_status(self, *args, **kwargs):
            if failed_stage == "report_status":
                return self._call("report_status", {"status": "failed"})
            return super().report_status(*args, **kwargs)

    client = TerminalFailure()
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0
    )

    assert result.status is RunStatus.DEGRADED
    assert downstream not in client.calls


@pytest.mark.parametrize(
    ("recovery_method", "missing_method"),
    [
        ("graph_project", "graph_task"),
        ("get_report_by_simulation", "report_status"),
    ],
)
def test_404_recovery_failure_degrades(
    valid_evidence_result, tmp_path, recovery_method, missing_method
):
    client = FakeClient(fail_at=recovery_method)
    client.missing.add(missing_method)
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )

    assert result.status is RunStatus.DEGRADED
    assert recovery_method in client.calls


def test_prepare_task_404_then_simulation_fallback_failure_degrades_safely(
    valid_evidence_result, tmp_path
):
    client = FakeClient(fail_at="prepare_status")
    client.missing.add("prepare_status")
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.DEGRADED
    assert result.report == valid_evidence_result.thaw_report()
    assert client.calls.count("prepare_status") == 2
    assert "start_simulation" not in client.calls
    assert manifest["simulation_id"] == "sim_1"
    assert manifest["prepare_task_id"] == "prepare_task_1"
    assert manifest["error_code"] == "mirofish_network"
    assert "traceback" not in manifest["message"].casefold()


@pytest.mark.parametrize(
    ("method", "downstream"),
    [
        ("generate_ontology", "build_graph"),
        ("build_graph", "create_simulation"),
        ("create_simulation", "prepare_simulation"),
    ],
)
def test_missing_required_response_id_degrades_before_downstream_post(
    valid_evidence_result, tmp_path, method, downstream
):
    class MissingIdentifier(FakeClient):
        def _call(self, name, result):
            if name == method:
                self.calls.append(name)
                return {}
            return super()._call(name, result)

    client = MissingIdentifier()
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0
    )

    assert result.status is RunStatus.DEGRADED
    assert downstream not in client.calls


@pytest.mark.parametrize(
    ("method", "downstream"),
    [
        ("graph_task", "create_simulation"),
        ("prepare_status", "start_simulation"),
        ("run_status", "generate_report"),
        ("report_status", "get_report"),
    ],
)
def test_unknown_status_times_out_without_crossing_gate(
    valid_evidence_result, tmp_path, method, downstream
):
    class UnknownStatus(FakeClient):
        def _call(self, name, result):
            if name == method:
                self.calls.append(name)
                field = "runner_status" if name == "run_status" else "status"
                return {field: "mystery"}
            return super()._call(name, result)

    client = UnknownStatus()
    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        timeout_seconds=2,
        poll_interval=1,
        retries=0,
    )

    assert result.status is RunStatus.DEGRADED
    assert downstream not in client.calls


def test_unsafe_report_is_rejected_and_preserves_entire_base_report(
    valid_evidence_result, tmp_path
):
    class UnsafeReport(FakeClient):
        def get_report(self, *args, **kwargs):
            return {"report_id": "report_1", "markdown_content": "Buy now"}

    result = orchestrator(UnsafeReport()).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0
    )

    assert result.status is RunStatus.REJECTED
    assert result.report == valid_evidence_result.thaw_report()
    assert json.loads(result.manifest_path.read_text(encoding="utf-8"))[
        "stage"
    ] == "rejected"


def test_completed_scenario_carries_real_audit_metadata(valid_evidence_result, tmp_path):
    result = orchestrator(FakeClient()).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        max_rounds=9,
        timeout_seconds=90,
        poll_interval=0,
        retries=3,
    )
    scenario = result.report["scenario"]

    assert scenario["evidence_hash"] == build_seed(valid_evidence_result).evidence_hash
    assert scenario["mirofish_commit"] == PINNED_MIROFISH_COMMIT
    assert scenario["task_ids"] == {
        "project": "proj_1",
        "graph_task": "graph_task_1",
        "graph": "graph_1",
        "simulation": "sim_1",
        "prepare_task": "prepare_task_1",
        "report_task": "report_task_1",
        "report": "report_1",
    }
    assert scenario["resource_limits"] == {
        "max_rounds": 9,
        "timeout_seconds": 90,
        "poll_interval_seconds": 0,
        "retries": 3,
    }
    assert scenario["type"] == "synthesized_scenario"
    assert scenario["not_probability"] is True
    assert scenario["research_only"] is True


def test_manifest_is_persisted_before_each_next_external_operation(
    valid_evidence_result, tmp_path
):
    manifest_path = tmp_path / "run-manifest.json"
    expected_stage = {
        "health": "seeded",
        "generate_ontology": "seeded",
        "build_graph": "ontology_generated",
        "graph_task": "graph_building",
        "create_simulation": "graph_ready",
        "prepare_simulation": "simulation_created",
        "prepare_status": "preparing",
        "start_simulation": "ready",
        "run_status": "running",
        "graph_project": {"graph_building", "running"},
        "generate_report": "running",
        "report_status": "reporting",
        "get_report": "reporting",
    }
    expected_id = {
        "build_graph": ("project_id", "proj_1"),
        "graph_task": ("graph_task_id", "graph_task_1"),
        "create_simulation": ("graph_id", "graph_1"),
        "prepare_simulation": ("simulation_id", "sim_1"),
        "prepare_status": ("prepare_task_id", "prepare_task_1"),
        "start_simulation": ("simulation_id", "sim_1"),
        "run_status": ("simulation_id", "sim_1"),
        "generate_report": ("simulation_id", "sim_1"),
        "report_status": ("report_task_id", "report_task_1"),
        "get_report": ("report_id", "report_1"),
    }

    class ManifestObserver(FakeClient):
        def _call(self, name, result):
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            allowed_stages = expected_stage[name]
            if isinstance(allowed_stages, str):
                allowed_stages = {allowed_stages}
            assert manifest["stage"] in allowed_stages
            assert manifest["stage"] in manifest["timestamps"]
            if name in expected_id:
                field, value = expected_id[name]
                assert manifest[field] == value
            return super()._call(name, result)

    assert orchestrator(ManifestObserver()).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0
    ).status is RunStatus.COMPLETED


def test_intermediate_failure_keeps_last_successful_ids_and_timestamps(
    valid_evidence_result, tmp_path
):
    result = orchestrator(FakeClient(fail_at="prepare_status")).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert manifest["stage"] == "degraded"
    assert manifest["project_id"] == "proj_1"
    assert manifest["graph_id"] == "graph_1"
    assert manifest["simulation_id"] == "sim_1"
    assert manifest["prepare_task_id"] == "prepare_task_1"
    assert set(manifest["timestamps"]) >= {
        "ontology_generated", "graph_building", "graph_ready",
        "simulation_created", "preparing", "degraded",
    }


def test_require_scenario_errors_have_stable_exit_codes(valid_evidence_result, tmp_path):
    cases = [
        (FakeClient(fail_at="health"), ExitCode.ENDPOINT_POLICY_OR_NETWORK),
        (FakeClient(run_status="failed"), ExitCode.MIROFISH_UPSTREAM),
    ]
    for index, (client, exit_code) in enumerate(cases):
        with pytest.raises(Exception) as exc_info:
            orchestrator(client).run(
                valid_evidence_result,
                tmp_path / str(index),
                execute=True,
                require_scenario=True,
                poll_interval=0,
                retries=0,
            )
        assert exc_info.value.exit_code == exit_code

    class UnsafeReport(FakeClient):
        def get_report(self, *args, **kwargs):
            return {"markdown_content": "Buy now"}

    with pytest.raises(ScenarioRejected) as exc_info:
        orchestrator(UnsafeReport()).run(
            valid_evidence_result,
            tmp_path / "unsafe",
            execute=True,
            require_scenario=True,
            poll_interval=0,
        )
    assert exc_info.value.exit_code == ExitCode.SCENARIO_REJECTED


def test_default_network_degradation_preserves_entire_base_report(
    valid_evidence_result, tmp_path
):
    result = orchestrator(FakeClient(fail_at="health")).run(
        valid_evidence_result, tmp_path, execute=True, retries=0
    )
    assert result.status is RunStatus.DEGRADED
    assert result.report == valid_evidence_result.thaw_report()


@pytest.mark.parametrize("signal", [KeyboardInterrupt(), SystemExit(7)])
def test_process_control_exceptions_are_never_degraded(
    valid_evidence_result, tmp_path, signal
):
    class Interrupted(FakeClient):
        def health(self, *args, **kwargs):
            raise signal

    with pytest.raises(type(signal)):
        orchestrator(Interrupted()).run(
            valid_evidence_result, tmp_path, execute=True, retries=0
        )
    assert not (tmp_path / f"{MANIFEST_NAME}.lock").exists()


def manifest_for_mutation(valid_evidence_result, tmp_path):
    result = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    return result.manifest_path, json.loads(
        result.manifest_path.read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "bad_timestamps",
    [
        [],
        {"created_at": "not-a-time", "seeded": "2026-07-29T00:00:00+00:00"},
        {"created_at": "2026-07-29T00:00:00+00:00", "seeded": "2026-07-29T00:00:00"},
    ],
)
def test_untrusted_resume_rejects_invalid_timestamp_structures_without_rewriting(
    valid_evidence_result, tmp_path, bad_timestamps
):
    path, manifest = manifest_for_mutation(valid_evidence_result, tmp_path)
    manifest["timestamps"] = bad_timestamps
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected) as exc_info:
        orchestrator(FakeClient()).run(valid_evidence_result, tmp_path, resume=path)

    assert exc_info.value.exit_code == ExitCode.SCENARIO_REJECTED
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "bad_id", [7, "../project", "sk-secret-value", "x" * 129]
)
def test_untrusted_resume_rejects_unsafe_identifiers_without_rewriting(
    valid_evidence_result, tmp_path, bad_id
):
    path, manifest = manifest_for_mutation(valid_evidence_result, tmp_path)
    manifest["project_id"] = bad_id
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected):
        orchestrator(FakeClient()).run(valid_evidence_result, tmp_path, resume=path)

    assert path.read_bytes() == original


@pytest.mark.parametrize("missing", ["created_at", "report_id"])
def test_untrusted_resume_rejects_missing_fixed_manifest_fields(
    valid_evidence_result, tmp_path, missing
):
    path, manifest = manifest_for_mutation(valid_evidence_result, tmp_path)
    if missing == "created_at":
        del manifest["timestamps"][missing]
    else:
        del manifest[missing]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected):
        orchestrator(FakeClient()).run(valid_evidence_result, tmp_path, resume=path)

    assert path.read_bytes() == original


@pytest.mark.parametrize("case", ["gap", "active_mismatch", "missing_prerequisite"])
def test_untrusted_resume_rejects_incoherent_progress_without_rewriting(
    valid_evidence_result, tmp_path, case
):
    path, manifest = manifest_for_mutation(valid_evidence_result, tmp_path)
    stamp = "2026-07-29T00:00:00+00:00"
    if case == "gap":
        manifest.update(stage="graph_ready", project_id="proj_1", graph_id="graph_1")
        manifest["timestamps"].update(graph_ready=stamp)
    elif case == "active_mismatch":
        manifest.update(stage="seeded", project_id="proj_1")
        manifest["timestamps"].update(ontology_generated=stamp)
    else:
        manifest["stage"] = "ontology_generated"
        manifest["timestamps"].update(ontology_generated=stamp)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected):
        orchestrator(FakeClient()).run(valid_evidence_result, tmp_path, resume=path)

    assert path.read_bytes() == original


class SideEffectThenNetworkClient(FakeClient):
    def __init__(self, target):
        super().__init__()
        self.target = target
        self.failed_once = False

    def _submit(self, name, normal):
        if self.target == name and not self.failed_once:
            self.failed_once = True
            self.calls.append(name)
            raise MiroFishNetworkError("response lost after submission")
        return normal()

    def generate_ontology(self, *args, **kwargs):
        return self._submit(
            "generate_ontology",
            lambda: super(SideEffectThenNetworkClient, self).generate_ontology(
                *args, **kwargs
            ),
        )

    def build_graph(self, *args, **kwargs):
        return self._submit(
            "build_graph",
            lambda: super(SideEffectThenNetworkClient, self).build_graph(
                *args, **kwargs
            ),
        )

    def create_simulation(self, *args, **kwargs):
        return self._submit(
            "create_simulation",
            lambda: super(SideEffectThenNetworkClient, self).create_simulation(
                *args, **kwargs
            ),
        )

    def prepare_simulation(self, *args, **kwargs):
        return self._submit(
            "prepare_simulation",
            lambda: super(SideEffectThenNetworkClient, self).prepare_simulation(
                *args, **kwargs
            ),
        )

    def start_simulation(self, *args, **kwargs):
        return self._submit(
            "start_simulation",
            lambda: super(SideEffectThenNetworkClient, self).start_simulation(
                *args, **kwargs
            ),
        )

    def generate_report(self, *args, **kwargs):
        return self._submit(
            "generate_report",
            lambda: super(SideEffectThenNetworkClient, self).generate_report(
                *args, **kwargs
            ),
        )


@pytest.mark.parametrize("post", sorted(WORK_POSTS))
def test_started_post_intent_prevents_blind_resubmission_after_lost_response(
    valid_evidence_result, tmp_path, post
):
    client = SideEffectThenNetworkClient(post)
    first = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    first_manifest = json.loads(first.manifest_path.read_text(encoding="utf-8"))

    assert first.status is RunStatus.DEGRADED
    assert first_manifest["submissions"][post]["status"] == "started"
    assert client.calls.count(post) == 1

    resumed = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        resume=first.manifest_path,
        poll_interval=0,
        retries=0,
    )
    resumed_manifest = json.loads(first.manifest_path.read_text(encoding="utf-8"))

    assert client.calls.count(post) == 1
    if post in {"generate_ontology", "create_simulation"}:
        assert resumed.status is RunStatus.DEGRADED
        assert resumed_manifest["error_code"] == "ambiguous_post"
    else:
        assert resumed.status is RunStatus.COMPLETED


@pytest.mark.parametrize(
    ("project_status", "expected_status"),
    [("building", RunStatus.DEGRADED), ("graph_completed", RunStatus.COMPLETED)],
)
def test_graph_id_only_build_response_requires_project_completion_gate(
    valid_evidence_result, tmp_path, project_status, expected_status
):
    class GraphIdOnly(FakeClient):
        def build_graph(self, *args, **kwargs):
            return self._call("build_graph", {"graph_id": "graph_1"})

        def graph_project(self, *args, **kwargs):
            payload = {"status": project_status, "graph_id": "graph_1"}
            if project_status == "graph_completed":
                payload.update(project_id="proj_1", zep_batch_id="batch_1")
            return self._call(
                "graph_project", payload
            )

    client = GraphIdOnly()
    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        timeout_seconds=2,
        poll_interval=1,
        retries=0,
    )

    assert result.status is expected_status
    assert "graph_project" in client.calls
    assert ("create_simulation" in client.calls) is (
        expected_status is RunStatus.COMPLETED
    )


@pytest.mark.parametrize("require_scenario", [False, True])
def test_deadline_crossed_inside_client_call_cannot_complete_or_continue(
    valid_evidence_result, tmp_path, require_scenario
):
    clock = [0.0]

    class SlowFinalGet(FakeClient):
        def get_report(self, *args, **kwargs):
            self.calls.append("get_report")
            clock[0] = 3.0
            return {"report_id": "report_1", "markdown_content": "Too late."}

    client = SlowFinalGet()
    runner = orchestrator(client, clock)
    if require_scenario:
        with pytest.raises(MiroFishNetworkError) as exc_info:
            runner.run(
                valid_evidence_result,
                tmp_path,
                execute=True,
                require_scenario=True,
                timeout_seconds=2,
                poll_interval=0,
            )
        assert exc_info.value.exit_code == ExitCode.ENDPOINT_POLICY_OR_NETWORK
    else:
        result = runner.run(
            valid_evidence_result,
            tmp_path,
            execute=True,
            timeout_seconds=2,
            poll_interval=0,
        )
        assert result.status is RunStatus.DEGRADED
        assert "scenario" not in result.report


def test_report_id_404_recovers_by_simulation_and_persists_new_id(
    valid_evidence_result, tmp_path
):
    class ReplacedReport(FakeClient):
        def get_report(self, *args, **kwargs):
            self.calls.append("get_report")
            raise MiroFishUpstreamError("report replaced", status_code=404)

        def get_report_by_simulation(self, *args, **kwargs):
            return self._call(
                "get_report_by_simulation",
                structured_report("Recovered report.", report_id="report_2"),
            )

    client = ReplacedReport()
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))

    assert result.status is RunStatus.COMPLETED
    assert "get_report_by_simulation" in client.calls
    assert manifest["report_id"] == "report_2"
    assert manifest["timestamps"]["updated_at"]


def test_async_report_id_waits_while_both_fixed_upstream_reads_are_404(
    valid_evidence_result, tmp_path
):
    class AsyncReport(FakeClient):
        def __init__(self):
            super().__init__()
            self.report_reads = 0

        def generate_report(self, *args, **kwargs):
            return self._call("generate_report", {"report_id": "report_1"})

        def get_report(self, *args, **kwargs):
            self.calls.append("get_report")
            self.report_reads += 1
            if self.report_reads < 3:
                raise MiroFishUpstreamError("report pending", status_code=404)
            return structured_report("Ready later.")

        def get_report_by_simulation(self, *args, **kwargs):
            self.calls.append("get_report_by_simulation")
            raise MiroFishUpstreamError("report pending", status_code=404)

    client = AsyncReport()
    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        poll_interval=1,
        timeout_seconds=10,
        retries=0,
    )

    assert result.status is RunStatus.COMPLETED
    assert client.calls.count("get_report") == 3
    assert client.calls.count("get_report_by_simulation") == 2


def test_report_status_by_simulation_waits_on_fixed_upstream_400(
    valid_evidence_result, tmp_path
):
    class PendingBySimulation(FakeClient):
        def __init__(self):
            super().__init__()
            self.status_reads = 0

        def generate_report(self, *args, **kwargs):
            return self._call("generate_report", {})

        def report_status(self, *args, **kwargs):
            self.calls.append("report_status")
            self.status_reads += 1
            if self.status_reads < 3:
                raise MiroFishUpstreamError("report not ready", status_code=400)
            return {"status": "completed", "report_id": "report_1"}

    client = PendingBySimulation()
    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        poll_interval=1,
        timeout_seconds=10,
        retries=0,
    )

    assert result.status is RunStatus.COMPLETED
    assert client.calls.count("report_status") == 3


def test_report_id_404_and_simulation_fallback_failure_degrades(
    valid_evidence_result, tmp_path
):
    class MissingReport(FakeClient):
        def get_report(self, *args, **kwargs):
            self.calls.append("get_report")
            raise MiroFishUpstreamError("report missing", status_code=404)

        def get_report_by_simulation(self, *args, **kwargs):
            self.calls.append("get_report_by_simulation")
            raise MiroFishNetworkError("fallback unavailable")

    client = MissingReport()
    result = orchestrator(client).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )

    assert result.status is RunStatus.DEGRADED
    assert client.calls[-2:] == ["get_report", "get_report_by_simulation"]


def test_started_simulation_freezes_effective_rounds_across_resume(
    valid_evidence_result, tmp_path
):
    first_client = FakeClient(fail_at="run_status")
    first = orchestrator(first_client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        max_rounds=9,
        poll_interval=0,
        retries=0,
    )
    second_client = FakeClient()
    resumed = orchestrator(second_client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        resume=first.manifest_path,
        poll_interval=0,
        retries=0,
    )
    manifest = json.loads(first.manifest_path.read_text(encoding="utf-8"))

    assert first.status is RunStatus.DEGRADED
    assert resumed.status is RunStatus.COMPLETED
    assert "start_simulation" not in second_client.calls
    assert resumed.report["scenario"]["resource_limits"]["max_rounds"] == 9
    assert manifest["resource_limits"]["max_rounds"] == 9
    assert manifest["attempts"][-1]["requested_resource_limits"]["max_rounds"] == 5


def test_dry_resume_records_attempt_without_changing_effective_limits(
    valid_evidence_result, tmp_path
):
    first = orchestrator(FakeClient()).run(
        valid_evidence_result, tmp_path, max_rounds=9
    )
    resumed = orchestrator(FakeClient()).run(
        valid_evidence_result, tmp_path, resume=first.manifest_path
    )
    manifest = json.loads(resumed.manifest_path.read_text(encoding="utf-8"))

    assert resumed.status is RunStatus.NOT_REQUESTED
    assert manifest["resource_limits"]["max_rounds"] == 9
    assert [
        attempt["requested_resource_limits"]["max_rounds"]
        for attempt in manifest["attempts"]
    ] == [9, 5]


@pytest.mark.parametrize("resume_stage", ["running", "reporting"])
def test_resume_rejects_progress_with_missing_submission_audit_without_rewriting(
    valid_evidence_result, tmp_path, resume_stage
):
    dry = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    path, _ = write_coherent_resume(dry, resume_stage)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["submissions"] = {}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected):
        orchestrator(FakeClient()).run(valid_evidence_result, tmp_path, resume=path)

    assert path.read_bytes() == original


def test_resume_rejects_future_started_submission(valid_evidence_result, tmp_path):
    path, manifest = manifest_for_mutation(valid_evidence_result, tmp_path)
    manifest["submissions"]["start_simulation"] = {
        "status": "started",
        "started_at": "2026-07-29T00:00:00+00:00",
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected):
        orchestrator(FakeClient()).run(valid_evidence_result, tmp_path, resume=path)

    assert path.read_bytes() == original


def test_report_started_at_reporting_is_the_only_post_stage_recovery_exception(
    valid_evidence_result, tmp_path
):
    dry = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    path, _ = write_coherent_resume(dry, "reporting")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["submissions"]["generate_report"] = {
        "status": "started",
        "started_at": "2026-07-29T00:00:00+00:00",
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")
    client = FakeClient()

    result = orchestrator(client).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        resume=path,
        poll_interval=0,
    )

    assert result.status is RunStatus.COMPLETED
    assert "generate_report" not in client.calls


def test_reporting_resume_requires_generate_report_audit_before_client_access(
    valid_evidence_result, tmp_path
):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client accessed: {name}")

    dry = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    path, _ = write_coherent_resume(dry, "reporting")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["submissions"]["generate_report"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ScenarioRejected) as exc_info:
        orchestrator(ExplodingClient()).run(
            valid_evidence_result, tmp_path, resume=path
        )

    assert exc_info.value.exit_code == ExitCode.SCENARIO_REJECTED
    assert path.read_bytes() == original


PREDECESSOR_STAGE = {
    "generate_ontology": "seeded",
    "build_graph": "ontology_generated",
    "create_simulation": "graph_ready",
    "prepare_simulation": "simulation_created",
    "start_simulation": "ready",
    "generate_report": "running",
}


@pytest.mark.parametrize("post", sorted(WORK_POSTS))
def test_completed_submission_without_atomic_progress_is_rejected_without_resubmit(
    valid_evidence_result, tmp_path, post
):
    dry = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    path, _ = write_coherent_resume(dry, PREDECESSOR_STAGE[post])
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["submissions"][post] = {
        "status": "completed",
        "started_at": "2026-07-29T00:00:00+00:00",
        "completed_at": "2026-07-29T00:00:01+00:00",
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")
    original = path.read_bytes()
    client = FakeClient()

    with pytest.raises(ScenarioRejected):
        orchestrator(client).run(
            valid_evidence_result, tmp_path, execute=True, resume=path
        )

    assert client.calls.count(post) == 0
    assert path.read_bytes() == original


def test_completed_submission_and_stage_are_never_written_in_separate_snapshots(
    valid_evidence_result, tmp_path
):
    snapshots = []

    class CapturingOrchestrator(MiroFishOrchestrator):
        def _write_manifest(self, path, manifest):
            snapshots.append(copy.deepcopy(manifest))
            MiroFishOrchestrator._write_manifest(path, manifest)

    result = CapturingOrchestrator(
        FakeClient(), sleep=lambda _: None, monotonic=lambda: 0.0
    ).run(
        valid_evidence_result,
        tmp_path,
        execute=True,
        confirm_external_data=True,
        poll_interval=0,
    )

    assert result.status is RunStatus.COMPLETED
    for snapshot in snapshots:
        for post, stage in POST_PROGRESS.items():
            submission = snapshot.get("submissions", {}).get(post, {})
            if submission.get("status") == "completed":
                assert stage in snapshot["timestamps"]


BAD_RESPONSE_CASES = [
    ("ontology", "../project"),
    ("build_task", "x" * 129),
    ("graph_task", "sk-secret-value"),
    ("graph_project", "github_pat_TOPSECRET"),
    ("create", "../simulation"),
    ("prepare", "x" * 129),
    ("report_post", "sk-report-secret"),
    ("report_status", "github_pat_REPORTSECRET"),
    ("report_by_simulation", "../report"),
]


@pytest.mark.parametrize(("source", "bad_id"), BAD_RESPONSE_CASES)
def test_unsafe_upstream_ids_are_rejected_before_persistence_or_downstream_use(
    valid_evidence_result, tmp_path, source, bad_id
):
    class UnsafeIdClient(FakeClient):
        def generate_ontology(self, *args, **kwargs):
            if source == "ontology":
                return self._call("generate_ontology", {"project_id": bad_id})
            return super().generate_ontology(*args, **kwargs)

        def build_graph(self, *args, **kwargs):
            if source == "build_task":
                return self._call("build_graph", {"task_id": bad_id})
            if source == "graph_project":
                return self._call("build_graph", {"graph_id": "graph_1"})
            return super().build_graph(*args, **kwargs)

        def graph_task(self, *args, **kwargs):
            if source == "graph_task":
                return self._call(
                    "graph_task", {"status": "completed", "graph_id": bad_id}
                )
            return super().graph_task(*args, **kwargs)

        def graph_project(self, *args, **kwargs):
            if source == "graph_project":
                return self._call(
                    "graph_project", {"status": "graph_completed", "graph_id": bad_id}
                )
            return super().graph_project(*args, **kwargs)

        def create_simulation(self, *args, **kwargs):
            if source == "create":
                return self._call("create_simulation", {"simulation_id": bad_id})
            return super().create_simulation(*args, **kwargs)

        def prepare_simulation(self, *args, **kwargs):
            if source == "prepare":
                return self._call("prepare_simulation", {"task_id": bad_id})
            return super().prepare_simulation(*args, **kwargs)

        def generate_report(self, *args, **kwargs):
            if source == "report_post":
                return self._call("generate_report", {"task_id": bad_id})
            if source == "report_by_simulation":
                return self._call("generate_report", {})
            return super().generate_report(*args, **kwargs)

        def report_status(self, *args, **kwargs):
            if source == "report_status":
                return self._call(
                    "report_status", {"status": "completed", "report_id": bad_id}
                )
            if source == "report_by_simulation":
                return self._call("report_status", {"status": "completed"})
            return super().report_status(*args, **kwargs)

        def get_report_by_simulation(self, *args, **kwargs):
            if source == "report_by_simulation":
                return self._call(
                    "get_report_by_simulation",
                    {"report_id": bad_id, "markdown_content": "Unsafe id."},
                )
            return super().get_report_by_simulation(*args, **kwargs)

    result = orchestrator(UnsafeIdClient()).run(
        valid_evidence_result, tmp_path, execute=True, poll_interval=0, retries=0
    )
    manifest_text = result.manifest_path.read_text(encoding="utf-8")

    assert result.status is RunStatus.DEGRADED
    assert bad_id not in manifest_text
    assert json.loads(manifest_text)["error_code"] == "mirofish_upstream"


def test_manifest_schema_is_1_1_and_old_internal_schema_is_rejected(
    valid_evidence_result, tmp_path
):
    result = orchestrator(FakeClient()).run(valid_evidence_result, tmp_path)
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "1.1"

    manifest["schema_version"] = "1.0"
    result.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    original = result.manifest_path.read_bytes()

    with pytest.raises(ScenarioRejected) as exc_info:
        orchestrator(FakeClient()).run(
            valid_evidence_result, tmp_path, resume=result.manifest_path
        )

    assert "manifest_schema" in {issue.code for issue in exc_info.value.issues}
    assert result.manifest_path.read_bytes() == original
