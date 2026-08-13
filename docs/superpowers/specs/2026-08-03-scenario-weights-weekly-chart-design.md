# Evidence-Weighted Scenarios And Weekly Chart Design

Date: 2026-08-03

## Goal

Upgrade every AShareTrace single-stock HTML report so an ordinary reader can:

1. See separate short-term and medium-term bull/bear scenario weights.
2. Trace every percentage to fixed factor weights, evidence scores, and data coverage.
3. Read a professional five-session candlestick and volume chart without remote assets.
4. Understand that scenario weights are not calibrated price probabilities, return promises, or trading instructions.

The first upgraded report is `688018.SH` (Espressif Systems / 乐鑫科技).

## Scenario Horizons

- Short term: the next 20 completed A-share trading sessions.
- Medium term: the next 6 to 12 months.

The report must never combine these horizons into one percentage.

## Fixed Factors And Weights

Short-term weights:

| Factor | Weight |
| --- | ---: |
| Price trend and volatility | 30% |
| Volume and liquidity | 15% |
| Announcements and events | 20% |
| Fundamentals | 15% |
| Valuation | 10% |
| Data quality and freshness | 10% |

Medium-term weights:

| Factor | Weight |
| --- | ---: |
| Earnings growth and profit quality | 30% |
| Valuation | 20% |
| Cash flow and balance sheet | 15% |
| Products and industry outlook | 15% |
| Governance and announcement risk | 10% |
| Data quality and freshness | 10% |

Weights are constants in the Skill helper. A report cannot silently change them.

## Evidence Scoring

Each factor receives one score from the completed six-role analysis:

- `+2`: strong positive evidence, independently checked where required.
- `+1`: moderate positive evidence.
- `0`: verified evidence is genuinely balanced.
- `-1`: moderate negative evidence or risk.
- `-2`: strong negative evidence or risk.
- unavailable: required evidence is missing, stale, conflicting, or not reproducible.

Every available score requires a plain-language rationale and at least one evidence reference. Missing evidence is unavailable, never zero.

For each horizon:

```text
available_weight = sum(weight for available factors)
coverage = available_weight / 100
evidence_balance = sum(weight * score / 2) / available_weight
adjusted_balance = evidence_balance * coverage
bull_weight = round(clamp(50 + 40 * adjusted_balance, 10, 90))
bear_weight = 100 - bull_weight
```

This makes incomplete evidence pull the result toward `50% / 50%`. The HTML displays factor weights, scores, rationales, evidence links, coverage, formula, and rounding.

If `available_weight` is zero, the report suppresses both numbers instead of showing a false `50% / 50%`. Identity or latest completed-trading-day failure also suppresses both numbers. Other critical research gaps may leave low-coverage evidence weights visible, but they are not a directional conclusion: the irreversible risk veto still blocks buy/sell, position, target-price, and timing language.

## Weekly Market Chart

The HTML embeds a self-contained SVG chart built from the five latest completed A-share trading sessions available at the report cut-off. It includes:

- open, high, low, and close candlesticks;
- A-share colors: red for an up day and green for a down day;
- volume bars;
- MA5 and MA10 overlays calculated from enough preceding sessions;
- date axis, price axis, volume scale, weekly return, weekly high/low, and source label;
- a corporate-action warning when unadjusted values are not comparable.

The chart uses no CDN, remote JavaScript, or remote font. Its data table remains in the HTML for accessibility and exact-value inspection. MACD, RSI, and Bollinger Bands are excluded from the one-week view because they add noise and can imply unsupported precision.

## Report Rules

The user-facing report calls the percentages `evidence-weighted scenario weights`, not forecast probabilities. It explains the term in ordinary Chinese and keeps the existing requirements for:

- A-share code and exchange;
- cut-off, `Asia/Shanghai`, market status, retrieval time, and freshness;
- three validation rounds;
- sources and URLs;
- bull and bear mechanisms;
- valuation, risks, invalidators, and data gaps;
- standalone UTF-8 HTML and research-only execution.

Internal role IDs, hashes, schema keys, and machine status codes stay outside the main HTML.

## Implementation Scope

Tracked repository changes:

- update the project Skill and its report, risk, and workflow references;
- add a deterministic standard-library scenario-weight helper;
- add focused tests for weights, coverage, missing evidence, bounds, and evidence requirements;
- update Chinese and English README feature descriptions;
- add the design and implementation documentation needed to reproduce the behavior.

Generated local changes:

- refresh the `688018.SH` evidence cut-off and completed-trading-day data;
- generate the factor audit, scenario weights, weekly SVG, and upgraded standalone HTML;
- browser-test desktop and mobile layouts and open the report locally.

Synchronized Skill copies:

- repository: `skills/a-share-super-agent`;
- local project Skill: `<workspace-root>\skills\a-share-super-agent`;
- installed Codex Skill: `<codex-home>\skills\a-share-super-agent`;
- desktop marketplace Skill: `<desktop-skill-root>\ashare-trace`;
- rebuild `<desktop-skill-root>\AShareTrace-skill.zip` from the updated desktop Skill.

The public marketplace Skill keeps the invocation name `$ashare-trace`; the repository-compatible invocation `$a-share-super-agent` remains unchanged.

## Verification

1. Helper tests prove weights sum to 100, bull plus bear equals 100, missing evidence reduces coverage, bounds remain 10-90, and unreferenced scores are rejected.
2. Chart checks prove exactly five completed sessions, valid OHLC relationships, deterministic MA5/MA10 values, and no in-progress market session.
3. HTML checks use a real Chrome browser at desktop and mobile sizes. They verify UTF-8, internal navigation, source links, scenario explanations, chart/table presence, no overflow or overlap, and no console or page errors.
4. Skill-copy hashes must match for the project, local, and installed copies. The desktop package may differ only where its public name and packaging text intentionally differ.
5. The rebuilt ZIP is opened and its required files are verified before delivery.
6. Run the repository test suite, inspect the final diff, commit the approved changes, and push the current GitHub default branch.

No broker, order, deployment, money movement, or trading operation is in scope.
