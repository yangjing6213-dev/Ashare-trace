# A-Share Data Access Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a real, auditable, fail-closed A-share data access layer that collects licensed Tushare data and first-party exchange announcements, freezes one deterministic snapshot, and feeds the existing six-role research coordinator without enabling trading execution.

**Architecture:** Add six focused Python modules around the existing `httpx`, `Decimal`, JSON Schema, quote verification, evidence gate, orchestration, and atomic-write code. Source-specific clients return immutable normalized observations and coverage proofs; `DataSnapshotBuilder` retains gaps and conflicts and computes a canonical SHA-256; `SnapshotAnalysisAdapter` projects only safely representable facts into unchanged `analysis-v1`; snapshot-backed research records the full `raw_hash -> snapshot_hash -> input_hash -> evidence_hash` lineage. No source SDK, provider plugin framework, database, queue, DataFrame layer, broker integration, or new agent framework is added.

**Tech Stack:** Python 3.11-3.13, standard-library `dataclasses`/`datetime`/`Decimal`/`hashlib`/`json`/`urllib.parse`, existing `httpx>=0.28.1`, existing `jsonschema>=4.26.0`, pytest, Ruff, setuptools, GitHub Actions, agentskills validator.

## Global Constraints

- Product mode remains personal, local, non-commercial, and `research_only`.
- `broker_connected` and `order_submission` remain permanently `false`.
- No account, position, funds, money movement, broker, order, simulated-order, target-return, or guaranteed-return capability may be introduced.
- A-share code and exchange identity must resolve before collection.
- `TUSHARE_TOKEN` is read only from the process environment and never appears in CLI arguments, files, logs, exceptions, snapshots, reports, fixtures, packages, Git history, or test output.
- Tushare uses only `https://api.tushare.pro`, `trust_env=False`, verified TLS, no redirects, bounded timeouts, and at most 50 requests in any rolling minute.
- Exchange access uses one in-flight request per host, at most one request per second, JSON capped at 8 MiB, each PDF capped at 50 MiB, and total PDFs capped at 250 MiB per collection.
- Exchange retries are limited to three total attempts for 429, 500, 502, 503, and 504, using 0.5 and 1 second delays; `Retry-After` is honored only up to 30 seconds; 403 is never retried.
- Collection limits are fixed: `daily` 260 completed trading days and at most 400 returned rows; `moneyflow` 60 completed trading days and at most 100 returned rows; `income` latest 20 distinct `end_date` periods and at most 200 rows while retaining every report version; announcements cover 365 calendar days plus annual reports for the latest five fiscal years; exchange metadata stops at 50 pages or 1,000 records.
- Reaching any configured row, page, record, JSON, PDF, or aggregate size limit while more source data exists sets `truncated` and forces `insufficient_data`.
- Missing, failed, stale, truncated, ambiguous, conflicting, unit-unknown, or version-conflicting critical data is never converted to zero, neutral, or no event.
- Tushare money flow is always `provider_derived`; it cannot independently create direction, raise confidence, clear a veto, change verification state, or establish causality.
- All six roles in a snapshot-backed run receive the same frozen `snapshot_hash`; no role may mutate the snapshot.
- Exactly three validation rounds remain mandatory: provenance/freshness, independent-source/calculation consistency, and risk/adversarial review.
- MiroFish, LLM, Zep, hosted services, and other users receive only explicitly authorized, frozen, sanitized evidence; user consent cannot override a data license.
- All CI network tests use `httpx.MockTransport`; live acceptance is local opt-in only with `ASHARE_LIVE_TESTS=1`.
- Windows and Linux, Python 3.11-3.13, wheel/sdist installation, canonical/package schema parity, Skill validation, secret scans, and runtime-artifact exclusion remain release gates.

---

## File Map

- `src/ashare_ai_agent/source_contract.py`: closed source failure codes, license/evidence classes, immutable observations, coverage proofs, conflicts, gaps, and captured datasets.
- `src/ashare_ai_agent/tushare_client.py`: fixed HTTPS Tushare transport, rolling-minute budget, application-response validation, field normalization, and Token redaction.
- `src/ashare_ai_agent/exchange_announcements.py`: strict SSE, SZSE, and BSE metadata paths plus PDF validation and bounded retry/rate policies.
- `src/ashare_ai_agent/data_snapshot.py`: `data-snapshot-v1` validation, deterministic canonical JSON, conflict/gap retention, and SHA-256.
- `src/ashare_ai_agent/data_collection.py`: fixed-window collection coordinator, current quote reuse, attachment selection, cache publication, coverage aggregation, and source readiness probes.
- `src/ashare_ai_agent/snapshot_analysis.py`: deterministic lossy projection from snapshot evidence into unchanged `analysis-v1`.
- `src/ashare_ai_agent/market_data.py`: retain SHA-256 of accepted Tencent/Sina response bytes on existing quote snapshots.
- `schemas/data-snapshot-v1.json`: canonical snapshot contract.
- `src/ashare_ai_agent/schemas/data-snapshot-v1.json`: byte-identical packaged contract.
- `src/ashare_ai_agent/research_orchestrator.py`: legacy/snapshot input routing, six-role snapshot context, risk-veto preservation, and hash lineage.
- `schemas/orchestration-v1.json` and packaged copy: optional root and per-role `snapshot_hash`.
- `src/ashare_ai_agent/scenario_seed.py` and `src/ashare_ai_agent/orchestrator.py`: external-transmission license gate and source-snapshot-aware scenario seed.
- `src/ashare_ai_agent/cli.py`: `source-check`, `collect`, and snapshot-aware `research`.
- `tests/test_source_contract.py`, `tests/test_tushare_client.py`, `tests/test_exchange_announcements.py`, `tests/test_data_snapshot.py`, `tests/test_data_collection.py`, `tests/test_snapshot_analysis.py`: deterministic unit and integration coverage.
- `tests/test_market_data.py`: regression coverage for raw quote hashes without changing existing quote reconciliation.
- `tests/live/source_probe.py`: explicit local live acceptance harness and sanitized manifest writer.
- `tests/test_cli.py`, `tests/test_research_orchestrator.py`, `tests/test_scenario_seed.py`, `tests/test_orchestrator.py`, `tests/test_package.py`, `tests/test_repository_safety.py`: public behavior, isolation, package, and safety regressions.
- `README.md`, `README.zh-CN.md`, `docs/architecture.md`, `docs/api-contract.md`, `docs/data-sources.md`, `docs/security.md`, `docs/mirofish-setup.md`: operator and product boundaries.
- `skills/a-share-super-agent/SKILL.md` and its `references/*.md`: source-first workflow, three-round verification, license gate, snapshot lineage, and HTML report routing.
- `.env.example`, `.gitignore`, `MANIFEST.in`, `pyproject.toml`, `.github/workflows/ci.yml`: local secret guidance, runtime exclusion, packaging, Ruff, and cross-platform gates.

### Task 1: Add closed source contracts and immutable evidence types

**Files:**
- Create: `src/ashare_ai_agent/source_contract.py`
- Create: `tests/test_source_contract.py`
- Modify: `src/ashare_ai_agent/errors.py`

**Interfaces:**
- Produces: `SourceFailure`, `CoverageProof`, `Observation`, `Conflict`, `Gap`, and `CapturedDataset`.
- Produces: closed constants `FAILURE_CODES`, `LICENSE_STATUSES`, `EVIDENCE_CLASSES`, and `COLLECTION_STATUSES`.
- Consumed by: all source clients, snapshot builder, collector, CLI summaries, and external-transmission tests.

- [ ] **Step 1: Write failing contract tests**

```python
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone, timedelta
from decimal import Decimal

import pytest

from ashare_ai_agent.errors import ExitCode
from ashare_ai_agent.source_contract import (
    COLLECTION_STATUSES,
    EVIDENCE_CLASSES,
    FAILURE_CODES,
    LICENSE_STATUSES,
    CapturedDataset,
    CoverageProof,
    Observation,
    SourceFailure,
)


SHANGHAI = timezone(timedelta(hours=8))


def test_closed_source_vocabularies_match_the_approved_contract():
    assert FAILURE_CODES == frozenset({
        "permission_denied",
        "rate_limited",
        "source_error",
        "stale",
        "truncated",
        "identity_mismatch",
        "unit_unknown",
        "version_conflict",
        "unavailable",
        "not_disclosed",
        "provider_model_only",
    })
    assert LICENSE_STATUSES == frozenset({
        "personal_noncommercial",
        "commercial_authorized",
        "review_required",
        "prohibited",
    })
    assert EVIDENCE_CLASSES == frozenset({
        "first_party_reported",
        "licensed_vendor_reported",
        "public_secondary",
        "provider_derived",
        "calculated",
        "synthesized_scenario",
    })
    assert COLLECTION_STATUSES == frozenset({
        "complete",
        "partial",
        "insufficient_data",
    })


def test_source_failure_exposes_only_stable_public_fields():
    failure = SourceFailure(
        "tushare",
        "permission_denied",
        transport_failure=False,
    )
    assert failure.exit_code == ExitCode.EVIDENCE_REJECTED
    assert failure.to_public_dict() == {
        "source": "tushare",
        "code": "permission_denied",
        "transport_failure": False,
    }
    assert "token" not in str(failure).casefold()


def test_observation_and_nested_values_are_immutable():
    observation = Observation(
        observation_id="tushare.daily.603266.SH.2026-07-31",
        instrument_code="603266.SH",
        exchange="SH",
        dataset_type="daily",
        effective_at="2026-07-31T15:00:00+08:00",
        retrieved_at="2026-08-01T13:00:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Tushare Pro",
        source_url="https://api.tushare.pro",
        endpoint="daily",
        source_kind="licensed_vendor",
        source_status="ok",
        raw_hash="a" * 64,
        currency="CNY",
        unit="mixed",
        value_units={"close": "CNY/share", "vol": "lot"},
        adjustment_method="unadjusted",
        report_version=None,
        method_version="tushare-daily-v1",
        license_status="personal_noncommercial",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=("no_audited_historical_second_source",),
        evidence_class="licensed_vendor_reported",
        values={"trade_date": "2026-07-31", "close": Decimal("22.31")},
    )
    assert observation.values["close"] == "22.31"
    with pytest.raises(TypeError):
        observation.values["close"] = "0"
    with pytest.raises(FrozenInstanceError):
        observation.provider = "changed"


def test_coverage_cannot_claim_complete_when_a_limit_was_hit():
    with pytest.raises(ValueError, match="complete coverage cannot be truncated"):
        CoverageProof(
            requested_start="2025-01-01",
            requested_end="2026-08-01",
            actual_start="2025-01-02",
            actual_end="2026-07-31",
            requested_code="603266.SH",
            returned_codes=("603266.SH",),
            row_count=400,
            page_count=1,
            file_count=0,
            source_reported_total=401,
            configured_limits={"rows": 400},
            complete=True,
            reason="row_limit_reached",
            truncated=True,
        )
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_source_contract.py -q
```

