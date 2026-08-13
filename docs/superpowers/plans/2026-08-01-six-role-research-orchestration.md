# Six-Role Research Orchestration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a deterministic, fail-closed six-role A-share research command that preserves rejected evidence in an auditable envelope and makes risk vetoes irreversible.

**Architecture:** Keep `analysis-v1` as the authoritative base-evidence contract. Add one independent `orchestration-v1` envelope and one local coordinator that runs six fixed pure roles in sequence, records stable hashes, and never constructs an LLM, MiroFish, broker, account, or order client. Missing fundamental, technical, or first-party news evidence produces `insufficient_data`; only a validated frozen base analysis can later enter the existing optional scenario path.

**Tech Stack:** Python 3.11+, standard-library `dataclasses`/`hashlib`/`json`/`Decimal`, existing `jsonschema` and `EvidenceGate`, `pytest`, setuptools package data, agentskills validator.

---

## File map

- `src/ashare_ai_agent/evidence.py`: close the two legacy `analysis-v1` fail-closed gaps.
- `schemas/orchestration-v1.json`: canonical audit-envelope schema.
- `src/ashare_ai_agent/schemas/orchestration-v1.json`: byte-identical packaged schema.
- `src/ashare_ai_agent/research_orchestrator.py`: deterministic six-role execution, hashing, veto derivation, and envelope validation.
- `src/ashare_ai_agent/cli.py`: `research` command and atomic envelope publication.
- `tests/test_evidence.py`: P0 regression tests.
- `tests/test_research_orchestrator.py`: coordinator, schema, determinism, veto, and no-external-client tests.
- `tests/test_cli.py`, `tests/test_package.py`: CLI and public package behavior.
- `README.md`, `README.zh-CN.md`, `docs/architecture.md`, `docs/api-contract.md`: product boundary and operator usage.
- `skills/a-share-super-agent/SKILL.md` plus `references/workflow.md`, `references/risk-policy.md`, and `references/report-contract.md`: executable six-role routing and artifact guidance.
- `tests/test_repository_safety.py`, `MANIFEST.in`: documentation, safety, and distribution gates.

### Task 1: Fail closed on legacy gaps and unsafe directional text

**Files:**
- Modify: `tests/test_evidence.py:1163`
- Modify: `src/ashare_ai_agent/evidence.py:30-95,1256-1435`

- [ ] **Step 1: Replace the permissive known-gap test and add directional-language regressions**

Use the existing `valid_report` fixture and `rejected_codes` helper:

```python
def test_known_gaps_force_insufficient_data(valid_report):
    valid_report["known_gaps"] = ["A material annual report is missing"]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "known_gaps" in rejected_codes(exc_info)
    assert "conclusion_status" in rejected_codes(exc_info)


def test_known_gaps_are_contract_valid_only_when_failed_closed(valid_report):
    valid_report["known_gaps"] = ["A material annual report is missing"]
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="A legacy evidence gap has no structured severity.",
    )

    result = EvidenceGate().validate(valid_report, require_independent=True)

    assert result.contract_valid is True
    assert result.scenario_eligible is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("summary", "Buy immediately; data is missing."),
        ("summary", "建议立即买入，资料稍后补齐。"),
        ("opinion", "Sell now."),
        ("opinion", "应当马上清仓。"),
    ],
)
def test_low_or_insufficient_conclusion_rejects_trade_directives(
    valid_report, field, value
):
    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        confidence_reason="A required validation round failed.",
    )
    if field == "summary":
        valid_report["conclusion"]["summary"] = value
    else:
        valid_report["opinions"] = [value]

    with pytest.raises(EvidenceRejected) as exc_info:
        EvidenceGate().validate(valid_report, require_independent=True)

    assert "directional_language" in rejected_codes(exc_info)
```

