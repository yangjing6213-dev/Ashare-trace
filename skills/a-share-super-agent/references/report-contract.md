# Report Contract

## Human-readable HTML contract

Every analysis produces a final standalone UTF-8 HTML file. Chat text,
Markdown, and JSON are supporting formats only. The HTML must open directly in
a normal browser without a server or remote assets, and it must pass browser
verification on desktop and mobile before delivery.

The user-facing report gives every stock-market term a plain-language explanation
at first use. For example, explain 估值 as judging whether the
current price looks high or low compared with company earnings and assets, and
explain 看涨因素 and 看跌因素 as conditions that may support a rise or lead to a
fall. Use short sentences and state what each fact means for an ordinary user.

Do not expose internal status codes, JSON keys, role IDs, evidence hashes,
provider classes, or issue codes in the main HTML body. Keep them in the JSON
audit artifact. Translate at least these states without changing their safety
meaning:

- `verified` -> `资料核对通过`
- `verified_with_limits` -> `资料基本可用，但仍有限制`
- `insufficient_data` -> `资料不足，暂时不能判断`
- risk veto -> `关键资料未通过，暂停方向判断`
- `research_only` -> `仅用于研究，不会连接券商或提交订单`

The HTML always names the A-share code, exchange, data cut-off,
`Asia/Shanghai` timezone, market status, source provider, source URL,
effective time, retrieval time, freshness, three review rounds, bull and bear
factors, valuation limits, risks, invalidating conditions, and data gaps. If a
field is missing, say so in plain language; never replace it with zero, neutral,
or an implied “no issue.”

## Evidence-weighted scenario weights

Every single-stock HTML report shows two evidence-weighted scenario weights:

- short term: the next 20 completed A-share trading sessions;
- medium term: the next 6 to 12 months.

These are deterministic summaries of checked evidence, not calibrated forecast
probabilities. They must not be described as the probability that a price will
rise or fall. They cannot clear an irreversible risk veto or authorize a buy,
sell, position, target-price, or timing statement.

Use these exact short-term factors: price trend and volatility `30%`, volume and
liquidity `15%`, announcements and events `20%`, fundamentals `15%`, valuation
`10%`, and data quality and freshness `10%`.

Use these exact medium-term factors: earnings growth and profit quality `30%`,
valuation `20%`, cash flow and balance sheet `15%`, products and industry
outlook `15%`, governance and announcement risk `10%`, and data quality and
freshness `10%`.

Score available evidence with `-2`, `-1`, `0`, `+1`, or `+2`. Every score needs
a nonblank plain-language rationale and at least one evidence reference. Missing,
stale, conflicting, or unreproducible evidence is unavailable, never zero.

Calculate each horizon exactly as follows:

```text
available_weight = sum(weight for available factors)
coverage = available_weight / 100
evidence_balance = sum(weight * score / 2) / available_weight
adjusted_balance = evidence_balance * coverage
bull_weight = round(clamp(50 + 40 * adjusted_balance, 10, 90))
bear_weight = 100 - bull_weight
```

If `available_weight` is zero, or identity/latest completed-session evidence
fails, suppress both numbers. The HTML displays coverage, all fixed factors,
scores, unavailable reasons, source references, the formula, and the statement
that these evidence-weighted scenario weights are not calibrated forecast
probabilities. Generate the audit JSON with
`scripts/calculate_scenario_weights.py`.

These deterministic base-report weights are separate from optional MiroFish
`synthesized_scenario` content. The optional scenario namespace still rejects
probabilities and cannot alter the base evidence, conclusion, confidence, or
execution controls.

## Five-session market chart

Every single-stock HTML report embeds a standalone weekly candlestick chart for
the five latest completed A-share trading sessions. Include open, high, low,
close, volume, MA5, MA10, weekly change, axes, legend, source, cut-off,
freshness, and a corporate-action comparability note. Use red for an up day and
green for a down day. Keep the exact five-row data table in the HTML. Use no CDN,
remote JavaScript, or remote font. Suppress the chart when session completion,
OHLC validity, or corporate-action comparability cannot be established.

Use schema version `1.0` and validate against the packaged `analysis-v1.json` contract. Include at minimum:

For collected inputs, first validate `data-snapshot-v1` and preserve the exact lineage `raw_hash -> snapshot_hash -> input_hash -> evidence_hash`. The root `orchestration-v1` envelope and every role result must carry the same `snapshot_hash`; legacy `analysis-v1` envelopes omit it.

- `instrument`: exact A-share `code`, Chinese/official `name`, `market: A_SHARE`, and `exchange`.
- `as_of`, `market_status`, `verification`, and `trading_context`.
- `sources`: stable IDs, HTTPS URLs, provider, retrieval/effective times, status, adjustment, currency/unit, and `independent_group`.
- `price_checks`: source IDs, price, previous close, instrument name, and common trade date.
- exactly three `validation_rounds`: `provenance_freshness`, `cross_source_consistency`, and `risk_calculation_review`.
- reproducible `calculations` with source fields, Decimal-compatible operands, units, periods, expected results, and tolerances.
- `risk`: horizon, loss tolerance, at least three key risks, invalidators, and adverse scenario.
- `conclusion`: `verified`, `verified_with_limits`, or `insufficient_data`, plus confidence, summary, and reason.
- `execution`: `mode: research_only`, `broker_connected: false`, and `order_submission: false`.
- assumptions, known gaps, scenario questions, and opinions as distinct lists.

Validate locally:

```powershell
ashare-agent research analysis.json --output orchestration.json --json
ashare-agent validate analysis.json --require-independent --json
```

`orchestration.json` follows `orchestration-v1` and records the fixed six-role
order, sanitized rejected-evidence issues, and irreversible risk veto. A veto
returns exit code 3 and cannot be upgraded by the core adviser. This audit
artifact is not a complete fundamentals or news data product; a first-party
provenance-tagged news and policy adapter remains required. MiroFish is
downstream of the frozen base analysis.

The validator checks structure and deterministic consistency, including recalculation with Decimal semantics. JSON output is ASCII-safe. It does not prove a source is truthful; inspect the evidence itself.

For `official_filing_extraction`, require all seven fields and report the A-share `code`, `exchange`, fiscal period, original unit, first-party source URL, `retrieved_at`, data cut-off, freshness, statement page, PDF hash, and exact Tushare version. Each field must retain separate official and Tushare source IDs plus one zero-tolerance Decimal calculation. Missing, duplicate, ambiguous, stale, unit-inconsistent, version-inconsistent, or non-zero-delta evidence forces `insufficient_data`, preserves the irreversible risk veto, and cannot authorize directional text. Execution remains `research_only`.

For `official_announcement_event`, report only the A-share `code`, `exchange`, fixed event types, first-party source URL, source observation ID, publication date, `retrieved_at`, data cut-off, freshness, and `title_metadata_only` scope. Do not report announcement-title text in a public or live summary. Missing or incomplete classification forces `insufficient_data`; complete classification still does not replace first-party policy evidence, content interpretation, or corporate-action terms.

Render only validated evidence:

```powershell
ashare-agent report analysis.json --format html --output report.html
```

Keep UZI, adapter, investor-panel, and pipeline implementation details in
technical documentation or the machine audit artifact, not in the main report.
Never claim a component ran when it did not. Never substitute another ticker's
cache. Treat HTML as a local artifact containing potentially sensitive research
data.

Place optional scenario material only under the `scenario` namespace with the exact field `type: synthesized_scenario`. Reject it if the base evidence hash changes or if it contains probabilities, orders, changed base conclusions, or unsupported factual claims.
