# Live A-Share Quote Evidence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the first real, auditable A-share data vertical slice: a fixed-host HTTPS dual-source quote collector that returns verified factual evidence or `insufficient_data` without directional investment language.

**Architecture:** Add a small provider-neutral quote contract, two independent fixed providers (Tencent Finance and Sina Finance), deterministic reconciliation, and an `ashare-agent quote` CLI. Provider parsers never see arbitrary endpoints, responses are bounded, TLS verification remains enabled, values are Decimal-compatible, and any identity/date/price conflict is preserved rather than averaged. This phase does not perform valuation, recommendation, position sizing, broker access, or order simulation.

**Tech Stack:** Python 3.11+, `httpx`, `Decimal`, `zoneinfo`, `dataclasses`, `pytest`, existing CLI error/JSON safety utilities.

---

### Task 1: A-share quote evidence types and identity resolver

**Files:**
- Create: `src/ashare_ai_agent/market_data.py`
- Create: `tests/test_market_data.py`

- [ ] **Step 1: Write failing identity and immutable-result tests**

Cover `603266.SH`, `000001.SZ`, and one valid Beijing code; reject missing suffixes, exchange/code mismatches, lowercase ambiguity, ETFs/non-A-share inputs outside the agreed stock contract, and unknown prefixes. Assert public result objects contain code, exchange, provider, independent group, fixed HTTPS URL, retrieval/effective timestamps, currency `CNY`, unit `CNY/share`, adjustment `none`, price, previous close, trade date, source status, and issues.

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_market_data.py -q`

Expected: import failure because `market_data.py` does not exist.

- [ ] **Step 3: Implement minimal frozen dataclasses and resolver**

Use `Decimal` for prices and aware `Asia/Shanghai` datetimes. The resolver must return the exact provider symbol prefix separately from the canonical code and must not guess an exchange from a contradictory suffix.

```python
@dataclass(frozen=True, slots=True)
class QuoteSnapshot:
    source_id: str
    provider: str
    independent_group: str
    url: str
    code: str
    name: str
    exchange: str
    price: Decimal
    previous_close: Decimal
    effective_at: datetime
    retrieved_at: datetime
    currency: str = "CNY"
    unit: str = "CNY/share"
    adjustment: str = "none"
```

- [ ] **Step 4: Run and verify GREEN**

Run: `python -m pytest tests/test_market_data.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/ashare_ai_agent/market_data.py tests/test_market_data.py
git commit -m "feat: add A-share quote evidence contract"
```

### Task 2: Fixed-host Tencent and Sina quote providers

**Files:**
- Modify: `src/ashare_ai_agent/market_data.py`
- Modify: `tests/test_market_data.py`

- [ ] **Step 1: Write failing provider parser and transport tests**

Use captured synthetic Tencent `v_sh603266` and Sina `hq_str_sh603266` payload fixtures. Cover GB18030 decoding, exact ticker/name, zero/missing price, negative previous close, malformed delimiters, response larger than 64 KiB, wrong symbol echoed by the provider, missing/invalid/future timestamps, non-2xx responses, redirects, timeouts, and control characters. Assert tests use `httpx.MockTransport`; CI must not call the live internet.

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_market_data.py -q`

Expected: FAIL because providers do not exist.

- [ ] **Step 3: Implement fixed providers**

Implement only these exact origins:

```text
https://qt.gtimg.cn/q=<fixed-derived-symbol>
https://hq.sinajs.cn/list=<fixed-derived-symbol>
```

Keep `follow_redirects=False`, default certificate verification, a bounded `httpx.Timeout`, a fixed user agent/referer, and a 64 KiB response ceiling. Never accept a base URL or TLS option from CLI input. Parse only documented fields used by the contract; reject all other ambiguity.

- [ ] **Step 4: Run and verify GREEN**

Run: `python -m pytest tests/test_market_data.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/ashare_ai_agent/market_data.py tests/test_market_data.py
git commit -m "feat: collect fixed-host dual-source quotes"
```