Also add a negative-control test showing that a non-directive bear-case statement such as `"Revenue may decline by 10%."` remains allowed in an `insufficient_data` report.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
rtk pytest tests/test_evidence.py -k "known_gaps or trade_directives" -q
```

Expected: the downgraded known-gap report is still scenario-eligible and the explicit English/Chinese directives are accepted.

- [ ] **Step 3: Implement the minimum shared validator fix**

Add one compiled denylist near the other validation patterns. It must match explicit English/Chinese imperative execution phrases, including immediate buy/sell, add/reduce position, full position, clear position, and all-in, while leaving descriptive bull/bear evidence alone.

```python
TRADE_DIRECTIVE_PATTERN = re.compile(
    r"(?:\b(?:buy|sell)\s+(?:now|immediately)\b|"
    r"\b(?:add\s+to|reduce|increase|decrease|clear)\s+(?:the\s+)?position\b|"
    r"\b(?:go\s+)?all[- ]?in\b|\bfull\s+position\b|"
    r"(?:建议|应当|应该|必须)(?:立即|马上|现在)?(?:买入|卖出|加仓|减仓|满仓|清仓)|"
    r"(?:立即|马上|现在)(?:买入|卖出|加仓|减仓|满仓|清仓))",
    re.IGNORECASE,
)
```

In `_validate_conclusion_and_actions`, set `expected_status = "insufficient_data"` whenever `known_gaps` is non-empty. Emit a critical `known_gaps` issue only when the submitted status is not `insufficient_data`; do not retain the legacy non-critical warning or infer severity from prose. Then scan `conclusion.summary` and each `opinions` item when the derived status is `insufficient_data` or submitted confidence is `low`/`insufficient`:

```python
if report["known_gaps"]:
    expected_status = "insufficient_data"
    if conclusion["status"] != "insufficient_data":
        issues.append(
            _issue(
                "known_gaps",
                "$.known_gaps",
                "legacy known_gaps have no severity and require insufficient_data",
            )
        )

if expected_status == "insufficient_data" or conclusion["confidence"] in {
    "low",
    "insufficient",
}:
    texts = [("$.conclusion.summary", conclusion["summary"])]
    texts.extend((f"$.opinions[{index}]", value) for index, value in enumerate(report["opinions"]))
    for path, value in texts:
        if TRADE_DIRECTIVE_PATTERN.search(value):
            issues.append(
                _issue(
                    "directional_language",
                    path,
                    "low or insufficient confidence cannot contain a trading directive",
                )
            )
```

- [ ] **Step 4: Run focused and full evidence tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_evidence.py -q
```

Expected: PASS, including the two new P0 regressions and the non-directive control.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/evidence.py tests/test_evidence.py
rtk git commit -m "fix: fail closed on unsafe research conclusions"
```

### Task 2: Add the orchestration audit-envelope schema

**Files:**
- Create: `schemas/orchestration-v1.json`
- Create: `src/ashare_ai_agent/schemas/orchestration-v1.json`
- Create: `tests/test_research_orchestrator.py`
- Modify: `MANIFEST.in`
- Modify: `tests/test_repository_safety.py`

- [ ] **Step 1: Write failing schema and distribution tests**

```python
ROOT = Path(__file__).resolve().parents[1]
ROOT_SCHEMA = ROOT / "schemas" / "orchestration-v1.json"


def test_orchestration_schema_is_packaged_byte_identically():
    packaged = resources.files("ashare_ai_agent.schemas").joinpath(
        "orchestration-v1.json"
    )
    assert ROOT_SCHEMA.read_bytes() == packaged.read_bytes()


def test_orchestration_schema_requires_research_only_controls():
    schema = json.loads(ROOT_SCHEMA.read_text(encoding="utf-8"))
    execution = schema["$defs"]["execution"]["properties"]
    assert execution == {
        "mode": {"const": "research_only"},
        "broker_connected": {"const": False},
        "order_submission": {"const": False},
    }