Expected: FAIL because `ashare_ai_agent.source_contract` does not exist.

- [ ] **Step 3: Implement the minimum closed contracts**

Add `SourceFailure` with fixed public text and an exit code derived only from `transport_failure`:

```python
class SourceFailure(AshareAgentError):
    def __init__(
        self,
        source: str,
        code: str,
        *,
        transport_failure: bool,
    ):
        if code not in FAILURE_CODES:
            raise ValueError("unsupported source failure code")
        self.source = source
        self.code = code
        self.transport_failure = transport_failure
        self.exit_code = (
            ExitCode.ENDPOINT_POLICY_OR_NETWORK
            if transport_failure
            else ExitCode.EVIDENCE_REJECTED
        )
        super().__init__(f"{source} failed with {code}")

    def to_public_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "code": self.code,
            "transport_failure": self.transport_failure,
        }
```

Use frozen, slotted dataclasses. `Observation.__post_init__` must:

```python
normalized_values = {
    key: (
        format(value.normalize(), "f")
        if isinstance(value, Decimal) and value.is_finite()
        else value
    )
    for key, value in self.values.items()
}
object.__setattr__(self, "values", MappingProxyType(normalized_values))
object.__setattr__(
    self,
    "value_units",
    MappingProxyType(dict(self.value_units)),
)
```

Reject non-finite `Decimal`, mutable `known_gaps`, invalid hash length, unknown vocabulary values, non-`Asia/Shanghai` timestamps, and `external_transmission_allowed=True` unless `license_status == "commercial_authorized"` and `authorization_reference` is nonblank. `CoverageProof` must reject negative counts, duplicate returned codes, `complete=True` with `truncated=True`, and `complete=True` with a non-null reason.

Add immutable `Conflict`, `Gap`, and `CapturedDataset` dataclasses with these exact fields:

```python
@dataclass(frozen=True, slots=True)
class Conflict:
    conflict_id: str
    conflict_type: str
    severity: str
    observation_ids: tuple[str, ...]
    candidate_values: tuple[str, ...]
    attempted_resolution: str
    rationale: str
    resolved: bool


@dataclass(frozen=True, slots=True)
class Gap:
    gap_id: str
    dataset_type: str
    code: str
    critical: bool
    reason: str
    recovery_step: str


@dataclass(frozen=True, slots=True)
class CapturedDataset:
    dataset_id: str
    dataset_type: str
    critical: bool
    observations: tuple[Observation, ...]
    coverage: CoverageProof
    conflicts: tuple[Conflict, ...] = ()
    gaps: tuple[Gap, ...] = ()
```

- [ ] **Step 4: Run focused tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_source_contract.py tests/test_package.py -q
```

Expected: PASS; existing exit-code ordering remains unchanged.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/source_contract.py src/ashare_ai_agent/errors.py tests/test_source_contract.py
rtk git commit -m "feat: define auditable source contracts"
```

### Task 2: Implement the fixed Tushare HTTPS client

**Files:**
- Create: `src/ashare_ai_agent/tushare_client.py`
- Create: `tests/test_tushare_client.py`

**Interfaces:**
- Consumes: `Observation`, `CoverageProof`, `CapturedDataset`, `Gap`, and `SourceFailure`.
- Produces: `TushareHttpClient.stock_basic`, `.daily`, `.income`, `.moneyflow`, `.source_check`, and `.close`.
- Constructor: `TushareHttpClient(*, transport=None, now=None, monotonic=None, sleep=None)`.

- [ ] **Step 1: Write failing transport, schema, rate, and secret tests**

Use `monkeypatch.setenv("TUSHARE_TOKEN", canary)` in every success test and `httpx.MockTransport` for every request:

```python
def test_stock_basic_uses_fixed_https_and_never_exposes_token(monkeypatch):
    canary = "tushare-canary-" + "A" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={
                "code": 0,
                "msg": None,
                "data": {
                    "fields": [
                        "ts_code", "symbol", "name", "market",
                        "exchange", "list_date",
                    ],
                    "items": [[
                        "603266.SH", "603266", "Test Company",
                        "主板", "SSE", "20170101",
                    ]],
                },
            },
        )

    client = TushareHttpClient(transport=httpx.MockTransport(handler))
    dataset = client.stock_basic("603266.SH")
    client.close()

    assert seen["url"] == "https://api.tushare.pro"
    assert seen["body"]["api_name"] == "stock_basic"
    assert seen["body"]["token"] == canary
    assert dataset.observations[0].instrument_code == "603266.SH"
    assert canary not in repr(dataset)


def test_missing_token_fails_before_network(monkeypatch):
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    transport = httpx.MockTransport(
        lambda request: pytest.fail("network must not be called")
    )
    with pytest.raises(SourceFailure) as exc_info:
        TushareHttpClient(transport=transport)
    assert exc_info.value.code == "permission_denied"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"code": -2001, "msg": "permission denied", "data": None}, "permission_denied"),
        ({"code": 0, "data": {"fields": "bad", "items": []}}, "source_error"),
        ({"code": 0, "data": {"fields": ["ts_code"], "items": [["603266.SH", "extra"]]}}, "source_error"),
        ({"code": 0, "data": {"fields": ["ts_code"], "items": []}}, "unavailable"),
    ],
)
def test_business_and_shape_failures_are_typed_and_redacted(
    monkeypatch, payload, expected
):
    canary = "tushare-canary-" + "B" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=payload,
        )
    )
    with pytest.raises(SourceFailure) as exc_info:
        TushareHttpClient(transport=transport).stock_basic("603266.SH")
    assert exc_info.value.code == expected
    assert canary not in str(exc_info.value)


def test_rolling_budget_delays_request_fifty_one(monkeypatch):
    monkeypatch.setenv("TUSHARE_TOKEN", "local-test-token")
    clock = [0.0]
    sleeps = []

    def monotonic():
        return clock[0]

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    client = TushareHttpClient(
        transport=httpx.MockTransport(successful_stock_basic_response),
        monotonic=monotonic,
        sleep=sleep,
    )
    for _ in range(51):
        client.stock_basic("603266.SH")
    assert sleeps == [60.0]
```

Add tests for:

- `trust_env=False`, `follow_redirects=False`, fixed final scheme/host, JSON MIME, 8 MiB cap, timeout mapping, and no retry.
- `fields/items` length consistency and duplicate field rejection.
- identity mismatch for each endpoint.
- daily OHLC ordering and `change`/`pct_chg` `Decimal` recalculation.
- income preservation of `ann_date`, `f_ann_date`, `end_date`, `report_type`, `comp_type`, and `update_flag`, including two versions of one period.
- money-flow evidence class `provider_derived`, fixed units, and `provider_model_only` known gap.
- a canary Token absent from `caplog`, exception text, public dictionaries, and `repr`.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_tushare_client.py -q
```

Expected: FAIL because `tushare_client.py` does not exist.

- [ ] **Step 3: Implement minimal transport and endpoint methods**

Use these fixed field sets:

```python
STOCK_BASIC_FIELDS = (
    "ts_code", "symbol", "name", "area", "industry",
    "market", "exchange", "list_date",
)
DAILY_FIELDS = (
    "ts_code", "trade_date", "open", "high", "low", "close",
    "pre_close", "change", "pct_chg", "vol", "amount",
)
INCOME_FIELDS = (
    "ts_code", "ann_date", "f_ann_date", "end_date",
    "report_type", "comp_type", "update_flag", "basic_eps",
    "total_revenue", "revenue", "operate_profit", "total_profit",
    "n_income", "n_income_attr_p",
)
MONEYFLOW_FIELDS = (
    "ts_code", "trade_date",
    "buy_sm_vol", "buy_sm_amount", "sell_sm_vol", "sell_sm_amount",
    "buy_md_vol", "buy_md_amount", "sell_md_vol", "sell_md_amount",
    "buy_lg_vol", "buy_lg_amount", "sell_lg_vol", "sell_lg_amount",
    "buy_elg_vol", "buy_elg_amount", "sell_elg_vol", "sell_elg_amount",
    "net_mf_vol", "net_mf_amount",
)
```

Construct one client:

```python
self._client = httpx.Client(
    timeout=httpx.Timeout(20.0, connect=5.0, write=5.0, pool=5.0),
    follow_redirects=False,
    trust_env=False,
    transport=transport,
    headers={"User-Agent": "ashare-ai-agent/0.1"},
)
```

Read `TUSHARE_TOKEN` once from `os.environ`; never accept a Token argument. `_call` must stream at most 8 MiB, verify `response.request.url.scheme == "https"` and host `api.tushare.pro`, require status 200 and JSON MIME, compute `raw_hash` over accepted bytes, parse JSON with duplicate-key rejection, require `code == 0`, and zip unique `fields` to equally sized row arrays.

The public methods normalize rows into `Observation` objects:

```python
def stock_basic(self, code: str) -> CapturedDataset: ...
def daily(self, code: str, start: date, end: date) -> CapturedDataset: ...
def income(self, code: str, start: date, end: date) -> CapturedDataset: ...
def moneyflow(self, code: str, start: date, end: date) -> CapturedDataset: ...
def source_check(self) -> tuple[CapturedDataset, ...]: ...
def close(self) -> None: ...
```

`source_check()` uses `600519.SH` and one bounded row for each of the four approved endpoints. Every Tushare observation uses:

```python
license_status="personal_noncommercial"
external_transmission_allowed=False
authorization_reference=None
```

Daily and income are `licensed_vendor_reported`; money flow is `provider_derived`. Keep all income versions; do not use a dictionary keyed only by code and period.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_tushare_client.py tests/test_source_contract.py -q
```

