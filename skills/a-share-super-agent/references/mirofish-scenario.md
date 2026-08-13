# MiroFish Synthesized Scenario

## Authority boundary

Treat MiroFish as an optional separately installed local sidecar. Label every accepted output `synthesized_scenario`. It is not a quote, evidence source, forecast, recommendation, native UZI result, or probability model.

Freeze the base evidence before simulation. Persist its hash, conclusion, confidence, sources, calculations, and three-round results. Scenario content must not alter base evidence, conclusion, confidence, or execution controls. On any failure, retain the base report unchanged and record scenario degradation.

Never assign a probability to a scenario. Never convert a scenario into an order, position command, price target certainty, or guaranteed-return statement.

## Readiness preflight

Use the optional health preflight without creating a graph or contacting LLM/Zep providers:

```powershell
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --config-file ..\MiroFish\.env --json
```

Treat `liveness`, `configuration_readiness`, and `simulation_readiness` as separate states. Local configuration can only return presence metadata; `provider_connectivity_verified` remains `false`. Supply both `--project-id` and `--simulation-id` only for a read-only simulation-state check. Never describe `/health`, key presence, or project state as proof that an LLM or Zep request will succeed.

## Exact command sequence

Use exactly `validate -> seed -> dry-run -> execute`:

```powershell
ashare-agent validate analysis.json --require-independent --json
ashare-agent seed analysis.json --output .ashare-agent/scenario-seed.md --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --json
```

1. **Validate:** Require independent evidence and all three rounds. Stop at `insufficient_data` when a critical gate fails.
2. **Seed:** Build a deterministic, bounded markdown seed from the frozen evidence.
3. **Dry-run:** Omit `--execute`. Produce local artifacts without constructing a MiroFish client and with zero MiroFish, LLM, or Zep calls.
4. **Execute:** Require the explicit confirmation gate `--confirm-external-data`. Add `--require-scenario` only when scenario absence should be a hard failure. Use `--allow-remote` only after an explicit remote-endpoint decision; loopback is the default.

## Acceptance gates

Accept a scenario only when all conditions hold:

- Independent evidence is confirmed before execution.
- External disclosure confirmation is explicit and contemporaneous.
- The returned evidence hash matches the frozen base report.
- The scenario schema and synthesized label validate.
- Claims remain hypothetical, traceable to seed facts, and free of probabilities/orders.
- Base conclusion, confidence, validation rounds, calculations, sources, and `research_only` controls are byte-for-byte semantically unchanged.

Accepted scenario `content` must be machine-readable and contain exactly `markdown`, `supporting_mechanisms`, `opposing_mechanisms`, `observable_triggers`, and `invalidation_conditions`. Each list must contain at least one unique nonblank string. Do not infer a missing list from free-form Markdown.

Reject or degrade the scenario when the sidecar is unavailable, times out, returns malformed content, exceeds bounded rounds, changes the evidence hash, adds unsupported facts, or violates policy. Degradation must never lower the integrity of the base report or promote `insufficient_data` into a directional conclusion.