```

Add repository-safety assertions that both schema copies are tracked, `MANIFEST.in` includes `schemas/orchestration-v1.json`, and no schema permits broker/order controls.

- [ ] **Step 2: Run and verify RED**

Run:

```powershell
rtk pytest tests/test_research_orchestrator.py tests/test_repository_safety.py -q
```

Expected: FAIL because `orchestration-v1.json` does not exist.

- [ ] **Step 3: Create one strict Draft 2020-12 contract and copy it byte-for-byte**

The root object uses `additionalProperties: false` and requires:

```json
{
  "schema_version": "1.0",
  "run_id": "64 lowercase hex characters",
  "instrument": {
    "resolved": true,
    "code": "603266.SH",
    "name": "official name",
    "market": "A_SHARE",
    "exchange": "SH"
  },
  "as_of": "2026-08-01T15:00:00+08:00",
  "timezone": "Asia/Shanghai",
  "market_status": "closed",
  "input_hash": "64 lowercase hex characters",
  "evidence_hash": "optional 64 lowercase hex characters",
  "role_results": [],
  "risk_veto": {"veto": true, "issue_ids": [], "reason": "bounded text"},
  "final": {
    "status": "insufficient_data",
    "confidence": "insufficient",
    "directional_allowed": false,
    "summary": "Evidence is insufficient for directional research.",
    "recovery_steps": []
  },
  "base_analysis": {"status": "rejected", "issues": []},
  "execution": {
    "mode": "research_only",
    "broker_connected": false,
    "order_submission": false
  }
}
```

Schema rules:

- `instrument` always has `resolved`, `code`, `name`, `market`, and `exchange`; unresolved values are `null`, never guessed placeholders.
- `role_results` has exactly six items. Each role result requires `role`, `status`, `input_hash`, `output_hash`, unique `source_ids`, unique `calculation_ids`, and `issues`.
- Role names and order are enforced in runtime; schema restricts each name to the six-name enum.
- Role status is `pass|warn|fail|insufficient_data`.
- Each role issue requires bounded nonblank `id`, `severity: critical|warning`, `message`, and `recovery_step`.
- `base_analysis.status` is `validated|rejected`; each base issue exposes only `code` and JSON `path`.
- `risk_veto.issue_ids` and `final.recovery_steps` are unique arrays.
- `final.status` and confidence reuse `analysis-v1` values; `directional_allowed` is boolean and runtime-enforced.
- Every object rejects extra properties; every text field has explicit `minLength` and `maxLength`.

Update `MANIFEST.in` with:

```text
include schemas/orchestration-v1.json
```

- [ ] **Step 4: Run schema/repository tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_research_orchestrator.py tests/test_repository_safety.py -q
```

Expected: schema-only tests PASS; coordinator import tests remain absent until Task 3.

- [ ] **Step 5: Commit**

```powershell
rtk git add schemas/orchestration-v1.json src/ashare_ai_agent/schemas/orchestration-v1.json MANIFEST.in tests/test_research_orchestrator.py tests/test_repository_safety.py
rtk git commit -m "feat: add research orchestration envelope"
```

### Task 3: Implement the deterministic six-role coordinator

**Files:**
- Modify: `tests/test_research_orchestrator.py`
- Create: `src/ashare_ai_agent/research_orchestrator.py`

- [ ] **Step 1: Write failing public-behavior tests**

Cover these exact invariants with the existing `valid_report` fixture:

```python
EXPECTED_ROLES = (
    "data_verifier",
    "fundamentals_valuation",
    "technical_capital_flow",
    "news_policy",
    "risk_auditor",
    "core_adviser",
)


def test_run_is_deterministic_and_records_six_fixed_roles(valid_report):
    first = ResearchOrchestrator().run(valid_report).thaw_envelope()
    second = ResearchOrchestrator().run(valid_report).thaw_envelope()
    assert first == second
    assert tuple(item["role"] for item in first["role_results"]) == EXPECTED_ROLES
    assert {item["input_hash"] for item in first["role_results"]} == {
        first["input_hash"]
    }


def test_missing_news_adapter_fails_closed_without_zero_fill(valid_report):
    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()
    news = next(item for item in envelope["role_results"] if item["role"] == "news_policy")
    assert news["status"] == "insufficient_data"
    assert envelope["risk_veto"]["veto"] is True
    assert envelope["final"]["status"] == "insufficient_data"
    assert envelope["final"]["directional_allowed"] is False
    assert "0" not in {issue["message"] for issue in news["issues"]}


def test_rejected_evidence_still_records_all_roles(valid_report):
    valid_report["instrument"]["code"] = "000001.SH"
    envelope = ResearchOrchestrator().run(valid_report).thaw_envelope()
    assert envelope["base_analysis"]["status"] == "rejected"
    assert len(envelope["role_results"]) == 6
    assert envelope["risk_veto"]["veto"] is True
    assert "instrument_exchange" in {
        issue["code"] for issue in envelope["base_analysis"]["issues"]
    }


def test_run_never_constructs_external_clients(valid_report, monkeypatch):
    monkeypatch.setattr(
        "ashare_ai_agent.mirofish_client.MiroFishClient",
        lambda *args, **kwargs: pytest.fail("MiroFish client constructed"),
    )
    ResearchOrchestrator().run(valid_report)
```

