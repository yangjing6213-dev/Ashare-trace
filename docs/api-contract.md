# CLI and Data Contract

## Scope

`ashare-agent` is a local A-share research CLI. All valid reports require `execution.mode: research_only`, `broker_connected: false`, and `order_submission: false`. There is no broker, order, account, or money-movement API.

## Commands

```text
ashare-agent validate INPUT [--require-independent] [--json]
ashare-agent seed INPUT --output PATH [--json]
ashare-agent report INPUT --format html --output PATH
ashare-agent quote CODE [--json]
ashare-agent research INPUT --output PATH [--json]
ashare-agent mirofish health [--base-url URL] [--allow-remote]
    [--config-file PATH] [--project-id ID] [--simulation-id ID] [--json]
ashare-agent mirofish validate-resume INPUT MANIFEST [--json]
ashare-agent mirofish run INPUT [--output-dir DIR] [--execute]
    [--require-scenario] [--resume MANIFEST] [--base-url URL]
    [--allow-remote] [--confirm-external-data] [--max-rounds 1..20]
    [--timeout-seconds SECONDS] [--json]
```

`validate` loads `analysis-v1.json`, checks A-share identity, provenance, independent-source policy, validation rounds, calculations, risk, conclusion, and execution boundaries. `seed` writes deterministic markdown bound to the frozen evidence hash. `report` writes escaped local HTML. `quote` resolves a strict SH/SZ/BJ stock code and reads only the fixed Tencent and Sina HTTPS quote origins; current Beijing Stock Exchange quotes require `920xxx.BJ`. It preserves both observations, never averages conflicts, and returns `insufficient_data` with exit code 3 unless two independent observations pass identity, date, timestamp, freshness, price, previous-close, unit, and adjustment checks. A verified quote is factual evidence only and is not a verified investment thesis. `mirofish health` reports three separate states: `liveness`, local `configuration_readiness`, and optional `simulation_readiness`. `--config-file` performs presence-only dotenv checks and never proves provider connectivity; both `--project-id` and `--simulation-id` are required for a simulation-state check. `mirofish run` is offline by default; only `--execute` creates a client, and execution also requires `--confirm-external-data`. `--timeout-seconds` must be finite `0 < x <= 1800`.

`research` runs the fixed local six-role sequence and atomically writes an
`orchestration-v1` envelope. Any required-role insufficiency, unresolved
critical issue, failed validation round, or irreversible risk veto forces
`insufficient_data`, disables directional output, and returns exit code 3.
The default news/policy role remains insufficient until a first-party
provenance-tagged news and policy adapter exists. No LLM or MiroFish client is
constructed; optional scenarios remain downstream of the frozen base analysis.

Successful JSON health output has this shape (values are status metadata only; no secret value is returned):

```json
{
  "liveness": {"status": "ready", "service": "MiroFish Backend"},
  "configuration_readiness": {
    "status": "ready_presence_only",
    "provider_connectivity_verified": false,
    "checks": {"LLM_API_KEY": "present", "ZEP_API_KEY": "present"}
  },
  "simulation_readiness": {"status": "not_checked"}
}
```

`mirofish validate-resume` is offline and read-only. It loads the evidence and manifest without constructing a MiroFish client, making a network request, or changing either file. With `--json`, success returns:

```json
{
  "manifest_valid": true,
  "manifest_path": "run-manifest.json",
  "evidence_hash": "sha256-value",
  "stage": "seeded",
  "mirofish_commit": "60757b3c825d577a1d7a86ab1ba6d5c21f51c261"
}
```

This validates the evidence hash, pinned commit, stage/timestamp continuity, persistent identifiers, submission audit, resource limits, and attempts. It does not prove sidecar resource ownership and does not establish execution eligibility or independent-source sufficiency. A manifest-contract failure returns exit code 6; invalid base input and failed evidence gates retain their normal exit codes 2 and 3.

## Analysis schema

The canonical schema is `schemas/analysis-v1.json`, packaged again under `ashare_ai_agent/schemas/`. Required domains include:

- schema version, instrument/exchange, timezone-aware cut-off, and market/trading context;
- verification metadata, HTTPS sources with independence groups, and price checks;
- the three named validation rounds and source-backed calculations;
- risk, conclusion/status/confidence, assumptions, gaps, questions, and opinions;
- fixed research-only execution controls.

