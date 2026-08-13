# Contributing to AShareTrace

Thank you for helping improve AShareTrace. The project is research-only and
evidence-first; contributions must preserve that contract.

## Before opening a pull request

```powershell
rtk ruff check .
rtk proxy uv run --extra test --extra build --python 3.11 pytest -q
rtk proxy uv run --extra build --python 3.11 python -m build
rtk git diff --check
```

For provider or contract changes, add focused tests before changing the
implementation. State the A-share code, exchange, source, cut-off, freshness,
and license assumptions in the PR description.

## Scope rules

- Keep `research_only`, `insufficient_data`, and the irreversible risk veto.
- Do not add broker, account, order, payment, or automatic trading behavior.
- Do not commit `.env`, tokens, raw payloads, PDFs, caches, generated reports,
  virtual environments, or private datasets.
- Preserve public technical identifiers unless a dedicated compatibility plan
  exists: `ashare-ai-agent`, `ashare_ai_agent`, `ashare-agent`,
  `$a-share-super-agent`, and `.ashare-agent`.

Use the pull request template and explain what changed, why, evidence used,
tests run, and any remaining limitations.
