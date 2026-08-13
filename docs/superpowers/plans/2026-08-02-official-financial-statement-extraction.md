# Official Financial Statement Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deterministically extract seven consolidated-income-statement values
from the latest unique official SSE/SZSE/BSE annual report, cross-check the exact
Tushare annual version, and carry the result through `data-snapshot-v1`,
`analysis-v1`, and the six-role fail-closed coordinator.

**Architecture:** Add one focused extraction module with pure report selection,
statement parsing, Decimal cross-checking, and a bounded `pypdf` child-process
reader. The existing collector supplies downloaded PDF cache files and original
Tushare observations; the projection emits field-level sources/calculations; the
coordinator verifies the complete seven-field contract before passing only the
fundamentals role.

**Tech Stack:** Python 3.11, `pypdf` 6.x, `Decimal`, `multiprocessing`, existing
immutable source/snapshot contracts, JSON Schema, pytest, Ruff.

**User constraints:** Do not commit, push, deploy, start trading services, connect
to a broker, submit orders, or perform any transaction. The normal commit steps
from the planning skill are intentionally replaced with read-only diff/status
checkpoints.

---

## File map

- Create `src/ashare_ai_agent/filing_extraction.py`: report/version selection,
  bounded PDF text extraction, statement parsing, exact cross-check, and captured
  dataset construction.
- Create `tests/test_filing_extraction.py`: pure parser, PDF worker, report/version,
  units, Decimal, and failure-contract tests.
- Modify `pyproject.toml`: add reviewed `pypdf>=6.10.0,<7` runtime dependency.
- Modify `src/ashare_ai_agent/data_collection.py`: retain merged metadata, invoke
  the extractor after cutoff/name resolution, and add its dataset to the snapshot.
- Modify `tests/test_data_collection.py`: inject deterministic statement pages and
  verify SH/SZ/BJ production routing plus snapshot provenance.
- Modify `src/ashare_ai_agent/snapshot_analysis.py`: emit 14 field-level sources,
  seven subtract calculations, and dynamic financial gaps/round evidence.
- Modify `tests/test_snapshot_analysis.py`: verify exact projection and precision
  fail-closed behavior.
- Modify `src/ashare_ai_agent/research_orchestrator.py`: replace the current
  any-first-party shortcut with the complete extraction/calculation contract.
- Modify `tests/test_research_orchestrator.py`: verify fundamentals-only pass,
  remaining veto, forged/partial rejection, and directional-text suppression.
- Modify `tests/live/source_probe.py`: add sanitized opt-in checks for the three
  verified exchange samples.
- Modify `docs/data-sources.md`, `docs/architecture.md`, `docs/security.md`,
  `docs/api-contract.md`, `README.md`, and `README.zh-CN.md`: document source,
  code/exchange, period, unit, cutoff, freshness, and fail-closed behavior.
- Modify `skills/a-share-super-agent/SKILL.md` and
  `skills/a-share-super-agent/references/report-contract.md`: require the new
  provenance and cross-check fields without allowing directional conclusions.

## Fixed contract used by all tasks

```python
FINANCIAL_FIELDS = (
    "basic_eps",
    "total_revenue",
    "revenue",
    "operate_profit",
    "total_profit",
    "n_income",
    "n_income_attr_p",
)

FIELD_UNITS = {
    "basic_eps": "CNY/share",
    "total_revenue": "CNY",
    "revenue": "CNY",
    "operate_profit": "CNY",
    "total_profit": "CNY",
    "n_income": "CNY",
    "n_income_attr_p": "CNY",
}

FIELD_LABELS = {
    "basic_eps": ("基本每股收益",),
    "total_revenue": ("营业总收入",),
    "revenue": ("营业收入",),
    "operate_profit": ("营业利润",),
    "total_profit": ("利润总额",),
    "n_income": ("净利润",),
    "n_income_attr_p": (
        "归属于母公司股东的净利润",
        "归属于母公司所有者的净利润",
    ),
}
```

Successful snapshot values are flat and deterministic:

```python
{
    "official_announcement_id": "sse-2025-report",
    "official_published_date": "2026-04-25",
    "official_published_precision": "date",
    "official_pdf_url": "https://static.sse.com.cn/report.pdf",
    "official_final_url": "https://star.sse.com.cn/report.pdf",
    "fiscal_period": "2025-12-31",
    "publication_date_delta_days": 0,
    "statement_page_start": 79,
    "statement_page_end": 81,
    "statement_unit_text": "单位：元 币种：人民币",
    "matched_tushare_observation_id": "tushare.income.603266.SH.2025-12-31.2026-04-25.1",
    "cross_checked_fields": list(FINANCIAL_FIELDS),
    "cross_check_status": "matched",
    "official_basic_eps": "0.53",
    "tushare_basic_eps": "0.53",
    "delta_basic_eps": "0",
    "label_basic_eps": "基本每股收益",
}
```

