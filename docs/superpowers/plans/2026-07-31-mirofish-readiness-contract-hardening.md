# MiroFish Readiness and Scenario Contract Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the three remaining MiroFish specification gaps without weakening the immutable A-share evidence or `research_only` boundaries.

**Architecture:** Extend the adapter at three existing seams. The CLI will report liveness, local configuration presence, and optional simulation readiness as separate states; the orchestrator will proactively re-read the simulation and project before report submission; and the scenario contract will require four machine-readable mechanism/trigger/invalidator lists in addition to Markdown. The pinned sidecar exposes no safe no-side-effect LLM/Zep capability probe, so local configuration readiness must explicitly remain a presence check and must never be described as provider connectivity.

**Tech Stack:** Python 3.11+, `httpx`, `jsonschema`, `pytest`, packaged JSON Schema, existing `ashare-agent` CLI.

---

### Task 1: Machine-enforced scenario reasoning fields

**Files:**
- Modify: `src/ashare_ai_agent/schemas/scenario-v1.json`
- Modify: `schemas/scenario-v1.json`
- Modify: `src/ashare_ai_agent/scenario_contract.py`
- Modify: `src/ashare_ai_agent/scenario_seed.py`
- Modify: `tests/test_scenario_contract.py`
- Modify: `tests/test_scenario_seed.py`
- Modify: `tests/test_repository_safety.py`

- [ ] **Step 1: Write failing contract tests**

Add tests which pass a structured `raw_output["content"]` containing `markdown`, `supporting_mechanisms`, `opposing_mechanisms`, `observable_triggers`, and `invalidation_conditions`, and assert all five values survive normalization. Add one parameterized rejection test which removes each list or supplies an empty/non-string item. Add a seed test asserting the prompt names all four required lists.

```python
def valid_scenario_content():
    return {
        "markdown": "A bounded pathway with explicit counterforces.",
        "supporting_mechanisms": ["Demand remains resilient."],
        "opposing_mechanisms": ["Input costs rise."],
        "observable_triggers": ["A filed quarterly report confirms demand."],
        "invalidation_conditions": ["The cited demand evidence reverses."],
    }
```

- [ ] **Step 2: Run focused tests and verify RED**

Run: `python -m pytest tests/test_scenario_contract.py tests/test_scenario_seed.py tests/test_repository_safety.py -q`

Expected: FAIL because the schema and normalizer currently retain only `content.markdown` and the seed does not require the four lists.

- [ ] **Step 3: Implement the minimum strict content contract**

Change both schema copies so `content.required` contains all five fields. Each mechanism/trigger/invalidator is a unique non-empty array of nonblank strings with at least one item. In `scenario_contract.py`, accept only the structured `raw_output.content` object and copy the five validated fields; do not infer lists from free-form prose. Continue rejecting base-fact overrides, credentials, probabilities, orders, and unsafe narrative at any depth.

```python
_SCENARIO_LIST_FIELDS = (
    "supporting_mechanisms",
    "opposing_mechanisms",
    "observable_triggers",
    "invalidation_conditions",
)
```

Extend `_render_markdown()` in `scenario_seed.py` with an exact output contract that requires a JSON-like structured content object with the five names. Do not ask MiroFish for probabilities, scores, target prices, recommendations, or orders.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_scenario_contract.py tests/test_scenario_seed.py tests/test_repository_safety.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the isolated task**

```powershell
git add src/ashare_ai_agent/schemas/scenario-v1.json schemas/scenario-v1.json src/ashare_ai_agent/scenario_contract.py src/ashare_ai_agent/scenario_seed.py tests/test_scenario_contract.py tests/test_scenario_seed.py tests/test_repository_safety.py
git commit -m "feat: require auditable scenario mechanisms"
```

### Task 2: Proactive report-readiness barrier

**Files:**
- Modify: `src/ashare_ai_agent/orchestrator.py`
- Modify: `tests/test_orchestrator.py`
- Modify: `docs/mirofish-setup.md`

- [ ] **Step 1: Write failing report-barrier tests**

Add independent tests where `_poll_run` reaches `completed` but, immediately before report submission, one of these conditions is returned: runner becomes `running`; project becomes `graph_building`; project returns another `graph_id`; project omits `zep_batch_id`. Assert the run degrades or fails according to `require_scenario`, `generate_report` is never called, and the base analysis remains unchanged. Add a passing test for `runner_status=stopped`, `status=graph_completed`, matching `graph_id`, and nonblank `zep_batch_id`.

- [ ] **Step 2: Run focused tests and verify RED**

Run: `python -m pytest tests/test_orchestrator.py -q`

Expected: FAIL because the orchestrator currently submits `generate_report` immediately after `_poll_run`.

- [ ] **Step 3: Implement `_assert_report_readiness`**

Immediately before `_start_submission(..., "generate_report")`, re-read `run_status` and `graph_project` through the existing retry/deadline helpers. Require a `completed` or `stopped` runner, project status exactly `graph_completed`, the same project/graph identifiers as the manifest, and a nonblank persisted Zep batch identifier. Treat HTTP 409 or a failed gate as a non-retryable upstream readiness error; never resubmit blindly.

```python
def _assert_report_readiness(self, manifest, deadline, retries):
    run = self._read("run_status", deadline, retries, manifest["simulation_id"])
    project = self._read("graph_project", deadline, retries, manifest["project_id"])
    # validate terminal runner, graph_completed, matching graph_id, zep_batch_id
```

