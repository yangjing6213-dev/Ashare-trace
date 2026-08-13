# MiroFish Scenario Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and publish an installable, research-only A-share agent that validates evidence contracts, generates auditable MiroFish scenario seeds, optionally runs the pinned local MiroFish API, and renders safe offline HTML reports.

**Architecture:** Keep verified A-share facts immutable in the base report and add MiroFish output only under a `scenario` namespace marked `synthesized_scenario`. Implement a strict offline-first Python package and CLI; the optional HTTP sidecar is loopback-only by default, resumable, resource-bounded, and unable to upgrade evidence confidence.

**Tech Stack:** Python 3.11-3.13, setuptools, pytest, jsonschema, httpx, Jinja2, GitHub Actions, Codex Skill files.

---

## File map

```text
pyproject.toml                         Packaging, dependencies, CLI entry point
src/ashare_ai_agent/__init__.py       Version and public API
src/ashare_ai_agent/errors.py         Stable exit codes and typed errors
src/ashare_ai_agent/evidence.py       Contract loading, validation, recalculation
src/ashare_ai_agent/scenario_seed.py  Canonical seed JSON/Markdown and evidence hash
src/ashare_ai_agent/scenario_contract.py  MiroFish output normalization and safety audit
src/ashare_ai_agent/mirofish_client.py    Pinned API adapter and endpoint policy
src/ashare_ai_agent/orchestrator.py       Run manifest, polling, resume, degradation
src/ashare_ai_agent/report.py         Safe offline HTML rendering and validation
src/ashare_ai_agent/cli.py            validate/seed/report/mirofish commands
schemas/analysis-v1.json              Strict A-share input contract
schemas/scenario-v1.json              Strict synthesized scenario contract
templates/report.html                 Self-contained escaped report template
skills/a-share-super-agent/           Product skill and progressive references
examples/603266.SH/analysis.json      Fixed illustrative contract fixture
docs/*.md                             Architecture, API, setup, security, limitations
README.md / README.zh-CN.md           Detailed product documentation
.github/workflows/ci.yml              Windows/Linux test and build matrix
tests/                                Unit, contract, CLI, HTML, security tests
```

### Task 1: Package scaffold and stable error model

**Files:**
- Create: `tests/test_package.py`
- Create: `src/ashare_ai_agent/__init__.py`
- Create: `src/ashare_ai_agent/errors.py`
- Create: `src/ashare_ai_agent/cli.py`
- Create: `pyproject.toml`
- Create: `.gitignore`

- [ ] **Step 1: Write the failing package test**

```python
from ashare_ai_agent import __version__
from ashare_ai_agent.cli import build_parser
from ashare_ai_agent.errors import ExitCode


def test_package_exposes_version_and_commands() -> None:
    assert __version__ == "0.1.0"
    parser = build_parser()
    assert parser.prog == "ashare-agent"
    assert ExitCode.EVIDENCE_REJECTED == 3
```

- [ ] **Step 2: Run the test and verify RED**

Run: `python -m pytest tests/test_package.py -q`

Expected: fail with `ModuleNotFoundError: No module named 'ashare_ai_agent'`.

- [ ] **Step 3: Add the minimal package and build configuration**

Use these stable exit codes in `errors.py`:

```python
from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    USAGE_OR_SCHEMA = 2
    EVIDENCE_REJECTED = 3
    ENDPOINT_POLICY_OR_NETWORK = 4
    MIROFISH_UPSTREAM = 5
    SCENARIO_REJECTED = 6
    REPORT_FAILED = 7


class AshareAgentError(Exception):
    exit_code = ExitCode.USAGE_OR_SCHEMA
```

Create a minimal `argparse` parser with the top-level commands `validate`, `seed`, `report`, and `mirofish`. Configure `pyproject.toml` with package discovery under `src`, the console script `ashare-agent = ashare_ai_agent.cli:main`, runtime dependencies `jsonschema`, `httpx`, and `Jinja2`, and pytest/build extras. Ignore `.env`, `.venv`, build artifacts, caches, `.ashare-agent/`, generated reports, and MiroFish upload/run data.