Critical missing or conflicting evidence must yield `insufficient_data`, not zero, neutral, or a directional recommendation. Scenario eligibility is stricter than basic contract validity and requires independently verified evidence.

## Scenario schema and merge

The canonical optional contract is `schemas/scenario-v1.json`. Accepted material is additive under `scenario` and must contain the exact field `type: synthesized_scenario`. It is tied to the base evidence hash, hypothetical, and free of probabilities/orders. It cannot alter base sources, calculations, rounds, conclusion, confidence, risk, or execution.

## Output rules

- JSON uses deterministic compact serialization and ASCII escapes for non-ASCII text.
- Finite Decimal values are emitted without binary-float coercion; non-finite values fail.
- `--json` writes one JSON value to standard output. Human warnings/errors use standard error.
- `seed` and run publication use temporary files; run publication treats `analysis.json` and `report.html` as an artifact pair.
- Default run outputs are `.ashare-agent/run/analysis.json`, `report.html`, `scenario-seed.md`, and `run-manifest.json`.
- `validate-resume` recursively rejects credential-shaped identifiers, credential-like field names and non-empty credential-like values without mutating the manifest; boolean metadata values such as `is_secret` are allowed.
- HTML publication requires the offline CSP/sanitization gate plus deterministic baseline accessibility checks: a supported nonblank language tag (common primary language with optional script, region, and variant subtags), one nonblank title, one `main`, one `h1` as the first heading, non-skipped heading levels, nonblank text checks through allowed descendants, one nonblank caption per table, explicit HTML `th` scope, and nonblank image alt text. This is not a complete WCAG conformance audit.

## Stable exit codes

| Exit code | Meaning |
| --- | --- |
| 0 | Success; an optional scenario may still be degraded while base artifacts remain valid. |
| 2 | Usage, argument, input/output, or base schema error. |
| 3 | Evidence rejected by A-share/provenance/independence/calculation gates. |
| 4 | Endpoint policy or network failure. |
| 5 | MiroFish upstream protocol/service failure. |
| 6 | Scenario schema, hash, or policy rejection. |
| 7 | HTML/report rendering failure. |

Public errors are sanitized and do not include tracebacks. Consumers should branch on exit code and structured JSON fields, not exact human error prose.

## Data collection commands

```powershell
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
```

`source-check` emits only bounded readiness summaries. `collect` accepts an exact `NNNNNN.SH`, `NNNNNN.SZ`, or `NNNNNN.BJ` A-share code and an optional non-future `--as-of` date; it atomically writes `data-snapshot-v1` even when the result is `insufficient_data`. Coverage, conflict, gap, recovery, cutoff, exchange, and hash metadata are public; raw vendor rows are not.

The snapshot schema preserves observation-level `raw_hash`, source class, license status, units, effective/retrieval times in `Asia/Shanghai`, coverage, conflicts, and gaps. The orchestration lineage is `raw_hash -> snapshot_hash -> input_hash -> evidence_hash`. Snapshot-backed envelopes carry the same `snapshot_hash` on all six role results. Current `personal_noncommercial` and `review_required` observations cannot pass the external license gate, and `provider_derived` money flow is non-directional.

An `official_filing_extraction` observation is successful only when seven fields from one exact official annual-report statement equal one exact Tushare income version. Its contract carries the A-share `code`, `exchange`, fiscal period, statement page, original unit, first-party source URL, `retrieved_at`, data cut-off, freshness, PDF hash, matched Tushare version, and per-field Decimal values. Missing, duplicate, ambiguous, non-zero-delta, stale, or version-inconsistent evidence keeps the role and root result `insufficient_data`; the irreversible risk veto removes directional text. Execution remains `research_only`.

An `official_announcement_event` observation is a calculated `title_metadata_only` classification of one first-party exchange announcement. It carries the A-share `code`, `exchange`, source observation ID, first-party source URL, publication date, `retrieved_at`, data cut-off, freshness, and fixed event-type labels. It carries no sentiment, materiality, policy, price-impact, or corporate-action terms. Missing, truncated, future-dated, or malformed metadata keeps announcement classification and `news_policy` at `insufficient_data`.
