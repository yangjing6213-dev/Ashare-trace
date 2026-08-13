# Six-Role Research Orchestration Design

**Date:** 2026-08-01
**Status:** Approved
**Decision:** Scheme A — deterministic local coordinator with a separate audit envelope

## Objective

Add an executable six-role A-share research pipeline without weakening the
existing evidence contract. The pipeline must fail closed, preserve rejected
evidence for audit, make the risk veto irreversible, and keep every external
LLM or MiroFish action optional and downstream of the frozen base conclusion.

This specification covers one releaseable vertical slice:

1. close the two confirmed P0 fail-closed gaps;
2. add a deterministic six-role coordinator;
3. add an `orchestration-v1` audit envelope;
4. expose the pipeline through `ashare-agent research`;
5. synchronize tests, documentation, packaged schemas, and the Skill.

Fundamental, technical, news, portfolio, backtest, monitoring, and UI data
adapters remain separate follow-on subprojects. Missing adapters must produce
`insufficient_data`; they must never be simulated with guessed values.

## Current gaps

- The six roles exist only in Skill documentation.
- `MiroFishOrchestrator` coordinates optional scenarios, not research roles.
- `analysis-v1` cannot retain evidence rejected before a valid analysis exists.
- A non-empty `known_gaps` list is always treated as non-critical.
- An `insufficient_data` conclusion may contain directional language such as
  “buy immediately,” which the HTML report renders.
- There is no CLI command that runs the six roles or emits a risk-veto record.

## Considered approaches

### A. Local coordinator plus independent audit envelope — selected

Keep `analysis-v1` as the validated base-evidence artifact. Store role state,
rejected evidence issues, hashes, vetoes, and merge decisions in a separate
`orchestration-v1` envelope.

This is deterministic, backward-compatible, and reuses the existing
`EvidenceGate`, quote layer, report renderer, and MiroFish isolation.

### B. Embed roles in `analysis-v2`

This produces one rich artifact but requires simultaneous migration of the
validator, fixtures, report template, scenario hash, and every consumer.
Defer until domain adapters prove the final role payload shape.

### C. Default external LLM or TradingAgents execution

This provides richer prose quickly but cannot establish facts, introduces cost
and privacy risk, and makes deterministic risk enforcement harder. It is
rejected as a default.

## Non-negotiable boundaries

- A-shares only; code and exchange must resolve before interpretation.
- `execution.mode` is always `research_only`.
- `broker_connected` and `order_submission` are always `false`.
- No broker, account, order, simulated order, money movement, or return promise.
- All role inputs derive from one immutable evidence snapshot.
- Critical conflicts are retained and never averaged, voted away, or coerced to
  zero, neutral, or “no event.”
- Any failed critical gate, required-role insufficiency, or risk veto forces the
  final status to `insufficient_data`.
- The core adviser cannot override the risk veto.
- MiroFish and future LLM adapters run only after a valid base analysis is
  frozen. They cannot change facts, three-round results, confidence, veto, or
  execution controls.

## P0 fail-closed behavior

### Legacy `known_gaps`

`analysis-v1` provides no severity field. Therefore every legacy string in
`known_gaps` is treated as critical:

- expected conclusion becomes `insufficient_data`;
- scenario eligibility becomes `false`;
- confidence follows the existing insufficient-data mapping;
- the validator returns a critical `known_gaps` issue when the submitted
  conclusion does not match the derived state.

Non-critical gaps will use structured severity in the orchestration envelope.
The legacy field must not guess severity from prose.

### Directional language

When the derived conclusion is `insufficient_data`, or confidence is `low`
or `insufficient`, the validator rejects explicit trading directives in
`conclusion.summary` and `opinions`.

The deterministic denylist covers direct English and Chinese execution terms,
including immediate buy/sell, add/reduce position, full position, clear
position, all-in, and equivalent imperative forms. It is a safety gate, not
sentiment analysis. Bull/bear evidence remains allowed in risk and assumption
fields.

The HTML renderer receives only contract-valid reports, so it cannot publish a
known unsafe insufficient-data summary.

## Roles and order

Every run records exactly these roles:

1. `data_verifier`
2. `fundamentals_valuation`
3. `technical_capital_flow`
4. `news_policy`
5. `risk_auditor`
6. `core_adviser`

Execution order is fixed:

```text
data_verifier
  -> fundamentals_valuation
  -> technical_capital_flow
  -> news_policy
  -> risk_auditor
  -> core_adviser
```

The three domain roles receive the same evidence snapshot hash and no desired
conclusion. Sequential execution is selected for deterministic audit logs;
parallel execution may be added only after role contracts are stable.

## Role result contract

Each role result contains:

```json
{
  "role": "data_verifier",
  "status": "pass",
  "input_hash": "<sha256>",
  "output_hash": "<sha256>",
  "source_ids": ["source-1"],
  "calculation_ids": ["calc-1"],
  "issues": [
    {
      "id": "role.issue.code",
      "severity": "critical",
      "message": "bounded public message",
      "recovery_step": "obtain the missing evidence"
    }
  ]
}
```