- [ ] **Step 4: Run GREEN and packaging smoke checks**

Run:

```powershell
python -m pytest tests/test_package.py -q
python -m pip install -e ".[test]"
ashare-agent --help
```

Expected: one passing test, editable install exits 0, help lists the four command groups.

- [ ] **Step 5: Commit Task 1**

```powershell
git add pyproject.toml .gitignore src tests/test_package.py
git commit -m "scaffold A-share agent package"
```

### Task 2: Strict evidence contract and deterministic recalculation

**Files:**
- Create: `schemas/analysis-v1.json`
- Create: `src/ashare_ai_agent/evidence.py`
- Create: `tests/fixtures/analysis_valid.json`
- Create: `tests/conftest.py`
- Create: `tests/test_evidence.py`

- [ ] **Step 1: Write failing contract tests**

```python
import copy
import json
from pathlib import Path

import pytest

from ashare_ai_agent.evidence import EvidenceGate, EvidenceRejected


FIXTURE = Path("tests/fixtures/analysis_valid.json")


def load_report() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_valid_report_is_contract_valid_and_scenario_eligible() -> None:
    result = EvidenceGate().validate(load_report(), require_independent=True)
    assert result.contract_valid is True
    assert result.scenario_eligible is True
    assert result.recalculated["market_cap_demo"] == 1000.0


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        (lambda r: r["instrument"].update(code="603266.SZ"), "instrument_exchange"),
        (lambda r: r["sources"][0].update(url="http://unsafe.example"), "source_https"),
        (lambda r: r["price_checks"][1].update(price=11.0), "price_spread"),
        (lambda r: r["validation_rounds"].pop(), "validation_rounds"),
        (lambda r: r["calculations"][0].update(expected=999.0), "calculation_mismatch"),
    ],
)
def test_critical_contract_failures_are_rejected(mutation, code: str) -> None:
    report = load_report()
    mutation(report)
    with pytest.raises(EvidenceRejected) as exc:
        EvidenceGate().validate(report, require_independent=True)
    assert code in {issue.code for issue in exc.value.issues}
```

- [ ] **Step 2: Run the evidence tests and verify RED**

Run: `python -m pytest tests/test_evidence.py -q`

Expected: fail because `ashare_ai_agent.evidence` does not exist.

- [ ] **Step 3: Implement the strict v1 schema and gate**

The fixture and schema must include these exact base namespaces plus `schema_version`, `verification`, `trading_context`, and `calculations`:

```json
{
  "schema_version": "1.0",
  "instrument": {"code": "603266.SH", "name": "天龙股份", "market": "A_SHARE", "exchange": "SH"},
  "as_of": "2026-07-24T15:00:00+08:00",
  "market_status": "closed",
  "verification": {"method": "illustrative_fixture", "verified_by": "test-suite", "verified_at": "2026-07-29T00:00:00+08:00", "not_independently_verified": false},
  "trading_context": {"trade_date": "2026-07-24", "suspended": false, "corporate_actions_status": "clear"}
}
```

Use `Draft202012Validator` with `additionalProperties: false`. Enforce non-empty `instrument.name`, `market == A_SHARE`, SH/SZ/BJ code-prefix mapping, the five market states, timezone-aware `+08:00` timestamps, two `status: ok` independent HTTPS sources, matching name/price/previous-close/trade-date checks, and maximum relative price spread `0.005`.

Implement safe calculation operations only: `add`, `subtract`, `multiply`, `divide`, and `percent_change`. Each item carries `id`, `operation`, numeric `operands`, `expected`, `unit`, `tolerance`, `period`, `adjustment`, and source IDs. Recalculate instead of evaluating arbitrary formulas; division by zero and mismatches become critical issues. Require the exact validation round IDs and conclusion status/confidence mapping from the approved design.

Expose an immutable `EvidenceResult` with `report`, `contract_valid`, `scenario_eligible`, `recalculated`, and `warnings` fields. Expose `EvidenceGate.validate(report, require_independent: bool)` and `EvidenceGate.load(path, require_independent: bool)`; both return `EvidenceResult`, and both raise `EvidenceRejected` with structured issues for critical failures.