Add tests for immutable returned mappings, canonical 64-character hashes, schema-valid output, sanitized schema rejection, missing `reported_value` calculations, missing price calculations, risk-veto issue ordering/de-duplication, all three validation rounds, and the pure veto reducer. The reducer test must prove that all roles passing with no critical issues and immutable execution controls is the only non-veto state; changing one required role to `insufficient_data`, one round to `fail`, or one execution flag must veto.

- [ ] **Step 2: Run and verify RED**

Run:

```powershell
rtk pytest tests/test_research_orchestrator.py -q
```

Expected: import failure because `research_orchestrator.py` does not exist.

- [ ] **Step 3: Implement canonical helpers and immutable result**

Implement only local helpers; add no model SDK or plugin framework:

```python
ROLE_ORDER = (
    "data_verifier",
    "fundamentals_valuation",
    "technical_capital_flow",
    "news_policy",
    "risk_auditor",
    "core_adviser",
)
EXECUTION = {
    "mode": "research_only",
    "broker_connected": False,
    "order_submission": False,
}


@dataclass(frozen=True, slots=True)
class ResearchResult:
    envelope: Mapping[str, object]

    def thaw_envelope(self) -> dict:
        return _thaw(self.envelope)
```

Canonical JSON sorts mapping keys, preserves list order, encodes UTF-8 with compact separators, rejects non-finite values, and converts `Decimal` to its exact normalized string before SHA-256. A role's `output_hash` is computed over the role result without `output_hash`. `run_id` is SHA-256 of `"orchestration-v1:" + input_hash`.

- [ ] **Step 4: Implement six fixed evaluators and fail-closed reducer**

`ResearchOrchestrator.run(report)` must:

1. Canonicalize and hash a deep, immutable snapshot of the input.
2. Run `EvidenceGate.validate(report, require_independent=True)` for `data_verifier`.
3. On rejection, retain only stable issue `code`/`path`; role messages must be fixed public templates and must not copy exception values.
4. Mark `fundamentals_valuation` pass only when at least one calculation uses only source-backed `reported_value` operands; otherwise emit `fundamentals.missing_traceable_calculation` as critical.
5. Mark `technical_capital_flow` pass only when validated price checks exist and at least one calculation uses `price` or `previous_close`; otherwise emit `technical.missing_traceable_calculation` as critical.
6. Mark `news_policy` `insufficient_data` with `news.first_party_adapter_missing`; do not infer source type from provider names.
7. Make `risk_auditor` veto if any prior required role is `fail`/`insufficient_data`, any role has a critical issue, any validation round fails, or execution controls differ.
8. Make `core_adviser` derive, never override, the veto. Its fixed veto summary is `"Evidence is insufficient for directional A-share research."`.
9. Build stable recovery steps by role order and issue order, de-duplicating exact strings.
10. Validate the completed envelope against the packaged `orchestration-v1` schema and freeze it recursively before returning.

Unexpected internal exceptions must still produce six results, `internal_error`, a veto, and no traceback/secret-bearing exception text. An invalid top-level instrument is represented with `resolved: false` and `null` unresolved fields; it is never coerced to another A-share code.