Expected: PASS; 51st request is delayed, malformed data fails closed, and Token canary is absent from all public output.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/tushare_client.py tests/test_tushare_client.py
rtk git commit -m "feat: add strict Tushare transport"
```

### Task 3: Add strict SSE announcement pagination

**Files:**
- Create: `src/ashare_ai_agent/exchange_announcements.py`
- Create: `tests/test_exchange_announcements.py`

**Interfaces:**
- Produces: `ExchangeAnnouncementClient.fetch_sse_page` and `.collect_sse`.
- Produces immutable `AnnouncementRecord` and `AnnouncementPage`.
- Later tasks add SZSE, BSE, and PDF methods to the same module.

- [ ] **Step 1: Write failing SSE policy and parser tests**

```python
def test_sse_page_uses_required_headers_and_one_based_coupled_paging():
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "GET"
        assert request.url.host == "query.sse.com.cn"
        assert request.headers["referer"] == "https://www.sse.com.cn/"
        assert request.url.params["pageHelp.pageNo"] == "1"
        assert request.url.params["beginPage"] == "1"
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={
                "success": True,
                "pageHelp": {
                    "pageNo": 1,
                    "pageCount": 2,
                    "total": 2,
                },
                "result": [{
                    "BULLETIN_ID": "SSE-1",
                    "SECURITY_CODE": "600519",
                    "SECURITY_NAME": "Test Issuer",
                    "TITLE": "2025 Annual Report",
                    "SSEDATE": "2026-03-31",
                    "BULLETIN_TYPE": "annual_report",
                    "PDF_URL": "/disclosure/listedinfo/announcement/c/new/2026-03-31/600519_20260331.pdf",
                }],
            },
        )

    client = ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    )
    page = client.fetch_sse_page(
        "600519.SH",
        start=date(2025, 8, 1),
        end=date(2026, 8, 1),
        page=1,
    )
    assert page.page_number == 1
    assert page.total_pages == 2
    assert page.total_records == 2
    assert page.records[0].pdf_url.startswith("https://static.sse.com.cn/")
    assert len(requests) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"success": False, "pageHelp": {}, "result": []},
        {"success": True, "pageHelp": {"pageNo": 2, "pageCount": 2, "total": 1}, "result": []},
        {"success": True, "pageHelp": {"pageNo": 1, "pageCount": 1, "total": 1}, "result": []},
    ],
)
def test_sse_false_success_page_mismatch_and_false_empty_fail_closed(payload):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=payload,
        )
    )
    with pytest.raises(SourceFailure):
        ExchangeAnnouncementClient(transport=transport).fetch_sse_page(
            "600519.SH",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )
```

Add tests for system-busy HTML/JSON, repeated page fingerprints, inconsistent `total/pageCount`, wrong issuer code, wrong PDF host, 8 MiB response cap, 403 without retry, retryable 429/5xx with exact delays, and 50-page/1,000-record truncation.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k sse -q
```

Expected: FAIL because `exchange_announcements.py` does not exist.

- [ ] **Step 3: Implement the SSE path and shared bounded request helper**

Define:

```python
@dataclass(frozen=True, slots=True)
class AnnouncementRecord:
    announcement_id: str
    instrument_code: str
    issuer_name: str
    title: str
    published_date: date
    category: str
    pdf_url: str
    exchange: str
    old_codes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AnnouncementPage:
    page_number: int
    page_size: int
    total_pages: int
    total_records: int
    records: tuple[AnnouncementRecord, ...]
    raw_hash: str
```

The shared request helper must enforce:

```python
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
RETRY_DELAYS = (0.5, 1.0)
JSON_LIMIT = 8 * 1024 * 1024
MAX_PAGES = 50
MAX_RECORDS = 1000
```

Use a per-host last-request timestamp and injected `monotonic`/`sleep` to maintain one request per second. No request may overlap on the same client; a non-blocking `threading.Lock` failure raises `SourceFailure("sse", "rate_limited", transport_failure=True)`.

`fetch_sse_page` must query only the current official paths:

```text
ordinary: https://query.sse.com.cn/security/stock/queryCompanyStatementNew.do
annual:   https://query.sse.com.cn/security/stock/queryCompanyBulletin.do
```

It must send the fixed Referer, bounded user agent, code/date filters, and synchronized one-based `pageHelp.pageNo`/`beginPage`. Ordinary metadata uses 100-row pages. Annual metadata uses 25-row pages plus `reportType2=DQBG` and `reportType=YEARLY`. Resolve relative PDFs against `https://static.sse.com.cn`; reject every other final host.

`collect_sse` fingerprints each page as SHA-256 of sorted announcement IDs. Repeated fingerprints, non-contiguous pages, inconsistent totals, or source-reported data beyond configured limits returns a `CapturedDataset` with `truncated=True`, a critical `Gap(code="truncated")`, and no `complete` claim.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k sse -q
```

Expected: PASS; SSE application status and pagination are validated independently of HTTP 200.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/exchange_announcements.py tests/test_exchange_announcements.py
rtk git commit -m "feat: collect SSE announcements safely"
```

### Task 4: Add strict SZSE POST JSON pagination

**Files:**
- Modify: `src/ashare_ai_agent/exchange_announcements.py`
- Modify: `tests/test_exchange_announcements.py`

**Interfaces:**
- Produces: `ExchangeAnnouncementClient.fetch_szse_page` and `.collect_szse`.
- Reuses: shared rate, retry, response-size, coverage, identity, and immutable record code from Task 3.

- [ ] **Step 1: Write failing SZSE method, MIME, and total tests**

```python
def test_szse_page_posts_json_and_validates_announce_count():
    def handler(request):
        assert request.method == "POST"
        assert request.url == httpx.URL(
            "https://www.szse.cn/api/disc/announcement/annList"
        )
        assert request.headers["content-type"].startswith("application/json")
        body = json.loads(request.content)
        assert body == {
            "seDate": ["2025-08-01", "2026-08-01"],
            "stock": ["000858"],
            "channelCode": ["listedNotice_disc"],
            "pageSize": 50,
            "pageNum": 1,
        }
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={
                "announceCount": 1,
                "data": [{
                    "id": "SZSE-1",
                    "secCode": ["000858"],
                    "secName": ["Test Issuer"],
                    "title": "2025 Annual Report",
                    "publishTime": "2026-03-31 18:00:00",
                    "catalogName": "annual_report",
                    "attachPath": "/disc/disk03/finalpage/2026-03-31/SZSE-1.PDF",
                }],
            },
        )

    page = ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    ).fetch_szse_page(
        "000858.SZ",
        start=date(2025, 8, 1),
        end=date(2026, 8, 1),
        page=1,
    )
    assert page.total_records == 1
    assert page.total_pages == 1
    assert page.records[0].pdf_url.startswith("https://disc.static.szse.cn/")


@pytest.mark.parametrize("mutation", ["get", "form", "html", "false_empty", "wrong_code"])
def test_szse_policy_violations_fail_closed(mutation):
    response = szse_response_for(mutation)
    with pytest.raises(SourceFailure):
        ExchangeAnnouncementClient(
            transport=httpx.MockTransport(response)
        ).fetch_szse_page(
            "000858.SZ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )
```

`szse_response_for` must create separate handlers proving GET, form-encoded request, HTML response, `announceCount > 0` with empty `data`, and non-target `secCode` cannot pass.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k szse -q
```

Expected: FAIL because SZSE methods do not exist.

- [ ] **Step 3: Implement only the fixed SZSE path**

Use only:

```text
POST https://www.szse.cn/api/disc/announcement/annList
Content-Type: application/json
```

`fetch_szse_page` uses one-based `pageNum`, the live exchange limit `pageSize=50`, `channelCode=["listedNotice_disc"]`, and exact stock/date filters. Require a non-negative integer `announceCount`, an array `data`, target code membership in every record, and:

```python
expected_pages = max(1, math.ceil(announce_count / 50))
if page > expected_pages:
    raise SourceFailure("szse", "source_error", transport_failure=False)
```

If `announceCount` is nonzero and a requested in-range page is empty, fail `source_error`. Resolve attachments only against `https://disc.static.szse.cn`. `collect_szse` must verify that the accumulated record count equals `announceCount` unless a configured limit caused an explicit `truncated` result.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k szse -q
```

Expected: PASS; wrong method/body/MIME and false-empty data fail locally even if upstream would accept them.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/exchange_announcements.py tests/test_exchange_announcements.py
rtk git commit -m "feat: collect SZSE announcements safely"
```

### Task 5: Add strict BSE cookie, JSONP, migration, and zero-based paging

**Files:**
- Modify: `src/ashare_ai_agent/exchange_announcements.py`
- Modify: `tests/test_exchange_announcements.py`

**Interfaces:**
- Produces: `ExchangeAnnouncementClient.fetch_bse_page` and `.collect_bse`.
- Preserves: old/new code mappings on `AnnouncementRecord.old_codes`.

- [ ] **Step 1: Write failing BSE session and JSONP tests**

```python
def test_bse_seeds_cookie_then_posts_zero_based_jsonp():
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url == httpx.URL("https://www.bse.cn/disclosure/announcement.html")
            return httpx.Response(
                200,
                headers={"set-cookie": "JSESSIONID=test; Path=/; Secure"},
                text="ready",
            )
        assert request.method == "POST"
        assert request.url == httpx.URL(
            "https://www.bse.cn/disclosureInfoController/companyAnnouncement.do"
        )
        assert request.headers["x-requested-with"] == "XMLHttpRequest"
        assert "JSESSIONID=test" in request.headers["cookie"]
        form = dict(parse_qsl(request.content.decode("ascii")))
        assert form["page"] == "0"
        assert form["pageSize"] == "20"
        assert form["callback"] == "jQuery331_ashare_agent"
        payload = {
            "number": 0,
            "size": 20,
            "totalElements": 1,
            "totalPages": 1,
            "content": [{
                "announcementId": "BSE-1",
                "companyCode": "920670",
                "oldCompanyCode": "830670",
                "companyName": "Test Issuer",
                "disclosureTitle": "2025 Annual Report",
                "disclosureTime": "2026-03-31",
                "destFilePath": "/disclosure/2026/03/BSE-1.pdf",
                "announcementType": "annual_report",
            }],
        }
        body = "jQuery331_ashare_agent(" + json.dumps(payload) + ");"
        return httpx.Response(
            200,
            headers={"content-type": "application/javascript"},
            text=body,
        )

    page = ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    ).fetch_bse_page(
        "920670.BJ",
        start=date(2025, 8, 1),
        end=date(2026, 8, 1),
        page=0,
    )
    assert [call.method for call in calls] == ["GET", "POST"]
    assert page.page_number == 0
    assert page.records[0].old_codes == ("830670",)


@pytest.mark.parametrize(
    "body",
    [
        "other_callback({});",
        "jQuery331_ashare_agent({});alert(1)",
        "<script>jQuery331_ashare_agent({});</script>",
        "jQuery331_ashare_agent(not-json);",
        " jQuery331_ashare_agent({}) trailing",
    ],
)
def test_bse_rejects_non_exact_jsonp(body):
    with pytest.raises(SourceFailure):
        parse_bse_jsonp(body.encode("utf-8"))
```

Add tests for a failed seed page, missing `X-Requested-With`, wrong Referer, cross-host redirect, one-based page input, inconsistent `number/size/totalElements/totalPages`, old-code-only identity, new-code migration, duplicate announcement IDs, duplicate PDF hashes, and 20-record page sizing.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k bse -q
```

Expected: FAIL because BSE methods and JSONP parser do not exist.

- [ ] **Step 3: Implement the strict BSE path**

Use:

```python
BSE_CALLBACK = "jQuery331_ashare_agent"
BSE_JSONP = re.compile(
    rb"\AjQuery331_ashare_agent\((?P<payload>\{[\s\S]*\})\);?\s*\Z"
)
```

Parse the captured payload with `json.loads` and duplicate-key rejection; never call `eval`. Seed the fixed disclosure page before the first POST. Use a bounded same-host redirect policy only for the seed GET; the query POST does not follow redirects. The current public page does not issue a session cookie, so success depends on the verified seed response, exact callback, request headers, and response structure rather than an invented cookie requirement.

Require:

```python
number == requested_page
size == 20
total_pages == max(1, math.ceil(total_elements / 20))
0 <= number < total_pages
```

Accept target identity when the canonical `920xxx` code appears as the current code or the record explicitly maps an older BSE code to it. Preserve every old code. `collect_bse` deduplicates metadata by announcement ID; PDF hash deduplication is completed after Task 6 downloads attachments. Same title/code is not a duplicate criterion.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k bse -q
```

