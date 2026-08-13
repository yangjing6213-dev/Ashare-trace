# Evidence-Weighted Scenarios And Weekly Chart Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add deterministic short- and medium-horizon bull/bear evidence weights plus a professional five-session chart to AShareTrace HTML research, then synchronize every supported Skill copy and GitHub.

**Architecture:** A standalone standard-library Skill helper owns the fixed factor names, weights, validation, coverage reduction, and percentage calculation. Skill documentation defines how six-role evidence becomes factor scores and how a self-contained SVG chart is built from completed sessions. The current `688018.SH` report consumes the helper output and embeds the chart without remote assets.

**Tech Stack:** Python 3.11 standard library, pytest, Markdown Skill contracts, standalone HTML/CSS/SVG, Playwright with local Chrome, PowerShell, Git/GitHub.

---

### Task 1: Deterministic Scenario-Weight Helper

**Files:**
- Create: `skills/a-share-super-agent/scripts/calculate_scenario_weights.py`
- Create: `tests/test_skill_scenario_weights.py`

- [ ] **Step 1: Write failing tests for fixed weights and deterministic output**

Create tests that load the script with `importlib.util.spec_from_file_location`, build complete short- and medium-term factor mappings, and assert:

```python
assert sum(module.HORIZON_WEIGHTS["short_term_20d"].values()) == 100
assert sum(module.HORIZON_WEIGHTS["medium_term_6_12m"].values()) == 100
result = module.calculate_scenario_weights(payload)
assert result["horizons"]["short_term_20d"]["bull_weight"] == 44
assert result["horizons"]["short_term_20d"]["bear_weight"] == 56
assert result["horizons"]["short_term_20d"]["coverage_pct"] == 65
```

- [ ] **Step 2: Run the focused tests and confirm they fail**

Run: `uv run pytest tests/test_skill_scenario_weights.py -q`

Expected: failure because the helper file does not exist.

- [ ] **Step 3: Implement strict input validation and the approved formula**

The helper must expose:

```python
HORIZON_WEIGHTS: dict[str, dict[str, int]]

class ScenarioWeightError(ValueError):
    pass

def calculate_scenario_weights(payload: Mapping[str, object]) -> dict[str, object]:
    ...

def main(argv: Sequence[str] | None = None) -> int:
    ...
```

Require every fixed factor to appear with either:

```json
{"status":"available","score":-1,"rationale":"...","evidence_refs":["source-id"]}
```

or:

```json
{"status":"unavailable","rationale":"...","evidence_refs":[]}
```

Reject unknown horizons/factors, booleans as scores, scores outside `-2..2`, blank rationales, available factors without evidence references, and unavailable factors that include a score. Suppress numeric weights when no factor is available. Serialize UTF-8 JSON with stable key order and `formula_version: evidence-weight-v1`.

- [ ] **Step 4: Add negative tests**

Cover unreferenced scores, missing factors, unknown factors, zero available weight, rounding, and the `10..90` bounds. Confirm bull plus bear is always 100 when numbers are present.

- [ ] **Step 5: Run focused tests and lint**

Run:

```powershell
uv run pytest tests/test_skill_scenario_weights.py -q
uv run ruff check skills/a-share-super-agent/scripts/calculate_scenario_weights.py tests/test_skill_scenario_weights.py
```

Expected: all focused tests pass and Ruff reports no errors.

### Task 2: Skill And Public Documentation Contract

**Files:**
- Modify: `skills/a-share-super-agent/SKILL.md`
- Modify: `skills/a-share-super-agent/references/report-contract.md`
- Modify: `skills/a-share-super-agent/references/risk-policy.md`
- Modify: `skills/a-share-super-agent/references/workflow.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `tests/test_repository_safety.py`

- [ ] **Step 1: Add failing repository-contract assertions**

Add a focused test that reads the Skill files and asserts the presence of:

```python
for phrase in (
    "evidence-weighted scenario weights",
    "20 completed A-share trading sessions",
    "6 to 12 months",
    "five latest completed A-share trading sessions",
    "calculate_scenario_weights.py",
):
    assert phrase in combined_skill_text