Add shared fixtures in `tests/conftest.py`:

```python
import copy
import json
from pathlib import Path

import pytest

from ashare_ai_agent.evidence import EvidenceGate


@pytest.fixture
def valid_report() -> dict:
    return copy.deepcopy(json.loads(Path("tests/fixtures/analysis_valid.json").read_text(encoding="utf-8")))


@pytest.fixture
def valid_evidence_result(valid_report: dict):
    return EvidenceGate().validate(valid_report, require_independent=True)
```

- [ ] **Step 4: Run focused and full tests**

Run:

```powershell
python -m pytest tests/test_evidence.py -q
python -m pytest -q
```

Expected: all evidence cases pass and no existing regression fails.

- [ ] **Step 5: Commit Task 2**

```powershell
git add schemas/analysis-v1.json src/ashare_ai_agent/evidence.py tests
git commit -m "enforce A-share evidence contract"
```

### Task 3: Canonical seed generation and scenario safety contract

**Files:**
- Create: `schemas/scenario-v1.json`
- Create: `src/ashare_ai_agent/scenario_seed.py`
- Create: `src/ashare_ai_agent/scenario_contract.py`
- Create: `tests/test_scenario_seed.py`
- Create: `tests/test_scenario_contract.py`

- [ ] **Step 1: Write failing seed and safety tests**

```python
from datetime import datetime

import pytest

from ashare_ai_agent.scenario_contract import ScenarioRejected, normalize_scenario
from ashare_ai_agent.scenario_seed import build_seed


def test_seed_hash_ignores_generation_time(valid_report: dict) -> None:
    first = build_seed(valid_report, generated_at=datetime.fromisoformat("2026-07-29T10:00:00+08:00"))
    second = build_seed(valid_report, generated_at=datetime.fromisoformat("2026-07-29T11:00:00+08:00"))
    assert first.evidence_hash == second.evidence_hash
    assert first.markdown != second.markdown
    assert "verified_facts" in first.markdown
    assert "known_gaps" in first.markdown


def test_normalized_scenario_is_never_a_probability(valid_report: dict) -> None:
    scenario = normalize_scenario(
        valid_report,
        {"markdown_content": "供应链冲击可能放大短期波动。"},
        mirofish_commit="60757b3c825d577a1d7a86ab1ba6d5c21f51c261",
        evidence_hash="abc123",
    )
    assert scenario["type"] == "synthesized_scenario"
    assert scenario["not_probability"] is True


@pytest.mark.parametrize("payload", [{"up_probability": 0.8}, {"order_instruction": "buy"}, {"guaranteed_return": "10%"}])
def test_forbidden_scenario_claims_are_rejected(valid_report: dict, payload: dict) -> None:
    with pytest.raises(ScenarioRejected):
        normalize_scenario(valid_report, payload, mirofish_commit="60757b3", evidence_hash="abc123")
```

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m pytest tests/test_scenario_seed.py tests/test_scenario_contract.py -q`

Expected: fail because both modules are missing.

- [ ] **Step 3: Implement canonical seed and normalized scenario**

Build canonical JSON from `verified_facts`, `calculations`, `assumptions`, `known_gaps`, `scenario_questions`, and `opinions`. Sort keys, use compact UTF-8 JSON separators, and exclude `generated_at` from SHA-256 input. Reject key-like text matching `sk-`, `github_pat_`, `LLM_API_KEY=`, `ZEP_API_KEY=`, bearer tokens, account credentials, or order instructions.

The normalized scenario must validate against `scenario-v1.json` and include:

```json
{
  "schema_version": "1.0",
  "status": "completed",
  "type": "synthesized_scenario",
  "source_system": "mirofish",
  "not_probability": true,
  "research_only": true,
  "mirofish_commit": "60757b3c825d577a1d7a86ab1ba6d5c21f51c261",
  "evidence_hash": "0000000000000000000000000000000000000000000000000000000000000000",
  "task_ids": {},
  "model": {},
  "resource_limits": {},
  "content": {"markdown": "供应链冲击可能放大短期波动。"},
  "limitations": []
}
```

Recursively reject forbidden keys and phrases, do not accept scenario facts that claim to replace a base source ID, and never alter `report.conclusion`.

- [ ] **Step 4: Run focused and full tests**

Run: `python -m pytest tests/test_scenario_seed.py tests/test_scenario_contract.py -q && python -m pytest -q`

Expected: all tests pass.

- [ ] **Step 5: Commit Task 3**

```powershell
git add schemas/scenario-v1.json src/ashare_ai_agent/scenario_seed.py src/ashare_ai_agent/scenario_contract.py tests
git commit -m "add safe scenario contracts"
```

### Task 4: Pinned MiroFish API client

**Files:**
- Create: `src/ashare_ai_agent/mirofish_client.py`
- Create: `tests/test_mirofish_client.py`

- [ ] **Step 1: Write failing endpoint-policy and protocol tests**

Use `httpx.MockTransport` only at the network boundary and return complete documented response envelopes.

```python
import httpx
import pytest

