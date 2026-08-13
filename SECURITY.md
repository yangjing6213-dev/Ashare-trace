# Security policy

AShareTrace handles untrusted provider text, JSON, filenames, PDFs, and optional
sidecar responses. See [docs/security.md](docs/security.md) for the threat model
and full retention rules.

Do not open a public issue with a token, API key, private dataset, raw provider
payload, generated report, or account information. Remove sensitive material and
provide a minimal synthetic reproduction instead. Credentials belong only in a
private process environment; `TUSHARE_TOKEN` is never a CLI argument or report
field.

Security fixes must preserve the research-only, fail-closed behavior. Critical
evidence failure must remain `insufficient_data`; risk vetoes cannot be bypassed.
