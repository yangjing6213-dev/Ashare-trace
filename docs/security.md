# Security and Privacy

## Threat model

The package processes untrusted JSON, provider text, filenames, endpoint responses, and scenario output. Main threats are credential disclosure, terminal control-sequence injection, HTML/script injection, server-side request forgery or accidental public endpoints, malicious/oversized upstream responses, stale or fabricated evidence, sensitive artifact retention, and license-boundary erosion.

The adapter reduces these risks but does not certify market data, the host, upstream services, provider behavior, or the investment thesis.

## Secrets

- Keep real credentials only in an untracked private environment or secret manager.
- `.env.example` contains placeholders; never commit `.env`.
- Offline `validate`, `seed`, `report`, and dry-run commands need no LLM or Zep secret.
- Obtain LLM and Zep credentials directly from their providers. Review billing, privacy, training/data-use, region, and retention settings.
- Terminal error output removes recognized credential forms, tracebacks, control sequences, and excessive upstream detail. Redaction is defense in depth, not permission to pass secrets as arguments or evidence.

Rotate a key and inspect provider audit logs immediately if it appears in a command, report, upload, terminal capture, issue, or commit.

## Terminal, HTML, and input protection

- CLI errors are mapped to stable exit codes and sanitized before display.
- Parser/upstream text is stripped of terminal escape/control sequences and bounded in length.
- JSON serialization is ASCII-safe and rejects non-finite values; calculations use Decimal-compatible values.
- HTML rendering escapes untrusted content and validates the generated document. Open reports locally; do not treat them as trusted active content.
- Schema, evidence, independence, calculation, scenario, and evidence-hash gates run before scenario acceptance.
- Input validation cannot establish factual truth. Verify source provenance independently.

## Endpoint protection

Default MiroFish access is loopback `http://127.0.0.1:5001`. Do not bind Flask or the sidecar to `0.0.0.0`, a LAN address, or a public ingress. Loopback is not authentication; use a trusted machine and review other local processes.

Remote use requires an explicit `--allow-remote` decision and HTTPS. Do not weaken TLS verification, follow arbitrary redirects, or place keys in URLs. Protect the sidecar with appropriate authentication and network controls if its upstream capabilities evolve.

## External disclosure and retention

Execution requires `--confirm-external-data` because evidence may be uploaded to MiroFish and graph materials may reach external LLM/Zep providers. Remove personal, proprietary, account, position, or credential data before disclosure. Confirm only for the reviewed payload and current run.

Generated `.ashare-agent/` files include `analysis.json`, `report.html`, `scenario-seed.md`, and `run-manifest.json`. They may contain research, provider metadata, and upstream identifiers. Restrict filesystem permissions, avoid cloud-sync/public folders, set a retention period appropriate to the data, and delete artifacts when no longer needed. Git ignores common runtime directories, but users remain responsible for backups and copies.

Source evidence may leave the process only when its snapshot observation is marked `commercial_authorized`, `external_transmission_allowed=true`, and has a reviewed nonblank reference. `personal_noncommercial`, `review_required`, and `prohibited` are fail-closed. Removing a denied source also removes dependent checks and calculations; user privacy consent cannot override the license gate.

The live acceptance harness requires `ASHARE_LIVE_TESTS=1` and writes only a sanitized manifest under `.ashare-agent/live-evidence/`. Keep that directory untracked. The manifest must not contain `TUSHARE_TOKEN`, raw provider rows, request or attachment bodies, session material, credential headers, or local cache locations. CI runs only offline `httpx.MockTransport` controls.

Official PDF bodies and raw Tushare payload files are local, bounded runtime inputs and must not be committed. Keep them under ignored `.ashare-agent/` storage, retain only sanitized hashes and evidence metadata in reports, and never print extracted full text, raw rows, tokens, request bodies, or cache paths.

An announcement title is untrusted first-party text and may appear only inside the bounded local snapshot. Live evidence and public summaries expose event-type counts, source hosts, cut-off, and freshness, never titles or a raw payload. Announcement titles, raw payload files, and generated event manifests must not be committed.

## License/process boundary

This adapter is MIT-licensed. MiroFish remains AGPL-3.0 and must be separately installed and run as a separate process sidecar. This repository does not vendor, copy, or import its code. Network/process separation does not waive upstream AGPL duties: review the pinned source's license and seek counsel for deployment or modification questions. Third-party data/provider and model-service terms remain separate from code licenses.

## Reporting issues

Do not include a live secret, private evidence file, generated report, or sidecar upload in an issue. Provide the smallest synthetic reproduction and disclose security issues privately to the maintainers when a channel is available.