The four field-specific keys repeat for every member of `FINANCIAL_FIELDS`.
Snapshot values remain strings; projected `analysis-v1` values are `Decimal`.

### Task 1: Pure statement parser and immutable result

**Files:**
- Create: `tests/test_filing_extraction.py`
- Create: `src/ashare_ai_agent/filing_extraction.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: Write the first failing parser test**

Add the imports, a three-page synthetic statement, and this exact success test:

```python
from datetime import date
from decimal import Decimal

import pytest

from ashare_ai_agent.filing_extraction import (
    FINANCIAL_FIELDS,
    FilingExtractionError,
    parse_income_statement_pages,
)


SAMPLE_PAGES = (
    "北京测试股份有限公司 股票代码 603266 2025年年度报告",
    """合并利润表
2025年度 2024年度
单位：元 币种：人民币
一、营业总收入 七、1 1,323,905,056.20 1,100,000,000.00
其中：营业收入 七、1 1,323,905,056.20 1,100,000,000.00
三、营业利润 119,314,351.47 100,000,000.00
四、利润总额 119,022,088.26 99,000,000.00
五、净利润 106,091,460.58 88,000,000.00
归属于母公司股东的净利润 106,091,460.58 88,000,000.00
八、每股收益
（一）基本每股收益 0.53 0.44""",
    "母公司利润表 2025年度",
)


def test_parses_exact_consolidated_income_fields():
    result = parse_income_statement_pages(
        SAMPLE_PAGES,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.fiscal_period == date(2025, 12, 31)
    assert result.page_start == 2
    assert result.page_end == 2
    assert tuple(result.values) == FINANCIAL_FIELDS
    assert result.values == {
        "basic_eps": Decimal("0.53"),
        "total_revenue": Decimal("1323905056.20"),
        "revenue": Decimal("1323905056.20"),
        "operate_profit": Decimal("119314351.47"),
        "total_profit": Decimal("119022088.26"),
        "n_income": Decimal("106091460.58"),
        "n_income_attr_p": Decimal("106091460.58"),
    }
```

- [ ] **Step 2: Run RED and confirm the missing module/API is the cause**

Run:

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_filing_extraction.py::test_parses_exact_consolidated_income_fields -q
```

Expected: collection error or failure naming
`ashare_ai_agent.filing_extraction`/`parse_income_statement_pages`.

- [ ] **Step 3: Add the dependency and minimum parser types**

Add `"pypdf>=6.10.0,<7",` to `[project].dependencies`, then implement:

```python
@dataclass(frozen=True, slots=True)
class ExtractedIncomeStatement:
    fiscal_period: date
    page_start: int
    page_end: int
    unit_text: str
    values: Mapping[str, Decimal]
    labels: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))
        object.__setattr__(self, "labels", MappingProxyType(dict(self.labels)))


class FilingExtractionError(ValueError):
    def __init__(self, detail_code: str, gap_code: str, message: str):
        self.detail_code = detail_code
        self.gap_code = gap_code
        super().__init__(message)
```

Implement `parse_income_statement_pages()` with these exact gates:

1. Normalize NFKC, whitespace, grouping commas, Unicode minus, and parentheses.
2. Require code ticker, whitespace-normalized issuer, annual-report identity, and
   fiscal year in the document text.
3. Require exactly one page containing `合并利润表`, `单位`, `营业收入`, and annual
   current/prior headers.
4. Join at most four pages and stop before `母公司利润表`, cash flow, or balance
   sheet headings.
5. Require CNY and `单位:元`; accept only an adjacent statement currency, an
   exact accounting-currency sentence, or an adjacent `记账本位币` / `人民币元`
   heading-value pair. Reject `万元`, missing, or conflicting units.
6. A wrapped field may consume at most two following lines and must stop before
   another known field label.
6. Match each anchored label exactly once and take the first of the final two
   numeric cells after optional note numbers.
7. Reject missing, duplicate, wrapped-ambiguous, blank, or non-finite values.

- [ ] **Step 4: Run GREEN**

Run the Step 2 command. Expected: `1 passed`.

- [ ] **Step 5: Add the fail-closed parser matrix before more implementation**

Add parametrized tests that mutate `SAMPLE_PAGES` for these exact outcomes:

| Mutation | `detail_code` | public gap code |
| --- | --- | --- |
| wrong ticker or issuer | `report_identity_mismatch` | `identity_mismatch` |
| no candidate | `statement_missing` | `unavailable` |
| two valid candidates | `statement_ambiguous` | `source_error` |
| `单位：万元` | `unit_missing_or_unsupported` | `unit_unknown` |
| duplicate `营业利润` row | `field_ambiguous` | `source_error` |
| missing `基本每股收益` | `field_missing` | `unavailable` |
| `净利润` only inside parent row | `field_missing` | `unavailable` |
| three plausible value columns | `number_invalid` | `source_error` |

Also add successful cases for the `所有者` parent-label variant, full-width minus,
and parenthesized negatives. Run the whole file and confirm the new tests fail for
the intended gates, then add only the parser branches needed to make them pass.

- [ ] **Step 6: Run the parser file and a read-only checkpoint**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_filing_extraction.py -q
rtk ruff check src/ashare_ai_agent/filing_extraction.py tests/test_filing_extraction.py
rtk proxy git diff --check
rtk proxy git status --short
```

Expected: parser tests pass, Ruff passes, no whitespace errors, no commit.

### Task 2: Bounded `pypdf` child-process reader

**Files:**
- Modify: `tests/test_filing_extraction.py`
- Modify: `src/ashare_ai_agent/filing_extraction.py`

- [ ] **Step 1: Write failing real-PDF envelope tests**

Use `PdfWriter`, `DictionaryObject`, `DecodedStreamObject`, and a Helvetica text
stream to create one ASCII text page without committing a fixture. Add tests for:

```python
def test_pdf_reader_returns_text_from_valid_local_pdf(tmp_path):
    path = tmp_path / "valid.pdf"
    write_ascii_pdf(path, "HELLO")
    assert read_pdf_pages(path, timeout_seconds=5) == ("HELLO",)


def test_pdf_reader_rejects_encrypted_pdf(tmp_path):
    path = tmp_path / "encrypted.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret")
    with path.open("wb") as stream:
        writer.write(stream)
    with pytest.raises(FilingExtractionError) as rejected:
        read_pdf_pages(path, timeout_seconds=5)
    assert rejected.value.detail_code == "pdf_encrypted"