Expected: PASS; JSONP accepts only the fixed full-response callback and paging remains zero-based.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/exchange_announcements.py tests/test_exchange_announcements.py
rtk git commit -m "feat: collect BSE announcements safely"
```

### Task 6: Gate exchange PDFs by host, MIME, size, magic, and hash

**Files:**
- Modify: `src/ashare_ai_agent/exchange_announcements.py`
- Modify: `tests/test_exchange_announcements.py`

**Interfaces:**
- Produces: immutable `PdfDocument`.
- Produces: `ExchangeAnnouncementClient.download_pdf(record, *, remaining_bytes)`.
- Consumed by: collection coordinator attachment selection and private cache publication.

- [ ] **Step 1: Write failing PDF acceptance and rejection tests**

```python
def test_pdf_download_validates_final_host_mime_magic_size_and_hash():
    content = b"%PDF-1.7\nverified test body\n%%EOF\n"
    record = AnnouncementRecord(
        announcement_id="SZSE-1",
        instrument_code="000858.SZ",
        issuer_name="Test Issuer",
        title="2025 Annual Report",
        published_date=date(2026, 3, 31),
        category="annual_report",
        pdf_url="https://disc.static.szse.cn/disc/test.pdf",
        exchange="SZ",
    )
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={
                "content-type": "application/pdf",
                "content-length": str(len(content)),
            },
            content=content,
        )
    )
    document = ExchangeAnnouncementClient(
        transport=transport
    ).download_pdf(record, remaining_bytes=250 * 1024 * 1024)
    assert document.sha256 == hashlib.sha256(content).hexdigest()
    assert document.size_bytes == len(content)
    assert document.body == content


@pytest.mark.parametrize(
    ("headers", "content", "expected"),
    [
        ({"content-type": "text/html"}, b"<html>challenge</html>", "source_error"),
        ({"content-type": "application/pdf"}, b"<html>challenge</html>", "source_error"),
        ({"content-type": "application/octet-stream"}, b"%PDF-1.7\n", "source_error"),
        ({"content-type": "application/pdf"}, b"x" * (50 * 1024 * 1024 + 1), "truncated"),
    ],
)
def test_pdf_rejects_html_wrong_mime_missing_magic_and_size(
    headers, content, expected
):
    with pytest.raises(SourceFailure) as exc_info:
        pdf_client(headers, content).download_pdf(
            sse_record(), remaining_bytes=250 * 1024 * 1024
        )
    assert exc_info.value.code == expected
```

Add tests for final redirected host outside the exchange allowlist, 403 without retry, bounded 429/5xx retry, `Content-Length` exceeding the cap before body iteration, streamed body exceeding declared size, aggregate remaining-byte exhaustion, SSE anti-bot HTML status 200, and BSE duplicate PDF hashes.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -k pdf -q
```

Expected: FAIL because `download_pdf` does not exist.

- [ ] **Step 3: Implement the bounded PDF stream**

Define:

```python
@dataclass(frozen=True, slots=True)
class PdfDocument:
    announcement_id: str
    final_url: str
    mime_type: str
    size_bytes: int
    sha256: str
    body: bytes
```

`download_pdf` must:

1. Match the record exchange to its allowlisted attachment host.
2. Make a bounded GET with the same rate/retry policy.
3. Reject a final host outside the allowlist.
4. Require MIME `application/pdf`.
5. Reject declared or streamed size above 50 MiB or above `remaining_bytes`.
6. Require the first five bytes to be `%PDF-`.
7. Compute SHA-256 while streaming.
8. Return bytes only after every gate passes.

For an SSE challenge page, create a metadata observation with `body_available=false` and a critical `Gap(code="unavailable")`; never set filing body verified. Do not add a browser automation dependency.

- [ ] **Step 4: Run all exchange tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_exchange_announcements.py -q
```

Expected: PASS; every metadata and PDF path is covered through `httpx.MockTransport`.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/exchange_announcements.py tests/test_exchange_announcements.py
rtk git commit -m "feat: validate exchange filing PDFs"
```

### Task 7: Add `data-snapshot-v1` and deterministic snapshot building

**Files:**
- Create: `schemas/data-snapshot-v1.json`
- Create: `src/ashare_ai_agent/schemas/data-snapshot-v1.json`
- Create: `src/ashare_ai_agent/data_snapshot.py`
- Create: `tests/test_data_snapshot.py`
- Modify: `MANIFEST.in`
- Modify: `tests/test_repository_safety.py`

**Interfaces:**
- Produces: `SnapshotResult(snapshot, canonical_json, snapshot_hash)`.
- Produces: `DataSnapshotBuilder.build(...)` and `load_snapshot(path)`.
- Consumes: captured datasets, quote evidence dictionary, conflicts, gaps, collection metadata, and immutable execution controls.

- [ ] **Step 1: Write failing schema, hash, conflict, and no-zero tests**

```python
def test_snapshot_schema_is_packaged_byte_identically():
    root = ROOT / "schemas" / "data-snapshot-v1.json"
    packaged = resources.files("ashare_ai_agent.schemas").joinpath(
        "data-snapshot-v1.json"
    )
    assert root.read_bytes() == packaged.read_bytes()


def test_same_captured_input_produces_same_snapshot_hash(captured_inputs):
    first = DataSnapshotBuilder().build(**captured_inputs)
    second = DataSnapshotBuilder().build(**captured_inputs)
    assert first.snapshot_hash == second.snapshot_hash
    assert first.canonical_json == second.canonical_json
    assert first.snapshot["snapshot_hash"] == first.snapshot_hash


def test_retrieval_time_is_hash_material(captured_inputs):
    first = DataSnapshotBuilder().build(**captured_inputs)
    changed = deepcopy(captured_inputs)
    changed["datasets"][0] = replace(
        changed["datasets"][0],
        observations=(
            replace(
                changed["datasets"][0].observations[0],
                retrieved_at="2026-08-01T13:00:01+08:00",
            ),
        ),
    )
    second = DataSnapshotBuilder().build(**changed)
    assert first.snapshot_hash != second.snapshot_hash


def test_quote_observations_keep_raw_hash_and_stable_source_ids(captured_inputs):
    result = DataSnapshotBuilder().build(**captured_inputs)
    quotes = [
        item for item in result.snapshot["observations"]
        if item["dataset_type"] == "current_quote"
    ]
    assert {item["observation_id"] for item in quotes} == {
        "tencent_quote",
        "sina_quote",
    }
    assert all(len(item["raw_hash"]) == 64 for item in quotes)
    assert all(item["evidence_class"] == "public_secondary" for item in quotes)
    assert all(item["license_status"] == "review_required" for item in quotes)


def test_missing_value_remains_null_and_creates_critical_gap(captured_inputs):
    changed = with_missing_daily_close(captured_inputs)
    result = DataSnapshotBuilder().build(**changed)
    daily = next(
        item for item in result.snapshot["observations"]
        if item["dataset_type"] == "daily"
    )
    assert daily["values"]["close"] is None
    assert result.snapshot["collection_status"] == "insufficient_data"
    assert "unit_unknown" not in daily["known_gaps"]
    assert any(gap["code"] == "unavailable" for gap in result.snapshot["gaps"])
```

Add tests for:

- exact instrument/exchange/date/unit/adjustment/report-version conflicts.
- unresolved critical conflicts never averaged or voted away.
- all candidates retained with source IDs and rationale.
- `daily` OHLC, `change`, and `pct_chg` recalculation using `Decimal`.
- `moneyflow` evidence class and non-authoritative gap.
- post-2024 missing northbound individual flows represented as `unavailable`, never zero.
- market-wide margin records for another code rejected with `identity_mismatch`.
- coverage proof completeness, row/page/file totals, and all truncation limits.
- snapshot mappings and sequences recursively immutable.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_data_snapshot.py tests/test_repository_safety.py -q
```

Expected: FAIL because the schema and builder do not exist.

- [ ] **Step 3: Create the strict schema and minimal builder**

The root schema uses `additionalProperties: false`, `schema_version: "data-snapshot-v1"`, and requires:

```json
{
  "schema_version": "data-snapshot-v1",
  "snapshot_hash": "64 lowercase hex",
  "instrument": {
    "code": "603266.SH",
    "ticker": "603266",
    "name": "Test Company",
    "market": "A_SHARE",
    "exchange": "SH"
  },
  "as_of": "2026-08-01",
  "cutoff_at": "2026-08-01T15:30:00+08:00",
  "timezone": "Asia/Shanghai",
  "market_status": "closed",
  "collection_status": "insufficient_data",
  "observations": [],
  "coverage": [],
  "conflicts": [],
  "gaps": [],
  "validation_rounds": [],
  "execution": {
    "mode": "research_only",
    "broker_connected": false,
    "order_submission": false
  }
}
```

Each observation carries every field required by the approved design. `values` permits only JSON scalars and arrays of JSON scalars; floating-point JSON numbers are prohibited, so normalized measured values are decimal strings. `report_version` is either null or a closed object requiring `ann_date`, `f_ann_date`, `end_date`, `report_type`, `comp_type`, and `update_flag`.

Implement:

```python
@dataclass(frozen=True, slots=True)
class SnapshotResult:
    snapshot: Mapping[str, object]
    canonical_json: str
    snapshot_hash: str

    def thaw_snapshot(self) -> dict:
        return thaw(self.snapshot)


class DataSnapshotBuilder:
    def build(
        self,
        *,
        instrument: ResolvedInstrument,
        name: str,
        as_of: date,
        cutoff_at: datetime,
        market_status: str,
        datasets: tuple[CapturedDataset, ...],
        quote_evidence: QuoteEvidence,
    ) -> SnapshotResult: ...
```

Convert every accepted `QuoteSnapshot` into the same flat observation array as captured datasets. Preserve `QuoteSnapshot.source_id` as `observation_id`, require its 64-character `raw_hash`, set `dataset_type="current_quote"`, `source_kind="public_secondary"`, `evidence_class="public_secondary"`, `license_status="review_required"`, and `external_transmission_allowed=False`. Convert quote provider failures and reconciliation issues into explicit gaps or conflicts. Never hash normalized quote text as a substitute for accepted response bytes.

Canonicalization sorts object keys, preserves array order, uses compact separators and UTF-8, rejects non-finite values, and excludes only `snapshot_hash`. Build the hash over the body, insert `snapshot_hash`, validate against the packaged schema, then freeze recursively. Sort observations by `(dataset_type, effective_at, observation_id)`, coverage by dataset ID, and conflicts/gaps by ID before hashing.

Collection status rules:

```python
if any(gap.critical for gap in gaps) or any(
    conflict.severity == "critical" and not conflict.resolved
    for conflict in conflicts
):
    status = "insufficient_data"
