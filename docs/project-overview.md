# AShareTrace project overview

AShareTrace (A股循证研究) is an offline-first, research-only toolkit and Codex
Skill for evidence-backed China A-share research. It is built for traceability:
each result states the A-share code, exchange, provider, source URL, retrieval
time, effective time, data cut-off, freshness, licensing status, and material
gaps.

## What it does

1. Resolves an A-share code and exchange before analysis.
2. Collects bounded quote, daily, income, money-flow, official filing, and
   official announcement evidence.
3. Preserves `raw_hash -> snapshot_hash -> input_hash -> evidence_hash` lineage.
4. Runs three validation rounds: provenance/freshness, cross-source and
   calculation consistency, and risk/adversarial review.
5. Coordinates six roles: data verification, fundamentals/valuation,
   technical/capital flow, news/policy, risk audit, and core adviser.
6. Produces `insufficient_data` when a critical gate fails and keeps the
   irreversible risk veto active.
7. Renders a safe standalone HTML report and a structured JSON envelope.
8. Optionally calls a separately installed MiroFish sidecar only after the
   base evidence is frozen; output is additive `synthesized_scenario` content.

Every analysis ends with a standalone UTF-8 HTML report. The main report keeps
accurate stock-market terms but explains them in everyday language, while raw
status codes and audit fields remain in JSON. Delivery requires desktop and
mobile browser checks. See [report-language-guide.md](report-language-guide.md).

## What it deliberately does not do

AShareTrace is not an investment service, stock picker, forecasting system,
commercial data service, or trading bot. It does not connect to a broker,
submit or simulate orders, move money, request account credentials, guarantee
returns, or turn scenario text into a price probability.

## Data sources and boundaries

| Evidence | Source | Use | Boundary |
| --- | --- | --- | --- |
| Basic identity, daily, income, money flow | Tushare | Structured provider observations | Token stays in a private process; money flow is provider-derived |
| Quote cross-check | Tencent Finance and Sina Finance | Independent current quote evidence | Factual quote verification only |
| Announcement metadata and PDFs | SSE, SZSE, BSE | First-party company disclosures | Official host, code, exchange, cut-off, and freshness are required |
| Annual-report fields | SSE, SZSE, BSE plus exact Tushare income version | Seven-field cross-check | Any missing or mismatched field keeps fundamentals insufficient |
| Optional scenario | Separate MiroFish sidecar | Labeled synthesis after evidence freeze | Never evidence, probability, target price, or order instruction |

For live or historical work, every handoff must name the code, exchange, source,
data cut-off, retrieval time, market status, and freshness. A valid schema is
not proof that an upstream fact is true.

## CLI workflow

```powershell
# Install from the repository
python -m pip install -e ".[test,build]"

# Inspect the local evidence contract
ashare-agent source-check --json

# Collect a bounded A-share snapshot
ashare-agent collect 603266.SH --output snapshot.json --json

# Run the six-role coordinator
ashare-agent research snapshot.json --output orchestration.json --json

# Validate or render a contract fixture
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent report examples/603266.SH/analysis.json --format html --output report.html
```

Optional MiroFish work follows `validate -> seed -> dry-run -> execute` and
requires explicit external-data confirmation. Dry-run commands make zero
MiroFish/LLM/Zep calls.

## Output contracts

- `data-snapshot-v1`: immutable source observations, coverage, conflicts, gaps,
  source hashes, cut-off, and freshness.
- `analysis-v1`: bounded projection used for deterministic reasoning.
- `orchestration-v1`: six-role results, validation rounds, risk veto, final
  status, and recovery steps.
- `scenario-v1`: optional additive scenario envelope; not market evidence.
- Standalone HTML: escaped, plain-language report for local review, verified in
  desktop and mobile browser sizes, never a broker screen.

## Working with the repository

Read [repository-map.md](repository-map.md) for file ownership. Start with
[api-contract.md](api-contract.md), [data-sources.md](data-sources.md), and
[security.md](security.md) before extending a provider or output contract.

```powershell
rtk ruff check .
rtk proxy uv run --extra test --extra build --python 3.11 pytest -q
rtk proxy uv run --extra build --python 3.11 python -m build
rtk git diff --check
```

Do not commit `.env`, tokens, raw provider payloads, PDFs, caches, generated
reports, virtual environments, or private datasets.