```

Add direct boundary tests for zero/401 pages and 20 MiB extracted text, plus fake
process-context tests proving timeout calls `terminate()` and abnormal exit maps
to `pdf_invalid`.

- [ ] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_filing_extraction.py -k "pdf_reader or pdf_limits" -q
```

Expected: failures because `read_pdf_pages` and boundary helpers are absent.

- [ ] **Step 3: Implement one bounded worker**

Implement top-level `_pdf_worker(path, connection)` and public
`read_pdf_pages(path, timeout_seconds=60)` using `multiprocessing.get_context("spawn")`.
The worker must use `PdfReader(path, strict=True)`, reject encryption, enforce
1-400 pages and 20 MiB UTF-8 text, and return only a tuple of page strings or a
sanitized error triple. The parent must close pipe ends, enforce the hard
deadline, terminate/join on timeout, reject abnormal exit, and never expose the
local cache path in public messages.

- [ ] **Step 4: Run GREEN and verify no child remains**

Run the Step 2 command twice. Expected: all selected tests pass and no lingering
Python child process from the tests.

### Task 3: Unique report/version selection and exact cross-check dataset

**Files:**
- Modify: `tests/test_filing_extraction.py`
- Modify: `src/ashare_ai_agent/filing_extraction.py`

- [ ] **Step 1: Write failing selection and BSE date tests**

Create immutable `Observation`/`CapturedDataset` fixtures and test these exact
rules:

```python
def test_bse_one_day_vendor_date_delta_is_accepted_when_unique(tmp_path):
    result = build_official_filing_dataset(
        code="920670.BJ",
        exchange="BJ",
        issuer_name="数字人网络科技股份有限公司",
        cutoff_at=datetime(2026, 8, 1, 15, tzinfo=SHANGHAI),
        announcements=annual_dataset(published="2026-03-13"),
        downloaded_filings=downloaded_dataset(tmp_path),
        income=income_dataset(f_ann_date="2026-03-14"),
        cache_root=tmp_path,
        page_reader=lambda path: BSE_PAGES,
    )

    observation = result.observations[0]
    assert observation.source_status == "ok"
    assert observation.values["publication_date_delta_days"] == 1
    assert observation.values["cross_check_status"] == "matched"
    assert observation.known_gaps == ()
```