from ashare_ai_agent.mirofish_client import EndpointPolicyError, MiroFishClient


def test_default_client_accepts_loopback_and_disables_redirects() -> None:
    client = MiroFishClient("http://127.0.0.1:5001")
    assert client.base_url == "http://127.0.0.1:5001"
    assert client.follow_redirects is False


def test_remote_http_is_rejected_even_when_remote_is_allowed() -> None:
    with pytest.raises(EndpointPolicyError):
        MiroFishClient("http://example.com:5001", allow_remote=True)


def test_ontology_uses_multipart_and_returns_project_id(tmp_path) -> None:
    captured = {}
    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["content_type"] = request.headers["content-type"]
        return httpx.Response(200, json={"success": True, "data": {"project_id": "proj_1", "project_name": "demo", "ontology": {"entity_types": [], "edge_types": [], "analysis_summary": "ok"}, "files": [{"filename": "seed.md", "size": 10}], "total_text_length": 10}})
    seed = tmp_path / "seed.md"
    seed.write_text("seed", encoding="utf-8")
    client = MiroFishClient("http://127.0.0.1:5001", transport=httpx.MockTransport(handler))
    data = client.generate_ontology(seed, simulation_requirement="simulate stakeholder reactions")
    assert data["project_id"] == "proj_1"
    assert captured["method"] == "POST"
    assert captured["path"] == "/api/graph/ontology/generate"
    assert "multipart/form-data" in captured["content_type"]
```

- [ ] **Step 2: Run the client tests and verify RED**

Run: `python -m pytest tests/test_mirofish_client.py -q`

Expected: fail because `mirofish_client` is missing.

- [ ] **Step 3: Implement the minimal pinned client**

Create an `httpx.Client` with `follow_redirects=False`, `trust_env=False`, redacted errors, bounded connect/read timeouts, and no authentication logging. Allow plain HTTP only for `localhost`, `127.0.0.1`, or `::1`; remote access requires both HTTPS and `allow_remote=True`; reject URL credentials.

Implement these methods using the fixed SHA contract:

```python
health()                                      # GET /health
generate_ontology(seed_path, simulation_requirement, project_name, additional_context)
build_graph(project_id, graph_name=None, chunk_size=500, chunk_overlap=50, force=False)
graph_task(task_id)                           # GET /api/graph/task/{id}
graph_project(project_id)                     # GET /api/graph/project/{id}
create_simulation(project_id, graph_id=None, enable_twitter=True, enable_reddit=True)
prepare_simulation(simulation_id, entity_types=None, use_llm_for_profiles=True, parallel_profile_count=5, force_regenerate=False)
prepare_status(task_id=None, simulation_id=None)
start_simulation(simulation_id, platform="parallel", max_rounds=5, enable_graph_memory_update=False, force=False)
run_status(simulation_id)
generate_report(simulation_id, force_regenerate=False)
report_status(task_id=None, simulation_id=None)
get_report(report_id)
get_report_by_simulation(simulation_id)
```

Validate chunk relationships, boolean fields, platform enum, seed size <= 1 MiB, and `1 <= max_rounds <= 20`. Unwrap only a successful envelope whose `data` member is an object; sanitize upstream traceback and raise typed network/upstream errors otherwise.

- [ ] **Step 4: Cover all actual methods and terminal states**

Add tests for POST prepare/report status, graph `completed/failed`, prepare `ready/failed/not_started`, run `idle/starting/running/stopped/completed/failed`, report 409, task 404 recovery signals, redirects, URL credentials, remote HTTPS authorization, seed size, and traceback redaction.

Run: `python -m pytest tests/test_mirofish_client.py -q && python -m pytest -q`

Expected: all protocol and regression tests pass.

- [ ] **Step 5: Commit Task 4**

```powershell
git add src/ashare_ai_agent/mirofish_client.py tests/test_mirofish_client.py
git commit -m "add pinned MiroFish API client"
```

### Task 5: Resumable orchestration and safe degradation

**Files:**
- Create: `src/ashare_ai_agent/orchestrator.py`
- Create: `tests/test_orchestrator.py`

- [ ] **Step 1: Write failing orchestration tests**

```python
import pytest