elif any(dataset.gaps for dataset in datasets):
    status = "partial"
else:
    status = "complete"
```

Create the three snapshot validation rounds from source state and calculation checks. A critical source or conflict failure sets its round to `fail`; non-critical optional gaps set `warn`; otherwise `pass`.

- [ ] **Step 4: Run snapshot and repository tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_data_snapshot.py tests/test_source_contract.py tests/test_repository_safety.py -q
```

Expected: PASS; canonical and packaged schemas are byte-identical and repeated captured input hashes identically.

- [ ] **Step 5: Commit**

```powershell
rtk git add schemas/data-snapshot-v1.json src/ashare_ai_agent/schemas/data-snapshot-v1.json src/ashare_ai_agent/data_snapshot.py tests/test_data_snapshot.py tests/test_repository_safety.py MANIFEST.in
rtk git commit -m "feat: freeze auditable data snapshots"
```

### Task 8: Coordinate fixed collection windows and private PDF caching

**Files:**
- Create: `src/ashare_ai_agent/data_collection.py`
- Create: `tests/test_data_collection.py`
- Modify: `src/ashare_ai_agent/market_data.py`
- Modify: `tests/test_market_data.py`
- Modify: `.gitignore`
- Modify: `tests/test_repository_safety.py`

**Interfaces:**
- Produces: `CollectionResult`, `SourceCheckResult`, and `DataCollector`.
- Constructor: `DataCollector(*, tushare=None, announcements=None, quote_collector=None, now=None, cache_root=None)`.
- Produces: `DataCollector.source_check()` and `.collect(code, as_of)`.

- [ ] **Step 1: Write failing fixed-window and truncation tests**

```python
def test_quote_snapshot_hashes_the_accepted_response_bytes(
    tencent_body, tencent_transport, fixed_now
):
    quote = fetch_tencent_quote(
        "603266.SH",
        transport=tencent_transport,
        now=fixed_now,
    )
    assert quote.raw_hash == hashlib.sha256(tencent_body).hexdigest()


def test_collect_uses_only_fixed_approved_windows(fake_sources):
    collector = DataCollector(
        tushare=fake_sources.tushare,
        announcements=fake_sources.announcements,
        quote_collector=fake_sources.quote_collector,
        now=lambda: datetime(2026, 8, 1, 16, 0, tzinfo=SHANGHAI_TZ),
        cache_root=fake_sources.cache_root,
    )
    result = collector.collect("603266.SH", date(2026, 8, 1))

    assert fake_sources.tushare.calls == [
        ("stock_basic", "603266.SH"),
        ("daily", "603266.SH", date(2025, 2, 1), date(2026, 8, 1)),
        ("moneyflow", "603266.SH", date(2026, 3, 28), date(2026, 8, 1)),
        ("income", "603266.SH", date(2018, 1, 1), date(2026, 8, 1)),
    ]
    observations = result.snapshot.snapshot["observations"]
    assert len([
        item for item in observations if item["dataset_type"] == "daily"
    ]) == 260
    assert len([
        item for item in observations if item["dataset_type"] == "moneyflow"
    ]) == 60
    assert distinct_income_periods(result.snapshot.snapshot) == 20
    assert all_income_versions_are_retained(result.snapshot.snapshot)


def test_open_current_trade_day_is_not_completed(fake_sources):
    collector = DataCollector(
        tushare=fake_sources.tushare,
        announcements=fake_sources.announcements,
        quote_collector=fake_sources.quote_collector,
        now=lambda: datetime(2026, 8, 3, 10, 0, tzinfo=SHANGHAI_TZ),
    )
    result = collector.collect("603266.SH", date(2026, 8, 3))
    assert result.completed_trade_date == date(2026, 7, 31)


@pytest.mark.parametrize(
    ("dataset", "rows", "limit"),
    [
        ("daily", 401, 400),
        ("moneyflow", 101, 100),
        ("income", 201, 200),
    ],
)
def test_source_row_limit_forces_truncated_and_exit_three(
    fake_sources, dataset, rows, limit
):
    fake_sources.set_row_count(dataset, rows)
    result = configured_collector(fake_sources).collect(
        "603266.SH", date(2026, 8, 1)
    )
    assert result.snapshot.snapshot["collection_status"] == "insufficient_data"
    assert result.exit_code == ExitCode.EVIDENCE_REJECTED
    coverage = coverage_for(result.snapshot.snapshot, dataset)
    assert coverage["configured_limits"]["rows"] == limit
    assert coverage["truncated"] is True
```

Add tests for:

- future `as_of` rejection.
- exact A-share identity before broader collection.
- fewer than 260/60/20 periods creates critical `unavailable` coverage.
- announcement 365-day window and annual reports for latest five fiscal years.
- latest 20 ordinary and five annual attachments selected deterministically.
- 50-page, 1,000-record, 50 MiB single-PDF, and 250 MiB aggregate truncation.
- atomic PDF cache writes under `.ashare-agent/cache/pdfs/<sha256>.pdf`.
- no cache path included in canonical snapshot JSON.
- duplicate BSE PDFs stored once by hash while both announcement IDs remain.
- quote failures reuse existing Tencent/Sina `insufficient_data`.
- source-check performs low-cost probes and never persists raw Tushare responses.
- a transport failure returns exit code 4 while still producing a fail-closed snapshot summary when enough metadata exists to do so.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_data_collection.py tests/test_repository_safety.py -q
```

Expected: FAIL because `data_collection.py` does not exist.

- [ ] **Step 3: Implement the bounded coordinator**

In `market_data.py`, add `raw_hash: str | None = None` to the existing `QuoteSnapshot` for legacy constructor compatibility. In each production fetcher, keep the accepted bytes before decoding and set:

```python
raw_body = _response_bytes(url, headers, transport)
body = _decode_payload(raw_body)
raw_hash = hashlib.sha256(raw_body).hexdigest()
```

Snapshot-backed collection rejects a quote whose `raw_hash` is missing or malformed; legacy quote reconciliation remains unchanged.

Use fixed constants:

```python
DAILY_CALENDAR_LOOKBACK_DAYS = 547
DAILY_REQUIRED_ROWS = 260
DAILY_MAX_ROWS = 400
MONEYFLOW_CALENDAR_LOOKBACK_DAYS = 126
MONEYFLOW_REQUIRED_ROWS = 60
MONEYFLOW_MAX_ROWS = 100
INCOME_LOOKBACK_YEARS = 8
INCOME_REQUIRED_PERIODS = 20
INCOME_MAX_ROWS = 200
ANNOUNCEMENT_LOOKBACK_DAYS = 365
ANNUAL_REPORT_YEARS = 5
ORDINARY_PDF_LIMIT = 20
ANNUAL_PDF_LIMIT = 5
TOTAL_PDF_BYTES = 250 * 1024 * 1024
```

Use calendar subtraction that produces the dates asserted by tests. Determine the completed trade date from normalized daily rows:

```python
eligible = [
    row_date
    for row_date in daily_dates
    if row_date <= as_of
    and not (
        as_of == now.date()
        and now.time() < time(15, 30)
        and row_date == as_of
    )
]
completed_trade_date = max(eligible)
```

Sort daily and money flow descending by trade date, retain the required count, then sort ascending for the snapshot. Sort income by `end_date` descending, choose the latest 20 distinct periods, and retain every row whose `end_date` is selected. More than the configured raw-row maximum is `truncated`, not silently sliced.

For announcements, call only the resolved exchange path. Make two bounded queries: ordinary metadata from `as_of - 365 days`, and annual-report metadata from January 1 of `as_of.year - 6` through `as_of`. SSE annual reports use the official `queryCompanyBulletin.do` regular-report path with `reportType2=DQBG` and `reportType=YEARLY`; ordinary SSE metadata uses `queryCompanyStatementNew.do`. SZSE annual reports use `bigCategoryId=010301`; BSE annual reports use `disclosureSubtype=9503-1001`. Historical BSE codes require an explicit mapping from the first-party `service/code_mapping.html` table. Require a complete annual report for each of the latest five fiscal years; a missing year is a critical gap.

Cache only validated PDF bytes:

```python
target = cache_root / "pdfs" / f"{document.sha256}.pdf"
atomic_write_bytes(target, document.body)
```

The snapshot records hash, size, MIME, final URL, and `body_available`; it does not record `target`.

Add `.ashare-agent/` coverage to repository tests and keep it ignored and excluded from packages.

- [ ] **Step 4: Run collection integration tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_data_collection.py tests/test_market_data.py tests/test_exchange_announcements.py tests/test_tushare_client.py -q
```

Expected: PASS; fixed windows and every cap have machine-checkable coverage proofs.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/data_collection.py src/ashare_ai_agent/market_data.py tests/test_data_collection.py tests/test_market_data.py .gitignore tests/test_repository_safety.py
rtk git commit -m "feat: coordinate bounded A-share collection"
```

### Task 9: Project snapshots into unchanged `analysis-v1`

**Files:**
- Create: `src/ashare_ai_agent/snapshot_analysis.py`
- Create: `tests/test_snapshot_analysis.py`

**Interfaces:**
- Produces: `SnapshotAnalysisResult`.
- Produces: `SnapshotAnalysisAdapter.project(snapshot)`.
- Consumed by: snapshot-aware `ResearchOrchestrator.load`.

- [ ] **Step 1: Write failing projection and lineage tests**

```python
def test_projection_is_deterministic_valid_and_lossy(complete_snapshot):
    adapter = SnapshotAnalysisAdapter(
        now=lambda: datetime(2026, 8, 1, 16, 0, tzinfo=SHANGHAI_TZ)
    )
    first = adapter.project(complete_snapshot)
    second = adapter.project(complete_snapshot)

    assert first.analysis == second.analysis
    assert first.snapshot_hash == complete_snapshot["snapshot_hash"]
    evidence = EvidenceGate().validate(
        first.thaw_analysis(),
        require_independent=True,
    )
    assert evidence.contract_valid is True
    assert evidence.scenario_eligible is False
    assert first.analysis["schema_version"] == "1.0"
    assert "raw_hash" not in json.dumps(first.analysis)
    assert first.analysis["conclusion"]["status"] == "insufficient_data"


def test_projection_uses_only_tencent_and_sina_for_price_checks(
    complete_snapshot
):
    result = SnapshotAnalysisAdapter().project(complete_snapshot)
    assert [item["source_id"] for item in result.analysis["price_checks"]] == [
        "tencent_quote",
        "sina_quote",
    ]
    assert {
        source["independent_group"] for source in result.analysis["sources"]
    } >= {"tencent", "sina"}