Add failures for a two-day delta, negative delta, duplicate eligible official
reports, cancelled report, summary-only report, duplicate Tushare version,
wrong `report_type`, wrong `comp_type`, wrong `update_flag`, post-cutoff rows,
missing field, and cache hash mismatch.

- [ ] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_filing_extraction.py -k "version or date_delta or official_filing_dataset" -q
```

Expected: failures because the dataset builder is absent.

- [ ] **Step 3: Implement deterministic selectors**

Implement the exact signature
`select_latest_annual_report(observations: Sequence[Observation], *, code: str,
cutoff_at: datetime) -> tuple[Observation, int]` and the exact signature
`select_tushare_income_version(observations: Sequence[Observation], *, code: str,
fiscal_period: date, official_published_date: date, cutoff_at: datetime) ->
tuple[Observation, int]`. Official selection must
exclude summaries/cancellations and require exactly one full report in the
latest eligible year. Vendor selection must require the complete six-field key,
`report_type/comp_type/update_flag == "1"`, all seven finite values, and one row.
Define date delta as `f_ann_date - official_published_date`; allow only 0 or the
strict unique one-day exception.

- [ ] **Step 4: Implement cross-check and captured dataset construction**

`build_official_filing_dataset()` must re-hash the cached PDF, call the injected
page reader, parse independently, then compare every official/vendor value with
`Decimal` and zero tolerance. Success emits one `official_filing_extraction`
observation with `unit="mixed"`, exact `value_units`, official PDF hash/URL,
matched Tushare observation ID/version, flat values, and empty gaps.

On parser/version failures, return a critical dataset gap using the existing
closed public gap enum. On value disagreement, retain a `partial` official
observation, add `cross_check_mismatch` to its known gaps, add a critical
`source_error` gap, and add one unresolved `cross_check_mismatch` conflict naming
the official and vendor observation IDs. Never emit `source_status="ok"` for a
partial result.

- [ ] **Step 5: Run all extraction tests**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_filing_extraction.py -q
```

Expected: all parser, worker, selection, date, unit, and mismatch tests pass.

### Task 4: Collector integration across SH, SZ, and BJ

**Files:**
- Modify: `src/ashare_ai_agent/data_collection.py`
- Modify: `tests/test_data_collection.py`

- [ ] **Step 1: Write failing integration tests first**

Extend `DataCollector.__init__` expectations with an injectable
`filing_page_reader`. Parameterize `603266.SH`, `000858.SZ`, and `920670.BJ` so
each fake exchange path yields one unique latest full report and a matching
income row. Assert:

```python
official = [
    item
    for item in result.snapshot.snapshot["observations"]
    if item["dataset_type"] == "official_filing_extraction"
]
assert len(official) == 1
assert official[0]["instrument_code"] == code
assert official[0]["exchange"] == exchange
assert official[0]["values"]["fiscal_period"] == "2025-12-31"
assert official[0]["values"]["cross_check_status"] == "matched"
assert tuple(official[0]["values"]["cross_checked_fields"]) == FINANCIAL_FIELDS
assert str(tmp_path) not in result.snapshot.canonical_json
```

Add one test where two eligible annual reports remain: collection must be
`insufficient_data`, contain a `version_conflict` gap, and contain no successful
official extraction observation.

- [ ] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_data_collection.py -k "official_filing or three_exchanges" -q
```

Expected: failures because the collector does not invoke the extractor.

- [ ] **Step 3: Add the minimum collector call**

Store `_merge_announcements(ordinary, annual)` before `_download_filings`.
After quote cutoff and issuer name are resolved, call
`build_official_filing_dataset()` with merged metadata, downloaded filings,
income, cache root, and the injected/default reader. Append the resulting
dataset as `official_financials` to the snapshot builder.

Pass exactly
`datasets=(stock, daily, moneyflow, income, filings, official_financials)` to the
snapshot builder. Do not add a command, registry, background service, alternate
parser, or manual fallback. Preserve all current transport-failure and exit-code
behavior.

- [ ] **Step 4: Run collector and nearby regressions**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_data_collection.py tests/test_data_snapshot.py tests/test_tushare_client.py tests/test_exchange_announcements.py -q
```

Expected: all selected tests pass.

### Task 5: Project 14 sources and seven exact calculations

