# Official Financial Statement Extraction and Cross-Check Design

**Date:** 2026-08-02
**Status:** Approved
**Product mode:** Personal local `research_only`
**Scope:** Non-financial A-shares; latest complete annual report; consolidated
income statement; SSE, SZSE, and BSE

## Objective

Add the smallest deterministic slice that extracts seven exact values from an
official exchange-hosted annual-report PDF and cross-checks them against the
matching Tushare income-statement version. The result becomes one auditable
`official_filing_extraction` observation in `data-snapshot-v1`, seven
source-backed subtraction calculations in `analysis-v1`, and a stricter
`fundamentals_valuation` role gate in the six-role coordinator.

The slice proves only that the selected official statement and licensed-vendor
record agree on the seven fields. It does not produce a valuation, forecast,
recommendation, target price, or executable action. Existing missing technical,
news, policy, and corporate-action evidence continues to make the final research
result `insufficient_data`.

## Approved scope

The implementation covers:

- ordinary non-financial A-share issuers on SSE, SZSE, and BSE;
- the latest complete fiscal-year annual report available at the run cutoff;
- the consolidated income statement only;
- text-based, non-encrypted PDF files downloaded through the existing verified
  exchange attachment paths;
- exact extraction and cross-check of these existing Tushare income fields:

| Field | Official statement label |
| --- | --- |
| `basic_eps` | `基本每股收益` |
| `total_revenue` | `营业总收入` |
| `revenue` | `营业收入` |
| `operate_profit` | `营业利润` |
| `total_profit` | `利润总额` |
| `n_income` | top-level `净利润` |
| `n_income_attr_p` | `归属于母公司股东的净利润` or `归属于母公司所有者的净利润` |

The implementation must operate through the production code/exchange routing.
The three verified examples below are acceptance samples, not hard-coded issuer
rules.

## Explicit non-goals

This slice does not add:

- balance-sheet, cash-flow, quarterly, interim, preliminary, forecast, or
  restatement analysis;
- financial-sector statement layouts;
- OCR, image understanding, table-learning, LLM extraction, or manual values;
- a generic parser plugin framework, database, queue, or alternate vendor;
- fuzzy issuer matching, fuzzy row matching, inferred units, or inferred report
  versions;
- valuation ratios, growth models, forecasts, target prices, rankings, alerts,
  monitoring, portfolio logic, broker connectivity, or order submission;
- redistribution of Tushare payloads or exchange PDFs.

## Verified evidence basis

The design was checked against fresh live samples on 2026-08-02. These facts are
test evidence for parser shape and version rules, not permanent market facts.

| Code | Exchange | Official report | Official publish date | PDF host | Statement starts | SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| `603266.SH` | SSE | `2025年年度报告` | 2026-04-25 | `star.sse.com.cn` | page 79 | `6b471a5a7827b266b69611cdaca99290104e5bcb5dab70e76bf0e24157fcc950` |
| `000858.SZ` | SZSE | `五 粮 液：2025年年度报告` | 2026-04-30 | `disc.static.szse.cn` | page 56 | `09133e1f44b3bb4b2cebe211529ad68f5b04b6be10b43870f2a78c947d5910a4` |
| `920670.BJ` | BSE | `[定期报告]数字人:2025年年度报告` | 2026-03-13 | `www.bse.cn` | page 92 | `fdedfd2e78331d47885a3f46df2e111023984bce312ddb5b4f643e67ac236116` |

All three PDFs were unencrypted text PDFs, stated `单位：元`, and exposed the
seven rows through deterministic text extraction. Their normalized Decimal
values matched the corresponding Tushare annual income records exactly.

The BSE sample has an intentional provenance edge case: the official publish
date is 2026-03-13 while Tushare `ann_date` and `f_ann_date` are 2026-03-14. A
one-day cross-source date difference therefore cannot by itself reject an
otherwise unique and exact report match. The difference must be retained in the
observation and is accepted only under the strict version rule below.

## Design principles

1. Official filing text is the independent check; Tushare is never allowed to
   supply a missing official value.
2. Extraction is deterministic and reviewable. The same PDF bytes and method
   version must produce the same values, pages, and status.
