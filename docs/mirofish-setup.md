# Optional MiroFish Sidecar Setup

MiroFish is not required for validation, seed generation, HTML reporting, or a dry run. It is an optional separately installed AGPL-3.0 process used only to produce a labeled `synthesized_scenario` after the base evidence is frozen.

The adapter does not clone, install, configure, or start MiroFish. The commands below are manual operator steps for the separately licensed sidecar; they do not vendor AGPL-3.0 source into this repository.

## Prerequisites

At the reviewed commit, the backend-only path requires Git, Node.js 18 or newer (including npm), Python 3.11 or 3.12, and [uv](https://docs.astral.sh/uv/). Node invokes the pinned root npm script; backend dependency installation itself is performed by uv. Check them before cloning.

Windows PowerShell:

```powershell
git --version
node --version
npm --version
python --version
uv --version
```

Linux:

```bash
git --version
node --version
npm --version
python3 --version
uv --version
```

## Pin the reviewed source

Clone MiroFish outside this repository and check out exactly:

```powershell
git clone https://github.com/666ghj/MiroFish.git ..\MiroFish
git -C ..\MiroFish checkout 60757b3c825d577a1d7a86ab1ba6d5c21f51c261
git -C ..\MiroFish rev-parse HEAD
Set-Location ..\MiroFish
```

Linux:

```bash
git clone https://github.com/666ghj/MiroFish.git ../MiroFish
git -C ../MiroFish checkout 60757b3c825d577a1d7a86ab1ba6d5c21f51c261
git -C ../MiroFish rev-parse HEAD
cd ../MiroFish
```

Confirm that `rev-parse` prints exactly `60757b3c825d577a1d7a86ab1ba6d5c21f51c261`. Review the upstream installation instructions and its AGPL-3.0 obligations before running or modifying the service. Do not copy, vendor, or import its code into this MIT package.

## Pinned sidecar configuration

From the pinned MiroFish repository root, copy its example to an untracked `.env`:

```powershell
Copy-Item .env.example .env
```

```bash
cp .env.example .env
```

Never commit the repository-root `.env`. The reviewed source reads `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL_NAME`, and `ZEP_API_KEY` from that file. Its launcher reads `FLASK_HOST` and `FLASK_PORT`; add those two fields and keep all six aligned:

```dotenv
FLASK_HOST=127.0.0.1
FLASK_PORT=5001
LLM_API_KEY=replace_me
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL_NAME=gpt-4o-mini
ZEP_API_KEY=replace_me
```

This example matches the pinned source's reviewed OpenAI-compatible defaults: obtain the key from your [OpenAI API-key account](https://platform.openai.com/api-keys), use `https://api.openai.com/v1`, and confirm `gpt-4o-mini` availability in the [OpenAI model documentation](https://platform.openai.com/docs/models/gpt-4o-mini). As an optional alternative, the pinned upstream example uses Alibaba Cloud Model Studio: get its key from the [DashScope/Model Studio console](https://bailian.console.aliyun.com/), then use `https://dashscope.aliyuncs.com/compatible-mode/v1` with `qwen-plus`. Do not mix a provider's key, base URL, and model name.

Obtain `ZEP_API_KEY` from the [Zep app](https://app.getzep.com/). LLM and Zep execution can incur material cost and disclose research to external services. Review provider billing, privacy, retention, regional availability, training/data-use, and other terms before adding real keys. Replace placeholders only in the untracked sidecar `.env`. The adapter itself does not need keys for offline commands.

Configuration presence does not prove LLM or Zep authentication, connectivity, model access, billing readiness, or provider health. Treat it only as a local configuration check until a separately authorized live run succeeds.

## Start on loopback

Run these commands from the pinned MiroFish repository root. `setup:backend` runs `uv sync` in the backend and does not install frontend dependencies. This avoids the pinned frontend's stricter Node requirement because the adapter needs only the backend. The second command starts that backend on the configured loopback address.

Windows PowerShell:

```powershell
npm run setup:backend
npm run backend
```

Linux:

```bash
npm run setup:backend
npm run backend
```

Keep that terminal open. In a second terminal, verify that port 5001 is listening only on `127.0.0.1`, then run the adapter health check.

Windows PowerShell:

```powershell
$listener = Get-NetTCPConnection -LocalPort 5001 -State Listen
if (($listener | Select-Object -ExpandProperty LocalAddress -Unique) -ne "127.0.0.1") { throw "MiroFish is not loopback-only" }
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --config-file <mirofish-root>\.env --json
```

Linux:

```bash
ss -ltn 'sport = :5001' | grep '127.0.0.1:5001'
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --config-file /path/to/MiroFish/.env --json
```

Stop if the listener is `0.0.0.0`, `[::]`, a LAN address, or a public ingress. Select the adapter endpoint with the CLI `--base-url` option; the adapter does not read the sidecar `.env` to discover it. The expected local API base is `http://127.0.0.1:5001`.

The JSON health result contains independent `liveness`, `configuration_readiness`, and `simulation_readiness` objects. `--config-file` reads only field presence, placeholder state, HTTPS LLM URL, and loopback binding; it never returns values or proves LLM/Zep connectivity. Supply both `--project-id` and `--simulation-id` to perform the optional read-only simulation gate check. Health never creates a project, graph, ontology, or external provider request.

Do not use `--allow-remote` merely to work around a policy failure. Remote endpoints require HTTPS, an explicit threat/privacy review, and a deliberate user decision.

## Safe sequence

```powershell
ashare-agent validate analysis.json --require-independent --json
ashare-agent seed analysis.json --output .ashare-agent/scenario-seed.md --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --json
```

The third command is a dry run: it does not construct a sidecar client and makes no automatic MiroFish, LLM, or Zep calls. Inspect the seed and base evidence first. The execution command requires `--confirm-external-data` because the sidecar may retain uploaded evidence and may send graph materials to LLM/Zep services. Confirmation is a disclosure gate, not blanket permission for unrelated data or future runs.

Use `--require-scenario` only if scenario absence must fail the command. Without it, an unavailable or rejected sidecar degrades safely and preserves the base conclusion/confidence.

### Report-readiness barrier

Immediately before the first report-generation POST, the adapter re-reads both the simulation and project. It requires `runner_status` to be terminal (`completed` or `stopped`), project status to be exactly `graph_completed`, the returned `project_id` and `graph_id` to match the preserved manifest, and `zep_batch_id` to be a nonblank persisted identifier. A failed gate is treated as a non-retryable conflict: `generate_report` is not submitted, and the verified base analysis is preserved.

This barrier follows reviewed MiroFish commit `60757b3c825d577a1d7a86ab1ba6d5c21f51c261`. In that source, the graph worker waits for the Zep batch to finish before it persists `graph_completed`; the same persisted project also carries the Zep batch identifier. Therefore an earlier `graph_building` observation, a terminal simulation alone, or configuration presence alone is not report readiness.

## Operational recovery

Resume only from a manifest whose identity can be proved. The resume manifest must match the current evidence hash and pinned MiroFish SHA, record a valid stage, contain the known persistent IDs required by that stage, contain coherent timezone-aware timestamps, and preserve every POST submission status. The same `run-manifest.json` is updated in place after each stage transition using an atomic replacement; keep that file with its output directory.

`run-manifest.json.lock` is a single-writer lock. A lock conflict means another writer may still own the run. Find and stop the other run, then confirm that it has released the lock. Do not delete the lock blindly or start a second writer against the same output directory.

After an ambiguous POST, inspect the pinned sidecar before resuming. A 404, an empty in-memory task list, `not_started`, or `idle` is not proof that the POST did not happen. Never blindly resubmit a POST whose outcome is unknown.

The fixed upstream exposes these recovery queries:

- `generate_ontology`: `GET /api/graph/project/list?limit=100`, then `GET /api/graph/project/<project_id>`.
- `build_graph`: `GET /api/graph/project/<project_id>` and, when known, `GET /api/graph/task/<task_id>`.
- `create_simulation`: `GET /api/simulation/list?project_id=<project_id>`, then `GET /api/simulation/<simulation_id>`.
- `prepare_simulation`: query-only `POST /api/simulation/prepare/status` with `{"simulation_id":"..."}`.
- `start_simulation`: `GET /api/simulation/<simulation_id>/run-status`.
- `generate_report`: `GET /api/report/check/<simulation_id>` and `GET /api/report/by-simulation/<simulation_id>`; when a task ID is known, query-only `POST /api/report/generate/status`.

Record recovery only from positive proof:

| Ambiguous POST | Required positive proof | Manifest fields after proof |
| --- | --- | --- |
| `generate_ontology` | One project whose uploaded seed contains the exact evidence hash and whose status is `ontology_generated`, `graph_building`, or `graph_completed` | `project_id`; submission `completed`; stage `ontology_generated` |
| `build_graph` | The project exposes the matching `graph_build_task_id` or `graph_id` | upstream `graph_build_task_id` becomes `graph_task_id`; record `graph_id` when present; submission `completed`; stage `graph_building` |
| `create_simulation` | Exactly one simulation matches `project_id`, `graph_id`, and the preserved submission time window | `simulation_id`; submission `completed`; stage `simulation_created` |
| `prepare_simulation` | A matching `simulation_prepare` task exists, or the simulation status proves preparation reached `ready` | matching task ID becomes `prepare_task_id`; submission `completed`; stage `preparing` |
| `start_simulation` | `runner_status` is `starting`, `running`, `paused`, `stopping`, `completed`, or `stopped` | submission `completed`; stage `running` |
| `generate_report` | A matching `report_generate` task or persisted report exists | matching task ID becomes `report_task_id`; record `report_id` when present; submission `completed`; stage `reporting` |

`/api/graph/tasks` is process-memory state. An empty result after a sidecar restart is not negative proof. A report is persisted only after background generation advances far enough, so an early `GET /api/report/by-simulation/<simulation_id>` 404 is also not negative proof.

For example, query only the local pinned sidecar and project the minimum fields needed for recovery:

```powershell
$base = "http://127.0.0.1:5001"
$manifest = Get-Content .ashare-agent/run/run-manifest.json -Raw | ConvertFrom-Json
$candidateProjectId = "replace-with-verified-project-id"
$candidateSimulationId = "replace-with-verified-simulation-id"

$projects = (Invoke-RestMethod "$base/api/graph/project/list?limit=100").data |
  Select-Object project_id, name, status, created_at
$project = (Invoke-RestMethod "$base/api/graph/project/$candidateProjectId").data |
  Select-Object project_id, status, graph_build_task_id, graph_id, created_at
$simulations = (Invoke-RestMethod "$base/api/simulation/list?project_id=$candidateProjectId").data |
  Select-Object simulation_id, project_id, graph_id, status, created_at
$simulation = (Invoke-RestMethod "$base/api/simulation/$candidateSimulationId").data |
  Select-Object simulation_id, project_id, graph_id, status, created_at
$run = (Invoke-RestMethod "$base/api/simulation/$candidateSimulationId/run-status").data |
  Select-Object simulation_id, runner_status, started_at, updated_at
$report = (Invoke-RestMethod "$base/api/report/check/$candidateSimulationId").data |
  Select-Object simulation_id, has_report, report_status, report_id
$tasks = (Invoke-RestMethod "$base/api/graph/tasks").data
$prepareTasks = $tasks | Where-Object {
  $_.task_type -eq "simulation_prepare" -and
  $_.metadata.project_id -eq $candidateProjectId -and
  $_.metadata.simulation_id -eq $candidateSimulationId
} | Select-Object task_id, task_type, status, created_at, updated_at, metadata
$reportTasks = $tasks | Where-Object {
  $_.task_type -eq "report_generate" -and
  $_.metadata.simulation_id -eq $candidateSimulationId
} | Select-Object task_id, task_type, status, created_at, updated_at,
  @{Name="report_id"; Expression={$_.metadata.report_id}}, metadata
```

The manifest can legitimately lack `project_id` after an ambiguous `generate_ontology` POST and lack `simulation_id` after an ambiguous `create_simulation` POST. Set the candidate variables only after identifying a unique persistent resource; do not substitute the missing manifest field into those recovery queries.

The sidecar project list does not contain the A-share evidence hash. For an ontology recovery, uniquely match the project and inspect the uploaded seed under the pinned local MiroFish path `backend/app/uploads/projects/<project_id>/files/` to confirm the exact `Evidence hash` before recording the `project_id`. If the candidate is not unique or the hash cannot be proved, keep the POST ambiguous and start a new output directory.

`/api/graph/tasks` returns process-memory task records. Recover `prepare_task_id` only from a unique task whose `task_type` is `"simulation_prepare"` and whose `metadata.project_id` and `metadata.simulation_id` match the positively proved resources. Recover `report_task_id` only from a unique `"report_generate"` task whose `metadata.simulation_id` matches; when present, `metadata.report_id` must also agree with the persisted report. If zero or multiple candidates remain, do not guess an ID.

Edit only a preserved manifest copy. Keep all existing fields and continuous stage timestamps. A recovered submission fragment has this shape:

```json
{
  "stage": "reporting",
  "project_id": "proj_example",
  "simulation_id": "sim_example",
  "report_task_id": "task_example",
  "report_id": null,
  "submissions": {
    "generate_report": {
      "status": "completed",
      "started_at": "2026-07-31T14:00:00+08:00",
      "completed_at": "2026-07-31T14:05:00+08:00"
    }
  },
  "timestamps": {
    "reporting": "2026-07-31T14:05:00+08:00",
    "updated_at": "2026-07-31T14:05:00+08:00"
  }
}
```

Use timezone-aware manifest timestamps created at recovery time; do not copy the fixed sidecar's timezone-naive timestamps. Preserve the original `started_at`. When replacing a `degraded` or `rejected` stage, remove the prior terminal timestamp from the candidate so the active stage is again the last continuous progress timestamp. Change a submission to `"status": "completed"` and add `completed_at` only when a persistent resource or matching task metadata positively proves that the POST was accepted. Then validate the candidate offline, without constructing a client or contacting MiroFish:

```powershell
ashare-agent mirofish validate-resume analysis.json candidate-run-manifest.json --json
```

Only after that command returns `manifest_valid=true` should the candidate atomically replace the active `run-manifest.json`. The normal execution command can then use `--resume`. The validation command proves manifest/evidence identity and internal stage coherence; it does not prove that a sidecar resource belongs to the run, so the endpoint and seed-hash checks above remain mandatory.

If recovery involves a `.bak` file, temporary files, or an incomplete rollback:

1. Stop every writer for that output directory and preserve copies of the manifest, backup, temporary files, and related artifacts.
2. Validate candidate JSON, evidence identity and hash, pinned SHA, stage progression, persistent IDs, timestamps, resource limits, and submission flags.
3. Restore exactly one known-good manifest as `run-manifest.json`; keep the other copies outside the active output path.
4. Resume only after the single-writer lock is clear and the restored manifest passes the normal resume checks.

If provenance cannot be proved, start a new output directory rather than guess. Recovered or resumed MiroFish output remains a labeled synthesized scenario; it is not evidence and must not be presented as a probability.

## Snapshot license boundary

Privacy confirmation and data licensing are separate gates. When a source snapshot is present, seed construction must validate its hash and require `commercial_authorized`, `external_transmission_allowed=true`, and a nonblank reviewed reference for every transmitted observation. `personal_noncommercial`, `review_required`, `prohibited`, missing mappings, and dependent calculations fail with `external_license_gate` before a seed, manifest lock, or client access. `--confirm-external-data` cannot override this result.