### Task 3: Deterministic cross-source reconciliation

**Files:**
- Modify: `src/ashare_ai_agent/market_data.py`
- Modify: `tests/test_market_data.py`

- [ ] **Step 1: Write failing reconciliation tests**

Require exactly two successful, distinct independent groups. Verify exact code/exchange/name, same trade date, relative price difference at most `0.005`, previous-close agreement at most `0.005`, no future effective time, and configurable factual freshness suitable for current/open versus last-close use. Test price conflict, date conflict, name conflict, stale source, one-source outage, duplicate group, and both-source outage. Every critical failure must produce `status: insufficient_data`; no average price may be produced.

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_market_data.py -q`

Expected: FAIL because reconciliation does not exist.

- [ ] **Step 3: Implement reconciliation and public JSON conversion**

Return the two original source observations, deterministic difference calculations, explicit issues, cutoff, timezone, and a factual-only summary. `verified` means quote evidence passed this contract; it must not be described as a verified investment thesis.

- [ ] **Step 4: Run and verify GREEN**

Run: `python -m pytest tests/test_market_data.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/ashare_ai_agent/market_data.py tests/test_market_data.py
git commit -m "feat: reconcile independent A-share quotes"
```

### Task 4: Safe `ashare-agent quote` CLI

**Files:**
- Modify: `src/ashare_ai_agent/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `docs/api-contract.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`

- [ ] **Step 1: Write failing CLI tests**

Assert `quote 603266.SH --json` returns an ASCII-safe evidence object, `research_only`, both provider records, cutoff/timezone, verification status, and no buy/sell/recommendation/target text. Assert conflicts and outages use the existing insufficient-evidence exit code and still print sanitized recovery diagnostics. Reject arbitrary provider URLs and broker/order flags because no such arguments exist.

- [ ] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_cli.py -q`

Expected: FAIL because the command is absent.

- [ ] **Step 3: Implement the minimum command**

Use dependency injection internally so tests pass a mock collector. Human output is a short factual snapshot; JSON is the canonical artifact. Do not automatically route a verified quote into a directional analysis because financials, announcements, valuation, and risk evidence are not yet present.

- [ ] **Step 4: Run and verify GREEN**

Run: `python -m pytest tests/test_cli.py tests/test_market_data.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/ashare_ai_agent/cli.py tests/test_cli.py docs/api-contract.md README.md README.zh-CN.md
git commit -m "feat: expose audited live quote command"
```

### Task 5: Live opt-in smoke, release gates, and review

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `tests/test_repository_safety.py`
- Create: `docs/data-sources.md`
- Modify: `skills/a-share-super-agent/references/workflow.md`

- [ ] **Step 1: Add failing safety and documentation tests**

Require fixed HTTPS hosts, disabled redirects, no TLS-disable switches, no broker/order capability, data-provider terms disclaimer, and a documented live opt-in command. CI remains deterministic/offline.

- [ ] **Step 2: Run and verify RED, then implement minimum documentation/gates**

Run: `python -m pytest tests/test_repository_safety.py -q`

Expected before implementation: FAIL on the missing provider documentation and gates. Expected after implementation: PASS.

- [ ] **Step 3: Run one explicitly bounded live factual smoke**

Run: `ashare-agent quote 603266.SH --json`

Record retrieval/effective times, provider status, trade date, price/previous-close differences, and exit code. This proves only the quote vertical slice. If either provider fails or conflicts, record `insufficient_data`; do not change tests or thresholds to force success.

- [ ] **Step 4: Run complete verification and two-stage review**

Run:

```powershell
python -m pytest -q
python -m compileall -q src tests
python -m build
git diff --check
```

Then require independent specification review followed by code-quality/security review. Fix every critical or important finding and rerun all commands.

- [ ] **Step 5: Commit**

```powershell
git add .github/workflows/ci.yml tests/test_repository_safety.py docs/data-sources.md skills/a-share-super-agent/references/workflow.md
git commit -m "docs: define live A-share quote evidence boundary"
```