3. Identity, period, version, statement, unit, row, and value gates are
   conjunctive. Passing one gate cannot compensate for another failure.
4. Ambiguity is data, not a parser invitation. Any unresolved ambiguity becomes
   a critical gap and keeps research `insufficient_data`.
5. Existing immutable execution controls remain `research_only=true`,
   `broker_connectivity=false`, and `order_submission=false`.

## Minimal architecture

The implementation adds one focused module and bounded integration changes:

- `filing_extraction.py` owns PDF validation, statement selection, row parsing,
  normalized official values, and cross-check results;
- `data_collection.py` passes the already validated cached PDF and matching
  Tushare income observation to the extractor, then adds the resulting captured
  dataset before building the immutable snapshot;
- `snapshot_analysis.py` projects the successful observation into two strict
  source records and seven reproducible subtraction calculations;
- `research_orchestrator.py` requires a complete successful seven-field
  cross-check before `fundamentals_valuation` may pass;
- existing schemas remain unchanged. `dataset_type` is already extensible,
  observation `values` already accepts flat scalar values and scalar arrays, and
  field-level `analysis-v1` sources can represent each reported value.

No generic extractor registry is introduced. One module with small pure helpers
is sufficient for this scope.

## Data flow

```text
resolved A-share code and exchange
  -> collect Tushare annual income versions as of cutoff
  -> collect official exchange annual-report metadata as of cutoff
  -> select one unique eligible full annual report and one unique vendor version
  -> use existing attachment validation and cache
  -> validate PDF envelope and extract text with pypdf
  -> locate one unique consolidated income statement
  -> parse seven unique current-period values with explicit units
  -> compare seven official Decimals with seven Tushare Decimals
  -> emit official_filing_extraction observation or critical gap/conflict
  -> freeze data-snapshot-v1 and snapshot hash
  -> project two sources plus seven subtract calculations into analysis-v1
  -> six roles read the same snapshot hash
  -> fundamentals_valuation passes only the exact cross-check gate
  -> unresolved domain gates keep final conclusion insufficient_data
```

The extractor receives local validated bytes or a validated cache path. It does
not perform network requests, follow redirects, or choose a different URL.

## Source and report identity contract

Before opening a PDF, collection must prove all of the following:

- the input code has already resolved to exactly one `SH`, `SZ`, or `BJ`
  instrument and matches the announcement metadata;
- the official item was published no later than `cutoff_at`;
- the title identifies a complete annual report for the target fiscal year;
- summaries, abstracts, English translations, quarterly/interim reports,
  cancellation notices, and titles marked `已取消` are ineligible;
- the target fiscal period is the latest complete annual period available no
  later than the cutoff, not merely the latest returned search row;
- the report body repeats the issuer identity, annual period, and full annual
  report identity consistently with metadata;
- exactly one non-cancelled eligible official full annual report exists for the
  code and fiscal year.

For this MVP, multiple non-cancelled eligible full annual reports for one fiscal
year are a critical `report_version_ambiguous` gap. The system does not infer a
correction chain from titles, publish order, or matching values. Explicit
correction-chain support belongs in a later design.

The observation must preserve code, exchange, issuer name, fiscal period,
official publish time, retrieval time, cutoff time, source URL, final URL,
official announcement identifier, PDF SHA-256, PDF byte size, and parser method
version. A mismatch or missing identity field fails closed.

## Tushare version contract

The matching licensed-vendor row must satisfy:

- exact `ts_code` and target fiscal-year `end_date`;
- `report_type == "1"` for consolidated statements;
- `comp_type == "1"` for a non-financial industrial/commercial issuer;
- `update_flag == "1"`;
- `ann_date` and `f_ann_date` are present and no later than the run cutoff;
- all seven required fields are present, finite, and Decimal-convertible;
- exactly one row remains after the complete version key is applied.

The complete key includes `ts_code`, `ann_date`, `f_ann_date`, `end_date`,
`report_type`, `comp_type`, and `update_flag`. The system must not deduplicate on
only code and period.

