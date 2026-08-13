# AShareTrace repository map

This map is the short orientation layer for maintainers. It describes the
current repository without changing the technical identifiers that existing
users and integrations rely on.

## Runtime and package

| Path | Responsibility | Public compatibility rule |
| --- | --- | --- |
| `src/ashare_ai_agent/cli.py` | `ashare-agent` command line entry point | Keep the command name and exit codes |
| `src/ashare_ai_agent/source_contract.py` | Immutable observations, coverage, gaps, and conflicts | Keep data contract fields stable |
| `src/ashare_ai_agent/tushare_client.py` | Bounded Tushare HTTP adapter | Keep `TUSHARE_TOKEN` private |
| `src/ashare_ai_agent/exchange_announcements.py` | SSE, SZSE, and BSE announcement metadata/PDF paths | First-party hosts and cut-offs remain explicit |
| `src/ashare_ai_agent/market_data.py` | Quote identity and independent quote evidence | No recommendation or order path |
| `src/ashare_ai_agent/filing_extraction.py` | Official annual-report field extraction | Missing or mismatched fields fail closed |
| `src/ashare_ai_agent/announcement_events.py` | Deterministic title-metadata event classification | `official_announcement_event` only; no sentiment |
| `src/ashare_ai_agent/data_collection.py` | Builds `data-snapshot-v1` | Preserves source lineage and freshness |
| `src/ashare_ai_agent/snapshot_analysis.py` | Lossy snapshot projection | Keeps risk veto and `insufficient_data` |
| `src/ashare_ai_agent/research_orchestrator.py` | Six-role `orchestration-v1` envelope | Core output remains research-only |
| `src/ashare_ai_agent/orchestrator.py` | Optional MiroFish sidecar workflow | Scenario output stays additive and labeled |
| `src/ashare_ai_agent/report.py` | Escaped standalone HTML report | No raw provider bodies or secrets |
| `src/ashare_ai_agent/schemas/` | Bundled machine-readable contracts | Schema IDs and versions are stable |
| `src/ashare_ai_agent/templates/` | HTML templates | Keep untrusted content escaped |

## Documentation and governance

| Path | Purpose |
| --- | --- |
| `README.md` | English project entry point |
| `README.zh-CN.md` | Chinese project entry point |
| `docs/project-overview.md` | Detailed product, data, CLI, and output guide |
| `docs/api-contract.md` | CLI and JSON contract reference |
| `docs/data-sources.md` | Providers, official sources, cut-offs, freshness, and licensing |
| `docs/security.md` | Threat model and secret/artifact boundaries |
| `docs/architecture.md` | Runtime architecture and fail-closed behavior |
| `docs/github-project-template.md` | Reusable README and repository documentation template |
| `docs/migration/github-account-migration.md` | New-account migration boundary, URL replacement registry, and local Skill delivery procedure |
| `docs/assets/` | Logo, cover, diagram source, and rendered diagram |
| `CONTRIBUTING.md` | Contributor workflow and quality gates |
| `SECURITY.md` | Security reporting entry point |
| `.github/` | CI, issue forms, and pull request template |

## Tests and release checks

| Path | Responsibility |
| --- | --- |
| `tests/test_*.py` | Offline unit, contract, package, and safety coverage |
| `tests/live/source_probe.py` | Opt-in production-source probe with sanitized output |
| `MANIFEST.in` | Source distribution inclusion and artifact exclusions |
| `pyproject.toml` | Python distribution metadata and console script |
| `uv.lock` | Reproducible dependency resolution |
| `.github/workflows/ci.yml` | Multi-platform lint, tests, build, and clean-install smoke checks |
| `scripts/build_agentpowers_package.py` | Builds the separate AgentPowers-compatible ZIP from the canonical Skill source |

## Compatibility identifiers

The public brand is `AShareTrace` / `A股循证研究`. The following are
intentionally unchanged: Python distribution `ashare-ai-agent`, import package
`ashare_ai_agent`, CLI `ashare-agent`, Skill directory and invocation
`a-share-super-agent` / `$a-share-super-agent`, artifact directory
`.ashare-agent`, schema IDs, environment variables, and protocol fields.
