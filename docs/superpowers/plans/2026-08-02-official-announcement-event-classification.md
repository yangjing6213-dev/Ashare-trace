# Official Announcement Event Classification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert complete first-party SSE, SZSE, and BSE announcement metadata into deterministic, provenance-tagged event evidence without making news, policy, corporate-action, or directional investment claims.

**Architecture:** Add one pure classifier that maps each source announcement to an immutable derived observation with fixed multi-label event types, cut-off, and freshness. `DataCollector` adds the derived dataset to `data-snapshot-v1`; analysis and orchestration consume it only to improve gap specificity and source lineage while retaining `insufficient_data` and the irreversible risk veto.

**Tech Stack:** Python 3.11+, standard library (`hashlib`, `json`, `unicodedata`), existing immutable source contracts, pytest, Ruff, JSON Schema.

**Git boundary:** Do not commit or push this implementation until the user explicitly requests another GitHub synchronization.

---

### Task 1: Pure title classifier and derived dataset

**Files:**
- Create: `src/ashare_ai_agent/announcement_events.py`
- Create: `tests/test_announcement_events.py`

- [x] **Step 1: Write failing normalization and taxonomy tests**

Add tests that import `classify_event_types` and assert:

```python
assert classify_event_types("2025 年年度报告") == ("periodic_report",)
assert classify_event_types("董事会关于利润分配及股份回购的公告") == (
    "corporate_action_candidate",
    "governance",
)
assert classify_event_types("股票交易异常波动暨监管问询回复公告") == (
    "legal_regulatory",
    "trading_status",
)
assert classify_event_types("自愿性信息披露公告") == ("other_disclosure",)
```

- [x] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_announcement_events.py -q
```

Expected: collection fails because `ashare_ai_agent.announcement_events` does not exist.

- [x] **Step 3: Implement the minimum pure classifier**

Create fixed tuples of literal phrases, normalize with NFKC/casefold/whitespace removal, and return event types in the documented stable order. Do not add configuration, regex engines, NLP, sentiment, or dependencies.

- [x] **Step 4: Write failing dataset tests**

Construct `CapturedDataset` fixtures for SH, SZ, and BJ and assert the wished-for API:

```python
result = classify_announcement_dataset(source, cutoff_at=cutoff)
assert result.dataset_id == "official_announcement_events"
assert result.dataset_type == "official_announcement_event"
assert result.observations[0].values["classification_scope"] == "title_metadata_only"
assert result.observations[0].values["freshness_days_at_cutoff"] == 2
assert result.observations[0].external_transmission_allowed is False
assert result.observations[0].evidence_class == "calculated"
```

Also require deterministic hashes, inherited HTTPS source/provider/license,
propagated conflicts/gaps, incomplete coverage, malformed metadata, and a
publication date after the cut-off to fail closed.

- [x] **Step 5: Run RED and implement the immutable dataset adapter**

The adapter must emit one derived observation per valid source observation,
sort by effective time and source ID, hash canonical bounded JSON, and create a
critical `official_announcement_event.metadata_invalid` gap when any source row
cannot be classified safely.

- [x] **Step 6: Run GREEN**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_announcement_events.py -q
```

Expected: all classifier tests pass.

### Task 2: Collector and snapshot integration

**Files:**
- Modify: `src/ashare_ai_agent/data_collection.py`
- Modify: `tests/test_data_collection.py`
- Modify: `tests/test_package.py`

- [x] **Step 1: Write a failing collector integration test**

Use an announcement fake where the merged metadata contains more rows than the
bounded PDF selection. Assert that `DataCollector.collect` adds all classified
rows as `official_announcement_event` observations while existing
`announcement_metadata` remains bounded.

