# AShareTrace

> Turn A-share research into traceable HTML and JSON records with visible sources, evidence gaps and review boundaries.

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white) [![MIT](https://img.shields.io/badge/MIT-yellowgreen?style=flat-square)](LICENSE)


![Project cover](assets/portfolio-promo-2026-11-02/cover-en.jpg)

中文封面与配图：[封面](assets/portfolio-promo-2026-11-02/cover-zh.jpg) · [配图](assets/portfolio-promo-2026-11-02/overview-zh.jpg)

> Auditable, evidence-first research for China A-shares.

<p align="center"><img src="docs/assets/asharetrace-cover-v2.png" alt="AShareTrace evidence-first research cover"></p>

[简体中文](README.zh-CN.md)

AShareTrace is an offline-first, research-only toolkit and Codex Skill for
auditable Chinese A-share research. It validates evidence provenance, enforces
three independent review rounds, renders safe standalone HTML reports, and can
optionally request a clearly labeled `synthesized_scenario` from a separately
installed MiroFish sidecar.

This project is decision support, not an investment service. It supports
A-shares only. It does not connect to a broker, submit or simulate orders, move
money, request account credentials, promise guaranteed returns, or turn scenario
text into a price probability.

## Naming and compatibility

- `AShareTrace` is the public project and repository name.
- The Chinese public name is `A股循证研究`.
- The Python distribution remains `ashare-ai-agent`.
- The Python import package remains `ashare_ai_agent`.
- The CLI remains `ashare-agent`.
- The Codex Skill remains `$a-share-super-agent`.
- Runtime artifacts remain under `.ashare-agent`.

These technical identifiers are intentionally retained for backward
compatibility. The public name and repository URL are the only branding layer
being changed in this release.

## Documentation

- [Project overview](docs/project-overview.md): features, data sources, CLI, outputs, and boundaries.
- [Repository map](docs/repository-map.md): file responsibilities and compatibility rules.
- [API and CLI contract](docs/api-contract.md): stable commands and JSON envelopes.
- [Data sources](docs/data-sources.md): providers, first-party sources, cut-offs, freshness, and licensing.
- [Architecture](docs/architecture.md): snapshot, six roles, risk veto, and optional sidecar.
- [Security](docs/security.md): threat model, retention, and secret boundaries.
- [Report language and HTML delivery](docs/report-language-guide.md): plain-language stock terms, machine-code translation, and browser checks.
- [Reusable GitHub project template](docs/github-project-template.md): the documentation pattern for future repositories.
- [GitHub account migration](docs/migration/github-account-migration.md): authoritative source, Skill delivery, and the files to update after a new repository URL is known.

## Architecture At A Glance
### Workflow illustration (concept only)

![Project workflow concept illustration](assets/portfolio-promo-2026-11-02/overview-en.jpg)

> AI-generated concept illustration: workflow only, not a real interface, runtime data, or result.

The same flow is shown as native Mermaid and as a stable SVG fallback. GitHub renders the Mermaid block directly; the SVG remains useful in package previews and other Markdown viewers.

```mermaid
flowchart LR
    A["A-share code + exchange"] --> B["Source adapters"]
    B --> C["Evidence contract"]
    C --> D["data-snapshot-v1"]
    D --> E["Three validation rounds"]
    E --> F["Six-role coordinator"]
    F --> G["Risk veto"]
    G --> H["orchestration-v1"]
    H --> I["Safe HTML / JSON report"]
    D --> J["Optional MiroFish sidecar"]
    J --> K["synthesized_scenario only"]
    G -. "critical gap" .-> L["insufficient_data"]
```

<p align="center"><img src="docs/assets/architecture-flow.svg" alt="AShareTrace evidence-first research flow"></p>

[Mermaid source](docs/assets/architecture-flow.mmd) · [SVG diagram](docs/assets/architecture-flow.svg) · [Cover](docs/assets/asharetrace-cover-v2.png)

### Visual Overview

<p align="center">
  <img src="docs/assets/asharetrace-workbench.png" alt="AShareTrace offline-first research workbench" width="32%">
  <img src="docs/assets/asharetrace-risk-gates.png" alt="AShareTrace evidence boundary and risk gates" width="32%">
  <img src="docs/assets/asharetrace-research-flow.png" alt="AShareTrace auditable A-share research flow" width="32%">
</p>

## What You Get

AShareTrace helps you answer a practical question: **is there enough reliable evidence to understand this A-share, and what is still unknown?**

You can use it to:

- collect a time-stamped snapshot for one A-share;
- compare independent sources instead of trusting one number;
- review company results, valuation inputs, price evidence, announcements, and risks in one place;
- see exactly which facts were checked, which sources were used, and when the data was retrieved;
- compare separate short-term and medium-term evidence-weighted scenario weights, with every factor and data gap shown;
- inspect a professional weekly candlestick with five completed sessions, MA5, MA10, and volume;
- receive a readable HTML report plus a JSON record that can be saved, shared, or checked later;
- get `insufficient_data` when an important fact is missing, rather than a made-up number or confident-looking answer.

Every A-share analysis ends with a standalone HTML report, even when HTML was
not requested explicitly. The report keeps correct stock-market terms but
explains them in everyday language, while internal machine codes stay in the
JSON audit record. Before delivery, the HTML is opened and checked in desktop
and mobile browser sizes for readable Chinese, working source links, and layout
errors.

For single-stock research, the report separates the next 20 completed trading
sessions from the next 6 to 12 months. The two bull/bear percentages come from
fixed factor weights and evidence-linked scores; missing data lowers coverage
and pulls the result toward `50% / 50%`. They are evidence summaries, not
calibrated price probabilities or trading advice. A self-contained weekly
candlestick and volume chart shows the five latest completed sessions without a
CDN or remote chart library.

This is useful for personal research, learning, preparing questions for an adviser, checking a data claim, or keeping a dated research note. It is not a promise that a stock will rise or fall.

## Quick Start: See a Report in Five Minutes

You need Git and Python 3.11 or newer. The example below is local and uses a fixed synthetic fixture; it does not fetch live prices and does not need a broker account.

```powershell
git clone https://github.com/yangjing6213-dev/Ashare-trace.git
cd ashare-trace
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/example-report.html
Start-Process (Resolve-Path .ashare-agent/example-report.html)
```

On macOS or Linux, activate the environment with `source .venv/bin/activate`. The report is a normal local HTML file. Open it in a browser and look for the evidence list, checks, risks, and missing-data notes. The bundled example is deliberately synthetic and must not be treated as current market research.

## Use Your Own A-Share

For a real research run, provide the code **and exchange**. For example, use `603266.SH` for Shanghai, `000001.SZ` for Shenzhen, or a current `920xxx.BJ` code for Beijing. Set your Tushare token only in your private terminal environment; never paste it into a prompt, commit, issue, or report.

```powershell
$env:TUSHARE_TOKEN = "<your-private-token>"
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
# The renderer accepts a validated analysis-v1 artifact:
ashare-agent report analysis.json --format html --output research-report.html
```

Before you start, write down the data cut-off, for example `2026-08-02 15:00 Asia/Shanghai`, and the freshness you need. The final result states the source URL, retrieval time, cut-off, freshness, and unresolved gaps. Machine-readable JSON keeps the exact status codes; the HTML explains them in ordinary language.

## Use It in Codex

If you use Codex, invoke the repository Skill directly:

```text
$a-share-super-agent

Please research 603266.SH on SSE.
Data cut-off: 2026-08-02 15:00 Asia/Shanghai.
Goal: explain the evidence, valuation assumptions, risks, and missing data.
Output: always create a standalone HTML report with sources and freshness. Use stock terms with plain-language explanations.
Keep it research_only. Do not produce an order or a buy/sell instruction.
```

The Skill coordinates the research steps for you. You do not need to understand the six internal roles to use it; you only need to provide the A-share identity, time cut-off, question, and desired output.

## What It Does Not Do

AShareTrace does not connect to a broker, place or simulate orders, move money, ask for account credentials, guarantee returns, or replace a licensed adviser. A failed evidence check is shown as `insufficient_data`; it is never silently converted into zero, neutral, or directional buy/sell text.

## Capability matrix

| Capability | Offline by default | Network/key use | Boundary |
| --- | --- | --- | --- |
| Validate A-share JSON evidence | Yes | None | Schema consistency is not factual verification |
| Recalculate supported metrics | Yes, with Decimal semantics | None | Inputs still require source review |
| Fetch a fixed dual-source A-share quote | No | Tencent/Sina HTTPS; no keys | Factual quote evidence only; conflicts yield `insufficient_data` |
| Enforce three validation rounds | Yes | None | Critical failure yields `insufficient_data` |
| Build a scenario seed | Yes | None | Base evidence is frozen and hash-bound |
| Render standalone HTML | Yes | None | Offline security and baseline accessibility gates; not a full WCAG audit or native full UZI |
| MiroFish dry run | Yes | Zero MiroFish/LLM/Zep calls | Produces local base artifacts only |
| Execute a synthesized scenario | No; explicit opt-in | Local sidecar may call LLM/Zep | Confirmation required; never evidence/probability/order |
| Broker/order/money movement | No | Not implemented | Permanently outside scope |

## Detailed Installation Options

Use Python 3.11, 3.12, or 3.13. A virtual environment is recommended.

```powershell
git clone https://github.com/yangjing6213-dev/Ashare-trace.git
cd ashare-trace
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[test,build]"
```

Linux/macOS activation is `source .venv/bin/activate`. Runtime-only users may install the repository or a built wheel without the extras.

To install freshly built distributions into separate new Windows environments:

```powershell
python -m build

$installRoot = Join-Path ([IO.Path]::GetTempPath()) ("ashare-agent-dist-" + [guid]::NewGuid().ToString("N"))
$wheelEnv = Join-Path $installRoot "wheel"
$sdistEnv = Join-Path $installRoot "sdist"

python -m venv $wheelEnv
$wheel = (Get-ChildItem dist\*.whl | Select-Object -First 1).FullName
$wheelPython = Join-Path $wheelEnv "Scripts\python.exe"
$wheelAgent = Join-Path $wheelEnv "Scripts\ashare-agent.exe"
& $wheelPython -m pip install $wheel
& $wheelAgent --help

python -m venv $sdistEnv
$sdist = (Get-ChildItem dist\*.tar.gz | Select-Object -First 1).FullName
$sdistPython = Join-Path $sdistEnv "Scripts\python.exe"
$sdistAgent = Join-Path $sdistEnv "Scripts\ashare-agent.exe"
& $sdistPython -m pip install $sdist
& $sdistAgent --help
```

Linux/macOS can keep the clean-install environments outside the repository too:

```bash
python -m build
install_root="$(mktemp -d "${TMPDIR:-/tmp}/ashare-agent-dist.XXXXXX")"
python -m venv "$install_root/wheel"
"$install_root/wheel/bin/python" -m pip install "$(find dist -maxdepth 1 -name '*.whl' -print -quit)"
"$install_root/wheel/bin/ashare-agent" --help
python -m venv "$install_root/sdist"
"$install_root/sdist/bin/python" -m pip install "$(find dist -maxdepth 1 -name '*.tar.gz' -print -quit)"
"$install_root/sdist/bin/ashare-agent" --help
```

The in-repository Skill lives at `skills/a-share-super-agent`. The plain-language Codex example above is the recommended starting point; the full Skill contract is documented in [SKILL.md](skills/a-share-super-agent/SKILL.md).

## First offline run

Run the deterministic six-role coordinator before producing a report:

```powershell
ashare-agent research analysis.json --output orchestration.json --json
```

The command writes an `orchestration-v1` audit envelope even when evidence is
rejected. Any required-role insufficiency, critical issue, failed validation
round, or irreversible risk veto returns `insufficient_data` with exit code 3.
This release is not a complete fundamentals or news data product: the default
news/policy role fails closed until a first-party provenance-tagged news and
policy adapter is installed. MiroFish remains optional and downstream of the
frozen base analysis.

The repository includes `examples/603266.SH/analysis.json`, a fixed synthetic contract fixture. It is not a live quote.

```powershell
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent seed examples/603266.SH/analysis.json --output .ashare-agent/603266-seed.md --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/603266-report.html
ashare-agent mirofish run examples/603266.SH/analysis.json --output-dir .ashare-agent/run --json
```

These commands make no MiroFish, LLM, or Zep calls. The generated HTML is the real local file `.ashare-agent/603266-report.html`; the dry-run pair is `.ashare-agent/run/analysis.json` and `.ashare-agent/run/report.html`.

Open the standalone report on Windows:

```powershell
Start-Process (Resolve-Path .ashare-agent/603266-report.html)
```

On Linux:

```bash
xdg-open "$(pwd)/.ashare-agent/603266-report.html"
```

No screenshot is shown here because report content must come from the actual generated artifact and its evidence limits.

## CLI examples

Show command help:

```powershell
ashare-agent --help
ashare-agent mirofish --help
ashare-agent mirofish run --help
ashare-agent mirofish validate-resume --help
```

Validate basic structure, then require genuinely independent evidence for scenario eligibility:

```powershell
ashare-agent validate analysis.json
ashare-agent validate analysis.json --require-independent --json
```

Fetch a factual dual-source quote without producing a recommendation:

```powershell
ashare-agent quote 603266.SH --json
```

The quote command uses only fixed Tencent and Sina HTTPS origins, disables redirects and environment proxies, and emits both original observations without averaging conflicts. It exits with code 3 and `status: insufficient_data` when two independent current observations cannot be verified. This verifies quote evidence only, not an investment thesis.

Review the [quote data-source and usage boundary](docs/data-sources.md), including the current `920xxx.BJ` requirement, before operational or commercial use.

Build a deterministic seed and render HTML:

```powershell
ashare-agent seed analysis.json --output .ashare-agent/scenario-seed.md --json
ashare-agent report analysis.json --format html --output .ashare-agent/report.html
```

Check a loopback sidecar and perform a zero-network dry run:

```powershell
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --config-file ..\MiroFish\.env --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --json
```

Health JSON separates service liveness, local configuration presence, and optional simulation readiness. Configuration presence is not provider connectivity; add `--project-id` and `--simulation-id` only when a read-only sidecar state check is needed. No health command creates a graph or sends LLM/Zep data.

After inspecting the seed and accepting external disclosure, execute the optional sidecar:

```powershell
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --max-rounds 5 --timeout-seconds 1800 --json
```

Require a scenario instead of graceful degradation, or resume from a local manifest:

```powershell
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --require-scenario --json
ashare-agent mirofish validate-resume analysis.json .ashare-agent/run/run-manifest.json --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --resume .ashare-agent/run/run-manifest.json --json
```

`validate-resume` is an offline, read-only check of the evidence/manifest identity and internal resume state. It does not contact MiroFish or prove that a recovered sidecar resource belongs to the run; complete the positive-proof recovery checks in `docs/mirofish-setup.md` before replacing or resuming a manifest.

`--allow-remote` is deliberately omitted from normal examples. Use it only with an explicitly reviewed HTTPS endpoint, an understood privacy boundary, and the same disclosure confirmation.

## Three-round evidence boundary

Every directional research conclusion must complete:

1. provenance and freshness—identity, exchange, provider/URL, effective/retrieval time, adjustment, units, and source health;
2. cross-source and calculation consistency—two independent critical quote sources and deterministic recalculation;
3. risk and adversarial review—bear case, invalidators, liquidity, policy/event risk, sensitivity, and A-share constraints.

`verified` requires all three rounds to pass without a material conflict. `verified_with_limits` preserves non-critical warnings. A critical failure yields `insufficient_data`; the tool must not convert missing data into zero, neutral, or a recommendation.

A-share constraints include exchange identity, T+1, board/ST price limits, suspensions, lot size, corporate actions, fees/stamp duty/slippage, liquidity, point-in-time data, and China-specific disclosure/policy sources. High confidence cannot be created by agent consensus or a simulation.

## Architecture and artifacts

The base report is validated and frozen before any simulation. Sources, calculations, three rounds, risk, conclusion, confidence, and `research_only` controls stay in the immutable base namespace. Optional output can only be added under a separate `scenario` namespace with the `synthesized_scenario` label and matching evidence hash.

If MiroFish is unavailable, times out, returns invalid content, or violates policy, the scenario degrades or is rejected; base analysis remains unchanged. See [architecture](docs/architecture.md) and the [CLI/data contract](docs/api-contract.md).

Default artifacts are:

- `.ashare-agent/run/analysis.json`—canonical base report plus accepted optional scenario;
- `.ashare-agent/run/report.html`—escaped standalone report;
- `.ashare-agent/run/scenario-seed.md`—bounded scenario request;
- `.ashare-agent/run/run-manifest.json`—local resume state.

Generated files are ignored by Git and may contain sensitive research/provider metadata.

## Optional MiroFish sidecar

MiroFish is pinned at commit `60757b3c825d577a1d7a86ab1ba6d5c21f51c261`. Install it outside this repository and run it as a separate AGPL-3.0 process. Do not vendor, copy, or import its code into this MIT adapter.

Copy `.env.example` into the pinned MiroFish repository root as an untracked `.env`. The reviewed sidecar reads these fields and must bind to loopback:

```dotenv
FLASK_HOST=127.0.0.1
FLASK_PORT=5001
LLM_API_KEY=replace_me
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL_NAME=gpt-4o-mini
ZEP_API_KEY=replace_me
```

Get the matching LLM key from your provider account—for this reviewed example, use [OpenAI API keys](https://platform.openai.com/api-keys). An optional DashScope-compatible pairing is available from the [Alibaba Cloud Model Studio console](https://bailian.console.aliyun.com/). Get `ZEP_API_KEY` from the [Zep app](https://app.getzep.com/). Keep each key/base URL/model combination consistent and private. LLM/Zep calls may incur significant cost and external data disclosure; review provider billing, privacy, regional, retention, training/data-use, and other terms.

The adapter does not read the sidecar `.env` and needs no keys for offline commands. Select the endpoint explicitly with `--base-url http://127.0.0.1:5001`. See [MiroFish setup](docs/mirofish-setup.md).

## Privacy and security

Do not put credentials, account/position data, personal data, or non-public research into commits or issue reports. `--confirm-external-data` acknowledges that execution may upload evidence to MiroFish and send graph material to LLM/Zep services. It applies only to the reviewed payload and run.

Keep services off `0.0.0.0`. Store artifacts outside synced/public folders, restrict permissions, choose a retention period, and delete files when no longer needed. Terminal output and HTML are sanitized, but sanitization is defense in depth. Read the [security guide](docs/security.md).

This adapter is MIT. MiroFish is AGPL-3.0 and remains separate. Other pinned projects use their recorded licenses; market-data/news/provider/model terms are separate from repository licenses. See [UPSTREAM_LOCK.json](UPSTREAM_LOCK.json).

## 603266.SH fixture limitations

The bundled 天龙股份 fixture is deliberately fixed, synthetic, non-real-time, not independently verified, not predictive, and prohibited for trading use. Its `.invalid` URLs never represent providers. It demonstrates schemas, recalculation, warning status, reporting, and offline dry-run behavior only. It must never be refreshed by guessing or presented as current 603266.SH research. Real analysis requires new first-party/licensed evidence and independent verification.

## Troubleshooting

- `scenario eligible: false`: use `--require-independent` to see whether real sources satisfy independence; the bundled fixture intentionally does not.
- Exit 2 or 3: inspect schema/evidence issues, timestamps, HTTPS provenance, independent groups, units, calculations, and all three rounds.
- Exit 4: keep the base URL at loopback; remote use needs explicit `--allow-remote` and HTTPS.
- Exit 5 or 6: inspect the pinned sidecar and local manifest; the base result is still authoritative unless `--require-scenario` was requested.
- Exit 7: verify that the output parent is writable and content satisfies report safety checks.
- Garbled Windows output: use a UTF-8-capable terminal; JSON output remains ASCII-safe.
- Do not bypass a gate to make a command green. Recover the missing evidence or return `insufficient_data`.

## Testing and packaging

```powershell
python -m pytest -q
python -m build
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
python -X utf8 "$codexHome\skills\.system\skill-creator\scripts\quick_validate.py" skills/a-share-super-agent
```

Linux/macOS uses `CODEX_HOME` when set and otherwise the current user's Codex directory:

```bash
if [ -n "${CODEX_HOME:-}" ]; then
  validator="$CODEX_HOME/skills/.system/skill-creator/scripts/quick_validate.py"
else
  validator="$HOME/.codex/skills/.system/skill-creator/scripts/quick_validate.py"
fi
python -X utf8 "$validator" skills/a-share-super-agent
```

CI covers Windows and Ubuntu on Python 3.11, 3.12, and 3.13, builds wheel/sdist, clean-installs the wheel and, in a separate virtual environment, clean-installs the sdist, and runs offline console smoke checks.

## Contributing

Keep changes surgical and test-first. Add a failing test for contract/security behavior, implement the smallest fix, and verify the full suite. Never commit `.env`, generated reports/manifests, caches, uploads, built distributions, or upstream source. Re-audit licenses, pins, data terms, and security before changing `UPSTREAM_LOCK.json`. Security reports should use synthetic reproductions and a private channel when available.

## Roadmap

- Add more independently sourced, redistributable A-share evidence adapters without weakening provenance gates.
- Add reproducible point-in-time test corpora for corporate actions and board-specific constraints.
- Expand offline contract fixtures and accessibility coverage beyond the current deterministic document, heading, table, and image checks.
- Keep scenario work optional, non-authoritative, and process-separated.

The roadmap does not include broker connectivity, order execution, money movement, guaranteed returns, or scenario probabilities.

## Auditable data snapshot workflow

Keep `TUSHARE_TOKEN` only in the private process environment; there is no CLI token argument and the value is never written to output. Run the bounded workflow in this order:

```powershell
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
ashare-agent report examples/603266.SH/analysis.json --format html --output report.html
```

Collection produces `data-snapshot-v1`. Its deterministic lineage is `raw_hash -> snapshot_hash -> input_hash -> evidence_hash`; the same `snapshot_hash` is recorded by all six roles. Tushare observations are `personal_noncommercial`, public quote and exchange observations are `review_required`, and money flow is `provider_derived`. These classes are not externally transmissible by default. Missing historical independence, official filing extraction, news/policy interpretation, or corporate-action classification keeps the affected role and final result `insufficient_data`. All output remains `research_only`.

`official_filing_extraction` cross-checks seven fields from one exact SSE, SZSE, or BSE annual-report statement against one exact Tushare income version. Every handoff states the A-share `code`, `exchange`, fiscal period, original unit, first-party source URL, data cut-off, retrieval time, and freshness. A missing or ambiguous report, table, unit, version, or non-zero field difference keeps fundamentals `insufficient_data`, preserves the irreversible risk veto, and cannot produce directional text. The workflow remains `research_only`.

`official_announcement_event` deterministically classifies the complete merged SSE, SZSE, or BSE announcement metadata with `title_metadata_only` labels. It retains the A-share `code`, `exchange`, first-party source URL, publication date, data cut-off, retrieval time, and freshness without sentiment, materiality, policy, or price-impact interpretation. Complete classification narrows the remaining gap to missing first-party policy evidence; it does not clear `corporate_actions_status`, remove the irreversible risk veto, or change `insufficient_data` into directional output.

This release is **not a complete stock adviser**, **not a forecasting system**, **not an authoritative capital-flow source**, **not a commercial data service**, and **not an order execution product**.