An official/Tushare publication-date delta of zero days is normal. A positive
delta of exactly one calendar day is accepted only when every report and vendor
version condition above is unique, no cancelled or competing official version
exists, and all seven values match exactly. The accepted delta is recorded as a
provenance warning; it is not silently normalized. A negative delta, a delta
larger than one day, duplicate vendor rows, missing version fields, or any value
difference fails closed.

Exact value equality participates in the one-day exception only as the final
conjunctive gate. It must never be used alone to discover or select a report.

## PDF input contract

The existing exchange downloader remains responsible for HTTPS, host allowlists,
redirect controls, MIME/signature checks, response limits, and SHA-256. The
extractor adds these document-level gates:

- PDF size is greater than zero and no more than the existing 50 MiB limit;
- the document opens through `pypdf` without repair warnings treated as success;
- the PDF is not encrypted;
- page count is between 1 and 400 inclusive;
- every page extraction is bounded and total extracted text is capped at 20 MiB;
- parsing runs in one short-lived child process with a 60-second hard deadline;
  the parent terminates the worker and fails closed on timeout or abnormal exit;
- at least one page contains usable text;
- the statement candidate and all seven rows are text-extractable;
- no OCR or fallback parser runs automatically.

`pypdf` is the only new runtime parsing dependency for this slice, pinned to a
reviewed compatible major range. PDF bytes and extracted full text remain local
cache artifacts and are not embedded in snapshots, reports, tests, or packages.

## Statement selection contract

A statement candidate page must contain all of:

- the exact heading `合并利润表`;
- an explicit unit declaration;
- the row label `营业收入`;
- a current-period and prior-period annual column header.

The candidate window begins on that page and may span at most four consecutive
pages. It ends before the next `母公司利润表`, cash-flow statement, balance
sheet, or equivalent top-level statement heading. Candidate text outside this
bounded window is not considered.

Exactly one candidate window must satisfy the contract. Zero candidates yield
`consolidated_income_statement_missing`; multiple candidates yield
`consolidated_income_statement_ambiguous`. Prose mentions of `合并利润表` are
rejected because they lack the required unit, revenue row, and annual columns.

## Unit contract

The statement must explicitly declare `人民币`/CNY and `单位：元` (spacing and
full-width punctuation may be normalized). The accepted units are:

- CNY yuan for revenue and profit fields;
- CNY yuan per share for `basic_eps`.

`万元`, `千元`, mixed units, omitted currency, omitted unit, or a unit changing
within the candidate window are rejected in this MVP. No multiplier is inferred.
Every observation preserves both the statement unit and per-field `value_units`.

## Row and number extraction contract

Row matching is label-specific and anchored. It must not use substring-only
matches that confuse parent and child rows:

- `revenue` cannot match `营业总收入`;
- `n_income` must match the top-level `净利润` row and cannot match continuing
  operations, discontinued operations, minority interest, or parent-attributable
  rows;
- `n_income_attr_p` accepts only the two explicit label variants in the scope
  table;
- every label must occur exactly once in the selected statement window after
  structural exclusions.

For each accepted row, the parser removes an optional note/reference column and
then reads the final two numeric columns as current period and prior period. The
current-period value is the first of those final two columns. A wrapped label or
number is accepted only when deterministic line joining produces one unique row;
otherwise extraction fails closed.

Number normalization may perform only these lossless operations:

- remove ASCII or Chinese grouping commas and ordinary spacing;
- normalize full-width or Unicode minus signs to ASCII `-`;
- convert surrounding parentheses to a negative sign;
- preserve the exact decimal scale in the extracted token for provenance;
- convert with `Decimal`, never binary floating point.

Blank markers, dashes, footnote-only cells, non-finite values, more than two
plausible value columns, duplicate rows, or unresolved line wrapping are
critical extraction gaps. None becomes zero.

## Cross-check contract

Cross-checking occurs only after both records independently pass their contracts.
For every field:

```text
delta = official_decimal - tushare_decimal
expected = 0
tolerance = 0
```

All seven deltas must equal exactly zero after lossless Decimal normalization.
No percentage, absolute, rounding, or materiality tolerance is allowed because
both sources report the same filed value in the same unit.