Allowed statuses are `pass`, `warn`, `fail`, and `insufficient_data`.
Issue severity is `critical` or `warning`. Messages and recovery steps must
be nonblank, bounded strings and must not contain credentials.

Default local roles:

- `data_verifier` runs the existing `EvidenceGate`.
- `fundamentals_valuation` requires traceable reported-value operands and
  reproducible calculations; otherwise it returns `insufficient_data`.
- `technical_capital_flow` requires verified price evidence and a
  reproducible price/volume calculation; otherwise it returns
  `insufficient_data`.
- `news_policy` returns `insufficient_data` until a first-party,
  provenance-tagged news/policy adapter is installed. Provider names alone are
  not enough to infer source type.
- `risk_auditor` checks specialist states, three validation rounds, critical
  issues, risks, invalidators, and the adverse scenario.
- `core_adviser` derives the final state from prior results. It has no method
  to clear a veto.

## Orchestration envelope

The canonical schema is `schemas/orchestration-v1.json`, packaged under
`ashare_ai_agent/schemas/`.

Required top-level fields:

- `schema_version: "1.0"`
- `run_id`: deterministic SHA-256 identifier
- `instrument`: code, name, market, exchange
- `as_of`, `timezone: "Asia/Shanghai"`, and `market_status`
- `input_hash` and optional validated `evidence_hash`
- exactly six `role_results`
- `risk_veto`: `veto`, `issue_ids`, and `reason`
- `final`: status, confidence, `directional_allowed`, summary, and recovery
  steps
- `base_analysis`: `validated` or `rejected`
- `execution`: immutable research-only controls

If `EvidenceGate` rejects the input, the envelope still records sanitized
issue codes and paths, but it does not claim a valid `analysis.json` or
evidence hash.

The canonical JSON encoding uses sorted keys, compact separators, UTF-8, and
SHA-256. Repeating a run with the same input and fixed time produces identical
role results, hashes, veto, and final state.

## Veto derivation

`risk_veto.veto` is true when any condition holds:

- data verification fails;
- any required domain role is `fail` or `insufficient_data`;
- any role has an unresolved critical issue;
- any validation round fails;
- the risk auditor reports a critical risk gap;
- execution controls differ from `research_only/false/false`.

When vetoed:

- final status is `insufficient_data`;
- confidence is `insufficient` for independently verified input, otherwise
  `low`;
- `directional_allowed` is `false`;
- scenario eligibility is `false`;
- final summary is generated from a fixed non-directional template;
- recovery steps are the stable, de-duplicated union of critical role issues.

## CLI

```text
ashare-agent research INPUT --output PATH [--json]
```

- `INPUT` is an `analysis-v1` JSON candidate.
- `--output` receives the orchestration envelope atomically.
- JSON terminal output contains status, confidence, veto, veto reasons, output
  path, and research-only controls.
- Exit code is `0` only for a non-vetoed final state.
- Exit code is `3` for `insufficient_data` or risk veto.
- Usage/schema path errors retain exit code `2`.
- No LLM, MiroFish, broker, account, position, order, or money flags exist.

## Error handling

- Schema and evidence failures become sanitized role issues.
- Unexpected internal exceptions fail closed with a generic message and no
  traceback or secret-bearing value in the envelope.
- Atomic output writing reuses the existing CLI helper.
- No network client is constructed by the coordinator.
- Optional scenario execution continues to require the existing explicit
  MiroFish command and external-data confirmation.

## Verification

Required tests:

1. legacy known gaps force `insufficient_data` and scenario ineligibility;
2. unsafe English and Chinese directives are rejected from insufficient/low
   conclusions;
3. fixed input produces stable hashes and exactly six ordered role results;
4. every domain role receives the same input hash;
5. early evidence rejection still records all six roles;
6. missing fundamentals, technical, or news evidence produces
   `insufficient_data`, never zero-filled output;
7. a risk veto cannot be overridden by the core adviser;
8. a non-vetoed result requires all three validation rounds and all required
   roles to pass or warn;
9. execution controls are immutable and no forbidden CLI flags exist;
10. no MiroFish or LLM client is constructed;
11. canonical and packaged schemas are byte-identical;
12. CLI writes the envelope atomically and returns exit code 3 on veto;
13. full pytest, compileall, package build, clean wheel/sdist smoke, Skill
    validation, and GitHub Actions pass.

## Documentation and release

Update English and Chinese README files, architecture, API contract, risk
policy, workflow, report contract, package manifests, and repository safety
tests. Describe this release as a deterministic research coordinator, not as a
complete fundamental/news data product.

The broader product goal remains active after this slice. Follow-on specs will
add official-data adapters, portfolio analytics, bias-controlled backtests,
monitoring/alerts, and the product interface without relaxing this contract.