**Files:**
- Modify: `src/ashare_ai_agent/snapshot_analysis.py`
- Modify: `tests/test_snapshot_analysis.py`

- [ ] **Step 1: Write the failing successful-projection test**

Add matched income/extraction datasets to the snapshot fixture. Assert exact IDs
and counts:

```python
financial_sources = [
    source for source in result.analysis["sources"]
    if source["id"].startswith(("official_filing.", "tushare_income."))
]
financial_calculations = [
    item for item in result.analysis["calculations"]
    if item["id"].startswith("official_filing_cross_check.")
]
assert len(financial_sources) == 14
assert len(financial_calculations) == 7
assert {item["expected"] for item in financial_calculations} == {Decimal("0")}
assert {item["tolerance"] for item in financial_calculations} == {Decimal("0")}
assert "financials:no_official_filing_extraction" not in result.analysis["known_gaps"]
```

Add rejection tests for missing vendor reference, incomplete checked-field array,
nonzero delta, mismatched report version, unsupported unit, and a Decimal that
does not round-trip through the existing JSON number serializer.

- [ ] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_snapshot_analysis.py -k "financial or official_filing" -q
```

Expected: no financial sources/calculations yet.

- [ ] **Step 3: Implement field-level projection**

Add a strict `_financial_evidence(payload)` helper that requires exactly one
successful extraction observation, finds the referenced original Tushare income
observation, verifies code/exchange/version/fields/units/zero deltas/no gaps, and
returns 14 sources plus seven calculations. Use deterministic IDs:

```text
official_filing.<code>.<period>.<field>
tushare_income.<code>.<period>.<field>
official_filing_cross_check.<field>
```

Every source carries one `reported_value`. Every calculation subtracts official
minus vendor with two field-specific source IDs. Keep values as `Decimal` and
verify serializer round-trip equality before accepting them.

Make `_FIXED_GAPS` exclude the financial gap only when this helper succeeds.
Include all 14 source IDs in provenance/cross-source round evidence and all seven
calculation IDs in risk-calculation evidence. Any malformed financial evidence
keeps the old gap and emits no partial financial calculations.

- [ ] **Step 4: Run projection and EvidenceGate tests**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_snapshot_analysis.py tests/test_evidence.py -q
```

Expected: all pass; EvidenceGate still rejects only unresolved corporate actions
for an otherwise valid projected snapshot.

### Task 6: Tighten the six-role fundamentals gate

**Files:**
- Modify: `src/ashare_ai_agent/research_orchestrator.py`
- Modify: `tests/test_research_orchestrator.py`

- [ ] **Step 1: Write failing complete and forged-evidence tests**

Build a valid matched snapshot and assert:

```python
roles = {item["role"]: item for item in envelope["role_results"]}
assert roles["fundamentals_valuation"]["status"] == "pass"
assert len(roles["fundamentals_valuation"]["calculation_ids"]) == 7
assert roles["technical_capital_flow"]["status"] == "insufficient_data"
assert roles["news_policy"]["status"] == "insufficient_data"
assert roles["risk_auditor"]["veto"] is True
assert envelope["final_status"] == "insufficient_data"
```

Parameterize forged snapshots for one missing checked field, a nonzero delta,
nonempty known gaps, duplicate extraction observations, a missing matching income
observation, and only six projected calculations. Every case must return
`fundamentals_valuation=insufficient_data`.

Add a case-insensitive serialization assertion excluding `buy`, `sell`,
`overweight`, `underweight`, `买入`, and `卖出` from fail-closed conclusions and
role summaries.

- [ ] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_research_orchestrator.py -k "official_filing or fundamentals" -q
```

Expected: current any-first-party shortcut incorrectly passes forged evidence or
does not attach the seven calculations.

- [ ] **Step 3: Implement the complete gate**

Pass the projected `analysis-v1` mapping into `_snapshot_domain_roles`. Require
exactly one successful first-party extraction observation, empty gaps, exact
ordered fields, matched original income version, all seven string deltas equal to
Decimal zero, no unresolved conflict touching either observation, and all seven
validated calculation IDs. Attach only the official/vendor observation IDs and
the seven calculation IDs to the role result.

Keep technical/news behavior unchanged. Do not weaken `derive_risk_veto`, final
status aggregation, execution controls, or directional-language safety.

- [ ] **Step 4: Run orchestration and contract regressions**

```powershell
rtk proxy uv run --extra test --extra build --python 3.11 pytest tests/test_research_orchestrator.py tests/test_orchestrator.py tests/test_repository_safety.py -q
```

Expected: all pass.

### Task 7: Documentation, Skill, packaging, and sanitized live proof

**Files:**
- Modify: `tests/live/source_probe.py`
- Modify: `docs/data-sources.md`
- Modify: `docs/architecture.md`
- Modify: `docs/security.md`
- Modify: `docs/api-contract.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `skills/a-share-super-agent/SKILL.md`
- Modify: `skills/a-share-super-agent/references/report-contract.md`
- Modify: `tests/test_package.py`
- Modify: `tests/test_repository_safety.py`