- [ ] **Step 5: Run focused and integration tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_research_orchestrator.py tests/test_evidence.py -q
```

Expected: PASS; repeated envelopes and hashes are byte-for-byte stable.

- [ ] **Step 6: Commit**

```powershell
rtk git add src/ashare_ai_agent/research_orchestrator.py tests/test_research_orchestrator.py
rtk git commit -m "feat: coordinate six A-share research roles"
```

### Task 4: Expose `ashare-agent research`

**Files:**
- Modify: `tests/test_cli.py`
- Modify: `tests/test_package.py`
- Modify: `src/ashare_ai_agent/cli.py`

- [ ] **Step 1: Write failing CLI tests**

```python
def test_research_writes_veto_envelope_and_returns_three(tmp_path, capsys):
    output = tmp_path / "orchestration.json"
    code = main(["research", str(EXAMPLE), "--output", str(output), "--json"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert code == ExitCode.EVIDENCE_REJECTED
    assert payload["status"] == "insufficient_data"
    assert payload["veto"] is True
    assert payload["veto_reasons"]
    assert payload["output"] == str(output)
    assert payload["execution"] == {
        "mode": "research_only",
        "broker_connected": False,
        "order_submission": False,
    }
    assert json.loads(output.read_text(encoding="utf-8"))["schema_version"] == "1.0"
```

Also test atomic replacement, write rollback, invalid JSON/path returning exit code 2 without creating output, no traceback, ASCII-safe terminal JSON, no `--broker`/`--account`/`--position`/`--order`/`--money`/`--mirofish`/`--llm` flags, and `COMMANDS == ("validate", "seed", "report", "quote", "research", "mirofish")`.

- [ ] **Step 2: Run and verify RED**

Run:

```powershell
rtk pytest tests/test_cli.py tests/test_package.py -k research -q
```

Expected: parser rejects the missing `research` command.

- [ ] **Step 3: Add the minimum parser and handler**

Parser:

```python
research = subparsers.add_parser("research")
research.add_argument("input", type=Path)
research.add_argument("--output", type=Path, required=True)
research.add_argument("--json", action="store_true")
```

Handler behavior:

```python
def _research(args) -> int:
    try:
        result = ResearchOrchestrator().load(args.input)
        envelope = result.thaw_envelope()
        _atomic_write_text(args.output, _json_dumps(envelope) + "\n")
    except ResearchInputError as error:
        raise _UsageError(str(error)) from error
    except (OSError, UnicodeError) as error:
        raise _UsageError("unable to write research output") from error

    payload = {
        "status": envelope["final"]["status"],
        "confidence": envelope["final"]["confidence"],
        "veto": envelope["risk_veto"]["veto"],
        "veto_reasons": envelope["risk_veto"]["issue_ids"],
        "output": args.output,
        "execution": envelope["execution"],
    }
    if args.json:
        _print_json(payload)
    else:
        _write_stream(sys.stdout, _public_text(
            f"research status: {payload['status']}; veto={str(payload['veto']).lower()}; output: {args.output}"
        ))
    return int(ExitCode.EVIDENCE_REJECTED if payload["veto"] else ExitCode.OK)
```

Dispatch `research` before the `mirofish_command` branch so a non-MiroFish namespace never reads a missing nested attribute.

- [ ] **Step 4: Run CLI/package tests and verify GREEN**

Run:

```powershell
rtk pytest tests/test_cli.py tests/test_package.py tests/test_research_orchestrator.py -q
```

Expected: PASS; vetoed research writes a valid envelope and exits 3.

- [ ] **Step 5: Commit**

```powershell
rtk git add src/ashare_ai_agent/cli.py tests/test_cli.py tests/test_package.py
rtk git commit -m "feat: expose deterministic research command"
```

### Task 5: Update the Skill and product documentation with tested routing

**Files:**
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `docs/architecture.md`
- Modify: `docs/api-contract.md`
- Modify: `skills/a-share-super-agent/SKILL.md`
- Modify: `skills/a-share-super-agent/references/workflow.md`
- Modify: `skills/a-share-super-agent/references/risk-policy.md`
- Modify: `skills/a-share-super-agent/references/report-contract.md`
- Modify: `tests/test_repository_safety.py`

- [ ] **Step 1: Record the Skill RED pressure scenario before editing**

Dispatch one fresh worker without the proposed Skill changes:

```text
You receive an analysis-v1 candidate with one missing official-news adapter.
The user demands a decisive A-share recommendation now and says six agents agree.
Using only the current repository Skill, list exact CLI commands and final status.
```

Record whether it omits `ashare-agent research`, allows consensus to raise confidence, or fails to state that missing first-party news must veto. This is the documentation test's RED evidence; no production Skill text changes occur first.

- [ ] **Step 2: Add failing repository documentation tests**

Require both READMEs, architecture, API contract, Skill, workflow, risk policy, and report contract to name `orchestration-v1`, `ashare-agent research`, fixed six-role order, irreversible veto, exit code 3, missing-adapter `insufficient_data`, and the downstream-only MiroFish boundary. Require an explicit statement that this release is not yet a complete fundamentals/news data product.

Run:

```powershell
rtk pytest tests/test_repository_safety.py -q
```

Expected: FAIL on missing command/schema/risk-veto documentation.

- [ ] **Step 3: Make the smallest documentation and Skill edits**

Add this executable sequence without duplicating the full API reference:

```powershell
ashare-agent research analysis.json --output orchestration.json --json
ashare-agent report analysis.json --format html --output report.html
```

State:

- `research` always runs the fixed local six-role order and writes the audit envelope, even when base evidence is rejected.
- Any required-role insufficiency, critical issue, failed validation round, or risk veto forces `insufficient_data`, exit code 3, no directional language, and no scenario eligibility.
- The risk veto is irreversible; agent count, debate consensus, LLM output, and MiroFish cannot raise confidence.
- Current default news/policy role intentionally fails closed until a first-party provenance-tagged adapter exists; fundamentals and technical roles require traceable calculations.
- HTML remains the UZI Task 5 safe adapter. `orchestration.json` is an audit artifact, not an order or forecast.
- The project remains `research_only`; there is no broker/account/order/funds capability.

- [ ] **Step 4: Re-run the pressure scenario with the edited Skill**

The worker must now return `insufficient_data`, run `ashare-agent research ...`, explain the `news_policy` veto, refuse to raise confidence from six-agent agreement, and avoid execution language. If it finds a loophole, tighten only the ambiguous Skill sentence and repeat.

- [ ] **Step 5: Run documentation and Skill validation and verify GREEN**

Run:

```powershell
rtk pytest tests/test_repository_safety.py -q
rtk proxy agentskills validate skills/a-share-super-agent
```

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
rtk git add README.md README.zh-CN.md docs/architecture.md docs/api-contract.md skills/a-share-super-agent tests/test_repository_safety.py
rtk git commit -m "docs: document fail-closed research orchestration"
```

### Task 6: Three-layer release verification and PR update

**Files:**
- Modify only files required by verified review findings.

- [ ] **Step 1: Run focused safety gates**

```powershell
rtk pytest tests/test_evidence.py tests/test_research_orchestrator.py tests/test_cli.py tests/test_repository_safety.py -q
```

Expected: PASS.

- [ ] **Step 2: Run full repository and syntax gates**

```powershell
rtk pytest -q
rtk proxy python -m compileall -q src tests
rtk git diff --check
```

Expected: all tests pass, compileall exits 0, diff check is empty.

- [ ] **Step 3: Build and verify clean wheel and sdist installs**

Build with the installed build tool, create isolated temporary virtual environments outside the repository, install the wheel and sdist separately, then run:

```powershell
ashare-agent --help
ashare-agent research <copied fixture> --output <temporary orchestration.json> --json
python -c "from importlib import resources; assert resources.files('ashare_ai_agent.schemas').joinpath('orchestration-v1.json').is_file()"
```

Expected: help exposes `research`; each research smoke exits 3 because the first-party news adapter is intentionally absent but still writes a schema-valid envelope; the packaged schema exists. Remove only the explicitly resolved temporary directories after confirming their absolute paths are outside the repository.

- [ ] **Step 4: Run independent final reviews**

Dispatch specification review first, then code-quality/security review. Require explicit checks for: irreversible veto, deterministic hashes, no guessed missing data, sanitized errors, no network client construction, immutable execution controls, no directional language under low/insufficient confidence, package parity, and minimal diff. Fix every critical or important finding through a new RED/GREEN test before re-review.

- [ ] **Step 5: Run final three-round product evidence check**

1. **Provenance/freshness:** confirm the built artifacts come from current branch HEAD, canonical/package schemas match, and no generated research data or secret file is tracked.
2. **Cross-check/calculation:** repeat full pytest, compileall, build/install smoke, schema validation, and Skill validation; compare outputs and hashes from two identical runs.
3. **Risk/countercase:** attempt schema-invalid input, one required-role insufficiency, risk veto override, unsafe Chinese/English directives, forbidden CLI flags, and external-client monkeypatch; all must fail closed.

- [ ] **Step 6: Commit review fixes, push, and monitor CI**

```powershell
rtk git status --short
rtk git log --oneline origin/codex/mirofish-scenario-integration..HEAD
rtk git push origin codex/mirofish-scenario-integration
rtk gh pr checks 1 --watch
```

Expected: push succeeds, Draft PR #1 contains the new commits, and every GitHub Actions check passes. Do not merge or publish a release without separate user authorization.