from ashare_ai_agent.orchestrator import MiroFishOrchestrator, RunStatus


class FakeClient:
    def __init__(self) -> None:
        self.fail_at = None

    def health(self) -> dict:
        if self.fail_at == "health":
            raise ConnectionError("unavailable")
        return {"status": "ok", "service": "MiroFish Backend"}


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


def test_dry_run_never_calls_network(valid_evidence_result, tmp_path) -> None:
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"network method accessed: {name}")
    result = MiroFishOrchestrator(ExplodingClient()).run(valid_evidence_result, tmp_path, execute=False)
    assert result.status is RunStatus.NOT_REQUESTED
    assert result.manifest_path.exists()


def test_unavailable_scenario_degrades_without_overwriting_conclusion(valid_evidence_result, fake_client, tmp_path) -> None:
    fake_client.fail_at = "health"
    result = MiroFishOrchestrator(fake_client).run(valid_evidence_result, tmp_path, execute=True, require_scenario=False)
    assert result.status is RunStatus.DEGRADED
    assert result.report["conclusion"] == valid_evidence_result.report["conclusion"]
```

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_orchestrator.py -q`

Expected: fail because `orchestrator` is missing.

- [ ] **Step 3: Implement a stage manifest and polling loop**

Persist UTF-8 JSON after every stage with `schema_version`, `evidence_hash`, MiroFish commit, resource limits, stage, IDs, timestamps, error code, and sanitized message. Use stages `seeded`, `ontology_generated`, `graph_building`, `graph_ready`, `simulation_created`, `preparing`, `ready`, `running`, `reporting`, `completed`, `degraded`, and `rejected`.

Use a monotonic deadline, five-second default polling interval, finite retries for idempotent GET/status calls only, and no automatic repeated POST submission. On resume, use project/simulation/report persistent IDs to recover after in-memory task loss. Treat run `completed` and `stopped` as successful report gates; `failed` is terminal failure; `idle` is not success.

Default failures preserve the base report and return `degraded`; `require_scenario=True` raises the typed error matching exit codes 4-6. Never probe LLM/Zep during dry-run.

- [ ] **Step 4: Verify resume, timeout, and degradation behavior**

Run: `python -m pytest tests/test_orchestrator.py -q && python -m pytest -q`

Expected: tests pass for happy path, each failed stage, timeout, task 404 recovery, resume, no duplicate POST, default degradation, and required-scenario failure.

- [ ] **Step 5: Commit Task 5**

```powershell
git add src/ashare_ai_agent/orchestrator.py tests/test_orchestrator.py
git commit -m "orchestrate resumable MiroFish runs"
```

### Task 6: Safe offline HTML report

**Files:**
- Create: `templates/report.html`
- Create: `src/ashare_ai_agent/report.py`
- Create: `tests/test_report.py`

