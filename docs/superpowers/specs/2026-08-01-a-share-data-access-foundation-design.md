# Auditable A-Share Data Access Foundation Design

**Date:** 2026-08-01
**Status:** Approved
**Decision:** Scheme A — direct, fail-closed adapters with immutable normalized snapshots
**Product mode:** Personal local `research_only`

## Objective

Add the first real and auditable A-share data layer to the existing deterministic
six-role coordinator. The data layer must collect licensed Tushare data and
first-party SSE, SZSE, and BSE announcements, preserve provenance and conflicts,
recalculate critical values, and freeze one normalized snapshot before any
research role interprets the evidence.

This specification is one releaseable vertical slice. It does not claim that the
broader super-agent product is complete. Fundamental and valuation models,
technical analysis, news and policy interpretation, portfolio analytics,
bias-controlled backtests, monitoring, alerts, and the product UI remain
follow-on specifications. Until their adapters exist and pass the evidence
contract, the corresponding roles continue to return `insufficient_data`.

## Verified starting state

The repository already provides:

- `analysis-v1` and `orchestration-v1` contracts;
- a deterministic six-role coordinator and irreversible risk veto;
- `ashare-agent research` with immutable `research_only/false/false` controls;
- deterministic evidence and scenario hashes;
- a safe HTML report adapter;
- optional MiroFish execution downstream of a frozen base report.

Live probes on 2026-08-01 confirmed that the locally configured Tushare account
can call `stock_basic`, `daily`, `income`, and `moneyflow`. Each representative
request returned HTTP 200, JSON `code: 0`, valid `fields/items`, and a matching
`600519.SH` row. The daily sample passed OHLC and change recalculation checks.
This proves only the tested account permissions at that time; it does not prove
all API permissions, future availability, SLA, or commercial authorization.

Read-only audits also confirmed real announcement metadata and PDF retrieval for
SSE, SZSE, and BSE, subject to their distinct request, pagination, anti-bot, and
content-validation requirements.

## Considered approaches

### A. Direct strict adapters — selected

Use the existing `httpx` dependency. Implement small source-specific clients,
normalize their results into one snapshot contract, and fail closed at every
transport, application, identity, unit, version, pagination, and license gate.

This minimizes dependencies, avoids unsafe upstream defaults, and gives the
project exact control over secret handling and audit semantics.

### B. Vendor SDK plus upstream scrapers

The Tushare SDK and AKShare provide faster coverage, but add dependencies and
inherit ambiguous proxy, HTTP, fallback, missing-data, unit, and provider-model
semantics. Existing upstream code also swallows errors and sometimes maps empty
or unrelated market-wide records to a target stock. This approach is rejected.

### C. General provider plugin framework

A generic DAG or plugin system would support many providers, but adds discovery,
configuration, retry, trust, versioning, and determinism complexity before one
strict production adapter exists. Defer until at least two licensed vendors have
stable, tested contracts.

## Non-negotiable boundaries

- A-shares only; code and exchange resolve before broader collection.
- Execution remains `research_only`; broker connectivity and order submission
  remain permanently `false`.
- No account, position, order, money-movement, or guaranteed-return capability.
- The first release is personal, local, and non-commercial.
- Source code may be open source, but Token values, vendor payloads, local
  snapshots, cached PDFs, and generated reports are never committed or bundled.
- Buying Tushare points is not commercial or redistribution permission.
  Multi-user, hosted, SaaS, or commercial use requires written data authorization.
- Missing, failed, stale, truncated, ambiguous, or conflicting critical data is
  never converted to zero, neutral, or “no event.” It yields `insufficient_data`.
- MiroFish and any future LLM run only after the base report is frozen and cannot
  alter evidence, validation rounds, confidence, veto, or execution controls.

## Architecture and data flow

```text
source-check
  -> direct Tushare and exchange collection
  -> transport and application-status gates
  -> identity, period, unit, adjustment, and report-version normalization
  -> independent-source checks and Decimal recalculation
  -> explicit conflict and gap retention
  -> immutable DataSnapshot plus SHA-256
  -> six roles read the same snapshot hash
  -> irreversible risk audit
  -> frozen base report
  -> optional, non-authoritative MiroFish scenario
```

The implementation adds only the minimum source boundary needed by this slice:

- `TushareHttpClient` for the fixed HTTPS API;
- `ExchangeAnnouncementClient` with separate SSE, SZSE, and BSE request paths;
- `DataSnapshotBuilder` for normalization, cross-check records, conflicts, gaps,
  canonical JSON, and hashing;
- `SnapshotAnalysisAdapter` for a deterministic, lossy projection from
  `data-snapshot-v1` into the existing strict `analysis-v1` fields;
- a backward-compatible `snapshot_hash` field in `orchestration-v1`, required
  for snapshot-backed runs and absent only for legacy `analysis-v1` runs;
- bounded changes to `research_orchestrator.py` so roles receive the snapshot
  and its hash in addition to the projected base analysis;
- CLI commands `source-check` and `collect`;
- one versioned snapshot schema in canonical and packaged locations.

No database, queue, generic provider registry, pandas data frame layer, or new
agent framework is added.

### Contract bridge and hash lineage

`analysis-v1` remains strict and unchanged. Rich snapshot fields such as
`raw_hash`, `source_kind`, `license_status`, coverage proofs, and conflicts are
not inserted into its closed source objects. Instead:

1. every accepted raw response produces a `raw_hash`;
2. canonical `data-snapshot-v1` produces `snapshot_hash`;
3. `SnapshotAnalysisAdapter` projects only representable fields into an
   `analysis-v1` candidate and produces the existing orchestration `input_hash`;
4. `EvidenceGate` validates that projection and produces `evidence_hash` when
   valid;
5. `orchestration-v1.snapshot_hash`, `input_hash`, and `evidence_hash` preserve
   the complete lineage without weakening `analysis-v1`.

For a snapshot-backed run, all six roles receive the same `snapshot_hash`.
Domain roles may read normalized snapshot evidence but cannot mutate it. Values
that cannot be represented safely in `analysis-v1` remain in the snapshot and
become explicit role gaps; the adapter never drops them silently or guesses a
replacement. `ashare-agent research` accepts either legacy `analysis-v1` or
`data-snapshot-v1` by exact schema version, then follows the matching path.

## Tushare contract

`TushareHttpClient` uses only `https://api.tushare.pro` and the existing
`httpx` dependency. It must:

- read `TUSHARE_TOKEN` from the process environment only;
- use `trust_env=False`, verified TLS, bounded timeouts and response size, and
  no automatic redirects;
- verify the final scheme and host;
- send `api_name`, Token, parameters, and explicit fields in the JSON body;
- require HTTP success, JSON content, `code == 0`, and valid `data.fields/items`;
- treat every non-zero business code, malformed response, empty required result,
  or truncation risk as a typed source failure;
- redact the Token from logs, exceptions, CLI JSON, reports, and test artifacts;
- preserve `ann_date`, `f_ann_date`, `end_date`, `report_type`, `comp_type`, and
  `update_flag` for financial report versions;
- preserve explicit units, currency, adjustment method, effective time,
  retrieval time, pagination state, and raw SHA-256;
- never deduplicate financial statements by only `ts_code + period`.

The client permits at most 50 Tushare requests per rolling minute in this
personal release. This conservative local budget is below the verified account
entitlement and avoids adding a dynamic points-to-rate policy before it is
needed.

Initial licensed fields cover instrument identity, unadjusted daily OHLCV,
income statements, and vendor money-flow observations. Further balance-sheet,
cash-flow, indicators, corporate actions, and valuation fields require their own
field and unit tests before a domain role may depend on them.

Collection does not make a single-vendor financial value independently verified.
Until an official filing value is extracted with matching issuer, period, unit,
and report version, the fundamentals role must retain the Tushare value as
`licensed_vendor_reported` and return `insufficient_data` for any directional or
valuation claim that critically depends on it. Critical price facts continue to
require the existing independent Tencent and Sina quote checks on one trade date;
Tushare may be an additional observation, not a replacement for independence.

## Independent-source matrix

Independence is evaluated per fact, not per request count. Different endpoints
or models from one provider remain one independent group.