- [ ] **Step 1: Write failing packaging/safety assertions**

Require `pypdf` in project metadata, require the new module in the built wheel,
require the Skill/report contract to mention code, exchange, report period,
source, cutoff, freshness, and `insufficient_data`, and reject committed `.pdf`,
raw Tushare payload, Token, cache, or extracted full-text artifacts.

- [ ] **Step 2: Run RED**

```powershell
rtk proxy uv run --extra test --extra build --python 3.11 pytest tests/test_package.py tests/test_repository_safety.py -q
```

Expected: new dependency/module/document assertions fail.

- [ ] **Step 3: Update behavior documentation and Skill**

Document the seven fields, exact units, report/version identity, BSE one-day
exception, child-process limits, cache/privacy rules, `official_filing_extraction`
shape, 14/7 projection, role gate, remaining domain gaps, and research-only
controls. State that MarkItDown, OCR, and LLMs are not factual extraction
fallbacks. Do not claim broad valuation or production readiness.

- [ ] **Step 4: Extend the opt-in live probe**

Under the existing `ASHARE_LIVE_TESTS=1` guard, probe `603266.SH`, `000858.SZ`,
and `920670.BJ`. Sanitize output to code, exchange, period, host, publish/vendor
dates, date delta, units, PDF hash/size/page window, checked-field names, and
matched status. Never write PDF bytes, full text, Token, raw vendor rows, or local
cache paths to the evidence report.

- [ ] **Step 5: Run package/safety tests GREEN**

Run the Step 2 command. Expected: all pass.

### Task 8: Fresh end-to-end verification and handoff

**Files:**
- No new production files unless a failing verification exposes a scoped defect.

- [ ] **Step 1: Run all focused tests**

```powershell
rtk proxy uv run --extra test --python 3.11 pytest tests/test_filing_extraction.py tests/test_data_collection.py tests/test_snapshot_analysis.py tests/test_research_orchestrator.py -q
```

Expected: all pass.

- [ ] **Step 2: Run quality and package checks**

```powershell
rtk ruff check .
rtk proxy uv run --extra test --python 3.11 python -m compileall -q src tests
rtk proxy uv run --extra test --extra build --python 3.11 pytest tests/test_package.py tests/test_repository_safety.py -q
rtk proxy git diff --check
```

Expected: all pass with no warnings/errors.

- [ ] **Step 3: Run the complete suite**

```powershell
rtk proxy uv run --extra test --extra build --python 3.11 pytest -q
```

Expected: all repository tests pass. Record the exact fresh count.

- [ ] **Step 4: Run the explicitly authorized research-only live probe**

Only when `TUSHARE_TOKEN` is present and without printing it:

```powershell
$env:ASHARE_LIVE_TESTS='1'
rtk proxy uv run --extra test --python 3.11 python tests/live/source_probe.py
Remove-Item Env:ASHARE_LIVE_TESTS
```

Expected: all three code/exchange samples report seven exact matches or a typed
`insufficient_data` result with source/date/unit/version evidence. A changed live
source is not repaired by loosening a gate.

- [ ] **Step 5: Final read-only safety audit**

```powershell
rtk proxy git status --short --branch
rtk proxy git diff --stat
rtk proxy git diff --check
rtk proxy --% powershell -NoProfile -Command "Get-ChildItem -Recurse -File | Where-Object { $_.Extension -eq '.pdf' -or $_.FullName -match '\\.ashare-agent\\cache' } | Select-Object FullName"
```

Confirm no Token, raw vendor payload, PDF, full extracted text, cache path,
generated report, broker call, order action, commit, or push was introduced.

- [ ] **Step 6: Handoff with verified boundaries**

Report exact changed files, focused/full/live results, sample code/exchange,
official and vendor dates, fiscal period, units, cutoff, freshness, remaining
technical/news/corporate-action gaps, risk veto state, and no-transaction/no-git
action status. Do not claim the overall A-share adviser is complete.