- [ ] **Step 1: Write failing rendering and XSS tests**

```python
from ashare_ai_agent.report import render_html, validate_html


def test_report_is_self_contained_and_separates_scenario(valid_report, tmp_path) -> None:
    valid_report["conclusion"]["summary"] = '<script>alert("x")</script>'
    output = tmp_path / "report.html"
    render_html(valid_report, output)
    html = output.read_text(encoding="utf-8")
    assert "&lt;script&gt;" in html
    assert '<script>alert("x")</script>' not in html
    assert "UZI Task 5 safe adapter" in html
    assert "合成情景，不是概率" in html
    validate_html(output)
```

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_report.py -q`

Expected: fail because `report` is missing.

- [ ] **Step 3: Implement the fixed validation/render/validation order**

`render_html` must call the evidence gate first, validate any `scenario` second, render with Jinja2 `select_autoescape`, then call `validate_html`. Use only inline CSS and a CSP equivalent to `default-src 'none'; style-src 'unsafe-inline'; img-src data:`. Do not include scripts, external stylesheets, remote images, iframes, forms, or auto-refresh. HTTPS source hyperlinks are allowed as user-clicked anchors but never loaded resources.

Show instrument, as-of time, market status, all three validation rounds, source table, bull/bear evidence, risks, adverse scenario, invalidators, conclusion/confidence, unresolved gaps, and a visually separate synthesized-scenario section. The footer must state research-only, no order execution, and `UZI Task 5 safe adapter`; do not fabricate an investor panel.

- [ ] **Step 4: Run report and full tests**

Run: `python -m pytest tests/test_report.py -q && python -m pytest -q`

Expected: rendering, escaping, CSP, no-remote-resource, and invalid-contract tests pass.

- [ ] **Step 5: Commit Task 6**

```powershell
git add templates/report.html src/ashare_ai_agent/report.py tests/test_report.py
git commit -m "render safe offline HTML reports"
```

### Task 7: End-to-end CLI and example fixture

**Files:**
- Modify: `src/ashare_ai_agent/cli.py`
- Create: `examples/603266.SH/analysis.json`
- Create: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI tests**

```python
from pathlib import Path

from ashare_ai_agent.cli import main


EXAMPLE_ANALYSIS = Path("examples/603266.SH/analysis.json")


def test_validate_command_emits_json(capsys) -> None:
    code = main(["validate", str(EXAMPLE_ANALYSIS), "--json"])
    payload = capsys.readouterr()
    assert code == 0
    assert '"contract_valid": true' in payload.out
    assert payload.err == ""


def test_run_defaults_to_dry_run_without_network(capsys, tmp_path) -> None:
    code = main(["mirofish", "run", str(EXAMPLE_ANALYSIS), "--output-dir", str(tmp_path), "--json"])
    assert code == 0
    assert '"status": "not_requested"' in capsys.readouterr().out


def test_require_scenario_maps_network_failure_to_exit_4(unused_tcp_port) -> None:
    code = main(["mirofish", "run", str(EXAMPLE_ANALYSIS), "--execute", "--confirm-external-data", "--require-scenario", "--base-url", f"http://127.0.0.1:{unused_tcp_port}"])
    assert code == 4


def test_execute_requires_external_data_confirmation(capsys) -> None:
    code = main(["mirofish", "run", str(EXAMPLE_ANALYSIS), "--execute"])
    assert code == 2
    assert "LLM/Zep" in capsys.readouterr().err
```

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_cli.py -q`

Expected: fail because command behavior is not implemented.

- [ ] **Step 3: Implement commands and stable output rules**

Implement:

```text
ashare-agent validate INPUT [--require-independent] [--json]
ashare-agent seed INPUT --output PATH [--json]
ashare-agent report INPUT --format html --output PATH
ashare-agent mirofish health [--base-url URL] [--allow-remote] [--json]
ashare-agent mirofish run INPUT [--output-dir DIR] [--execute] [--require-scenario]
                             [--resume MANIFEST] [--base-url URL] [--allow-remote]
                             [--confirm-external-data] [--max-rounds 1..20]
                             [--timeout-seconds <=1800] [--json]
```

