# Architecture

## Design objective

The package is a local, research-only adapter for Chinese A-shares. It validates a structured evidence bundle, generates bounded scenario input, optionally coordinates a separately installed MiroFish process, and renders a safe HTML report. It never connects to a broker, moves money, submits orders, or guarantees returns.

## Immutable base evidence flow

```text
analysis.json
  -> ashare-agent research
  -> orchestration-v1 six-role audit envelope
  -> schema + A-share + provenance + calculation gates
  -> three validation rounds
  -> immutable base evidence and evidence hash
  -> base conclusion / base confidence / research_only execution
       |                         |
       |                         +-> safe report.html
       +-> scenario seed -> optional MiroFish sidecar
                              -> scenario namespace only
                              -> contract/policy/hash gates
                              -> accepted synthesized_scenario or degradation
```

The base namespace owns sources, price checks, calculations, validation rounds, risks, conclusion, confidence, assumptions, gaps, and execution controls. These values are frozen before simulation. The scenario namespace may add a labeled hypothetical narrative, but cannot mutate, shadow, reinterpret, or upgrade the base namespace.

## Components

- `ResearchOrchestrator` runs the fixed six-role sequence locally, emits the
  `orchestration-v1` envelope, and applies an irreversible risk veto. Use
  `ashare-agent research INPUT --output PATH --json`; a veto returns exit code 3.
- `EvidenceGate` loads `analysis-v1.json`, resolves the A-share code/exchange contract, verifies HTTPS/source metadata, checks independence, applies the three-round gate, and recalculates supported operations with Decimal semantics.
- `build_seed` serializes only bounded fields from the validated report and binds the result to an evidence hash.
- `MiroFishClient` applies endpoint policy and talks only to an explicitly selected sidecar. Loopback HTTP is accepted; remote endpoints require HTTPS plus an explicit override.
- `MiroFishOrchestrator` records resumable state, bounds rounds/time, validates scenario output, and keeps base analysis available on optional failures.
- `render_html` uses a packaged template and escaping/sanitization rules to create the UZI Task 5 safe-adapter view.
- `ashare-agent` exposes deterministic commands and stable exit codes.

The local coordinator is not a complete fundamentals or news data product.
Until a first-party provenance-tagged news and policy adapter exists, that role
returns `insufficient_data`. MiroFish stays downstream of the frozen base
analysis and cannot change role results, veto, conclusion, or confidence.

## Scenario namespace invariants

An accepted scenario is labeled `synthesized_scenario`, contains no probability or order language, and matches the seed's evidence hash. The merge operation is additive: only `scenario` may be added. Base conclusion, confidence, evidence, calculations, validation rounds, risk, and `research_only` execution remain semantically unchanged.

## Failure and degradation

- Invalid input or a failed critical validation returns an error or `insufficient_data`; no scenario is eligible.
- A dry run never creates a MiroFish client and therefore makes no MiroFish, LLM, or Zep call.
- An optional sidecar policy/network/upstream/schema failure becomes a degraded or rejected scenario while retaining the base report.
- `--require-scenario` changes optional scenario absence into an explicit failure; it still cannot change base evidence.
- Artifact publication stages files and preserves/recovers the prior pair when a write fails.
- Errors are mapped to stable codes and sanitized before terminal output.

## Artifacts

- `analysis.json`: canonical validated report, including an optional scenario namespace.
- `report.html`: escaped local HTML rendered from the same report.
- `scenario-seed.md`: bounded synthesized-scenario request bound to the evidence hash.
- `run-manifest.json`: local orchestration/resume state; it may include upstream identifiers and must not be committed.

Default generated paths are below `.ashare-agent/`, which is ignored by Git. These files may contain research inputs or provider metadata; apply the retention guidance in [security.md](security.md).

## Data snapshot path

`DataCollector` coordinates fixed Tushare, SSE, SZSE, BSE, Tencent, and Sina adapters and freezes their bounded output as `data-snapshot-v1`. The immutable chain is `raw_hash -> snapshot_hash -> input_hash -> evidence_hash`. `SnapshotAnalysisAdapter` makes a deliberately lossy projection into unchanged `analysis-v1`; only Tencent and Sina current quotes become price checks. `ResearchOrchestrator` records one `snapshot_hash` on the root envelope and every one of the six roles.

`official_filing_extraction` is the narrow fundamentals bridge: a bounded child process extracts seven fields from one exact official annual-report income statement, and the collector compares them to one exact Tushare income version with Decimal zero tolerance. The projection emits fourteen field-level sources and seven reproducible calculations only when all identity, fiscal-period, original-unit, version, source, cut-off, and freshness checks pass.

`official_announcement_event` is the narrow first-party disclosure bridge. A pure classifier maps the complete merged exchange announcement metadata to fixed `title_metadata_only` multi-label events and retains source, code, exchange, cut-off, and freshness. These labels improve `news_policy` lineage but are not first-party policy evidence or content interpretation, and they never set `corporate_actions_status` to `clear`; the role and final result remain `insufficient_data`.

The snapshot path remains fail-closed. Tushare `moneyflow` is `provider_derived` auxiliary evidence and cannot alter direction, confidence, or the irreversible risk veto. Missing historical independence, exact official filing extraction, news/policy interpretation, or corporate-action classification keeps the relevant roles `insufficient_data`. Before any MiroFish, LLM, or Zep call, the license gate requires explicit commercial transmission rights for every transmitted observation.

This release is **not a complete stock adviser**, **not a forecasting system**, **not an authoritative capital-flow source**, **not a commercial data service**, and **not an order execution product**.