def test_vendor_moneyflow_cannot_change_projected_conclusion(
    complete_snapshot
):
    changed = mutate_all_moneyflow_values(complete_snapshot)
    first = SnapshotAnalysisAdapter().project(complete_snapshot).thaw_analysis()
    second = SnapshotAnalysisAdapter().project(changed).thaw_analysis()
    assert first["conclusion"] == second["conclusion"]
    assert first["validation_rounds"] == second["validation_rounds"]
```

Add tests for no official filing extraction, no audited historical second source, missing news/policy interpretation, unresolved corporate actions, conflict propagation, null values, source status mapping, and no guessed reported financial value.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_snapshot_analysis.py -q
```

Expected: FAIL because `snapshot_analysis.py` does not exist.

- [ ] **Step 3: Implement the minimal strict bridge**

Define:

```python
@dataclass(frozen=True, slots=True)
class SnapshotAnalysisResult:
    snapshot: Mapping[str, object]
    analysis: Mapping[str, object]
    snapshot_hash: str

    def thaw_analysis(self) -> dict:
        return thaw(self.analysis)
```

`project()` first validates `data-snapshot-v1` and its recomputed hash. It then:

1. Copies resolved instrument, cutoff, market status, and immutable execution controls.
2. Projects only verified Tencent and Sina quote observations into `analysis-v1.sources` and `price_checks`.
3. Creates one deterministic `percent_change` calculation from independently checked price and previous close.
4. Marks `corporate_actions_status="unresolved"` until a separate corporate-action classifier exists.
5. Copies snapshot gap/conflict codes into `known_gaps` using bounded stable text.
6. Emits the exact three validation rounds; any critical snapshot gap or conflict makes the risk round `fail`.
7. Uses fixed non-directional research risks:

```python
key_risks = [
    "Historical price evidence lacks an audited independent source.",
    "Financial values lack exact official filing extraction.",
    "News and policy interpretation is not implemented in this release.",
]
```

8. Sets conclusion to `insufficient_data` and confidence `insufficient`.
9. Validates the result through `EvidenceGate(require_independent=True)` and freezes both snapshot and analysis.

Do not add snapshot fields to `analysis-v1`; lineage is carried by orchestration.

- [ ] **Step 4: Run projection and evidence tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_snapshot_analysis.py tests/test_evidence.py -q
```

Expected: PASS; projection is deterministic, schema-valid, non-directional, and explicitly incomplete.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/snapshot_analysis.py tests/test_snapshot_analysis.py
rtk git commit -m "feat: project snapshots into analysis evidence"
```

### Task 10: Carry one snapshot hash through all six roles

**Files:**
- Modify: `schemas/orchestration-v1.json`
- Modify: `src/ashare_ai_agent/schemas/orchestration-v1.json`
- Modify: `src/ashare_ai_agent/research_orchestrator.py`
- Modify: `tests/test_research_orchestrator.py`
- Modify: `tests/test_package.py`

**Interfaces:**
- Adds: optional root `snapshot_hash` and optional per-role `snapshot_hash`.
- Adds: `ResearchOrchestrator.run_snapshot(result: SnapshotAnalysisResult)`.
- Changes: `ResearchOrchestrator.load(path)` detects exact `schema_version`.

- [ ] **Step 1: Write failing legacy/snapshot routing and six-hash tests**

```python
def test_snapshot_backed_run_records_one_hash_on_every_role(
    complete_snapshot_path
):
    envelope = ResearchOrchestrator().load(
        complete_snapshot_path
    ).thaw_envelope()
    assert envelope["snapshot_hash"] == json.loads(
        complete_snapshot_path.read_text(encoding="utf-8")
    )["snapshot_hash"]
    assert {
        role["snapshot_hash"] for role in envelope["role_results"]
    } == {envelope["snapshot_hash"]}


def test_legacy_analysis_run_remains_byte_compatible(valid_report):
    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()
    assert "snapshot_hash" not in envelope
    assert all(
        "snapshot_hash" not in role for role in envelope["role_results"]
    )


def test_snapshot_lineage_is_complete(complete_snapshot_path):
    snapshot = json.loads(complete_snapshot_path.read_text(encoding="utf-8"))
    envelope = ResearchOrchestrator().load(
        complete_snapshot_path
    ).thaw_envelope()
    assert {
        item["raw_hash"] for item in snapshot["observations"]
    }
    assert envelope["snapshot_hash"] == snapshot["snapshot_hash"]
    assert len(envelope["input_hash"]) == 64
    assert len(envelope["evidence_hash"]) == 64
```

Add tests proving:

- unknown `schema_version` is usage/schema error.
- snapshot hash mismatch is rejected.
- all roles read frozen snapshot data but cannot mutate it.
- fundamentals remain `insufficient_data` until exact official filing extraction exists.
- technical/capital-flow remains `insufficient_data` because historical prices have one audited vendor and money flow is provider-derived.
- news/policy remains `insufficient_data`.
- changing only money-flow values does not change final status, confidence, directional flag, or risk veto.
- a prior risk veto remains irreversible.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_research_orchestrator.py tests/test_package.py -q
```

Expected: FAIL because snapshot routing and schema fields are absent.

- [ ] **Step 3: Extend the schema and coordinator without changing legacy input**

Add `snapshot_hash` to the root and role-result definitions as optional 64-character lowercase hashes. Runtime, not schema, enforces all-or-none equality.

Change `_role_result`:

```python
def _role_result(
    role: str,
    status: str,
    input_hash: str,
    *,
    snapshot_hash: str | None = None,
    source_ids: Sequence[str] = (),
    calculation_ids: Sequence[str] = (),
    issues: Sequence[dict] = (),
) -> dict:
    result = {
        "role": role,
        "status": status,
        "input_hash": input_hash,
        "source_ids": _unique(list(source_ids)),
        "calculation_ids": _unique(list(calculation_ids)),
        "issues": [dict(issue) for issue in issues],
    }
    if snapshot_hash is not None:
        result["snapshot_hash"] = snapshot_hash
    result["output_hash"] = _hash(result)
    return result
```

Add:

```python
def run_snapshot(
    self,
    projected: SnapshotAnalysisResult,
) -> ResearchResult:
    return self._run(
        projected.thaw_analysis(),
        source_snapshot=projected.snapshot,
        snapshot_hash=projected.snapshot_hash,
    )
```

Snapshot-aware domain role rules must inspect dataset types and gaps, not provider names. A money-flow observation may appear in `source_ids` for audit visibility, but it cannot remove the technical role's fixed critical issue.

`load` parses once and routes:

```python
version = payload.get("schema_version") if isinstance(payload, Mapping) else None
if version == "data-snapshot-v1":
    return self.run_snapshot(SnapshotAnalysisAdapter().project(payload))
if version == "1.0":
    return self.run(payload)
raise ResearchInputError("unsupported research schema version")
```

- [ ] **Step 4: Run orchestration, schema, and legacy tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_research_orchestrator.py tests/test_snapshot_analysis.py tests/test_package.py tests/test_cli.py -k "research or orchestration or package" -q
```

Expected: PASS; legacy envelopes remain unchanged and every snapshot-backed role records the same hash.

- [ ] **Step 5: Commit**

```powershell
rtk git add schemas/orchestration-v1.json src/ashare_ai_agent/schemas/orchestration-v1.json src/ashare_ai_agent/research_orchestrator.py tests/test_research_orchestrator.py tests/test_package.py
rtk git commit -m "feat: preserve snapshot lineage across roles"
```

### Task 11: Enforce license-aware external transmission

**Files:**
- Modify: `src/ashare_ai_agent/scenario_seed.py`
- Modify: `src/ashare_ai_agent/orchestrator.py`
- Modify: `tests/test_scenario_seed.py`
- Modify: `tests/test_orchestrator.py`
- Modify: `tests/test_scenario_contract.py`

**Interfaces:**
- Changes: `build_seed(evidence, *, generated_at=None, source_snapshot=None)`.
- Changes: `MiroFishOrchestrator.run(..., source_snapshot=None)`.
- Produces: fail-closed `external_license_gate` evidence issue.

- [ ] **Step 1: Write failing license and reversible-calculation tests**

```python
@pytest.mark.parametrize(
    "license_status",
    ["personal_noncommercial", "review_required", "prohibited"],
)
def test_snapshot_evidence_cannot_leave_process_without_authorization(
    valid_evidence_result, complete_snapshot, license_status
):
    snapshot = set_all_snapshot_licenses(
        complete_snapshot,
        license_status=license_status,
        external_transmission_allowed=False,
    )
    with pytest.raises(EvidenceRejected) as exc_info:
        build_seed(
            valid_evidence_result,
            generated_at=TIME_ONE,
            source_snapshot=snapshot,
        )
    assert {
        issue.code for issue in exc_info.value.issues
    } == {"external_license_gate"}


def test_user_confirmation_cannot_override_snapshot_license(
    valid_evidence_result, complete_snapshot, tmp_path
):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError(f"client accessed: {name}")

    with pytest.raises(EvidenceRejected):
        MiroFishOrchestrator(ExplodingClient()).run(
            valid_evidence_result,
            tmp_path,
            execute=True,
            confirm_external_data=True,
            source_snapshot=complete_snapshot,
        )


def test_reversible_calculation_is_removed_with_denied_operand(
    valid_evidence_result, mixed_license_snapshot
):
    with pytest.raises(EvidenceRejected) as exc_info:
        build_seed(
            valid_evidence_result,
            source_snapshot=mixed_license_snapshot,
        )
    assert "external_license_gate" in {
        issue.code for issue in exc_info.value.issues
    }
```

Add tests for:

- authorized observations require `commercial_authorized`, `external_transmission_allowed=True`, and a nonblank authorization reference.
- calculations referencing any denied source are removed before seed construction.
- fewer than two authorized independent price sources makes the remaining seed insufficient and fails.
- Token, raw payload, cache path, cookie, authorization header, and vendor raw values never appear in seed Markdown or canonical JSON.
- MiroFish success, timeout, failure, or malicious fact override leaves the frozen base report semantically unchanged.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_scenario_seed.py tests/test_orchestrator.py tests/test_scenario_contract.py -k "license or external or reversible" -q
```

Expected: FAIL because snapshot license context is ignored.

- [ ] **Step 3: Add one license gate before seed publication or client access**

Implement `_authorized_external_report(report, source_snapshot)` in `scenario_seed.py`. It must:

1. Validate snapshot hash and schema.
2. Build `denied_source_ids` from every observation not explicitly authorized.
3. Remove analysis sources whose IDs map to denied observations.
4. Remove price checks tied to removed sources.
5. Remove calculations if any operand references a removed source.
6. Remove recalculated outputs for removed calculations.
7. Reject with one fixed `ValidationIssue("external_license_gate", "$.source_snapshot", ...)` if the remaining projection has fewer than two independent price sources, cannot pass `EvidenceGate(require_independent=True)`, or contains a value derivable from denied evidence.

`build_seed` uses the authorized projection only when `source_snapshot` is supplied. It must not mutate the original evidence or snapshot.

In `MiroFishOrchestrator._run`, call `build_seed(evidence_result, source_snapshot=source_snapshot)` before writing seed or accessing the client. `confirm_external_data` remains a separate privacy-consent gate after license authorization.

- [ ] **Step 4: Run scenario isolation tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_scenario_seed.py tests/test_orchestrator.py tests/test_scenario_contract.py -q
```