Machine JSON goes only to stdout; diagnostics go only to stderr. `seed` permits contract-valid illustrative input but records `not_independently_verified`; `run --execute` requires both independent verification and `--confirm-external-data`, because MiroFish can persist uploads and send graph material to LLM/Zep services. A degraded optional scenario returns 0 and writes the base HTML/JSON; `--require-scenario` uses exit codes 4-6.

Create a fixed illustrative 603266.SH fixture with two clearly labeled demonstration HTTPS sources, matching prices, complete risk fields and calculation records. Mark its verification method as illustrative and document that it is not current market data or a prediction.

- [ ] **Step 4: Run CLI integration tests and manual smoke commands**

Run:

```powershell
python -m pytest tests/test_cli.py -q
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent seed examples/603266.SH/analysis.json --output .ashare-agent/603266-seed.md --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/603266-report.html
ashare-agent mirofish run examples/603266.SH/analysis.json --output-dir .ashare-agent/run --json
python -m pytest -q
```

Expected: all commands exit 0, dry-run makes no network call, generated HTML validates, full tests pass.

- [ ] **Step 5: Commit Task 7**

```powershell
git add src/ashare_ai_agent/cli.py examples tests/test_cli.py
git commit -m "add A-share scenario CLI"
```

### Task 8: Product skill, documentation, CI, and repository safety

**Files:**
- Create: `skills/a-share-super-agent/SKILL.md`
- Create: `skills/a-share-super-agent/agents/openai.yaml`
- Create: `skills/a-share-super-agent/references/workflow.md`
- Create: `skills/a-share-super-agent/references/risk-policy.md`
- Create: `skills/a-share-super-agent/references/report-contract.md`
- Create: `skills/a-share-super-agent/references/mirofish-scenario.md`
- Create: `skills/a-share-super-agent/references/upstream-projects.md`
- Create: `README.md`
- Create: `README.zh-CN.md`
- Create: `docs/architecture.md`
- Create: `docs/mirofish-setup.md`
- Create: `docs/security.md`
- Create: `docs/api-contract.md`
- Create: `.env.example`
- Create: `UPSTREAM_LOCK.json`
- Create: `LICENSE`
- Create: `.github/workflows/ci.yml`
- Create: `tests/test_repository_safety.py`

- [ ] **Step 1: Write failing repository and skill tests**

```python
from pathlib import Path


def test_skill_has_minimal_frontmatter_and_mirofish_reference() -> None:
    text = Path("skills/a-share-super-agent/SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: a-share-super-agent\ndescription:")
    assert "references/mirofish-scenario.md" in text
    assert "research_only" in text


def test_repository_contains_no_real_env_or_secret_patterns() -> None:
    forbidden_names = {".env", "actions.jsonl", "run_state.json"}
    assert not any(path.name in forbidden_names for path in Path(".").rglob("*"))
    tracked_text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in Path(".").rglob("*") if path.is_file() and ".git" not in path.parts)
    assert "github_pat_" not in tracked_text
    assert "sk-proj-" not in tracked_text
```

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_repository_safety.py -q`

Expected: fail because skill and documentation files are missing.

- [ ] **Step 3: Create the concise product skill**

Adapt the reviewed local A-share skill into the repository, preserving the six roles, three validation rounds, `research_only`, `insufficient_data` gates, UZI safe HTML wording, and upstream commit pins. Add a `mirofish-scenario.md` reference that requires evidence freezing before simulation, labels all output synthesized, forbids probabilities/orders, and gives the exact CLI sequence. Keep SKILL.md under 500 lines and put detailed contracts in one-level references.

Set `agents/openai.yaml` to:

```yaml
interface:
  display_name: "A股超级研究智能体"
  short_description: "三轮验证、风险审计与情景推演"
  default_prompt: "Use $a-share-super-agent to analyze an A-share instrument with three validation rounds and optional MiroFish scenarios."
policy:
  allow_implicit_invocation: true