One unequal, missing, unparseable, non-finite, or differently unitized field
makes the entire official cross-check incomplete. Partial success is preserved
for audit detail but cannot pass the fundamentals role.

## Snapshot observation contract

Successful extraction adds one observation with:

- `dataset_type`: `official_filing_extraction`;
- `source_kind`: `first_party_exchange`;
- `evidence_class`: `first_party_reported`;
- `source_status`: `ok` only after every gate and all seven checks pass;
- `currency`: `CNY`;
- `unit`: `mixed`, because the observation contains both currency amounts and
  per-share values;
- explicit `value_units` for all seven fields;
- `raw_hash`: the official PDF SHA-256;
- `method_version`: `official-income-statement-v1`;
- `report_version`: the existing strict Tushare version object containing only
  `ann_date`, `f_ann_date`, `end_date`, `report_type`, `comp_type`, and
  `update_flag`;
- `known_gaps`: empty only for a complete successful observation;
- `values`: flat scalar keys for official announcement identity and publish
  precision, official and final URLs, fiscal period, date delta, statement
  start/end pages, unit text, each official/vendor/delta value, each matched
  label, the matched Tushare observation ID, ordered checked-field array, and
  overall cross-check status.

Snapshot Decimals are canonical strings, consistent with the current immutable
snapshot contract. The values object must include the exact ordered field set
and `cross_check_status == "matched"`; it does not contain nested objects. It
must not contain PDF bytes, full extracted text, Tushare Token, raw licensed
payloads, local cache paths, or mutable URLs without their hash/provenance
fields.

An extraction or version failure produces a typed critical snapshot gap. A
value disagreement also produces an unresolved critical conflict containing the
two observation identifiers and candidate values. Failed extraction must not
emit a successful first-party observation.

## Analysis projection contract

For a complete matched observation, `SnapshotAnalysisAdapter` projects:

- seven field-level first-party official sources derived from the extraction
  observation, each carrying one `reported_value` permitted by the strict
  schema;
- seven field-level licensed-vendor sources derived from the referenced original
  Tushare income observation, each carrying the matching `reported_value` and
  retaining that observation's vendor URL, retrieval time, and raw hash lineage;
- seven calculations, one per field, using `operation: "subtract"`;
- two `reported_value` operands per calculation, each carrying its source ID;
- `expected: 0`, `tolerance: 0`, the fiscal period, and exact field unit.

Calculation IDs and source IDs must be deterministic for the same snapshot.
The 14 logical sources may share URLs and retrieval metadata, but their IDs and
`reported_value` fields are field-specific. Projection must validate against the
existing strict `analysis-v1` schema and the packaged schema copy. Numeric
conversion is accepted only when serializing the projected JSON number and
reading that token back with `Decimal` reproduces the canonical snapshot value.
Any failed round trip is a critical precision gap; projection must not round to
fit.

The prior blanket financial gap is removed only when this exact matched
observation is present. Other financial limitations remain explicit assumptions
or gaps and cannot be hidden by the seven-field match.

## Six-role gate

`fundamentals_valuation` may return `pass` only when the frozen snapshot contains
exactly one relevant `official_filing_extraction` observation that has:

- matching target code, exchange, fiscal period, and snapshot hash lineage;
- `source_status == "ok"`;
- first-party source/evidence classifications;
- empty `known_gaps`;
- exact seven-field set;
- `cross_check_status == "matched"`;
- seven zero deltas and seven matching traceable calculations.

The role must not pass merely because any first-party observation exists. Any
missing calculation, duplicate observation, unresolved critical conflict, unit
problem, version problem, stale evidence, or incomplete field set returns
`insufficient_data` with a public issue describing the failed gate.

Passing this one role does not authorize a directional conclusion. The
coordinator, risk auditor, and final conclusion continue to fail closed when
technical, news/policy, corporate-action, freshness, or other critical evidence
is unresolved. The irreversible risk veto remains unchanged.

## Cutoff and freshness contract

Every run and report must state:

- A-share code and exchange;
- fiscal period and official report version;
- `as_of` market date and exact `cutoff_at` timestamp with timezone;
- official publication value at source precision, plus retrieval time;
- Tushare `ann_date`, `f_ann_date`, and retrieval time;
- source URLs, provider/source kinds, units, and hashes;
- freshness age at cutoff using the source's stated date/time precision, and any
  accepted one-day date delta. Missing time-of-day is recorded as date precision
  and is never invented.

No source item published or vendor version announced after `cutoff_at` may enter
the snapshot. A report is complete for this slice only if both matching source
records were retrievable and version-resolved by the cutoff. Runtime freshness
is measured against the requested cutoff, not against the machine clock alone.

Because an annual report is period evidence rather than an intraday quote, this
slice does not invent a fixed expiry interval. Freshness means: latest eligible
complete annual report as of cutoff, no later correction/cancellation known by
cutoff, and both retrieval timestamps preserved. If latest-status completeness
cannot be proven, the result is stale/ambiguous and `insufficient_data`.

## Fail-closed matrix

| Condition | Snapshot result | Role/final behavior |
| --- | --- | --- |
| code/exchange/issuer mismatch | critical identity conflict | `insufficient_data`; risk veto retained |
| no unique complete annual report | critical version gap | `insufficient_data` |
| cancelled or competing report | critical version gap | `insufficient_data` |
| Tushare row missing/duplicate/wrong version | critical vendor-version gap | `insufficient_data` |
| PDF invalid, encrypted, oversized, textless, or over page cap | critical extraction gap | `insufficient_data` |
| zero or multiple statement candidates | critical statement gap | `insufficient_data` |
| missing/unsupported/changed unit | critical unit gap | `insufficient_data` |
| missing, duplicate, or ambiguous row | critical field gap | `insufficient_data` |
| any official/Tushare value differs | unresolved critical conflict | `insufficient_data`; no tolerance |
| publication delta outside accepted rule | critical version conflict | `insufficient_data` |
| precision lost in analysis projection | critical calculation gap | `insufficient_data` |
| all seven fields match | fundamentals role may pass | final still observes all other gates |
| any downstream risk veto | snapshot remains auditable | directional text suppressed; `insufficient_data` |

`insufficient_data`, critical gaps, risk vetoes, and suppression of directional
buy/sell text remain mandatory. Error paths must never produce `buy`, `sell`,
`overweight`, `underweight`, `买入`, `卖出`, or equivalent actionable language.

## Error model

The module uses narrow internal errors or result codes grouped as:

- `pdf_invalid`;
- `pdf_encrypted`;
- `pdf_resource_limit`;
- `pdf_text_missing`;
- `report_identity_mismatch`;
- `report_version_ambiguous`;
- `statement_missing`;
- `statement_ambiguous`;
- `unit_missing_or_unsupported`;
- `field_missing`;
- `field_ambiguous`;
- `number_invalid`;
- `vendor_version_missing_or_ambiguous`;
- `publication_date_conflict`;
- `cross_check_mismatch`;
- `projection_precision_loss`.

The current snapshot gap-code enum remains unchanged. Internal details map to
the existing public codes: identity failures to `identity_mismatch`, unit
failures to `unit_unknown`, version/date failures to `version_conflict`, bounded
or missing document/field failures to `truncated`, `unavailable`, or
`source_error` as applicable. The specific internal code remains in the
deterministic gap ID and bounded reason; no generic schema expansion is needed.

Public CLI/report errors state the code, exchange, period, failed gate, cutoff,
and remediation without exposing secrets or licensed raw data.

## TDD strategy

Implementation follows red-green-refactor in these bounded layers:

1. PDF and identity envelope tests.
2. Statement-candidate and boundary tests.
3. Exact row, number, and unit parser tests.
4. Report/version selection and BSE one-day exception tests.
5. Seven-field Decimal cross-check tests.
6. Snapshot observation, gap, and conflict tests.
7. `analysis-v1` projection and schema tests.
8. Six-role and final fail-closed regression tests.
9. CLI/package/Skill documentation tests.

Unit tests use minimal generated text PDFs or isolated `pypdf` reader doubles.
They must not commit exchange PDFs, extracted full report text, Tushare payloads,
or credentials. Fixtures include:

- all seven successful labels and both parent-attributable variants;
- commas, spaces, Unicode minus, and parenthesized negatives;
- optional note columns and deterministic line wraps;
- prose heading false positives;
- mother-company table boundaries;
- duplicate/missing rows and duplicate statement candidates;
- `万元`, missing units, changed units, encrypted/textless/oversized/page-capped
  documents;
- parser child-process timeout and abnormal exit;
- cancelled/competing official reports and duplicate Tushare versions;
- same-day and accepted one-day publication dates, plus rejected negative and
  larger deltas;
- each of seven one-field mismatches;
- Decimal precision loss during strict JSON-schema projection;
- role false positives from partial or forged first-party observations;
- risk veto and directional-language suppression on every critical path.

Opt-in live tests may re-fetch the three verified samples only when credentials
and network flags are explicitly present. They assert source identities, hashes
when stable, field values, units, dates, and current cutoff metadata. Live tests
are evidence of current integrations, not substitutes for deterministic unit and
repository tests.

## Documentation and Skill changes

The implementation updates only documentation that describes behavior:

- data-source provenance, version, cutoff, unit, freshness, and licensing rules;
- architecture flow from official PDF to snapshot, analysis, and role gate;
- CLI output fields and typed errors if the command surface changes;
- the project `a-share-super-agent` Skill and report contract so every result
  states code, exchange, source, fiscal period, cutoff, freshness, and gaps;
- security guidance for local caches, untrusted PDF parsing, resource caps,
  credential redaction, and no external transmission.

MarkItDown is not used in the production extraction path. It remains available
for relevant document-to-Markdown tasks but cannot become a factual fallback for
this deterministic financial gate.

## Security, license, and privacy

- Parse exchange PDFs as untrusted input with strict byte, page, text, and time
  bounds; do not execute embedded content or follow document links.
- Keep `trust_env=False` and existing host/redirect/TLS gates in network clients.
- Never log or serialize `TUSHARE_TOKEN`.
- Do not commit or package vendor payloads, exchange PDFs, full extracted text,
  local cache paths, or generated research reports.
- Record only normalized values and provenance needed for audit.
- Preserve `external_transmission_allowed=false` for licensed/vendor and cached
  report content unless explicit rights are documented.
- Personal local research use does not establish commercial or redistribution
  rights.

## Acceptance criteria

The slice is complete only when all of these are freshly verified:

1. Production code supports the strict seven-field flow for SH, SZ, and BJ
   instruments without issuer-specific branches.
2. The three current live samples produce exact official/Tushare equality with
   code, exchange, fiscal period, units, source URLs, cutoff, retrieval time,
   freshness, PDF hash, and version fields preserved.
3. Every ambiguity and mismatch in the fail-closed matrix produces a typed
   critical gap/conflict and no successful first-party observation.
4. `data-snapshot-v1` freezes a deterministic matched observation and hash.
5. `analysis-v1` validates 14 field-level sources and seven deterministic
   zero-delta calculations with traceable official and vendor provenance.
6. `fundamentals_valuation` passes only for the complete exact match and returns
   `insufficient_data` for partial or forged observations.
7. Final output remains `insufficient_data` while other critical domain gaps or
   risk vetoes remain, with no directional buy/sell language.
8. Unit, focused integration, schema/package, repository-safety, and full test
   suites pass; Ruff, compile checks, and diff checks pass.
9. No secret, PDF, raw licensed payload, cache artifact, or generated report is
   staged or committed.
10. No trading action, broker call, commit, or push occurs as part of this goal.

## Deferred follow-on work

After this slice is accepted, separate designs may cover:

- explicit corrected-report chains and restatements;
- balance-sheet and cash-flow extraction;
- unit scaling after additional official-layout evidence;
- financial-sector statements;
- audited second-source historical prices;
- first-party news/policy and corporate-action resolution;
- valuation models that consume fully verified statements.

Each follow-on must keep code, exchange, source, period, cutoff, freshness,
counter-evidence, and fail-closed behavior explicit.