Expected: PASS; current personal Tushare and exchange observations cannot be transmitted even with user confirmation.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/scenario_seed.py src/ashare_ai_agent/orchestrator.py tests/test_scenario_seed.py tests/test_orchestrator.py tests/test_scenario_contract.py
rtk git commit -m "fix: gate external evidence by license"
```

### Task 12: Expose `source-check`, `collect`, and snapshot-aware `research`

**Files:**
- Modify: `src/ashare_ai_agent/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_package.py`

**Interfaces:**
- Adds commands:
  - `ashare-agent source-check [--json]`
  - `ashare-agent collect CODE [--as-of YYYY-MM-DD] --output PATH [--json]`
- Keeps: `ashare-agent research INPUT --output PATH [--json]`, now accepting exact snapshot version.
- Changes test seam: `main(argv=None, *, quote_collector=None, collector_factory=None)`.

- [ ] **Step 1: Write failing CLI and exit-code tests**

```python
def test_source_check_prints_bounded_readiness_without_token(
    monkeypatch, capsys
):
    canary = "tushare-canary-" + "C" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)
    code = main(
        ["source-check", "--json"],
        collector_factory=lambda: FakeCollector(source_check_status="ready"),
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert code == ExitCode.OK
    assert payload["status"] == "ready"
    assert canary not in captured.out
    assert canary not in captured.err


def test_collect_writes_snapshot_atomically_and_returns_hash(
    tmp_path, capsys
):
    output = tmp_path / "snapshot.json"
    collector = FakeCollector(snapshot=valid_snapshot_result())
    code = main(
        [
            "collect", "603266.SH",
            "--as-of", "2026-08-01",
            "--output", str(output),
            "--json",
        ],
        collector_factory=lambda: collector,
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == ExitCode.EVIDENCE_REJECTED
    assert payload["status"] == "insufficient_data"
    assert payload["snapshot_hash"] == "a" * 64
    assert json.loads(output.read_text(encoding="utf-8"))[
        "schema_version"
    ] == "data-snapshot-v1"


def test_collect_rejects_future_as_of_before_network(tmp_path, capsys):
    collector = ExplodingCollector()
    code = main(
        [
            "collect", "603266.SH",
            "--as-of", "2026-08-02",
            "--output", str(tmp_path / "snapshot.json"),
        ],
        collector_factory=lambda: collector,
    )
    assert code == ExitCode.USAGE_OR_SCHEMA
    assert collector.accessed is False


def test_research_accepts_snapshot_and_records_lineage(
    complete_snapshot_path, tmp_path, capsys
):
    output = tmp_path / "orchestration.json"
    code = main(
        [
            "research", str(complete_snapshot_path),
            "--output", str(output),
            "--json",
        ]
    )
    envelope = json.loads(output.read_text(encoding="utf-8"))
    assert code == ExitCode.EVIDENCE_REJECTED
    assert envelope["snapshot_hash"]
    assert {role["snapshot_hash"] for role in envelope["role_results"]} == {
        envelope["snapshot_hash"]
    }
```

Add tests for:

- command order `("validate", "seed", "report", "quote", "source-check", "collect", "research", "mirofish")`.
- `--as-of` defaults to current `Asia/Shanghai` date.
- invalid code/date/schema is exit 2.
- critical missing/conflict is exit 3.
- transport/endpoint policy is exit 4.
- atomic write rollback and no partial output.
- source summary includes coverage/conflict/gap IDs and recovery steps but no raw vendor rows.
- no `--token`, provider URL, broker, account, position, funds, money, order, or simulated-order flags.
- legacy `analysis-v1` research output remains unchanged.
- canary Token absent from stdout, stderr, output snapshot, HTML report, and CLI exception handling.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_cli.py tests/test_package.py -k "source_check or collect or research or commands" -q
```

Expected: FAIL because new commands are absent.

- [ ] **Step 3: Add the minimum parser, handlers, and dependency seam**

Parser:

```python
source_check = subparsers.add_parser("source-check")
source_check.add_argument("--json", action="store_true")

collect = subparsers.add_parser("collect")
collect.add_argument("code")
collect.add_argument("--as-of", type=date.fromisoformat)
collect.add_argument("--output", type=Path, required=True)
collect.add_argument("--json", action="store_true")
```

Handlers:

```python
def _source_check(args, collector_factory) -> int:
    with collector_factory() as collector:
        result = collector.source_check()
    payload = result.to_public_dict()
    _emit(payload, args.json)
    return int(result.exit_code)


def _collect(args, collector_factory) -> int:
    as_of = args.as_of or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    with collector_factory() as collector:
        result = collector.collect(args.code, as_of)
    _atomic_write_text(
        args.output,
        result.snapshot.canonical_json + "\n",
    )
    payload = result.to_public_dict(output=args.output)
    _emit(payload, args.json)
    return int(result.exit_code)
```

Use a small `_emit` wrapper around existing `_print_json`/`_write_stream`; do not duplicate serialization or redaction. Default factory is `DataCollector`. Close clients through `DataCollector.__exit__`.

Keep `_research` unchanged except for `ResearchOrchestrator.load` handling snapshot versions.

- [ ] **Step 4: Run CLI, package, and console tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_cli.py tests/test_package.py tests/test_research_orchestrator.py -q
```

Expected: PASS; commands return stable exit codes and never expose secrets.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/cli.py tests/test_cli.py tests/test_package.py
rtk git commit -m "feat: expose auditable data collection"
```

### Task 13: Add opt-in live source acceptance

**Files:**
- Create: `tests/live/source_probe.py`
- Modify: `tests/test_repository_safety.py`
- Modify: `docs/data-sources.md`
- Modify: `docs/security.md`

**Interfaces:**
- Executable only when `ASHARE_LIVE_TESTS=1`.
- Writes sanitized evidence under `.ashare-agent/live-evidence/`.
- Calls production clients, parsers, normalizers, policies, collector, and snapshot builder.

- [ ] **Step 1: Write failing offline-gate and manifest tests**

Add repository tests:

```python
def test_live_probe_refuses_without_explicit_opt_in():
    environment = os.environ.copy()
    environment.pop("ASHARE_LIVE_TESTS", None)
    completed = subprocess.run(
        [sys.executable, "tests/live/source_probe.py"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert completed.returncode == 2
    assert completed.stdout == ""
    assert "ASHARE_LIVE_TESTS=1" in completed.stderr


def test_live_probe_source_never_prints_or_serializes_token():
    source = read("tests/live/source_probe.py")
    assert 'os.environ["TUSHARE_TOKEN"]' not in source
    assert "authorization" not in source.casefold()
    assert "cookie" not in source.casefold()
    assert "raw_payload" not in source.casefold()
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_repository_safety.py -k live_probe -q
```

Expected: FAIL because the live harness does not exist.

- [ ] **Step 3: Implement the gated production-path harness**

The script must:

```python
if os.environ.get("ASHARE_LIVE_TESTS") != "1":
    print(
        "error: set ASHARE_LIVE_TESTS=1 for explicit local live acceptance",
        file=sys.stderr,
    )
    raise SystemExit(2)
```

Then run:

1. Tushare `stock_basic`, `daily`, `income`, and `moneyflow` for `600519.SH`.
2. Real `DataCollector.collect("603266.SH", current_shanghai_date)`.
3. SSE `600519.SH`, SZSE `000858.SZ`, and BSE `920670.BJ` ordinary and annual-report metadata.
4. Page 1/2 exclusivity only after page 1 proves at least two pages.
5. Attachment final host, MIME, `%PDF-`, size, and SHA-256.
6. Local negative-policy controls for missing Referer, wrong method/MIME, wrong callback, HTML/PDF confusion, and failed BSE seeding. These controls use `httpx.MockTransport`, not hostile upstream requests.

Write an atomic manifest named with an ISO basic UTC timestamp under `.ashare-agent/live-evidence/`. It may contain:

```python
{
    "schema_version": "1.0",
    "observed_at": now.isoformat(),
    "timezone": "Asia/Shanghai",
    "secret_material_included": False,
    "probes": [{
        "provider": "tushare",
        "endpoint_host": "api.tushare.pro",
        "status": "passed",
        "content_type": "application/json",
        "application_code": 0,
        "row_count": 1,
        "coverage_complete": True,
        "response_hash": "64 lowercase hex",
    }],
}
```

It must never contain raw vendor payloads, full vendor values, Token, cookies, request bodies, authorization headers, cache paths, or PDF bodies.

- [ ] **Step 4: Run offline safety tests and explicit live acceptance**

Offline:

```powershell
rtk pytest tests/test_repository_safety.py -k live_probe -q
```

Expected: PASS.

Local live acceptance after implementation:

```powershell
$env:ASHARE_LIVE_TESTS = "1"
rtk proxy python -X utf8 tests/live/source_probe.py
Remove-Item Env:ASHARE_LIVE_TESTS
```

Expected: exit 0, one sanitized manifest under `.ashare-agent/live-evidence/`, no Token or raw payload in terminal or manifest. If any critical live check fails, the script exits 3 or 4 and retains a sanitized failure manifest.

- [ ] **Step 5: Commit only the harness and documentation**

```powershell
rtk git add tests/live/source_probe.py tests/test_repository_safety.py docs/data-sources.md docs/security.md
rtk git commit -m "test: add opt-in live source acceptance"
```

Do not add `.ashare-agent/live-evidence/` or any live manifest.

### Task 14: Synchronize package, Skill, documentation, and CI

**Files:**
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `docs/architecture.md`
- Modify: `docs/api-contract.md`
- Modify: `docs/data-sources.md`
- Modify: `docs/security.md`
- Modify: `docs/mirofish-setup.md`
- Modify: `.env.example`
- Modify: `skills/a-share-super-agent/SKILL.md`
- Modify: `skills/a-share-super-agent/references/workflow.md`
- Modify: `skills/a-share-super-agent/references/risk-policy.md`
- Modify: `skills/a-share-super-agent/references/report-contract.md`
- Modify: `tests/test_repository_safety.py`
- Modify: `tests/test_package.py`
- Modify: `pyproject.toml`
- Modify: `.github/workflows/ci.yml`
- Modify: `MANIFEST.in`

**Interfaces:**
- Documents exact commands, limits, exit codes, license boundary, three-round validation, HTML reporting, and incomplete product scope.
- Adds Ruff to test tooling only; no runtime dependency is added.
- Synchronizes the repository Skill to the active local copy through a reviewed bounded copy after tests pass.

- [ ] **Step 1: Add failing documentation, package, and CI assertions**

Require all relevant documents to name:

```text
data-snapshot-v1
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
raw_hash -> snapshot_hash -> input_hash -> evidence_hash
personal_noncommercial
review_required
provider_derived
insufficient_data
research_only
```

Add exact assertions:

```python
def test_tushare_token_is_environment_only():
    assert "TUSHARE_TOKEN=" not in read(".env.example")
    assert "--token" not in read("src/ashare_ai_agent/cli.py")
    for relative in ("README.md", "README.zh-CN.md", "docs/security.md"):
        assert "TUSHARE_TOKEN" in read(relative)


def test_snapshot_schema_is_in_source_distribution():
    manifest = read("MANIFEST.in").splitlines()
    assert "include schemas/data-snapshot-v1.json" in manifest


def test_ci_runs_ruff_and_snapshot_console_smoke():
    ci = read(".github/workflows/ci.yml")
    assert "python -m ruff check src tests" in ci
    assert "& $agent source-check --help" in ci
    assert "& $agent collect --help" in ci
```

Require the docs to state that this release is not a complete stock adviser, forecasting system, authoritative capital-flow source, commercial data service, or order execution product.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
rtk pytest tests/test_repository_safety.py tests/test_package.py -q
```

Expected: FAIL on missing schema/commands/license/CI documentation.

- [ ] **Step 3: Make the smallest documentation, Skill, package, and CI edits**

Add `ruff` only to the test extra:

```toml
[project.optional-dependencies]
test = ["pytest", "ruff"]
build = ["build", "setuptools>=77"]
```

Add:

```text
include schemas/data-snapshot-v1.json
```

to `MANIFEST.in`.

CI must keep its current Windows/Linux and Python 3.11-3.13 matrix, then run:

```yaml
- name: Lint
  run: python -m ruff check src tests
```

Wheel and sdist smokes add:

```powershell
& $agent source-check --help
& $agent collect --help
& $agent research --help
& $python -c "from importlib import resources; assert resources.files('ashare_ai_agent.schemas').joinpath('data-snapshot-v1.json').is_file()"
```

Do not run live collection in CI.

The Skill workflow must require:

1. `source-check`.
2. `collect`.
3. snapshot schema/hash verification.
4. exactly three validation rounds.
5. fixed six-role research.
6. irreversible risk veto.
7. HTML report generation through the existing safe report adapter.
8. license gate before any MiroFish/LLM/Zep call.

State that money flow is auxiliary provider modeling only and cannot alter direction/confidence/veto. State that missing historical independence, official filing extraction, or news/policy interpretation keeps relevant roles `insufficient_data`.

After repository Skill validation passes, compare repository and active local Skill files:

```powershell
rtk proxy powershell -NoProfile -Command '$repo = Resolve-Path "skills/a-share-super-agent"; $active = Resolve-Path "../skills/a-share-super-agent"; Get-FileHash "$repo/SKILL.md"; Get-FileHash "$active/SKILL.md"'
```

Copy only changed canonical Skill files to `../skills/a-share-super-agent` after verifying no unrelated active-local differences. Re-run file hashes and the validator on both copies.

- [ ] **Step 4: Run docs, Skill, lint, and package gates and verify GREEN**

Run:

```powershell
rtk pytest tests/test_repository_safety.py tests/test_package.py -q
rtk proxy python -m ruff check src tests
rtk proxy agentskills validate skills/a-share-super-agent
rtk proxy agentskills validate ../skills/a-share-super-agent
rtk git diff --check
```

Expected: PASS; both Skill copies validate, and no runtime data or secret is tracked.

- [ ] **Step 5: Commit**

```powershell
rtk git add README.md README.zh-CN.md docs .env.example skills/a-share-super-agent tests/test_repository_safety.py tests/test_package.py pyproject.toml .github/workflows/ci.yml MANIFEST.in
rtk git commit -m "docs: document auditable A-share data access"
```

The active local Skill copy is outside this repository and must not be added to the commit.

### Task 15: Run three-round release acceptance and independent review

**Files:**
- Modify only files required by verified review findings.
- Do not add live manifests, raw payloads, PDFs, snapshots, reports, caches, build output, or secrets.

- [ ] **Step 1: Run focused deterministic gates**

```powershell
rtk pytest tests/test_source_contract.py tests/test_tushare_client.py tests/test_exchange_announcements.py tests/test_data_snapshot.py tests/test_data_collection.py tests/test_snapshot_analysis.py tests/test_research_orchestrator.py tests/test_cli.py -q
```

Expected: PASS.

- [ ] **Step 2: Run full syntax, lint, repository, and deterministic-hash gates**

```powershell
rtk pytest -q
rtk proxy python -m ruff check src tests
rtk proxy python -m compileall -q src tests
rtk git diff --check
rtk git status --short
```

Expected: all tests pass; Ruff and compileall exit 0; diff check is empty; only intended source, test, schema, and documentation changes are present.

Run the same fixed snapshot fixture twice and assert byte-identical `snapshot_hash`, projected analysis, `input_hash`, `evidence_hash`, role outputs, and final envelope.

- [ ] **Step 3: Build and verify clean wheel and sdist installs**

```powershell
rtk proxy python -m build
```

Create two explicit temporary virtual environments under `$env:TEMP`, install wheel and sdist separately, and run:

```powershell
ashare-agent --help
ashare-agent source-check --help
ashare-agent collect --help
ashare-agent research --help
ashare-agent validate examples/603266.SH/analysis.json --json
python -c "from importlib import resources; root=resources.files('ashare_ai_agent.schemas'); assert root.joinpath('data-snapshot-v1.json').is_file(); assert root.joinpath('orchestration-v1.json').is_file()"
```

Expected: both installations expose all commands and packaged schemas. Do not invoke live source commands inside build smoke.

- [ ] **Step 4: Run opt-in real-data acceptance**

Confirm local environment contains `TUSHARE_TOKEN` by presence only:

```powershell
if (-not $env:TUSHARE_TOKEN) { throw "TUSHARE_TOKEN is not configured in this process" }
```

Then:

```powershell
$env:ASHARE_LIVE_TESTS = "1"
rtk proxy python -X utf8 tests/live/source_probe.py
Remove-Item Env:ASHARE_LIVE_TESTS
```

Acceptance samples:

- Tushare: `600519.SH`.
- Full collect smoke: `603266.SH`.
- SSE: `600519.SH`.
- SZSE: `000858.SZ`.
- BSE: `920670.BJ`.

Expected: production transport/parser/normalizer/policy functions pass; page 1/2 are exclusive when available; annual reports cover five fiscal years; attachments pass host/MIME/magic/size/hash checks; one sanitized manifest is written outside the package. Any critical failure keeps the release unaccepted and records `insufficient_data`.

- [ ] **Step 5: Perform the final three validation rounds**

Round 1, provenance and freshness:

```powershell
rtk git rev-parse HEAD
rtk git ls-files
rtk proxy powershell -NoProfile -Command 'Compare-Object (Get-Content -Raw schemas/data-snapshot-v1.json) (Get-Content -Raw src/ashare_ai_agent/schemas/data-snapshot-v1.json)'
```

Verify current HEAD, endpoint hosts, retrieval times, `Asia/Shanghai`, account permission results, canonical/package schema identity, no tracked runtime artifacts, and no stale live manifest represented as current.

Round 2, independent source and calculation consistency:

- Re-run full pytest, Ruff, compileall, build/install, Skill validation, and deterministic hash checks.
- Verify Tencent/Sina same-trade-date price spread remains within 0.5%.
- Verify daily OHLC and change recalculation.
- Verify income report versions are retained.
- Verify money flow remains provider-derived and non-directional.

Round 3, risk and adversarial review:

- Attempt missing Token, wrong code/exchange, stale data, truncated rows/pages/PDFs, unit conflicts, version conflicts, wrong exchange methods/headers/callback, HTML masquerading as JSON/PDF, unlicensed external transmission, malicious MiroFish fact override, canary Token leakage, and forbidden broker/order flags.
- Every critical case must produce `insufficient_data` or exit code 4, preserve the irreversible veto, and expose no secret or raw payload.

- [ ] **Step 6: Run independent specification and code-quality reviews**

Use fresh reviewers in this order:

1. Specification reviewer maps every approved design statement to a test and implementation task.
2. Security/data-license reviewer checks Token handling, host policy, retries, caps, external transmission, cache/package boundaries, and source independence.
3. Code-quality/Ponytail reviewer checks minimal modules, no speculative abstractions, no unused dependency, no duplicate transport stack, and no unrelated refactor.

Fix every critical or important finding with a new failing test, verify RED, implement the smallest correction, verify GREEN, and re-run the reviewer.

- [ ] **Step 7: Run leak scans and record final branch state**

Use a generated canary only in the current process:

```powershell
$env:TUSHARE_TOKEN = "tushare-canary-" + ("Z" * 32)
rtk pytest tests/test_tushare_client.py tests/test_cli.py tests/test_repository_safety.py -q
Remove-Item Env:TUSHARE_TOKEN
rtk git grep -n -I -e "tushare-canary-" -e "TUSHARE_TOKEN=" -- .
rtk git status --short --branch
rtk git log --oneline origin/codex/mirofish-scenario-integration..HEAD
```

Expected: tests pass; grep finds no canary or stored Token assignment; worktree contains no live/runtime/build artifacts.

Do not create a release-acceptance-only commit. If review finds a defect, return to the owning Task 1-14, add a failing regression test, apply the smallest fix, run that task's GREEN gates, and use that task's explicit `git add` list and commit command. Then restart Task 15 from Step 1. If review finds no defect, leave the branch unchanged. Do not push, merge, release, or publish unless the active execution turn still has explicit user authorization for that action.

---

## Plan Self-Review Checklist

- Every approved source, limit, license, failure, hash, CLI, live-test, package, and documentation requirement maps to Tasks 1-15.
- Every implementation task begins with a failing test, names the RED command and expected failure, shows the minimum implementation interface, names the GREEN command, and ends with a small commit.
- All network tests use `httpx.MockTransport`; only Task 15 performs explicit opt-in live access.
- Module count remains six new production modules; shared logic stays inside the source module that owns it.
- Existing `analysis-v1`, Tencent/Sina quote checks, `EvidenceGate`, atomic writes, HTML report adapter, six-role coordinator, and MiroFish isolation are reused.
- No new runtime dependency, SDK, database, queue, DataFrame layer, provider registry, broker integration, account surface, or order surface is planned.
- Snapshot, input, evidence, and role hash names are consistent across tasks.
- Current personal Tushare and exchange licenses fail closed for external transmission.
- This slice intentionally leaves fundamentals, historical technical direction, news/policy interpretation, valuation, backtests, portfolio analytics, monitoring, alerts, and product UI for later approved specifications.