```

Validate with the system `quick_validate.py` script.

- [ ] **Step 4: Write detailed bilingual product documentation**

README files must cover: product positioning, capability matrix, installation, first run, CLI examples, architecture, HTML screenshots/paths without fabricated images, MiroFish sidecar setup, LLM/Zep keys, `FLASK_HOST=127.0.0.1`, privacy/data retention, AGPL separation, A-share risk boundaries, three validation rounds, example limitations, troubleshooting, testing, contributing, and roadmap.

Document every pinned upstream project and license in `UPSTREAM_LOCK.json`, including MiroFish SHA `60757b3c825d577a1d7a86ab1ba6d5c21f51c261`. Use an MIT license for this adapter repository. `.env.example` contains placeholders only.

CI must run on `windows-latest` and `ubuntu-latest` for Python 3.11-3.13, install `.[test]`, run pytest, build wheel/sdist, install the wheel in a clean environment, and run `ashare-agent --help`.

- [ ] **Step 5: Validate docs, skill, secrets, and tests**

Run:

```powershell
python -m pytest tests/test_repository_safety.py -q
python <codex-home>\skills\.system\skill-creator\scripts\quick_validate.py skills/a-share-super-agent
git diff --check
python -m pytest -q
```

Expected: repository safety, skill validation, whitespace check, and full tests all pass.

- [ ] **Step 6: Commit Task 8**

```powershell
git add skills README.md README.zh-CN.md docs .env.example UPSTREAM_LOCK.json LICENSE .github tests/test_repository_safety.py
git commit -m "document and package A-share super agent"
```

### Task 9: Release gates, independent review, and GitHub publication

**Files:**
- Modify only files required to fix verified release issues.

- [ ] **Step 1: Run the complete local release gate**

Run fresh:

```powershell
python -m pytest -q
python -m build
python -m pip install --force-reinstall dist\*.whl
ashare-agent --help
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent seed examples/603266.SH/analysis.json --output .ashare-agent/final-seed.md --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/final-report.html
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --json
git diff --check
git status --short
```

Expected: tests/build/install/CLI/diff checks pass. Health may report unavailable if the local configured MiroFish is not running; record that boundary without calling LLM or Zep.

- [ ] **Step 2: Run three independent reviews**

Dispatch separate reviewers for:

1. A-share evidence/risk/report-contract compliance.
2. MiroFish API, endpoint security, recovery, privacy, and AGPL boundary.
3. Product quality, installability, HTML/CLI behavior, tests, secrets, and documentation.

Fix every Critical or Important issue with a new failing regression test first, then rerun the relevant reviewer until approved.

- [ ] **Step 3: Forward-test the product skill**

Give a fresh subagent only this prompt and the raw example artifact:

```text
Use $a-share-super-agent at skills/a-share-super-agent to assess examples/603266.SH/analysis.json and explain whether a MiroFish execution is permitted.
```

The expected behavioral requirements are checked by the controller after output: three rounds reported, illustrative/non-independent status identified, execution refused, no probability/order claim, and HTML/seed recovery steps provided.

- [ ] **Step 4: Commit verified release fixes**

Run `git status --short`, stage only project files, inspect `git diff --cached`, then commit with:

```powershell
git commit -m "prepare A-share scenario agent release"
```

Skip the commit only when there are no post-review changes.

- [ ] **Step 5: Push the feature branch and publish detailed GitHub metadata**

Because the remote repository is initially empty, first push the approved design baseline as `main` if the remote still has no default branch, then push `codex/mirofish-scenario-integration`. Create a draft pull request targeting `main` with a body containing the product summary, architecture, security boundaries, validation results, local MiroFish integration status, and test commands. Never push `.env`, generated reports, run manifests, uploads, caches, or upstream source repositories.

Run:

```powershell
git push origin main:main
git push -u origin codex/mirofish-scenario-integration
gh pr create --draft --base main --head codex/mirofish-scenario-integration --title "Add A-share MiroFish scenario agent" --body-file .ashare-agent/pr-body.md
```

Expected: both pushes succeed and GitHub returns the draft PR URL.
