# Upstream Projects

Use only the reviewed commits below. Re-audit code, dependencies, licenses, security posture, and provider/data terms before updating.

## TradingAgents

- URL: `https://github.com/TauricResearch/TradingAgents.git`
- Commit: `a33fd4c0f134485a43553a2c23a63cb14adbd88f`
- License: Apache-2.0.
- Use: role orchestration, debate structure, structured outputs, and regression patterns.
- Boundary: adapt for A-shares; never treat debate consensus as evidence; freeze verified facts first.

## daily_stock_analysis

- URL: `https://github.com/ZhuLinsen/daily_stock_analysis.git`
- Commit: `e1e042096d31cb741929347d984186c70df89605`
- License: MIT.
- Use: Chinese-market routing, reporting, calendars, and operational patterns.
- Boundary: keep services private and local; do not expose default Web/API/Docker surfaces; isolate secrets and verify every provider.

## a-stock-data

- URL: `https://github.com/simonlin1212/a-stock-data.git`
- Commit: `de6ee598db76f9414c55659775ad105eefee7776`
- License: Apache-2.0.
- Use: endpoint discovery and A-share field-mapping knowledge.
- Boundary: do not reuse plaintext HTTP, disabled TLS, broad exception-to-empty behavior, or universal valuation anchors.

## UZI-Skill

- URL: `https://github.com/wbh604/UZI-Skill.git`
- Commit: `fce996c33e70eddce8e375f53cd252b549eb3d7c`
- License: MIT.
- Use: A-share workflow, valuation/report components, LHB/trap checks, and review gates.
- Boundary: keep remote publication, browser login, browser/system installers, and broad output paths disabled unless separately approved. Describe adapter HTML as the UZI Task 5 safe adapter, not as a native full UZI pipeline result.

## MiroFish

- URL: `https://github.com/666ghj/MiroFish.git`
- Commit: `60757b3c825d577a1d7a86ab1ba6d5c21f51c261`
- License: AGPL-3.0.
- Use: optional `synthesized_scenario` sidecar after frozen evidence validation.
- Boundary: install and run separately on loopback; do not vendor, copy, or import AGPL code into this MIT adapter. Make external LLM/Zep disclosure explicit and opt-in.

Repository licenses do not grant rights to third-party market data, news, filings, model services, or providers. Review and comply with each provider's terms separately.