Document why `graph_completed` is the pinned sidecar's durable post-ingestion state: it is persisted only after the Zep batch wait completes.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_orchestrator.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the isolated task**

```powershell
git add src/ashare_ai_agent/orchestrator.py tests/test_orchestrator.py docs/mirofish-setup.md
git commit -m "fix: enforce report readiness before submission"
```

### Task 3: Tiered health and readiness output

**Files:**
- Create: `src/ashare_ai_agent/readiness.py`
- Modify: `src/ashare_ai_agent/cli.py`
- Modify: `tests/test_cli.py`
- Create: `tests/test_readiness.py`
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `docs/api-contract.md`
- Modify: `docs/mirofish-setup.md`

- [ ] **Step 1: Write failing readiness tests**

Add tests for a local `.env` fixture which expose only status/reason metadata and never values. Cover missing file, missing required key, placeholder key, non-HTTPS LLM URL, non-loopback Flask host, valid presence-only configuration, and secret redaction. Add CLI tests asserting JSON contains separate `liveness`, `configuration_readiness`, and `simulation_readiness` objects. When no project/simulation IDs are supplied, simulation readiness must be `not_checked`, never `ready`.

- [ ] **Step 2: Run focused tests and verify RED**

Run: `python -m pytest tests/test_readiness.py tests/test_cli.py -q`

Expected: FAIL because `readiness.py` and tiered health output do not exist.

- [ ] **Step 3: Implement local presence checks and tiered output**

Add optional CLI arguments `--config-file`, `--project-id`, and `--simulation-id`. Parse an explicitly supplied dotenv file without importing it into `os.environ`; record only field presence, placeholder rejection, endpoint scheme, and loopback binding. Never return or log any value. Continue calling `/health` for liveness. Only when both IDs are supplied, read the existing project and run status endpoints and report whether their states satisfy current operation gates.

```python
{
    "liveness": {"status": "ready", "service": "MiroFish Backend"},
    "configuration_readiness": {
        "status": "ready_presence_only",
        "provider_connectivity_verified": False,
    },
    "simulation_readiness": {"status": "not_checked"},
}
```

If liveness is unreachable, preserve the public network exit code. If the explicitly supplied local config is unsafe or incomplete, return a nonzero readiness result without pretending that liveness failed. The pinned sidecar has no safe zero-side-effect provider probe; document this limitation instead of making an ontology/graph submission during a health check.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_readiness.py tests/test_cli.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the isolated task**

```powershell
git add src/ashare_ai_agent/readiness.py src/ashare_ai_agent/cli.py tests/test_readiness.py tests/test_cli.py README.md README.zh-CN.md docs/api-contract.md docs/mirofish-setup.md
git commit -m "feat: report tiered MiroFish readiness"
```

### Task 4: Release gates and Skill synchronization

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `pyproject.toml`
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `skills/a-share-super-agent/references/mirofish-scenario.md`
- Modify: `tests/test_package.py`
- Modify: `tests/test_repository_safety.py`

- [ ] **Step 1: Add failing repository tests**

Assert CI invokes the packaged Skill validator, runtime dependencies carry tested minimum versions, Python support is documented as tested on 3.11-3.13, and the Skill reference describes tiered readiness plus the new structured scenario fields.

- [ ] **Step 2: Run focused tests and verify RED**

Run: `python -m pytest tests/test_package.py tests/test_repository_safety.py -q`

Expected: FAIL on the missing CI Skill gate, dependency baselines, and documentation.

- [ ] **Step 3: Make the minimum release updates**

Pin only compatible minimum versions already present in the verified environment, add the Skill validator to CI using the established cross-platform path resolution, and update English/Chinese documentation and the repository Skill copy. Do not claim provider connectivity or a real MiroFish run.

- [ ] **Step 4: Run complete verification**

Run:

```powershell
python -m pytest -q
python -m compileall -q src tests
python -m build
git diff --check
$validator = '<codex-home>\skills\.system\skill-creator\scripts\quick_validate.py'
python -X utf8 $validator skills/a-share-super-agent
```

Expected: all tests pass, build exits 0, diff check is empty, and Skill validation reports valid.

- [ ] **Step 5: Commit the release gate task**

```powershell
git add .github/workflows/ci.yml pyproject.toml README.md README.zh-CN.md skills/a-share-super-agent/references/mirofish-scenario.md tests/test_package.py tests/test_repository_safety.py
git commit -m "chore: enforce MiroFish readiness release gates"
```

### Task 5: Independent specification and quality review

**Files:**
- Review all files changed since the plan baseline commit.

- [ ] **Step 1: Dispatch specification review**

Require a reviewer to compare the implementation with design lines 167-179 and this plan. Any missing readiness distinction, report barrier, or machine-required scenario field is blocking.

- [ ] **Step 2: Fix and re-review specification findings**

Use RED-GREEN tests for every fix and repeat until the specification reviewer approves.

- [ ] **Step 3: Dispatch code-quality and security review**

Require review of secret handling, SSRF/TLS policy, no-side-effect health behavior, manifest immutability, schema parity, docs accuracy, dependency baselines, and regression risk.

- [ ] **Step 4: Fix and re-review quality findings**

Resolve critical and important findings, rerun the complete verification commands, and obtain final approval.
