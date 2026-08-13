# Orchestration Workflow

## Six roles

Keep final accountability with the core adviser.

1. **Data verifier** — Resolve identity, exchange, trading calendar, market status, units, timestamps, adjustments, and source health. Produce a source table and conflict list; do not recommend action.
2. **Fundamentals and valuation analyst** — Inspect filings, earnings quality, cash flow, balance sheet, industry economics, peers, and bear/base/bull valuation. Recalculate every critical metric and state assumptions.
3. **Technical and capital-flow analyst** — Inspect adjusted price/volume, trend, volatility, liquidity, price-limit constraints, LHB, margin financing, and flows. Do not infer causality from charts or one-day flows.
4. **News and policy analyst** — Prefer exchange filings, CNINFO, company disclosures, ministries, CSRC, PBOC, NDRC, MIIT, and other first-party sources. Separate confirmed events from media and social interpretation.
5. **Risk auditor** — Challenge provenance, calculations, bullish assumptions, model sensitivity, event/policy/liquidity risk, and portfolio fit. Veto a directional conclusion when a critical gate fails.
6. **Core adviser** — Reconcile conflicts, complete all three validation rounds, assign status/confidence, and produce the final `research_only` answer.

## Sequence

1. Frame the instrument, horizon, objective, supplied position context, and risk constraints.
2. Run `ashare-agent source-check --json`, then verify A-share identity and market status before collecting broader evidence.
   For a live factual snapshot, run `ashare-agent quote CODE --json`; it uses fixed Tencent and Sina HTTPS sources. Treat `verified` as factual quote evidence only. Preserve both observations, and return `insufficient_data` on any critical identity, date, timestamp, freshness, price, previous-close, unit, or source-independence failure.
3. Run `ashare-agent collect 603266.SH --output snapshot.json --json`; verify `data-snapshot-v1`, schema identity, and `snapshot_hash` before interpretation.
4. Run specialists independently. Share immutable evidence, not a desired conclusion.
5. Complete exactly three validation rounds: provenance/freshness, cross-source consistency, and risk/calculation review.
6. Cross-check independent sources and recalculate critical metrics.
7. Run the risk auditor after both bull and bear cases exist; its irreversible risk veto cannot be cleared later.
8. Freeze the base evidence bundle and its conclusion/confidence.
9. Run `ashare-agent research snapshot.json --output orchestration.json --json` in the fixed six-role order.
10. For a single stock, map checked role evidence to the fixed short- and medium-term factors. Run `scripts/calculate_scenario_weights.py`; do not calculate percentages in prose or silently change a weight.
11. Build a standalone weekly candlestick from the five latest completed A-share trading sessions. Validate OHLC relationships, MA5/MA10 inputs, market-session completion, and corporate-action comparability first.
12. Always render a standalone UTF-8 HTML report through the safe report adapter, even when the user did not request HTML. Keep critical failures fail-closed and explain them in ordinary Chinese without showing raw machine codes.
13. Complete browser verification on desktop and mobile: confirm direct opening, UTF-8 Chinese, required sections, source links, evidence-weighted scenario weights, the exact chart table, no page overflow or overlap, and no console/page errors. Do not deliver a report that fails this check.
14. Only when requested and after the license gate, route the frozen report to the optional scenario workflow.

The factor audit uses the next 20 completed A-share trading sessions and the
next 6 to 12 months as separate horizons. The HTML chart uses the five latest
completed A-share trading sessions. These base-report weights are not calibrated
forecast probabilities, do not override `insufficient_data`, and cannot clear
the irreversible risk veto. Never connect a broker or turn them into execution
language.

Run the deterministic helper from the repository root:

```powershell
python skills/a-share-super-agent/scripts/calculate_scenario_weights.py factor-scores.json --output scenario-weights.json
```

Execute the fixed role sequence and retain its audit record:

```powershell
ashare-agent research analysis.json --output orchestration.json --json
```

The `orchestration-v1` envelope records all six roles even on rejection. A
required-role insufficiency, critical issue, failed round, or irreversible risk
veto returns exit code 3. The current coordinator is not a complete
fundamentals or news data product; the first-party provenance-tagged news and
policy adapter is still required. MiroFish stays downstream of the frozen base
analysis.

## Evidence bundle discipline

- Keep one bundle per instrument and analysis timestamp.
- Give each source a stable ID and cite it from claims and calculations.
- Record both effective and retrieval timestamps for cached values.
- Keep upstream/model commentary separate from raw evidence.
- Preserve gaps and conflicts across turns.
- Do not let debate consensus or scenario output overwrite evidence.

## Default routing

1. Prefer safe official or licensed direct sources for facts.
2. Use UZI-Skill or daily_stock_analysis only for reviewed orchestration/report patterns.
3. Use a-stock-data only to discover endpoint/field mappings; implement secure calls separately.
4. Use TradingAgents only for structured debate after facts are frozen.
5. Use MiroFish only as an optional local sidecar after base validation and explicit confirmation.

No upstream project can skip a validation round or the `insufficient_data` gate.

## Snapshot evidence limits

Preserve `raw_hash -> snapshot_hash -> input_hash -> evidence_hash` for every run. Tushare evidence is `personal_noncommercial`, public quote/exchange evidence is `review_required`, and capital flow is `provider_derived` unless stronger evidence says otherwise. Money-flow values are auxiliary and cannot alter direction, confidence, or veto. Missing historical independence, official filing extraction, or news/policy interpretation keeps the relevant role `insufficient_data`; all outputs remain `research_only`.