| Fact | Primary evidence | Independent check | Rule on failure |
| --- | --- | --- | --- |
| Instrument identity and exchange | matching SSE/SZSE/BSE issuer metadata | Tushare `stock_basic` | mismatch is critical |
| Latest price, previous close, and trade date | existing Tencent HTTPS quote | existing Sina HTTPS quote | same trade date; existing 0.5% relative price tolerance; otherwise `insufficient_data` |
| Tushare historical OHLCV | Tushare `daily` | no audited historical second source in this slice | collect as `licensed_vendor_reported`; technical directional claims remain `insufficient_data` |
| Financial statement value | Tushare statement row with full version fields | exact value extracted later from the matching official filing | until extraction exists, valuation claims depending on the value remain `insufficient_data` |
| Announcement identity and body | official exchange metadata and verified PDF | optional CNINFO distribution copy | exchange is authoritative; CNINFO does not create a second origin |
| Vendor money flow | Tushare model | none authoritative | always non-authoritative and non-directional |

This matrix intentionally leaves historical technical and financial-value gaps
visible. A later audited historical-price source and official filing extractor
are required before those domain roles can become directional.

## Exchange announcement contracts

Each exchange uses a dedicated request and parser path. Shared success means a
valid application response, matching instrument identity, self-consistent
pagination, and verified attachment metadata. HTTP 200 alone never means success.
Public exchange access uses one in-flight request per host and at most one request
per second. Connect, write, and pool timeouts are five seconds; read timeout is
20 seconds. JSON is capped at 8 MiB. Each PDF is capped at 50 MiB and one run is
capped at 250 MiB of PDFs.

Logically idempotent reads, including POST-based query endpoints, may make at
most three total attempts. Retry only 429, 500, 502, 503, and 504 with delays of
0.5 and 1 second; honor `Retry-After` only up to 30 seconds. A configured 403 is
not retried. Permission, identity, schema, content, and license failures are not
retried.

### SSE

- Query `https://query.sse.com.cn/security/stock/queryCompanyBulletin.do`.
- Send the official SSE Referer and a bounded user agent.
- Treat `success: false`, system-busy content, repeated pages, or inconsistent
  `pageHelp.total/pageCount` as source failure.
- Keep `pageHelp.pageNo` and `beginPage` synchronized; paging is one-based.
- Resolve metadata PDFs only to `static.sse.com.cn`. If that fixed host returns
  an identified JavaScript cookie challenge, allow one direct request for the
  identical path on the fixed first-party mirror `star.sse.com.cn`. Do not
  accept mirror URLs as metadata input, execute JavaScript, replay challenge
  cookies, follow cross-host redirects, or relax PDF validation.
- Reject anti-bot HTML even when status is 200. A PDF succeeds only after final
  host, MIME, size, and `%PDF-` magic validation. If the challenge cannot be
  completed by the approved transport, retain metadata and mark body evidence
  unavailable; do not claim the filing body was verified.

### SZSE

- POST JSON to `https://www.szse.cn/api/disc/announcement/annList` with
  `Content-Type: application/json`.
- Paging is one-based; validate `announceCount` against returned pages.
- Resolve attachments only to `disc.static.szse.cn`.
- GET, form bodies, HTML errors, false empty results, identity mismatches, and
  inconsistent totals fail closed.

### BSE

- POST form data to
  `https://www.bse.cn/disclosureInfoController/companyAnnouncement.do`.
- Use the official Referer, browser user agent, `X-Requested-With`, cookie
  continuity, and a bounded redirect policy for the same allowlisted host.
- Use the fixed ASCII callback identifier `jQuery331_ashare_agent`. Parse only a
  full-response match of `callback(JSON)` with an optional trailing semicolon.
  Never use `eval`; reject tags, extra script, a different callback, or trailing
  non-whitespace before validating the JSON schema.
- Paging is zero-based with 20 records per page; validate `number`, `size`,
  `totalElements`, and `totalPages`.
- Preserve old/new code mappings and deduplicate by announcement ID and PDF
  hash, not by code and title alone.
- Resolve PDFs only to the allowlisted BSE host and apply MIME, magic, size, and
  hash checks.

CNINFO is not a primary source in this slice. It may later act as a distribution
completeness check, but never as an independent origin for the same statutory
fact and never as a replacement for exchange identity checks.

## Snapshot and evidence contract

Every normalized observation records at least:

```text
instrument_code, exchange, dataset_type
effective_at, retrieved_at, timezone, market_status
provider, source_url, endpoint, source_kind, source_status
raw_hash, currency, unit, adjustment_method
report_version, method_version, license_status
external_transmission_allowed, authorization_reference, known_gaps
```

Each requested dataset also records a coverage proof: requested and actual
start/end, requested and returned security identity, row/page/file counts,
source-reported totals, configured limits, and `complete: true|false` with a
bounded reason.

The snapshot has a collection status distinct from an analysis conclusion:

- `complete`: every requested critical dataset passed its source contract;
- `partial`: only explicitly optional, non-critical datasets failed;
- `insufficient_data`: a requested critical dataset failed or conflicts remain.

`complete` never means a stock conclusion is `verified`. Directional eligibility
is derived later by the existing three-round evidence and role gates.

Allowed `license_status` values are `personal_noncommercial`,
`commercial_authorized`, `review_required`, and `prohibited`. Current Tushare
observations use `personal_noncommercial`. Public first-party access does not by
itself prove redistribution rights, so exchange material remains
`review_required` for any use beyond private local research.

Evidence classes are closed and explicit:

- `first_party_reported`
- `licensed_vendor_reported`
- `public_secondary`
- `provider_derived`
- `calculated`
- `synthesized_scenario`

Canonical snapshot JSON uses sorted keys, compact separators, UTF-8, and
SHA-256. Hash input excludes volatile file paths and generation-only metadata,
but includes evidence values, provenance, effective/retrieval times, units,
versions, source status, gaps, and conflicts. Repeating normalization over the
same captured input produces the same hash.

All six roles receive the same frozen snapshot hash. Domain roles may append
analysis only; no role may modify source observations. Rejected evidence remains
available in the orchestration envelope without manufacturing a valid base
analysis.

## Conflict and error semantics

Conflicts are never averaged, voted away, or silently overwritten. The snapshot
keeps all candidates, source IDs, units, periods, versions, severity, attempted
resolution, and rationale. Identity, exchange, date, price, unit, adjustment,
and report-version conflicts are critical until resolved by stronger evidence.
First-party statutory disclosures arbitrate issuer facts. If they do not resolve
the conflict, final status is `insufficient_data`.

Typed failure states include:

- `permission_denied`
- `rate_limited`
- `source_error`
- `stale`
- `truncated`
- `identity_mismatch`
- `unit_unknown`
- `version_conflict`
- `unavailable`
- `not_disclosed`
- `provider_model_only`

An empty response is not equivalent to `not_disclosed`. It becomes a confirmed
absence only when the source contract, requested period, pagination, identity,
and known-positive controls prove the query completed correctly.

Exactly three validation rounds remain mandatory:

1. provenance and freshness;
2. independent-source and calculation consistency;
3. risk and adversarial review.

All pass yields `verified`; non-critical warnings yield
`verified_with_limits`; any critical failure yields `insufficient_data`.
The risk veto is irreversible.

## Capital-flow semantics

Tushare money-flow fields describe a vendor-defined order-size and active-trade
classification. They are `provider_derived`, not an exchange fact or investor
identity. They may be displayed as bounded auxiliary evidence, but cannot alone:

- create a directional conclusion;
- raise confidence;
- clear a risk veto;
- change a `verified` state;
- establish causality.

Two vendors using similar taxonomies do not create authoritative independent
confirmation. Official margin-financing and LHB records may be collected as
first-party facts, but must match target code and exchange. The audited UZI path
that attaches the latest market-wide top-five margin rows to an arbitrary target
stock is prohibited and receives a regression test.

Post-2024 northbound individual buy/sell or net-buy fields are not synthesized
when official disclosure does not provide them. Missing disclosure is
`unavailable`, never zero.

## Secrets, caching, and external transmission

- Token values never appear in CLI arguments, configuration files, errors,
  logs, JSON, HTML, fixtures, snapshots, package metadata, or Git history.
- Tushare raw responses are validated in memory and not persisted by default.
- Local snapshots retain normalized fields, provenance, gaps, and raw hashes.
- Public exchange PDFs may be stored in the private local cache after content
  validation.
- `.ashare-agent` runtime data, snapshots, cached files, reports, and temporary
  downloads remain Git-ignored and excluded from distributions.