```

Also assert the Skill still contains `research_only`, `insufficient_data`, no broker access, and irreversible risk-veto language.

- [ ] **Step 2: Run the contract test and confirm it fails**

Run: `uv run pytest tests/test_repository_safety.py -k scenario_weight -q`

Expected: failure because the new contract text is absent.

- [ ] **Step 3: Update the Skill and references**

Document:

- separate short and medium horizons;
- fixed factor weights and `-2..2` rubric;
- missing evidence as unavailable rather than neutral;
- coverage reduction toward `50/50`;
- evidence weights are not calibrated forecast probabilities;
- risk veto still blocks directional trading language;
- identity or latest completed-session failure suppresses percentages;
- weekly candlestick, MA5, MA10, volume, exact table, source, freshness, and corporate-action note;
- the exact helper command:

```powershell
python skills/a-share-super-agent/scripts/calculate_scenario_weights.py factor-scores.json --output scenario-weights.json
```

- [ ] **Step 4: Update Chinese and English README descriptions**

Add plain-language bullets explaining that users receive two separately timed evidence ratios and a five-session chart, while preserving the existing statement that the project does not predict guaranteed rises or place orders.

- [ ] **Step 5: Run contract tests and Skill validation**

Run:

```powershell
uv run pytest tests/test_repository_safety.py -k "scenario_weight or skill" -q
uv run agentskills validate skills/a-share-super-agent
```

Expected: tests and Skill validation pass.

### Task 3: Refresh And Score `688018.SH`

**Files:**
- Generate: `.ashare-agent/reports/688018.SH-snapshot-v2.json`
- Generate: `.ashare-agent/reports/688018.SH-orchestration-v2.json`
- Generate: `.ashare-agent/reports/688018.SH-factor-scores.json`
- Generate: `.ashare-agent/reports/688018.SH-scenario-weights.json`

- [ ] **Step 1: Record current time and market status**

Run `Get-Date`, `ashare-agent source-check --json`, and `ashare-agent quote 688018.SH --json`. Record the exact `Asia/Shanghai` cut-off and whether 2026-08-03 is an in-progress or completed session.

- [ ] **Step 2: Refresh the immutable snapshot and six-role audit**

Run:

```powershell
uv run ashare-agent collect 688018.SH --output .ashare-agent/reports/688018.SH-snapshot-v2.json --json
uv run ashare-agent research .ashare-agent/reports/688018.SH-snapshot-v2.json --output .ashare-agent/reports/688018.SH-orchestration-v2.json --json
```

Retain a non-zero research exit when the risk veto is expected; inspect the written audit instead of converting the failure into a pass.

- [ ] **Step 3: Build evidence-linked factor scores**

Use only the refreshed snapshot, official filings, official announcement URLs, independently checked quote values, and disclosed gaps. Every available factor must cite source IDs or URLs; every unavailable factor must explain the missing evidence.

- [ ] **Step 4: Calculate both horizons with the helper**

Run:

```powershell
python skills/a-share-super-agent/scripts/calculate_scenario_weights.py .ashare-agent/reports/688018.SH-factor-scores.json --output .ashare-agent/reports/688018.SH-scenario-weights.json
```

Verify the displayed percentages exactly match the JSON and sum to 100 for each horizon.

### Task 4: Upgrade And Browser-Test The HTML Report

**Files:**
- Modify: `.ashare-agent/reports/688018.SH-乐鑫科技-2026-08-02-研究报告.html`
- Modify: `.ashare-agent/verify-688018-report.cjs`
- Generate: `.ashare-agent/reports/688018.SH-report-desktop-v2.png`
- Generate: `.ashare-agent/reports/688018.SH-report-mobile-v2.png`

- [ ] **Step 1: Extract the latest five completed sessions**

Validate `low <= open/close <= high`, sort by trade date, and calculate weekly return against the preceding completed session. Calculate MA5 and MA10 with Decimal-compatible arithmetic using enough preceding rows. If the five-session range crosses a corporate action without comparable adjustment, suppress the chart and explain the gap.

- [ ] **Step 2: Embed the analyst-dashboard scenario section**

Show two percentage bars, coverage badges, factor tables, rationales, formula, and the exact statement `证据加权情景比例，不是股价涨跌概率`. Preserve the existing risk-veto explanation and absence of buy/sell instructions.

- [ ] **Step 3: Embed the self-contained SVG chart and exact data table**

Use A-share red-up/green-down colors, price and volume axes, five candlesticks, volume bars, MA5 and MA10 lines, a legend, source, cut-off, and freshness. Keep all values visible in an adjacent or following HTML table.

- [ ] **Step 4: Extend browser assertions**

Require two horizon labels, four percentages whose horizon pairs each total 100, a visible SVG with five candlestick groups and five volume bars, MA5/MA10 labels, the exact-value table, source links, and no internal machine codes.

- [ ] **Step 5: Run desktop/mobile verification and inspect screenshots**

Run:

```powershell
node .ashare-agent/verify-688018-report.cjs .ashare-agent/reports/688018.SH-乐鑫科技-2026-08-02-研究报告.html .ashare-agent/reports/688018.SH-report-v2
```

Expected: UTF-8, navigation, chart counts, percentages, sources, no overflow, no console/page errors. Visually inspect both screenshots and open the report in the default browser.

### Task 5: Synchronize Skills, Rebuild Package, And Publish

**Files:**
- Synchronize repository Skill to: `<workspace-root>\skills\a-share-super-agent`
- Synchronize repository Skill to: `<codex-home>\skills\a-share-super-agent`
- Update public package: `<desktop-skill-root>\ashare-trace`
- Rebuild: `<desktop-skill-root>\AShareTrace-skill.zip`

- [ ] **Step 1: Run the full repository gates**

Run:

```powershell
uv run pytest -q
uv run ruff check .
uv build
```

Expected: all tests and lint pass and source/wheel packages build successfully.

- [ ] **Step 2: Copy the reviewed Skill tree to local and installed locations**

Use exact file-level copies that preserve unrelated files. Verify SHA256 equality for `SKILL.md`, all references, the agent metadata, and `scripts/calculate_scenario_weights.py` across all three internal copies.

- [ ] **Step 3: Update the desktop public Skill**

Keep `name: ashare-trace` and its public wording, but copy the approved scenario/chart contract and helper. Ensure its safety text still forbids broker access, orders, money movement, credentials, guaranteed returns, and presenting weights as forecast probabilities.

- [ ] **Step 4: Rebuild and inspect the desktop ZIP**

Create the ZIP from the `ashare-trace` directory so the archive root is `ashare-trace/`. Open the ZIP, verify required files and the helper, and confirm no secret, report cache, or temporary file is included.

- [ ] **Step 5: Inspect Git changes and commit implementation**

Run `git diff --check`, inspect `git diff`, and commit only tracked project changes with:

```powershell
git commit -m "feat: add evidence-weighted stock scenarios"
```

- [ ] **Step 6: Push GitHub and verify remote state**

Run `git push origin main`, then verify `origin/main` resolves to local `HEAD` and the working tree has no tracked changes. Do not deploy or execute any trading operation.
