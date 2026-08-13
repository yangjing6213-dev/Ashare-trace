# A-share data sources

## Scope and endpoints

The live quote vertical slice is `research_only` and uses two fixed HTTPS origins:

- Tencent Finance: `https://qt.gtimg.cn/q=<derived-symbol>`
- Sina Finance: `https://hq.sinajs.cn/list=<derived-symbol>`

The symbol is derived only from a validated SH/SZ/BJ stock code. Live Beijing Stock Exchange quotes require the current `920xxx.BJ` code; legacy `43/83/87/88` aliases remain accepted by the offline evidence schema for historical compatibility but are not accepted by the live quote command. Callers remain responsible for matching a legacy code to its evidence date. The CLI cannot supply another host, disable TLS, follow redirects, use environment proxies, connect a broker, or submit an order. Responses are capped at 64 KiB and parsed as GB18030.

## Terms, attribution, and availability

These public endpoints are operational dependencies, not a grant of redistribution or commercial-use rights. Review the current data-provider terms, attribution requirements, rate limits, robots/access policy, and licensing position for Tencent Finance and Sina Finance before deployment, redistribution, or a commercial release. Endpoint format, access controls, coverage, latency, and availability can change without notice. This repository does not claim that either feed is official exchange data, licensed for every use, complete, real-time, or continuously available.

Do not cache or republish provider content beyond rights you have independently confirmed. A provider error, block, delay, format change, stale timestamp, or source conflict is evidence failure; it must not be converted to zero, neutral data, or a guessed quote.

## Live opt-in smoke

CI is deterministic and offline: provider tests use `httpx.MockTransport`. A human may run this bounded factual smoke when network use is intended:

```powershell
ashare-agent quote 603266.SH --json
```

The command returns both original observations, retrieval/effective timestamps, trade dates, units, adjustment, relative differences, cutoff, and issue codes. `verified` means only that factual quote evidence passed this narrow dual-source contract. Any critical gap returns `insufficient_data` and exit code 3. It is not a valuation, forecast, recommendation, position instruction, or proof that a broader three-round stock analysis has passed.

No API key or account credential is required. Record the command time, exit code, provider statuses, and any conflict without copying sensitive local diagnostics into public reports.

## Licensed and first-party collection

The `data-snapshot-v1` collection path also uses the fixed Tushare Pro API host and the official SSE, SZSE, and BSE disclosure hosts. Tushare covers `stock_basic`, `daily`, `income`, and `moneyflow`; exchange clients collect announcement metadata and bounded PDF attachments. Every observation records the A-share code, exchange, effective and retrieval times, source status, unit, evidence class, license status, coverage, and a hash. `provider_derived` money-flow values never become independently verified facts.

Current fixed disclosure paths are:

- SSE ordinary metadata: `queryCompanyStatementNew.do`; SSE annual reports: `queryCompanyBulletin.do` with `reportType2=DQBG` and `reportType=YEARLY`; attachment metadata must resolve to `static.sse.com.cn`. Only an identified JavaScript cookie challenge may trigger one same-path request to the fixed first-party mirror `star.sse.com.cn`; direct mirror URLs are not accepted as input.
- SZSE metadata: `api/disc/announcement/annList`, fixed `listedNotice_disc` channel and 50-row pages; annual reports add the official `bigCategoryId=010301` filter; validated attachments must end on `disc.static.szse.cn`.
- BSE metadata: `disclosureInfoController/companyAnnouncement.do`, after a bounded seed-page request, with exact JSONP and 20-row pages; annual reports add the official `disclosureSubtype=9503-1001` filter. Historical codes are accepted only when the first-party `service/code_mapping.html` table explicitly maps them to the requested current `920xxx.BJ` code. Validated attachments must end on `www.bse.cn`.

Each collection or research handoff must state the provider or first-party source, canonical A-share code, exchange, data cutoff, latest completed trade date, retrieval time, and freshness or staleness result. Active-session quotes retain the 15-minute freshness gate; outside an active session, both quote sources must report the exact latest completed trade date. Missing or stale critical evidence remains `insufficient_data`. An SSE JavaScript cookie challenge is HTML, not a PDF. It is classified as `permission_denied`; the downloader may try the fixed official `star.sse.com.cn` mirror once with the identical path, without executing JavaScript, calculating or replaying challenge cookies, following a cross-host redirect, or weakening MIME, magic, size, and hash checks. Mirror failure remains fail-closed.

The `official_filing_extraction` observation selects one exact full annual report and one exact Tushare income version, then compares seven fields without tolerance. It records the code, exchange, fiscal period, first-party source URL, `retrieved_at`, freshness at the cut-off, statement page, original unit, PDF hash, and matched Tushare version. The PDF body and raw Tushare payload remain local runtime material and are never report evidence or repository fixtures. A missing, duplicate, ambiguous, mismatched, textless, encrypted, or unsupported document remains `insufficient_data`.

The seven fields are `basic_eps` (`CNY/share`) plus `total_revenue`, `revenue`, `operate_profit`, `total_profit`, `n_income`, and `n_income_attr_p` (`CNY`). CNY must be explicit either beside the statement unit, in an exact accounting-currency sentence, or as an adjacent `记账本位币` / `人民币元` heading-value pair. A wrapped row may consume at most two following lines, and extraction stops before any line containing another known field label. The PDF gate keeps the existing 50 MiB download cap, accepts 1 to 400 pages, caps extracted text at 20 MiB, and terminates the child parser at a 60-second deadline. Publication dates normally match; a positive difference of exactly one calendar day is retained only for an otherwise unique report/version match and all seven exact values. Negative or larger differences fail closed. MarkItDown, OCR, and LLM tools are not factual extraction fallbacks for this path.

The `official_announcement_event` dataset derives fixed `title_metadata_only` labels from the complete merged first-party SSE, SZSE, or BSE announcement metadata before the separate PDF subset is selected. Every event retains the code, exchange, source observation ID, first-party source URL, publication date, retrieval time, data cut-off, and freshness. Coverage, conflicts, gaps, and license restrictions propagate without broadening external-transmission rights. These labels are factual metadata organization only; they do not establish policy meaning, sentiment, materiality, corporate-action terms, or a directional conclusion.

Set `TUSHARE_TOKEN` only in the private process environment. Current Tushare observations are `personal_noncommercial`, public quote and exchange observations are `review_required`, and neither class is eligible for external transmission. A user confirmation does not override those license statuses.

## Explicit live acceptance

The production-path probe is disabled unless the operator explicitly sets `ASHARE_LIVE_TESTS=1`. It checks Tushare, all three exchange adapters, bounded attachments, `DataCollector`, page exclusivity, official filing extraction and sanitized announcement-event counts for `603266.SH`, `000858.SZ`, and `920670.BJ`, and local `httpx.MockTransport` policy controls. Run it only when network access and the current provider terms have been reviewed:

```powershell
$env:ASHARE_LIVE_TESTS = "1"
python -X utf8 tests/live/source_probe.py
Remove-Item Env:ASHARE_LIVE_TESTS
```

Exit 2 means opt-in is absent, exit 3 means evidence is incomplete or a policy control failed, and exit 4 means a source or network policy failed. The probe writes one atomic, sanitized manifest under `.ashare-agent/live-evidence/`; it contains counts, statuses, coverage booleans, hosts, timestamps, and hashes only. Do not commit that directory. It never records a Token, request body, vendor rows, attachment body, session material, or local cache location.