- Every observation carries `license_status`,
  `external_transmission_allowed`, and an optional non-secret
  `authorization_reference`. The Boolean defaults to `false` and may be true
  only when the recorded authorization explicitly covers the destination and
  processing purpose. User confirmation is privacy consent, not a data license.
- `personal_noncommercial`, `review_required`, and `prohibited` observations
  cannot be transmitted to MiroFish, an LLM, Zep, a hosted service, or another
  user. The seed builder also removes calculations from which excluded vendor
  values can be reconstructed. If the remaining seed is insufficient, scenario
  execution fails closed.
- MiroFish receives no Token, vendor payload, cache file, or unredacted secret.
  Explicit external-data confirmation remains required after the license gate,
  but cannot override it. Only the minimum frozen, sanitized, independently
  authorized seed may leave the process boundary.
- This personal release relies on Windows user environment and account ACLs.
  It does not add a custom encryption system. A commercial release requires a
  managed secret store and a licensed data-retention design.

## CLI behavior

```text
ashare-agent source-check [--json]
ashare-agent collect CODE [--as-of YYYY-MM-DD] --output PATH [--json]
ashare-agent research INPUT --output PATH [--json]
```

`source-check` verifies configuration presence, endpoint policy, permissions,
and source readiness without printing secrets. Explicit invocation authorizes
only low-cost readiness probes; it does not persist raw responses.

`collect` resolves the A-share instrument, gathers fixed bounded datasets, writes
one snapshot atomically, and returns a bounded summary with source states,
coverage proofs, conflicts, hash, and recovery steps. `--as-of` defaults to the
current `Asia/Shanghai` date. Future dates are rejected. The historical cut-off
is the latest completed trading day on or before `as_of`; an open trading day is
not treated as completed.

Fixed collection coverage is:

- one current `stock_basic` identity row;
- existing Tencent and Sina latest quote checks;
- 260 completed trading days of unadjusted Tushare `daily`, maximum 400 rows;
- 60 completed trading days of Tushare `moneyflow`, maximum 100 rows;
- the latest 20 distinct financial `end_date` periods announced by `as_of`,
  retaining every report version, maximum 200 income rows;
- official exchange announcement metadata for the preceding 365 calendar days;
- complete annual reports for the latest five fiscal years;
- attachment bodies for the latest 20 ordinary announcements and five annual
  reports, still subject to the 250 MiB per-run cap.

Exchange collection stops at 50 pages or 1,000 metadata records. Reaching a
row, page, file, response-size, or aggregate-size limit while the source reports
more data sets `truncated` and forces snapshot `insufficient_data`. Every dataset
records requested start/end, actual earliest/latest, rows, pages, reported total,
selected attachments, and a machine-checkable completeness result. Historical
backfill or custom unbounded windows are a separate future command.

`research` keeps legacy `analysis-v1` behavior and additionally accepts exact
`data-snapshot-v1`, invokes `SnapshotAnalysisAdapter`, passes the immutable
snapshot to all six roles, and records the complete hash lineage.

Stable exit codes:

- `0`: requested collection and critical evidence gates passed;
- `2`: usage or schema error;
- `3`: critical evidence missing or conflicting (`insufficient_data`);
- `4`: transport or endpoint-policy failure.

No broker, account, position, funds, order, or money flags exist.

## Verification and acceptance

### Deterministic automated tests

Use `httpx.MockTransport` for CI. Cover:

1. successful Tushare and exchange responses;
2. missing Token, non-zero Tushare business codes, malformed JSON, invalid
   `fields/items`, empty required results, response caps, and pagination limits;
3. proxy bypass, redirect rejection, allowlisted hosts, HTML masquerading as
   JSON/PDF, wrong MIME, missing PDF magic, timeouts, 403, 429, 5xx, and bounded
   retry behavior;
4. SSE missing Referer and page-number coupling;
5. SZSE wrong method or content type and false empty results;
6. BSE missing browser session, JSONP failure, zero-based paging, code migration,
   and duplicate attachments;
7. identity, date, unit, adjustment, and report-version conflicts;
8. missing values never becoming zero, neutral, or no event;
9. market-wide margin rows never attaching to a target stock;
10. vendor money flow never changing confidence, veto, verified state, or
    directional output;