- [x] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_data_collection.py -q
```

Expected: no derived event observations exist.

- [x] **Step 3: Add the minimum collector call**

After quote collection establishes the final cut-off, call
`classify_announcement_dataset(announcement_metadata, cutoff_at=cutoff)` and
include its result in the datasets passed to `DataSnapshotBuilder`. Do not
modify exchange transport, pagination, PDF selection, or source limits.

- [x] **Step 4: Add package coverage**

Require `announcement_events.py` in wheel and sdist assertions.

- [x] **Step 5: Run collector and package-adjacent tests**

```powershell
rtk proxy uv run --extra test --extra build --python 3.11 pytest tests/test_announcement_events.py tests/test_data_collection.py tests/test_data_snapshot.py tests/test_package.py -q
```

Expected: all pass.

### Task 3: Fail-closed projection and six-role lineage

**Files:**
- Modify: `src/ashare_ai_agent/snapshot_analysis.py`
- Modify: `src/ashare_ai_agent/research_orchestrator.py`
- Modify: `tests/test_snapshot_analysis.py`
- Modify: `tests/test_research_orchestrator.py`

- [x] **Step 1: Write failing projection tests**

For a snapshot containing complete derived event observations, assert the
analysis gap is `news_policy:first_party_policy_missing`. Without complete
derived evidence, assert `news_policy:announcement_classification_missing`.
Both cases must retain `corporate_actions_status="unresolved"`,
`conclusion.status="insufficient_data"`, and nondirectional text.

- [x] **Step 2: Write failing role tests**

Assert `news_policy.source_ids` contains only derived event observation IDs,
the issue becomes `news.first_party_policy_missing` when classifications are
present, and the role/final/risk-veto states remain fail-closed.

- [x] **Step 3: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_snapshot_analysis.py tests/test_research_orchestrator.py -q
```

- [x] **Step 4: Implement the minimum gap and lineage selection**

Add small helpers that inspect `dataset_type == "official_announcement_event"`
and related snapshot gaps. Do not interpret event types, calculate sentiment,
or remove corporate-action/policy gaps.

- [x] **Step 5: Run GREEN**

Run the Step 3 command. Expected: all pass.

### Task 4: Documentation, Skill, safety, and live proof

**Files:**
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `docs/api-contract.md`
- Modify: `docs/architecture.md`
- Modify: `docs/data-sources.md`
- Modify: `docs/security.md`
- Modify: `skills/a-share-super-agent/SKILL.md`
- Modify: `skills/a-share-super-agent/references/report-contract.md`
- Modify: `tests/live/source_probe.py`
- Modify: `tests/test_repository_safety.py`

- [x] **Step 1: Write failing documentation and live-sanitization assertions**

Require the taxonomy, `title_metadata_only`, source/cut-off/freshness fields,
policy/corporate-action non-completion, and no directional interpretation to be
documented. Require the live probe to serialize event counts/types but prohibit
titles, PDF text, raw payloads, values, tokens, and cache paths.

- [x] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_repository_safety.py -q
```

- [x] **Step 3: Update docs and Skill minimally**

Document that event classification is derived title metadata, not news/policy
interpretation or a corporate-action clearance mechanism. Preserve the global
research-only, source, freshness, risk-veto, and no-transaction requirements.

- [x] **Step 4: Extend the sanitized live probe**

For each SH/SZ/BJ sample, emit one `official_announcement_events:<code>` probe
with code, exchange, source hosts, observation count, event-type counts, newest
publication date, cut-off, and freshness. Any missing/invalid metadata yields a
typed `insufficient_data` probe.

- [x] **Step 5: Run safety tests GREEN**

Run the Step 2 command. Expected: all pass.

### Task 5: Final verification

**Files:**
- No additional production files unless a failing test exposes a scoped defect.

- [x] **Step 1: Run quality checks**

```powershell
rtk ruff check .
rtk proxy uv run --extra test --python 3.11 python -m compileall -q src tests
rtk proxy git diff --check
```

- [x] **Step 2: Run focused tests**

```powershell
rtk proxy uv run --extra test --extra build --python 3.11 pytest tests/test_announcement_events.py tests/test_data_collection.py tests/test_snapshot_analysis.py tests/test_research_orchestrator.py tests/test_package.py tests/test_repository_safety.py -q
```

- [x] **Step 3: Run the full suite**

```powershell
rtk proxy uv run --extra test --extra build --python 3.11 pytest -q
```

- [x] **Step 4: Run the opt-in live probe**

Only when `TUSHARE_TOKEN` is present, without printing it:

```powershell
$env:ASHARE_LIVE_TESTS='1'
rtk proxy uv run --extra test --python 3.11 python tests/live/source_probe.py
Remove-Item Env:ASHARE_LIVE_TESTS
```

Accept only sanitized code/exchange/source/cut-off/freshness/event-count
evidence. Existing independent data gaps may keep the overall collector at
exit code 3; do not weaken a gate to force a zero exit.

- [x] **Step 5: Perform final safety audit and handoff**

Confirm no PDF, cache, token, raw payload, generated report, broker/order call,
commit, or push was introduced. Report exact test counts, live evidence, git
status, remaining historical-price, policy, and corporate-action gaps.