11. post-2024 missing northbound individual flows remaining `unavailable`;
12. fixed collection windows, coverage proofs, and every configured truncation
    limit;
13. deterministic canonical snapshots and hashes from fixed captured input;
14. exact `raw_hash -> snapshot_hash -> input_hash -> evidence_hash` lineage,
    including both legacy and snapshot-backed research runs;
15. all six roles receiving the same snapshot hash and preserving an irreversible
    risk veto;
16. external transmission denied for every unlicensed value and reversible
    calculation even when user confirmation is present;
17. MiroFish success, failure, timeout, or malicious fact override leaving the
    frozen base report semantically unchanged;
18. a canary Token absent from output, logs, exceptions, snapshots, reports,
    package contents, and Git diff.

### Opt-in live acceptance

Live tests never run in untrusted pull-request CI and never print the Token.
Implement them in `tests/live/source_probe.py`, gated by
`ASHARE_LIVE_TESTS=1`. The harness calls the same production transport, parser,
normalizer, and policy functions as the CLI; it does not duplicate acceptance
logic. With explicit local opt-in, verify:

- Tushare `stock_basic`, `daily`, `income`, and `moneyflow` for `600519.SH`;
- a real `collect` smoke for `603266.SH`;
- SSE `600519.SH`, SZSE `000858.SZ`, and BSE `920670.BJ` ordinary announcements
  and complete annual reports;
- page 1/2 exclusivity and self-consistent totals for every exchange, after first
  proving that the selected query currently reports at least two pages;
- attachment final host, MIME, `%PDF-` magic, size, and SHA-256;
- calculation invariants and independent-source checks;
- explicit local-policy rejection for missing Referer, wrong method/content type,
  wrong callback, HTML/PDF confusion, and missing session state. Direct upstream
  negative probes are diagnostic controls only; an upstream becoming permissive
  cannot make the local policy test pass.

Live success proves only the recorded endpoints, samples, time, and account
permissions. The evidence artifact records exact cut-off, `Asia/Shanghai`
timezone, market state, provider, URL, effective and retrieval time, and known
limits.

Every live run writes a sanitized manifest outside the package. The manifest may
contain endpoint host, status, content type, application code, schema checks,
row/page counts, coverage, and response/row hashes. It never contains the Token,
raw vendor payload, full vendor values, cookies, or authorization headers. The
initial 2026-08-01 permission and source audit is recorded in
`docs/evidence/2026-08-01-source-probe-summary.json`; future live runs write to
the Git-ignored `.ashare-agent/live-evidence/` directory unless separately
reviewed for publication.

### Repository and package gates

- full pytest suite;
- Ruff and `compileall`;
- wheel and sdist build;
- clean Windows and Linux installation and CLI smoke;
- canonical and packaged snapshot schemas byte-identical;
- repository and installed Skill references synchronized and independently
  validated;
- secret and runtime-artifact scans;
- deterministic hash regression;
- GitHub Actions green on the exact release commit.

## Documentation and release claims

Update English and Chinese README files, architecture, API contract, workflow,
risk policy, report contract, environment example, source documentation, and
live-test instructions. Describe the release as a real, auditable A-share data
access foundation. Do not describe it as a complete stock adviser, full UZI
pipeline, authoritative capital-flow source, forecasting system, or production
commercial data service.

The repository Skill copy is canonical. Synchronize the older active local copy
only through a reviewed, bounded copy of changed Skill files, then verify both
copies. Never overwrite unrelated local Skill changes.

Pushing the specification or implementation branch is allowed only when the
user has explicitly requested it. Merge, release, and publication remain
separate explicit gates.

## Follow-on sequence

After this slice passes, continue the broader objective through separate specs:

1. fundamental statements, quality checks, peer valuation, and bear/base/bull
   valuation;
2. unadjusted and adjusted price history, corporate actions, technical metrics,
   LHB, margin financing, and bounded vendor flow observations;
3. first-party news and policy collection plus interpretation separation;
4. portfolio exposure, concentration, liquidity, correlation, and scenario loss;
5. point-in-time, cost-aware, bias-controlled backtests;
6. monitoring and alerts;
7. local product UI and report experience.

Every follow-on slice inherits the same evidence classification, three-round
validation, `insufficient_data`, irreversible veto, secret handling, and
permanent no-broker/no-order constraints.
