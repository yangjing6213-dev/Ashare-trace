import io
import json
import os
import subprocess
import sysconfig
import threading
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import pytest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "603266.SH" / "analysis.json"


@pytest.fixture(scope="session")
def console_script_path():
    scripts_dir = Path(sysconfig.get_path("scripts")).resolve()
    candidates = [scripts_dir / "ashare-agent", scripts_dir / "ashare-agent.exe"]
    existing = [candidate.resolve() for candidate in candidates if candidate.is_file()]

    assert len(existing) == 1
    assert existing[0].parent == scripts_dir
    return existing[0]


@pytest.fixture
def console_script_sidecar_failure_bootstrap(tmp_path):
    bootstrap_dir = tmp_path / "console-bootstrap"
    bootstrap_dir.mkdir()
    (bootstrap_dir / "sitecustomize.py").write_text(
        """\
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

import ashare_ai_agent.cli as cli
from ashare_ai_agent.evidence import EvidenceGate
from ashare_ai_agent.mirofish_client import MiroFishUpstreamError
from ashare_ai_agent.scenario_contract import ScenarioIssue, ScenarioRejected


_original_evidence_gate_init = EvidenceGate.__init__


def _fixed_evidence_gate_init(self, *, now=None):
    fixed_now = datetime(
        2026, 7, 31, 23, 59, tzinfo=timezone(timedelta(hours=8))
    )
    _original_evidence_gate_init(self, now=now or (lambda: fixed_now))


EvidenceGate.__init__ = _fixed_evidence_gate_init


class FakeClient:
    def __init__(self, **kwargs):
        pass

    def health(self, *, timeout=None):
        return {"status": "ok", "service": "offline-test"}

    def generate_ontology(self, *args, **kwargs):
        secret = "sk-" + "proj-" + "A" * 24
        message = (
            "safe "
            + secret
            + " \\x1b[31mcontrolled\\x1b[0m\\x00\\x85 \u5408\u6cd5\U0001f600"
        )
        if os.environ["ASHARE_TEST_FAILURE_KIND"] == "upstream":
            raise MiroFishUpstreamError("upstream failure " + message)
        raise ScenarioRejected(
            [
                ScenarioIssue(
                    "fixture_rejected",
                    "$.scenario",
                    "scenario failure " + message,
                )
            ]
        )

    def close(self):
        Path(os.environ["ASHARE_TEST_CLOSED_SENTINEL"]).write_text(
            "closed", encoding="ascii"
        )


cli.MiroFishClient = FakeClient
""",
        encoding="utf-8",
    )
    return bootstrap_dir


def invoke(argv, capsys):
    from ashare_ai_agent.cli import main

    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def cli_quote_evidence(*, outage=False, conflict=False):
    from ashare_ai_agent.market_data import (
        ProviderQuoteFailure,
        QuoteEvidence,
        QuoteIssue,
        QuoteSnapshot,
    )

    shanghai = ZoneInfo("Asia/Shanghai")
    effective_at = datetime(2026, 8, 1, 15, 0, tzinfo=shanghai)
    retrieved_at = effective_at + timedelta(seconds=1)
    tencent = QuoteSnapshot(
        source_id="tencent_quote",
        provider="Tencent Finance",
        independent_group="tencent",
        url="https://qt.gtimg.cn/q=sh603266",
        code="603266.SH",
        name="天龙股份",
        exchange="SH",
        price=Decimal("22.31"),
        previous_close=Decimal("22.10"),
        effective_at=effective_at,
        retrieved_at=retrieved_at,
        trade_date=date(2026, 8, 1),
        source_status="ok",
        issues=(),
    )
    sina = QuoteSnapshot(
        source_id="sina_quote",
        provider="Sina Finance",
        independent_group="sina",
        url="https://hq.sinajs.cn/list=sh603266",
        code="603266.SH",
        name="天龙股份",
        exchange="SH",
        price=Decimal("22.32"),
        previous_close=Decimal("22.10"),
        effective_at=effective_at,
        retrieved_at=retrieved_at,
        trade_date=date(2026, 8, 1),
        source_status="ok",
        issues=(),
    )
    failures = ()
    observations = (tencent, sina)
    issues = ()
    status = "verified"
    if outage:
        observations = (tencent,)
        failures = (
            ProviderQuoteFailure(
                provider="Sina Finance",
                independent_group="sina",
                code="timeout",
                message="timeout sk-proj-abcdefghijklmnop",
            ),
        )
        issues = (
            QuoteIssue("provider_failure", "Sina Finance failed with timeout"),
            QuoteIssue(
                "independent_source_count",
                "exactly two successful quote sources are required",
            ),
        )
        status = "insufficient_data"
    elif conflict:
        issues = (
            QuoteIssue(
                "price_conflict", "relative quote price spread exceeds 0.5%"
            ),
        )
        status = "insufficient_data"
    return QuoteEvidence(
        status=status,
        code="603266.SH",
        exchange="SH",
        name="天龙股份",
        cutoff=datetime(2026, 8, 1, 15, 2, tzinfo=shanghai),
        timezone="Asia/Shanghai",
        observations=observations,
        failures=failures,
        price_relative_difference=Decimal("0.0004482294935006723442402510085"),
        previous_close_relative_difference=Decimal("0"),
        issues=issues,
        summary=(
            "Two independent quote sources passed factual evidence checks."
            if status == "verified"
            else "Quote evidence failed one or more critical verification gates."
        ),
    )


class FakeDataCollector:
    def __init__(self, *, source_status="ready", collection_status="insufficient_data"):
        from ashare_ai_agent.errors import ExitCode

        self.source_status = source_status
        self.collection_status = collection_status
        self.exit_code = (
            ExitCode.OK
            if collection_status == "complete"
            else ExitCode.EVIDENCE_REJECTED
        )
        self.closed = False
        self.collected = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.closed = True

    def source_check(self):
        from ashare_ai_agent.errors import ExitCode

        payload = {"status": self.source_status, "checks": [{"source": "tushare"}]}
        return SimpleNamespace(
            exit_code=ExitCode.OK,
            to_public_dict=lambda: payload,
        )

    def collect(self, code, as_of):
        self.collected = (code, as_of)
        snapshot = {
            "schema_version": "data-snapshot-v1",
            "snapshot_hash": "a" * 64,
            "collection_status": self.collection_status,
        }
        snapshot_result = SimpleNamespace(
            canonical_json=json.dumps(snapshot, separators=(",", ":")),
            snapshot_hash="a" * 64,
        )
        public = {
            "status": self.collection_status,
            "snapshot_hash": "a" * 64,
            "instrument": {"code": code, "exchange": code[-2:]},
            "as_of": as_of.isoformat(),
            "coverage": [{"dataset_id": "daily", "complete": False}],
            "conflicts": [],
            "gaps": [
                {
                    "gap_id": "daily.unavailable",
                    "code": "unavailable",
                    "recovery_step": "retry source",
                }
            ],
        }
        return SimpleNamespace(
            snapshot=snapshot_result,
            exit_code=self.exit_code,
            to_public_dict=lambda **kwargs: {
                **public,
                **(
                    {"output": kwargs["output"]}
                    if kwargs.get("output") is not None
                    else {}
                ),
            },
        )


def test_quote_json_returns_ascii_safe_research_only_evidence(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module

    result = cli_quote_evidence()
    monkeypatch.setattr(
        cli_module, "collect_quote_evidence", lambda code: result, raising=False
    )

    code, stdout, stderr = invoke(["quote", "603266.SH", "--json"], capsys)
    payload = json.loads(stdout)

    assert code == 0
    assert stderr == ""
    assert stdout.isascii()
    assert payload["status"] == "verified"
    assert payload["research_only"] is True
    assert payload["code"] == "603266.SH"
    assert payload["cutoff"] == "2026-08-01T15:02:00+08:00"
    assert payload["timezone"] == "Asia/Shanghai"
    assert {item["provider"] for item in payload["observations"]} == {
        "Tencent Finance",
        "Sina Finance",
    }
    for prohibited in ("buy", "sell", "recommendation", "target price"):
        assert prohibited not in stdout.casefold()


@pytest.mark.parametrize("result", [cli_quote_evidence(conflict=True), cli_quote_evidence(outage=True)])
def test_quote_conflict_or_outage_returns_insufficient_exit_and_safe_diagnostics(
    monkeypatch, capsys, result
):
    import ashare_ai_agent.cli as cli_module

    monkeypatch.setattr(
        cli_module, "collect_quote_evidence", lambda code: result, raising=False
    )

    code, stdout, stderr = invoke(["quote", "603266.SH", "--json"], capsys)

    assert code == 3
    assert json.loads(stdout)["status"] == "insufficient_data"
    assert "quote evidence insufficient_data" in stderr.casefold()
    assert "sk-proj-abcdefghijklmnop" not in stdout
    assert "sk-proj-abcdefghijklmnop" not in stderr
    assert "traceback" not in stderr.casefold()


def test_quote_human_output_is_short_and_factual(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module

    monkeypatch.setattr(
        cli_module,
        "collect_quote_evidence",
        lambda code: cli_quote_evidence(),
        raising=False,
    )

    code, stdout, stderr = invoke(["quote", "603266.SH"], capsys)

    assert code == 0
    assert stderr == ""
    assert stdout.count("\n") == 1
    assert "603266.SH" in stdout
    assert "verified" in stdout
    assert "research_only" in stdout


def test_quote_rejects_ambiguous_identity_before_network(capsys):
    code, stdout, stderr = invoke(["quote", "603266.sh", "--json"], capsys)

    assert code == 2
    assert stdout == ""
    assert "unsupported or ambiguous a-share stock code" in stderr.casefold()
    assert "traceback" not in stderr.casefold()


def test_source_check_prints_bounded_readiness_without_token(monkeypatch, capsys):
    from ashare_ai_agent.cli import main

    canary = "tushare-canary-" + "C" * 32
    monkeypatch.setenv("TUSHARE_TOKEN", canary)
    collector = FakeDataCollector(source_status="ready")

    code = main(
        ["source-check", "--json"],
        collector_factory=lambda: collector,
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert code == 0
    assert payload["status"] == "ready"
    assert canary not in captured.out
    assert canary not in captured.err
    assert collector.closed is True


def test_collect_writes_snapshot_atomically_and_returns_hash(tmp_path, capsys):
    from ashare_ai_agent.cli import main

    output = tmp_path / "snapshot.json"
    collector = FakeDataCollector(collection_status="insufficient_data")

    code = main(
        [
            "collect",
            "603266.SH",
            "--as-of",
            "2026-08-01",
            "--output",
            str(output),
            "--json",
        ],
        collector_factory=lambda: collector,
    )
    payload = json.loads(capsys.readouterr().out)

    assert code == 3
    assert payload["status"] == "insufficient_data"
    assert payload["snapshot_hash"] == "a" * 64
    assert payload["gaps"][0]["recovery_step"] == "retry source"
    assert json.loads(output.read_text(encoding="utf-8"))["schema_version"] == (
        "data-snapshot-v1"
    )
    assert collector.collected == ("603266.SH", date(2026, 8, 1))
    assert collector.closed is True


def test_collect_rejects_future_as_of_before_collector_construction(tmp_path, capsys):
    from ashare_ai_agent.cli import main

    accessed = False

    def factory():
        nonlocal accessed
        accessed = True
        raise AssertionError("collector constructed")

    code = main(
        [
            "collect",
            "603266.SH",
            "--as-of",
            "2099-01-01",
            "--output",
            str(tmp_path / "snapshot.json"),
        ],
        collector_factory=factory,
    )
    captured = capsys.readouterr()

    assert code == 2
    assert accessed is False
    assert captured.out == ""
    assert "future" in captured.err.casefold()


def test_collect_rejects_ambiguous_code_before_collector_construction(
    tmp_path, capsys
):
    from ashare_ai_agent.cli import main

    accessed = False

    def factory():
        nonlocal accessed
        accessed = True
        raise AssertionError("collector constructed")

    code = main(
        [
            "collect",
            "603266.sh",
            "--output",
            str(tmp_path / "snapshot.json"),
        ],
        collector_factory=factory,
    )

    assert code == 2
    assert accessed is False
    assert "ambiguous" in capsys.readouterr().err.casefold()


def test_collect_defaults_as_of_to_current_shanghai_date(tmp_path, capsys):
    from ashare_ai_agent.cli import main

    collector = FakeDataCollector(collection_status="complete")
    expected = datetime.now(ZoneInfo("Asia/Shanghai")).date()

    code = main(
        [
            "collect",
            "603266.SH",
            "--output",
            str(tmp_path / "snapshot.json"),
        ],
        collector_factory=lambda: collector,
    )

    assert code == 0
    assert collector.collected == ("603266.SH", expected)
    assert capsys.readouterr().err == ""


def test_research_writes_veto_envelope_and_returns_three(
    valid_report, tmp_path, capsys
):
    input_path = tmp_path / "analysis.json"
    output_path = tmp_path / "orchestration.json"
    input_path.write_text(json.dumps(valid_report), encoding="utf-8")

    code, stdout, stderr = invoke(
        [
            "research",
            str(input_path),
            "--output",
            str(output_path),
            "--json",
        ],
        capsys,
    )
    payload = json.loads(stdout)
    envelope = json.loads(output_path.read_text(encoding="utf-8"))

    assert code == 3
    assert payload["status"] == "insufficient_data"
    assert payload["confidence"] == "insufficient"
    assert payload["veto"] is True
    assert payload["veto_reasons"]
    assert payload["output"] == str(output_path)
    assert payload["execution"] == {
        "mode": "research_only",
        "broker_connected": False,
        "order_submission": False,
    }
    assert envelope["schema_version"] == "1.0"
    assert envelope["risk_veto"]["veto"] is True
    assert "research result vetoed" in stderr.casefold()


def test_research_invalid_json_is_usage_error_without_output(tmp_path, capsys):
    input_path = tmp_path / "invalid.json"
    output_path = tmp_path / "orchestration.json"
    input_path.write_text("{invalid", encoding="utf-8")

    code, stdout, stderr = invoke(
        ["research", str(input_path), "--output", str(output_path), "--json"],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert not output_path.exists()
    assert "invalid research json" in stderr.casefold()
    assert "traceback" not in stderr.casefold()


@pytest.mark.parametrize(
    "forbidden_args",
    [
        ["--broker", "fixture"],
        ["--account", "fixture"],
        ["--position", "100"],
        ["--order", "buy"],
        ["--money", "1000"],
        ["--mirofish"],
        ["--llm"],
    ],
)
def test_research_rejects_external_and_execution_flags(
    valid_report, tmp_path, capsys, forbidden_args
):
    input_path = tmp_path / "analysis.json"
    output_path = tmp_path / "orchestration.json"
    input_path.write_text(json.dumps(valid_report), encoding="utf-8")

    code, stdout, stderr = invoke(
        [
            "research",
            str(input_path),
            "--output",
            str(output_path),
            *forbidden_args,
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert not output_path.exists()
    assert "unrecognized arguments" in stderr.casefold()


@pytest.mark.parametrize(
    "forbidden_args",
    [
        ["--provider-url", "https://evil.invalid"],
        ["--broker", "fixture"],
        ["--order", "buy"],
    ],
)
def test_quote_rejects_provider_and_execution_flags_before_collection(
    monkeypatch, capsys, forbidden_args
):
    import ashare_ai_agent.cli as cli_module

    called = False

    def collector(code):
        nonlocal called
        called = True
        return cli_quote_evidence()

    monkeypatch.setattr(cli_module, "collect_quote_evidence", collector, raising=False)

    code, stdout, stderr = invoke(
        ["quote", "603266.SH", *forbidden_args, "--json"], capsys
    )

    assert code == 2
    assert stdout == ""
    assert "error:" in stderr.casefold()
    assert called is False


def independent_example(tmp_path):
    fixture = ROOT / "tests" / "fixtures" / "analysis_valid.json"
    report = json.loads(fixture.read_text(encoding="utf-8"))
    path = tmp_path / "independent-analysis.json"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return path


def high_precision_example(tmp_path):
    price = Decimal("10.123456789012345678901234567890123456789")
    with localcontext() as context:
        context.prec = 80
        expected = price * Decimal(100)
    fixture = ROOT / "tests" / "fixtures" / "analysis_valid.json"
    contents = fixture.read_text(encoding="utf-8")
    contents = contents.replace('"price": 10.0', f'"price": {price}')
    contents = contents.replace('"value": 10.0', f'"value": {price}')
    contents = contents.replace('"expected": 1000.0', f'"expected": {expected}')
    path = tmp_path / "high-precision-analysis.json"
    path.write_text(contents, encoding="utf-8")
    return path, price, expected


def test_validate_json_accepts_contract_valid_illustrative_fixture(capsys):
    code, stdout, stderr = invoke(["validate", str(EXAMPLE), "--json"], capsys)

    assert code == 0
    assert stderr == ""
    assert stdout.count("\n") == 1
    payload = json.loads(stdout)
    assert payload["contract_valid"] is True
    assert payload["scenario_eligible"] is False
    assert payload["recalculated"]["illustrative_market_cap"] == 4471699996.05
    assert [warning["code"] for warning in payload["warnings"]] == [
        "validation_round_warning",
        "independent_verification",
    ]


def test_validate_require_independent_refuses_fixture_without_stdout(capsys):
    code, stdout, stderr = invoke(
        ["validate", str(EXAMPLE), "--require-independent", "--json"], capsys
    )

    assert code == 3
    assert stdout == ""
    assert "not independently verified" in stderr.casefold()
    assert "traceback" not in stderr.casefold()


def test_validate_json_preserves_high_precision_decimal(tmp_path, capsys):
    evidence, _, expected = high_precision_example(tmp_path)

    code, stdout, stderr = invoke(["validate", str(evidence), "--json"], capsys)

    assert code == 0, stderr
    assert stderr == ""
    payload = json.loads(stdout, parse_float=Decimal)
    assert payload["recalculated"]["market_cap_demo"] == expected


def test_strict_json_serializer_emits_extreme_finite_decimal_exactly():
    from ashare_ai_agent.cli import _json_dumps

    extreme = Decimal("1" + "0" * 400 + ".12345678901234567890123456789")

    encoded = _json_dumps({"value": extreme})

    assert json.loads(encoded, parse_float=Decimal)["value"] == extreme


def test_strict_json_serializer_ascii_escapes_unicode_keys_strings_and_paths():
    from ashare_ai_agent.cli import _json_dumps

    value = {
        "键😀": "雪😀",
        "path": Path("目录") / "报告😀.html",
        "precise": Decimal("0.12345678901234567890123456789"),
    }

    encoded = _json_dumps(value)

    assert encoded.isascii()
    assert json.loads(encoded, parse_float=Decimal) == {
        "键😀": "雪😀",
        "path": str(Path("目录") / "报告😀.html"),
        "precise": Decimal("0.12345678901234567890123456789"),
    }


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), float("inf"), object()])
def test_strict_json_serializer_rejects_nonfinite_and_unknown_values(value):
    from ashare_ai_agent.cli import _UsageError, _json_dumps

    with pytest.raises(_UsageError) as exc_info:
        _json_dumps({"value": value})

    assert exc_info.value.exit_code == 2


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["unknown"],
        ["validate"],
        ["mirofish", "run", str(EXAMPLE), "--max-rounds", "0"],
        ["mirofish", "run", str(EXAMPLE), "--max-rounds", "21"],
        ["mirofish", "run", str(EXAMPLE), "--timeout-seconds", "0"],
        ["mirofish", "run", str(EXAMPLE), "--timeout-seconds", "nan"],
        ["mirofish", "run", str(EXAMPLE), "--timeout-seconds", "1801"],
    ],
)
def test_argument_errors_return_two_instead_of_raising(argv, capsys):
    code, stdout, stderr = invoke(argv, capsys)

    assert code == 2
    assert stdout == ""
    assert stderr


def test_argument_error_strips_controls_and_redacts_interleaved_secret(capsys):
    malicious = "--bad=\x1b[31msk-proj-ab\x1b[0m\x00\x85cdef"

    code, stdout, stderr = invoke(["validate", str(EXAMPLE), malicious], capsys)

    assert code == 2
    assert stdout == ""
    assert "usage: ashare-agent" in stderr
    assert "unrecognized arguments:" in stderr
    assert "[REDACTED]" in stderr
    assert "sk-proj-abcdef" not in stderr
    assert "\x1b" not in stderr
    assert "\x00" not in stderr and "\x85" not in stderr
    assert not any(ord(char) < 32 and char != "\n" for char in stderr)
    assert not any(0x7F <= ord(char) <= 0x9F for char in stderr)


def test_argument_error_removes_user_linefeeds_before_redaction(capsys):
    malicious = "--bad=sk-\nproj-abcdef"

    code, stdout, stderr = invoke(["validate", str(EXAMPLE), malicious], capsys)

    assert code == 2
    assert stdout == ""
    lines = stderr.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("usage: ashare-agent")
    assert lines[1].startswith("ashare-agent: error: unrecognized arguments:")
    assert "[REDACTED]" in lines[1]
    assert "proj-abcdef" not in stderr


def test_help_returns_zero(capsys):
    code, stdout, stderr = invoke(["--help"], capsys)

    assert code == 0
    assert "usage:" in stdout
    assert stderr == ""


def test_seed_writes_markdown_for_non_independent_fixture(tmp_path, capsys):
    output = tmp_path / "nested" / "build_seed.markdown"

    code, stdout, stderr = invoke(
        ["seed", str(EXAMPLE), "--output", str(output), "--json"], capsys
    )

    assert code == 0
    assert stderr == ""
    payload = json.loads(stdout)
    assert payload["output"] == str(output)
    assert len(payload["evidence_hash"]) == 64
    assert payload["not_independently_verified"] is True
    assert output.is_file()
    markdown = output.read_text(encoding="utf-8")
    assert payload["evidence_hash"] in markdown
    assert "Synthetic scenario seed" in markdown


def test_seed_io_failure_returns_public_usage_error(tmp_path, capsys):
    blocking_file = tmp_path / "blocking-file"
    blocking_file.write_text("block", encoding="utf-8")

    code, stdout, stderr = invoke(
        [
            "seed",
            str(EXAMPLE),
            "--output",
            str(blocking_file / "build_seed.markdown"),
            "--json",
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert "unable to write seed" in stderr.casefold()
    assert "traceback" not in stderr.casefold()


def test_seed_atomic_write_failure_preserves_existing_output_and_cleans_temp(
    tmp_path, monkeypatch, capsys
):
    import tempfile

    import ashare_ai_agent.cli as cli_module

    real_named_temporary_file = tempfile.NamedTemporaryFile
    created_paths = []

    class FailingTemporary:
        def __init__(self, *args, **kwargs):
            self._handle = real_named_temporary_file(*args, **kwargs)
            self.name = self._handle.name

        def __enter__(self):
            created_paths.append(Path(self.name))
            return self

        def write(self, value):
            raise OSError("injected seed write failure")

        def __exit__(self, *args):
            self._handle.close()

    monkeypatch.setattr(
        cli_module, "NamedTemporaryFile", FailingTemporary, raising=False
    )
    output = tmp_path / "build_seed.markdown"
    output.write_text("existing seed", encoding="utf-8")

    code, stdout, stderr = invoke(
        ["seed", str(EXAMPLE), "--output", str(output), "--json"], capsys
    )

    assert code == 2
    assert stdout == ""
    assert "unable to write seed" in stderr.casefold()
    assert output.read_text(encoding="utf-8") == "existing seed"
    assert created_paths
    assert all(not path.exists() for path in created_paths)


def test_report_writes_validated_offline_html(tmp_path, capsys):
    from ashare_ai_agent.report import validate_html

    output = tmp_path / "nested" / "analysis.html"

    code, stdout, stderr = invoke(
        [
            "report",
            str(EXAMPLE),
            "--format",
            "html",
            "--output",
            str(output),
        ],
        capsys,
    )

    assert code == 0
    assert stdout == f"report written: {output}\n"
    assert stderr == ""
    assert validate_html(output) == output
    html = output.read_text(encoding="utf-8")
    assert "603266.SH" in html
    assert "天龙股份" in html
    assert "固定示例、非实时行情、非预测" in html
    assert "不得交易使用" in html


def test_health_json_closes_client(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module

    instances = []

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.closed = False
            instances.append(self)

        def health(self):
            return {"status": "ok", "service": "fixture-mirofish"}

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli_module, "MiroFishClient", FakeClient)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "health",
            "--base-url",
            "https://mirofish.invalid",
            "--allow-remote",
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert json.loads(stdout) == {
        "liveness": {"status": "ready", "service": "fixture-mirofish"},
        "configuration_readiness": {
            "status": "not_checked",
            "reason": "config_file_not_supplied",
            "provider_connectivity_verified": False,
        },
        "simulation_readiness": {
            "status": "not_checked",
            "reason": "project_id_and_simulation_id_not_supplied",
        },
    }
    assert stderr == ""
    assert instances[0].kwargs == {
        "base_url": "https://mirofish.invalid",
        "allow_remote": True,
    }
    assert instances[0].closed is True


@pytest.mark.parametrize(
    "single_id",
    [
        ("--project-id", "proj-1"),
        ("--simulation-id", "sim-1"),
    ],
)
def test_health_with_only_one_simulation_identifier_stays_not_checked(
    monkeypatch, capsys, single_id
):
    import ashare_ai_agent.cli as cli_module

    class LiveClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            return {"status": "ok", "service": "fixture-mirofish"}

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", LiveClient)

    code, stdout, stderr = invoke(
        ["mirofish", "health", *single_id, "--json"], capsys
    )

    assert code == 0
    assert stderr == ""
    assert json.loads(stdout)["simulation_readiness"] == {
        "status": "not_checked",
        "reason": "project_id_and_simulation_id_required_together",
    }


def test_health_failure_still_closes_client(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishNetworkError

    instances = []

    class FailingClient:
        def __init__(self, **kwargs):
            self.closed = False
            instances.append(self)

        def health(self):
            raise MiroFishNetworkError("fixture endpoint unavailable")

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli_module, "MiroFishClient", FailingClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 4
    assert stdout == ""
    assert "fixture endpoint unavailable" in stderr
    assert instances[0].closed is True


def test_health_json_whitelists_and_cleans_public_fields(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module

    instances = []

    class ControlledHealthClient:
        def __init__(self, **kwargs):
            self.closed = False
            instances.append(self)

        def health(self):
            return {
                "status": "\x1b[32mok\x1b[0m",
                "service": "\x1b[31mfixture\x1b[0m\x00\x85\n  service",
                "extra": "must not be public",
            }

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli_module, "MiroFishClient", ControlledHealthClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 0
    assert stderr == ""
    assert json.loads(stdout)["liveness"] == {
        "status": "ready",
        "service": "fixture service",
    }
    assert json.loads(stdout)["configuration_readiness"]["status"] == "not_checked"
    assert instances[0].closed is True


def test_health_human_output_has_no_terminal_controls(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module

    class ControlledHealthClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            return {
                "status": "ok",
                "service": "\x1b[31mfixture\x1b[0m\x00\x85\n service",
            }

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", ControlledHealthClient)

    code, stdout, stderr = invoke(["mirofish", "health"], capsys)

    assert code == 0
    assert stdout == (
        "MiroFish readiness: liveness=ready; configuration=not_checked; "
        "simulation=not_checked\n"
    )
    assert stderr == ""
    assert "\x1b" not in stdout
    assert not any(ord(char) < 32 and char != "\n" for char in stdout)
    assert not any(0x7F <= ord(char) <= 0x9F for char in stdout)


def test_health_reports_config_presence_and_ready_simulation(
    monkeypatch, tmp_path, capsys
):
    import ashare_ai_agent.cli as cli_module

    config = tmp_path / ".env"
    config.write_text(
        "FLASK_HOST=127.0.0.1\n"
        "FLASK_PORT=5001\n"
        "LLM_API_KEY=provider-secret\n"
        "LLM_BASE_URL=https://api.example.test/v1\n"
        "LLM_MODEL_NAME=model-name\n"
        "ZEP_API_KEY=zep-secret\n",
        encoding="utf-8",
    )

    class ReadyClient:
        def __init__(self, **kwargs):
            self.closed = False

        def health(self):
            return {"status": "ok", "service": "fixture-mirofish"}

        def run_status(self, simulation_id):
            assert simulation_id == "sim-1"
            return {"runner_status": "stopped"}

        def graph_project(self, project_id):
            assert project_id == "proj-1"
            return {
                "project_id": project_id,
                "status": "graph_completed",
                "graph_id": "graph-1",
                "zep_batch_id": "batch-1",
            }

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli_module, "MiroFishClient", ReadyClient)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "health",
            "--config-file",
            str(config),
            "--project-id",
            "proj-1",
            "--simulation-id",
            "sim-1",
            "--json",
        ],
        capsys,
    )
    payload = json.loads(stdout)

    assert code == 0
    assert stderr == ""
    assert payload["configuration_readiness"]["status"] == "ready_presence_only"
    assert payload["configuration_readiness"]["provider_connectivity_verified"] is False
    assert payload["simulation_readiness"]["status"] == "ready"
    assert "provider-secret" not in stdout
    assert "zep-secret" not in stdout


def test_health_unsafe_config_returns_nonzero_without_mislabeling_liveness(
    monkeypatch, tmp_path, capsys
):
    import ashare_ai_agent.cli as cli_module

    config = tmp_path / ".env"
    config.write_text(
        "FLASK_HOST=0.0.0.0\n"
        "FLASK_PORT=5001\n"
        "LLM_API_KEY=replace_me\n"
        "LLM_BASE_URL=http://api.example.test/v1\n"
        "LLM_MODEL_NAME=model-name\n"
        "ZEP_API_KEY=replace_me\n",
        encoding="utf-8",
    )

    class LiveClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            return {"status": "ok", "service": "fixture-mirofish"}

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", LiveClient)

    code, stdout, stderr = invoke(
        ["mirofish", "health", "--config-file", str(config), "--json"], capsys
    )
    payload = json.loads(stdout)

    assert code == 2
    assert stderr == ""
    assert payload["liveness"]["status"] == "ready"
    assert payload["configuration_readiness"]["status"] == "not_ready"
    assert payload["configuration_readiness"]["provider_connectivity_verified"] is False
    assert "replace_me" not in stdout


def test_public_errors_strip_terminal_controls_and_redact_secrets(
    monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    class ControlledErrorClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            raise MiroFishUpstreamError(
                "\x1b[31mfailed\x1b[0m\x00\x85\n"
                "sk-proj-abcdefghijklmnop more"
            )

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", ControlledErrorClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 5
    assert stdout == ""
    assert "failed" in stderr and "more" in stderr and "[REDACTED]" in stderr
    assert "sk-proj-abcdefghijklmnop" not in stderr
    assert "\x1b" not in stderr
    assert not any(ord(char) < 32 and char != "\n" for char in stderr)
    assert not any(0x7F <= ord(char) <= 0x9F for char in stderr)


def test_public_error_cleans_before_traceback_truncation_and_secret_redaction(
    monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    class InterleavedErrorClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            raise MiroFishUpstreamError(
                "safe sk-proj-ab\x1b[31mcdef\x1b[0m "
                "tr\x1b[32mace\x1b[0mback hidden-payload"
            )

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", InterleavedErrorClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 5
    assert stdout == ""
    assert "safe" in stderr and "[REDACTED]" in stderr
    assert "abcdef" not in stderr
    assert "traceback" not in stderr.casefold()
    assert "hidden-payload" not in stderr
    assert "\x1b" not in stderr


def test_public_error_removes_c1_csi_before_matching_security_markers(
    monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    class C1ErrorClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            raise MiroFishUpstreamError(
                "safe sk-proj-ab\x9b31;1mcdef "
                "tr\x9b31;1maceback hidden-payload"
            )

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", C1ErrorClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 5
    assert stdout == ""
    assert "safe" in stderr and "[REDACTED]" in stderr
    assert "cdef" not in stderr
    assert "traceback" not in stderr.casefold()
    assert "hidden-payload" not in stderr
    assert "\x9b" not in stderr


@pytest.mark.parametrize("interleaving", ["\x1b\\", "\x1bE", "\x1b]"])
def test_public_error_removes_standalone_and_unterminated_escapes_before_security_checks(
    interleaving, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    class EscapeErrorClient:
        def __init__(self, **kwargs):
            pass

        def health(self):
            raise MiroFishUpstreamError(
                f"safe sk-proj-ab{interleaving}cdef "
                f"tr{interleaving}aceback hidden-payload"
            )

        def close(self):
            pass

    monkeypatch.setattr(cli_module, "MiroFishClient", EscapeErrorClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 5
    assert stdout == ""
    assert "safe" in stderr and "[REDACTED]" in stderr
    assert "cdef" not in stderr
    assert "aceback" not in stderr.casefold()
    assert "hidden-payload" not in stderr
    assert interleaving not in stderr


@pytest.mark.parametrize("interleaving", ["\x1b7", "\x1bc", "\x1b(B"])
def test_public_error_removes_iso2022_escape_before_traceback_truncation(
    interleaving,
):
    from ashare_ai_agent.cli import _public_error
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    message = _public_error(
        MiroFishUpstreamError(
            f"safe tr{interleaving}aceback hidden-payload"
        )
    )

    assert "safe" in message
    assert "aceback" not in message.casefold()
    assert "hidden-payload" not in message
    assert interleaving not in message


def test_public_error_removes_iso2022_escape_before_github_secret_redaction():
    from ashare_ai_agent.cli import _public_error
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    message = _public_error(
        MiroFishUpstreamError("safe github_\x1b7pat_abcdef visible")
    )

    assert "safe" in message and "visible" in message
    assert "[REDACTED]" in message
    assert "github_" not in message and "pat_abcdef" not in message
    assert "\x1b7" not in message


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[31m",
        "\x9b31m",
        "\x1b]osc-payload\x07",
        "\x9dosc-payload\x9c",
        "\x1bPdcs-payload\x1b\\",
        "\x90dcs-payload\x9c",
        "\x1bXsos-payload\x1b\\",
        "\x98sos-payload\x9c",
        "\x1b^pm-payload\x1b\\",
        "\x9epm-payload\x9c",
        "\x1b_apc-payload\x1b\\",
        "\x9fapc-payload\x9c",
    ],
)
def test_public_text_removes_7bit_and_c1_terminal_sequences(sequence):
    from ashare_ai_agent.cli import _public_text

    assert _public_text(f"before {sequence} after") == "before after"


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[31;",
        "\x9b31;",
        "\x1b]osc-payload",
        "\x9dosc-payload",
        "\x1bPdcs-payload",
        "\x90dcs-payload",
        "\x1bXsos-payload",
        "\x98sos-payload",
        "\x1b^pm-payload",
        "\x9epm-payload",
        "\x1b_apc-payload",
        "\x9fapc-payload",
    ],
)
def test_public_text_consumes_unterminated_terminal_sequence_tail(sequence):
    from ashare_ai_agent.cli import _public_text

    assert _public_text(f"before {sequence}") == "before"


@pytest.mark.parametrize("sequence", ["\x1b\\", "\x9c", "\x1bE", "\x85"])
def test_public_text_removes_standalone_7bit_and_c1_controls(sequence):
    from ashare_ai_agent.cli import _public_text

    assert _public_text(f"before {sequence} after") == "before after"


def test_run_dry_writes_base_artifacts_without_constructing_client(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module

    def forbidden_client(**kwargs):
        raise AssertionError("dry-run constructed a network client")

    monkeypatch.setattr(cli_module, "MiroFishClient", forbidden_client)
    output_dir = tmp_path / "dry"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert stderr == ""
    payload = json.loads(stdout)
    assert payload["status"] == "not_requested"
    assert Path(payload["manifest_path"]).is_file()
    assert Path(payload["analysis_path"]).is_file()
    assert Path(payload["report_path"]).is_file()
    assert (output_dir / "scenario-seed.md").is_file()
    analysis = json.loads(Path(payload["analysis_path"]).read_text(encoding="utf-8"))
    assert analysis["calculations"][0]["expected"] == 4471699996.05
    assert isinstance(analysis["calculations"][0]["expected"], float)
    assert "scenario" not in analysis


def test_run_analysis_preserves_high_precision_and_revalidates(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.evidence import EvidenceGate

    evidence, price, expected = high_precision_example(tmp_path)

    def forbidden_client(**kwargs):
        raise AssertionError("dry-run constructed a network client")

    monkeypatch.setattr(cli_module, "MiroFishClient", forbidden_client)
    output_dir = tmp_path / "high-precision-run"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(evidence),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert stderr == ""
    analysis_path = Path(json.loads(stdout)["analysis_path"])
    analysis = json.loads(analysis_path.read_text(encoding="utf-8"), parse_float=Decimal)
    assert analysis["price_checks"][0]["price"] == price
    assert analysis["calculations"][0]["expected"] == expected
    assert EvidenceGate().load(
        analysis_path, require_independent=True
    ).contract_valid is True


def test_require_scenario_requires_execute_before_client(tmp_path, monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module

    def forbidden_client(**kwargs):
        raise AssertionError("require-scenario constructed a client without execute")

    monkeypatch.setattr(cli_module, "MiroFishClient", forbidden_client)
    output_dir = tmp_path / "require-without-execute"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--require-scenario",
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert "--require-scenario requires --execute" in stderr
    assert not output_dir.exists()


def test_execute_requires_explicit_external_data_confirmation_before_client(
    monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module

    def forbidden_client(**kwargs):
        raise AssertionError("client constructed before confirmation")

    monkeypatch.setattr(cli_module, "MiroFishClient", forbidden_client)

    code, stdout, stderr = invoke(
        ["mirofish", "run", str(EXAMPLE), "--execute", "--json"], capsys
    )

    assert code == 2
    assert stdout == ""
    lowered = stderr.casefold()
    assert "persist" in lowered
    assert "upload" in lowered
    assert "llm/zep" in lowered
    assert "traceback" not in lowered


def test_confirmation_option_cannot_be_abbreviated_before_client(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module

    def forbidden_client(**kwargs):
        raise AssertionError("abbreviated confirmation constructed a client")

    monkeypatch.setattr(cli_module, "MiroFishClient", forbidden_client)
    output_dir = tmp_path / "abbreviated-confirmation"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--execute",
            "--confirm",
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert "unrecognized arguments: --confirm" in stderr
    assert not output_dir.exists()


def test_execute_refuses_illustrative_fixture_before_client(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module

    def forbidden_client(**kwargs):
        raise AssertionError("client constructed before independent gate")

    monkeypatch.setattr(cli_module, "MiroFishClient", forbidden_client)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--execute",
            "--confirm-external-data",
            "--output-dir",
            str(tmp_path / "refused"),
            "--json",
        ],
        capsys,
    )

    assert code == 3
    assert stdout == ""
    assert "not independently verified" in stderr.casefold()
    assert not (tmp_path / "refused").exists()


def test_execute_independent_require_scenario_unreachable_maps_exit_four(
    tmp_path, capsys
):
    import socket

    evidence = independent_example(tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(0.05)
        port = listener.getsockname()[1]
        stop = threading.Event()

        def reject_connections():
            while not stop.is_set():
                try:
                    connection, _ = listener.accept()
                except TimeoutError:
                    continue
                connection.close()

        rejector = threading.Thread(target=reject_connections)
        rejector.start()
        try:
            code, stdout, stderr = invoke(
                [
                    "mirofish",
                    "run",
                    str(evidence),
                    "--execute",
                    "--confirm-external-data",
                    "--require-scenario",
                    "--base-url",
                    f"http://127.0.0.1:{port}",
                    "--output-dir",
                    str(tmp_path / "unreachable"),
                    "--timeout-seconds",
                    "1",
                    "--json",
                ],
                capsys,
            )
        finally:
            stop.set()
            rejector.join(timeout=1)

    assert code == 4
    assert stdout == ""
    assert "mirofish" in stderr.casefold()


def test_console_script_execute_fixture_exits_three_without_stdout(
    console_script_path, tmp_path
):
    completed = subprocess.run(
        [
            str(console_script_path),
            "mirofish",
            "run",
            str(EXAMPLE),
            "--execute",
            "--confirm-external-data",
            "--output-dir",
            str(tmp_path / "console-refused"),
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=10,
    )

    assert completed.returncode == 3
    assert completed.stdout == ""
    assert "not independently verified" in completed.stderr.casefold()


@pytest.mark.parametrize("json_output", [False, True])
def test_console_script_handles_unicode_output_on_legacy_console(
    console_script_path, json_output, tmp_path
):
    output = tmp_path / "合法😀.md"
    argv = [
        str(console_script_path),
        "seed",
        str(EXAMPLE),
        "--output",
        str(output),
    ]
    if json_output:
        argv.append("--json")
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "cp1252:strict"

    completed = subprocess.run(
        argv,
        cwd=ROOT,
        capture_output=True,
        check=False,
        timeout=10,
        env=environment,
    )

    stdout = completed.stdout.decode("cp1252")
    stderr = completed.stderr.decode("cp1252")
    assert completed.returncode == 0, stderr
    assert stderr == ""
    assert output.is_file()
    if json_output:
        assert json.loads(stdout)["output"] == str(output)
        assert stdout.isascii()
    else:
        expected_path = str(output).encode(
            "cp1252", errors="backslashreplace"
        ).decode("cp1252")
        assert stdout.splitlines() == [f"seed written: {expected_path}"]


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [("usage", 2), ("evidence", 3), ("policy", 4), ("report", 7)],
)
def test_console_script_stable_exit_codes_on_legacy_console(
    console_script_path, case, expected_code, tmp_path
):
    if case == "usage":
        argv = ["validate", str(EXAMPLE), "--未知😀"]
    elif case == "evidence":
        argv = ["validate", str(EXAMPLE), "--require-independent", "--json"]
    elif case == "policy":
        argv = [
            "mirofish",
            "health",
            "--base-url",
            "https://remote.invalid",
            "--json",
        ]
    else:
        blocking_file = tmp_path / "blocking-file"
        blocking_file.write_text("block", encoding="utf-8")
        argv = [
            "report",
            str(EXAMPLE),
            "--format",
            "html",
            "--output",
            str(blocking_file / "report.html"),
        ]
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "cp1252:strict"

    completed = subprocess.run(
        [str(console_script_path), *argv],
        cwd=ROOT,
        capture_output=True,
        check=False,
        timeout=10,
        env=environment,
    )

    stderr = completed.stderr.decode("cp1252")
    assert completed.returncode == expected_code, stderr
    assert completed.stdout == b""
    assert stderr
    assert "traceback" not in stderr.casefold()


@pytest.mark.parametrize("kind, expected_code", [("upstream", 5), ("scenario", 6)])
def test_console_script_maps_sidecar_failures_on_legacy_console(
    console_script_path,
    console_script_sidecar_failure_bootstrap,
    kind,
    expected_code,
    tmp_path,
):
    evidence = independent_example(tmp_path)
    closed_sentinel = tmp_path / f"{kind}-client-closed"
    expected_secret = "sk-" + "proj-" + "A" * 24
    environment = os.environ.copy()
    environment.update(
        {
            "ASHARE_TEST_FAILURE_KIND": kind,
            "ASHARE_TEST_CLOSED_SENTINEL": str(closed_sentinel),
            "PYTHONPATH": str(console_script_sidecar_failure_bootstrap),
            "PYTHONIOENCODING": "cp1252:strict",
        }
    )

    completed = subprocess.run(
        [
            str(console_script_path),
            "mirofish",
            "run",
            str(evidence),
            "--execute",
            "--confirm-external-data",
            "--require-scenario",
            "--base-url",
            "https://remote.invalid",
            "--output-dir",
            str(tmp_path / f"console-{kind}"),
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
        timeout=10,
        env=environment,
    )

    stderr = completed.stderr.decode("cp1252")
    assert completed.returncode == expected_code, stderr
    assert completed.stdout == b""
    assert stderr
    assert "safe" in stderr
    assert "\\u5408\\u6cd5" in stderr and "\\U0001f600" in stderr
    assert "traceback" not in stderr.casefold()
    assert expected_secret not in stderr
    assert "[REDACTED]" in stderr
    assert "\x1b" not in stderr and "\x00" not in stderr and "\x85" not in stderr
    assert r"\x85" not in stderr
    normalized_stderr = stderr.replace("\r\n", "\n")
    assert not any(ord(char) < 32 and char != "\n" for char in normalized_stderr)
    assert not any(0x7F <= ord(char) <= 0x9F for char in normalized_stderr)
    assert closed_sentinel.read_text(encoding="ascii") == "closed"


def test_main_error_writes_unicode_safely_to_legacy_stderr(monkeypatch):
    import ashare_ai_agent.cli as cli_module

    raw_stderr = io.BytesIO()
    legacy_stderr = io.TextIOWrapper(
        raw_stderr, encoding="cp1252", errors="strict", write_through=True
    )

    def fail_with_unicode(args):
        raise cli_module._UsageError("合法错误😀")

    monkeypatch.setattr(cli_module, "_validate", fail_with_unicode)
    monkeypatch.setattr(cli_module.sys, "stderr", legacy_stderr)

    code = cli_module.main(["validate", str(EXAMPLE)])
    output = raw_stderr.getvalue().decode("cp1252")

    assert code == 2
    assert output.startswith("error: ")
    assert "\\u5408\\u6cd5" in output and "\\U0001f600" in output
    assert "traceback" not in output.casefold()


def test_execute_optional_network_failure_degrades_and_keeps_base_artifacts(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishNetworkError

    evidence = independent_example(tmp_path)
    instances = []

    class FailingClient:
        def __init__(self, **kwargs):
            self.closed = False
            instances.append(self)

        def generate_ontology(self, *args, **kwargs):
            raise MiroFishNetworkError("offline fixture failure")

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli_module, "MiroFishClient", FailingClient)
    output_dir = tmp_path / "degraded"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(evidence),
            "--execute",
            "--confirm-external-data",
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert "degraded" in stderr.casefold()
    payload = json.loads(stdout)
    assert payload["status"] == "degraded"
    for key in ("manifest_path", "analysis_path", "report_path"):
        assert Path(payload[key]).is_file()
    analysis = json.loads(Path(payload["analysis_path"]).read_text(encoding="utf-8"))
    assert "scenario" not in analysis
    assert instances[0].closed is True


def test_optional_execute_constructor_policy_error_degrades_with_base_artifacts(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.evidence import EvidenceGate
    from ashare_ai_agent.mirofish_client import EndpointPolicyError

    evidence = independent_example(tmp_path)

    def failing_constructor(**kwargs):
        raise EndpointPolicyError("safe constructor policy failure")

    monkeypatch.setattr(cli_module, "MiroFishClient", failing_constructor)
    output_dir = tmp_path / "constructor-degraded"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(evidence),
            "--execute",
            "--confirm-external-data",
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert "degraded" in stderr.casefold()
    payload = json.loads(stdout)
    assert payload["status"] == "degraded"
    assert (output_dir / "scenario-seed.md").is_file()
    manifest_path = Path(payload["manifest_path"])
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["stage"] == "degraded"
    assert manifest["error_code"] == "endpoint_policy"
    analysis_path = Path(payload["analysis_path"])
    report_path = Path(payload["report_path"])
    assert analysis_path.is_file()
    assert report_path.is_file()
    validated = EvidenceGate().load(analysis_path, require_independent=True)
    assert validated.contract_valid is True
    assert "scenario" not in validated.thaw_report()


def test_required_execute_constructor_policy_error_remains_exit_four(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import EndpointPolicyError

    evidence = independent_example(tmp_path)

    def failing_constructor(**kwargs):
        raise EndpointPolicyError("safe required policy failure")

    monkeypatch.setattr(cli_module, "MiroFishClient", failing_constructor)
    output_dir = tmp_path / "constructor-required"

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(evidence),
            "--execute",
            "--confirm-external-data",
            "--require-scenario",
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 4
    assert stdout == ""
    assert "safe required policy failure" in stderr
    assert not output_dir.exists()


@pytest.mark.parametrize("kind, expected_code", [("upstream", 5), ("scenario", 6)])
def test_require_scenario_propagates_stable_errors_and_closes_client(
    kind, expected_code, tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError
    from ashare_ai_agent.scenario_contract import ScenarioIssue, ScenarioRejected

    evidence = independent_example(tmp_path)
    instances = []

    class FakeClient:
        def __init__(self, **kwargs):
            self.closed = False
            instances.append(self)

        def close(self):
            self.closed = True

    class FailingOrchestrator:
        def __init__(self, client):
            pass

        def run(self, *args, **kwargs):
            assert kwargs["confirm_external_data"] is True
            if kind == "upstream":
                raise MiroFishUpstreamError("safe upstream failure")
            raise ScenarioRejected(
                [ScenarioIssue("fixture_rejected", "$.scenario", "safe scenario failure")]
            )

    monkeypatch.setattr(cli_module, "MiroFishClient", FakeClient)
    monkeypatch.setattr(cli_module, "MiroFishOrchestrator", FailingOrchestrator)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(evidence),
            "--execute",
            "--confirm-external-data",
            "--require-scenario",
            "--output-dir",
            str(tmp_path / kind),
            "--json",
        ],
        capsys,
    )

    assert code == expected_code
    assert stdout == ""
    assert "safe" in stderr
    assert instances[0].closed is True


def test_run_io_failure_is_public_usage_error(tmp_path, capsys):
    blocking_file = tmp_path / "blocking-file"
    blocking_file.write_text("block", encoding="utf-8")

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(blocking_file / "run"),
            "--json",
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert "unable to write run artifacts" in stderr.casefold()
    assert "traceback" not in stderr.casefold()


def test_validate_resume_is_offline_read_only_and_reports_manifest_identity(
    tmp_path, monkeypatch, capsys
):
    import socket

    import ashare_ai_agent.cli as cli_module

    class ForbiddenClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("validate-resume must not construct MiroFishClient")

    def forbid_connection(*args, **kwargs):
        raise AssertionError("validate-resume must not open a network connection")

    monkeypatch.setattr(cli_module, "MiroFishClient", ForbiddenClient)
    monkeypatch.setattr(socket, "create_connection", forbid_connection)

    output_dir = tmp_path / "resume-validation"
    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )
    assert code == 0
    assert stderr == ""
    manifest_path = Path(json.loads(stdout)["manifest_path"])
    manifest_before = manifest_path.read_bytes()
    directory_before = sorted(
        path.relative_to(output_dir) for path in output_dir.rglob("*")
    )

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "validate-resume",
            str(EXAMPLE),
            str(manifest_path),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert stderr == ""
    payload = json.loads(stdout)
    assert payload == {
        "manifest_valid": True,
        "manifest_path": str(manifest_path),
        "evidence_hash": json.loads(manifest_before)["evidence_hash"],
        "stage": "seeded",
        "mirofish_commit": "60757b3c825d577a1d7a86ab1ba6d5c21f51c261",
    }
    assert manifest_path.read_bytes() == manifest_before
    assert sorted(path.relative_to(output_dir) for path in output_dir.rglob("*")) == (
        directory_before
    )


@pytest.mark.parametrize(
    "sensitive_identifier",
    ["sk-" + "a" * 32, "access-key-credentialmaterial"],
    ids=["secret-token", "access-key"],
)
def test_validate_resume_rejects_sensitive_identifier_without_mutating_files(
    tmp_path, capsys, sensitive_identifier
):
    output_dir = tmp_path / "resume-validation-rejected"
    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )
    assert code == 0
    assert stderr == ""
    manifest_path = Path(json.loads(stdout)["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["project_id"] = sensitive_identifier
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest_before = manifest_path.read_bytes()
    directory_before = sorted(
        path.relative_to(output_dir) for path in output_dir.rglob("*")
    )

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "validate-resume",
            str(EXAMPLE),
            str(manifest_path),
            "--json",
        ],
        capsys,
    )

    assert code == 6
    assert stdout == ""
    assert "safe persistent identifier" in stderr
    assert sensitive_identifier not in stderr
    assert manifest_path.read_bytes() == manifest_before
    assert sorted(path.relative_to(output_dir) for path in output_dir.rglob("*")) == (
        directory_before
    )


@pytest.mark.parametrize(
    ("mutation", "injected_value", "sensitive_material"),
    [
        (
            ("project_id",),
            "ghp_" + "a1B2" * 9,
            "ghp_" + "a1B2" * 9,
        ),
        (
            ("unexpected", "nested", "api_key"),
            "manifest-private-value",
            "manifest-private-value",
        ),
        (
            ("unexpected", "ghp_" + "c3D4" * 9),
            "ordinary-value",
            "ghp_" + "c3D4" * 9,
        ),
        (
            ("unexpected", "credential"),
            "credential-private-value",
            "credential-private-value",
        ),
        (
            ("unexpected", "access_token"),
            "access-token-private-value",
            "access-token-private-value",
        ),
        (
            ("unexpected", "notes"),
            "access_key=credential-material",
            "access_key=credential-material",
        ),
        (
            ("unexpected", "quoted_notes"),
            '"access_key": "credential-material"',
            '"access_key": "credential-material"',
        ),
        (
            ("unexpected", "aws_session"),
            "ASIA" + "A" * 16,
            "ASIA" + "A" * 16,
        ),
        (
            ("unexpected", "google_api"),
            "AIza" + "B" * 35,
            "AIza" + "B" * 35,
        ),
        (
            ("unexpected", "private_key"),
            "private-key-private-value",
            "private-key-private-value",
        ),
        (
            ("unexpected", "refresh_token"),
            "refresh-token-private-value",
            "refresh-token-private-value",
        ),
        (
            ("unexpected", "client_secret"),
            "client-secret-private-value",
            "client-secret-private-value",
        ),
        (
            ("unexpected", "db_password"),
            "db-password-private-value",
            "db-password-private-value",
        ),
        (
            ("unexpected", "service.api_key"),
            "namespaced-api-key-private-value",
            "namespaced-api-key-private-value",
        ),
        (
            ("unexpected", "service/api_key"),
            "slashed-api-key-private-value",
            "slashed-api-key-private-value",
        ),
        (
            ("unexpected", "clientSecret"),
            "camel-client-secret-private-value",
            "camel-client-secret-private-value",
        ),
        (
            ("unexpected", "refreshToken"),
            "camel-refresh-token-private-value",
            "camel-refresh-token-private-value",
        ),
        (
            ("unexpected", "dbPassword"),
            "camel-db-password-private-value",
            "camel-db-password-private-value",
        ),
        (
            ("unexpected", "authToken"),
            "camel-auth-token-private-value",
            "camel-auth-token-private-value",
        ),
        (
            ("unexpected", "_private_key"),
            "leading-private-key-private-value",
            "leading-private-key-private-value",
        ),
        (
            ("unexpected", "APIKey"),
            "acronym-api-key-private-value",
            "acronym-api-key-private-value",
        ),
        (
            ("unexpected", "DBPassword"),
            "acronym-db-password-private-value",
            "acronym-db-password-private-value",
        ),
        (
            ("unexpected", "LLMApiKey"),
            "acronym-llm-api-key-private-value",
            "acronym-llm-api-key-private-value",
        ),
        (
            ("unexpected", "secretKey"),
            "secret-key-private-value",
            "secret-key-private-value",
        ),
        (
            ("unexpected", "awsSecretAccessKey"),
            "aws-secret-access-key-private-value",
            "aws-secret-access-key-private-value",
        ),
        (
            ("unexpected", "clientSecretKey"),
            "client-secret-key-private-value",
            "client-secret-key-private-value",
        ),
        (
            ("unexpected", "access_key_id"),
            "access-key-id-private-value",
            "access-key-id-private-value",
        ),
        (
            ("unexpected", "AWSAccessKeyId"),
            "aws-access-key-id-private-value",
            "aws-access-key-id-private-value",
        ),
        (
            ("unexpected", "secret_access_key"),
            "secret-access-key-private-value",
            "secret-access-key-private-value",
        ),
        (
            ("unexpected", "credential_material"),
            "credential-material-private-value",
            "credential-material-private-value",
        ),
        (
            ("unexpected", "credentials_material"),
            "credentials-material-private-value",
            "credentials-material-private-value",
        ),
        (
            ("unexpected", "api_keys_value"),
            "api-keys-private-value",
            "api-keys-private-value",
        ),
        (
            ("unexpected", "api_key"),
            True,
            "true",
        ),
        (
            ("unexpected", "ASIA"),
            "ASIA" + "A" * 16,
            "ASIA" + "A" * 16,
        ),
        (
            ("unexpected", "AIza"),
            "AIza" + "B" * 35,
            "AIza" + "B" * 35,
        ),
    ],
    ids=[
        "credential-shaped-id",
        "unknown-field-secret",
        "secret-mapping-key",
        "credential-field",
        "access-token-field",
        "access-key-value",
        "quoted-access-key-value",
        "aws-session-value",
        "google-api-value",
        "private-key-field",
        "refresh-token-field",
        "client-secret-field",
        "db-password-field",
        "namespaced-api-key-field",
        "slashed-api-key-field",
        "camel-client-secret-field",
        "camel-refresh-token-field",
        "camel-db-password-field",
        "camel-auth-token-field",
        "leading-private-key-field",
        "acronym-api-key-field",
        "acronym-db-password-field",
        "acronym-llm-api-key-field",
        "secret-key-field",
        "aws-secret-access-key-field",
        "client-secret-key-field",
        "access-key-id-field",
        "aws-access-key-id-field",
        "secret-access-key-field",
        "credential-material-field",
        "plural-credential-material-field",
        "plural-api-key-value-field",
        "boolean-api-key-field",
        "aws-session-identifier",
        "google-api-identifier",
    ],
)
def test_validate_resume_rejects_secrets_anywhere_without_leaking_or_mutating(
    tmp_path, capsys, mutation, injected_value, sensitive_material
):
    output_dir = tmp_path / mutation[0]
    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )
    assert code == 0
    assert stderr == ""
    manifest_path = Path(json.loads(stdout)["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = manifest
    for key in mutation[:-1]:
        target = target.setdefault(key, {})
    target[mutation[-1]] = injected_value
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest_before = manifest_path.read_bytes()

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "validate-resume",
            str(EXAMPLE),
            str(manifest_path),
            "--json",
        ],
        capsys,
    )

    assert code == 6
    assert stdout == ""
    assert "manifest" in stderr.casefold()
    assert sensitive_material not in stderr
    assert manifest_path.read_bytes() == manifest_before


@pytest.mark.parametrize(
    ("field_name", "field_value"),
    [
        ("monkey", "ordinary-value"),
        ("tokenization", "ordinary-value"),
        ("company_secretary", "ordinary-value"),
        ("is_secret", True),
        ("is_secret", False),
        ("has_password", True),
        ("has_password", False),
    ],
)
def test_validate_resume_allows_near_sensitive_field_names_without_mutating(
    tmp_path, capsys, field_name, field_value
):
    output_dir = tmp_path / field_name
    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )
    assert code == 0
    assert stderr == ""
    manifest_path = Path(json.loads(stdout)["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["unexpected"] = {field_name: field_value}
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest_before = manifest_path.read_bytes()

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "validate-resume",
            str(EXAMPLE),
            str(manifest_path),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert json.loads(stdout)["manifest_valid"] is True
    assert stderr == ""
    assert manifest_path.read_bytes() == manifest_before


def test_run_report_render_failure_preserves_existing_artifact_pair(
    tmp_path, monkeypatch, capsys
):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.report import ReportFailed

    output_dir = tmp_path / "render-failure"
    output_dir.mkdir()
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    analysis_path.write_text("existing analysis", encoding="utf-8")
    report_path.write_text("existing report", encoding="utf-8")

    def fail_render(report, output):
        raise ReportFailed("injected render failure")

    monkeypatch.setattr(cli_module, "render_html", fail_render)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 7
    assert stdout == ""
    assert "injected render failure" in stderr
    assert analysis_path.read_text(encoding="utf-8") == "existing analysis"
    assert report_path.read_text(encoding="utf-8") == "existing report"
    assert not any(
        path.name.endswith((".tmp", ".stage", ".bak"))
        for path in output_dir.iterdir()
    )


def test_run_second_publish_replace_failure_rolls_back_existing_artifact_pair(
    tmp_path, monkeypatch, capsys
):
    output_dir = tmp_path / "replace-failure"
    output_dir.mkdir()
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    analysis_path.write_text("existing analysis", encoding="utf-8")
    report_path.write_text("existing report", encoding="utf-8")
    real_replace = Path.replace
    failed = False

    def fail_first_report_replace(path, target):
        nonlocal failed
        if Path(target) == report_path and not failed:
            failed = True
            raise OSError("injected report publish failure")
        return real_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_first_report_replace)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert failed is True
    assert code == 2
    assert stdout == ""
    assert "unable to write run artifacts" in stderr.casefold()
    assert analysis_path.read_text(encoding="utf-8") == "existing analysis"
    assert report_path.read_text(encoding="utf-8") == "existing report"
    assert not any(
        path.name.endswith((".tmp", ".stage", ".bak"))
        for path in output_dir.iterdir()
    )


def test_run_backup_move_that_raises_after_success_restores_existing_pair(
    tmp_path, monkeypatch, capsys
):
    output_dir = tmp_path / "backup-state-window"
    output_dir.mkdir()
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    analysis_path.write_text("existing analysis", encoding="utf-8")
    report_path.write_text("existing report", encoding="utf-8")
    real_replace = Path.replace
    failed = False

    def move_backup_then_raise(path, target):
        nonlocal failed
        result = real_replace(path, target)
        if path == analysis_path and Path(target).suffix == ".bak" and not failed:
            failed = True
            raise OSError("injected post-backup-move failure")
        return result

    monkeypatch.setattr(Path, "replace", move_backup_then_raise)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert failed is True
    assert code == 2
    assert stdout == ""
    assert "unable to write run artifacts" in stderr.casefold()
    assert analysis_path.read_text(encoding="utf-8") == "existing analysis"
    assert report_path.read_text(encoding="utf-8") == "existing report"
    assert not any(
        path.name.endswith((".tmp", ".stage", ".bak"))
        for path in output_dir.iterdir()
    )


def test_run_publish_that_raises_after_success_removes_new_artifacts(
    tmp_path, monkeypatch, capsys
):
    output_dir = tmp_path / "publish-state-window"
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    real_replace = Path.replace
    failed = False

    def publish_analysis_then_raise(path, target):
        nonlocal failed
        result = real_replace(path, target)
        if (
            Path(target) == analysis_path
            and path.suffix == ".stage"
            and not failed
        ):
            failed = True
            raise OSError("injected post-publish failure")
        return result

    monkeypatch.setattr(Path, "replace", publish_analysis_then_raise)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert failed is True
    assert code == 2
    assert stdout == ""
    assert "unable to write run artifacts" in stderr.casefold()
    assert not analysis_path.exists()
    assert not report_path.exists()
    assert not any(
        path.name.endswith((".tmp", ".stage", ".bak"))
        for path in output_dir.iterdir()
    )


def test_run_rollback_failure_retains_backup_and_reports_public_recovery_error(
    tmp_path, monkeypatch, capsys
):
    output_dir = tmp_path / "rollback-failure"
    output_dir.mkdir()
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    analysis_path.write_text("existing analysis", encoding="utf-8")
    report_path.write_text("existing report", encoding="utf-8")
    real_replace = Path.replace
    publish_failed = False
    restore_failed = False

    def fail_publish_and_restore(path, target):
        nonlocal publish_failed, restore_failed
        target = Path(target)
        if target == report_path and path.suffix == ".stage" and not publish_failed:
            publish_failed = True
            raise OSError("injected publish failure")
        if target == analysis_path and path.suffix == ".bak" and not restore_failed:
            restore_failed = True
            raise OSError("injected sk-proj-secret rollback failure")
        return real_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_publish_and_restore)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    backups = list(output_dir.glob(".*.bak"))
    assert publish_failed is True and restore_failed is True
    assert code == 2
    assert stdout == ""
    assert "rollback incomplete" in stderr.casefold()
    assert "recovery backup retained" in stderr.casefold()
    assert "sk-proj-secret" not in stderr
    assert "traceback" not in stderr.casefold()
    assert report_path.read_text(encoding="utf-8") == "existing report"
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "existing analysis"


def test_run_success_warns_and_stays_successful_when_all_backup_cleanup_fails(
    tmp_path, monkeypatch, capsys
):
    output_dir = tmp_path / "backup-cleanup-failure"
    output_dir.mkdir()
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    analysis_path.write_text("existing analysis", encoding="utf-8")
    report_path.write_text("existing report", encoding="utf-8")
    real_unlink = Path.unlink
    real_exists = Path.exists
    cleanup_attempts = []
    failed_cleanup_paths = set()

    def fail_backup_cleanup(path, *args, **kwargs):
        if path.suffix == ".bak" and path.stat().st_size:
            cleanup_attempts.append(path)
            failed_cleanup_paths.add(path)
            raise OSError("injected sk-proj-secret cleanup failure")
        return real_unlink(path, *args, **kwargs)

    def fail_backup_status(path):
        if path in failed_cleanup_paths:
            raise OSError("injected backup status failure")
        return real_exists(path)

    monkeypatch.setattr(Path, "unlink", fail_backup_cleanup)
    monkeypatch.setattr(Path, "exists", fail_backup_status)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 0
    assert json.loads(stdout)["status"] == "not_requested"
    assert "backup cleanup incomplete" in stderr.casefold()
    assert "sk-proj-secret" not in stderr
    assert "traceback" not in stderr.casefold()
    assert len(cleanup_attempts) == 2
    assert json.loads(analysis_path.read_text(encoding="utf-8"))["schema_version"]
    assert report_path.read_text(encoding="utf-8").startswith("<!doctype html>")
    assert len(list(output_dir.glob(".*.bak"))) == 2


def test_run_publish_failure_reports_staged_cleanup_failure(
    tmp_path, monkeypatch, capsys
):
    output_dir = tmp_path / "staged-cleanup-failure"
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    real_replace = Path.replace
    real_unlink = Path.unlink
    publish_failed = False
    cleanup_failed = False

    def fail_report_publish(path, target):
        nonlocal publish_failed
        if Path(target) == report_path and path.suffix == ".stage":
            publish_failed = True
            raise OSError("injected publish failure")
        return real_replace(path, target)

    def fail_staged_cleanup(path, *args, **kwargs):
        nonlocal cleanup_failed
        if path.suffix == ".stage" and path.exists():
            cleanup_failed = True
            raise OSError("injected staged cleanup failure")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "replace", fail_report_publish)
    monkeypatch.setattr(Path, "unlink", fail_staged_cleanup)

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert publish_failed is True and cleanup_failed is True
    assert code == 2
    assert stdout == ""
    assert "staged cleanup incomplete" in stderr.casefold()
    assert "traceback" not in stderr.casefold()
    assert not analysis_path.exists()
    assert not report_path.exists()


def test_analysis_atomic_write_failure_preserves_existing_output_and_cleans_temp(
    tmp_path, monkeypatch, capsys
):
    import tempfile

    import ashare_ai_agent.cli as cli_module

    real_named_temporary_file = tempfile.NamedTemporaryFile
    created_paths = []

    class FailingTemporary:
        def __init__(self, *args, **kwargs):
            self._handle = real_named_temporary_file(*args, **kwargs)
            self.name = self._handle.name

        def __enter__(self):
            created_paths.append(Path(self.name))
            return self

        def write(self, value):
            raise OSError("injected analysis write failure")

        def __exit__(self, *args):
            self._handle.close()

    monkeypatch.setattr(
        cli_module, "NamedTemporaryFile", FailingTemporary, raising=False
    )
    output_dir = tmp_path / "atomic-analysis"
    output_dir.mkdir()
    analysis_path = output_dir / "analysis.json"
    analysis_path.write_text("existing analysis", encoding="utf-8")

    code, stdout, stderr = invoke(
        [
            "mirofish",
            "run",
            str(EXAMPLE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert "unable to write run artifacts" in stderr.casefold()
    assert analysis_path.read_text(encoding="utf-8") == "existing analysis"
    assert created_paths
    assert all(not path.exists() for path in created_paths)


def test_seed_missing_input_is_usage_io_error(tmp_path, capsys):
    missing = tmp_path / "secret-sk-proj-abcdefghijklmnop" / "missing.json"

    code, stdout, stderr = invoke(
        [
            "seed",
            str(missing),
            "--output",
            str(tmp_path / "build_seed.markdown"),
            "--json",
        ],
        capsys,
    )

    assert code == 2
    assert stdout == ""
    assert "unable to read evidence input" in stderr.casefold()
    assert "sk-proj-abcdefghijklmnop" not in stderr


@pytest.mark.parametrize(
    "argv",
    [
        [
            "mirofish",
            "health",
            "--base-url",
            "https://remote.invalid",
            "--json",
        ],
        [
            "mirofish",
            "health",
            "--base-url",
            "http://remote.invalid",
            "--allow-remote",
            "--json",
        ],
    ],
)
def test_health_remote_policy_fails_before_network(argv, capsys):
    code, stdout, stderr = invoke(argv, capsys)

    assert code == 4
    assert stdout == ""
    assert "error:" in stderr.casefold()


def test_public_errors_redact_keys_and_close_client(monkeypatch, capsys):
    import ashare_ai_agent.cli as cli_module
    from ashare_ai_agent.mirofish_client import MiroFishUpstreamError

    instances = []

    class SecretErrorClient:
        def __init__(self, **kwargs):
            self.closed = False
            instances.append(self)

        def health(self):
            raise MiroFishUpstreamError(
                "upstream rejected sk-proj-abcdefghijklmnop"
            )

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli_module, "MiroFishClient", SecretErrorClient)

    code, stdout, stderr = invoke(["mirofish", "health", "--json"], capsys)

    assert code == 5
    assert stdout == ""
    assert "sk-proj-abcdefghijklmnop" not in stderr
    assert "[REDACTED]" in stderr
    assert "traceback" not in stderr.casefold()
    assert instances[0].closed is True


def test_report_io_failure_maps_exit_seven(tmp_path, capsys):
    blocking_file = tmp_path / "blocking-file"
    blocking_file.write_text("block", encoding="utf-8")

    code, stdout, stderr = invoke(
        [
            "report",
            str(EXAMPLE),
            "--format",
            "html",
            "--output",
            str(blocking_file / "report.html"),
        ],
        capsys,
    )

    assert code == 7
    assert stdout == ""
    assert "unable to write html report" in stderr.casefold()
    assert "traceback" not in stderr.casefold()


def test_human_validate_output_is_concise(capsys):
    code, stdout, stderr = invoke(["validate", str(EXAMPLE)], capsys)

    assert code == 0
    assert stdout.count("\n") == 1
    assert "contract valid" in stdout.casefold()
    assert "scenario eligible: false" in stdout.casefold()
    assert stderr == ""


def test_603266_example_is_explicitly_fixed_non_trading_fixture():
    report = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    assert report["instrument"] == {
        "code": "603266.SH",
        "name": "天龙股份",
        "market": "A_SHARE",
        "exchange": "SH",
    }
    assert report["verification"]["method"] == "illustrative_fixture"
    assert report["verification"]["not_independently_verified"] is True
    assert report["conclusion"]["status"] == "insufficient_data"
    assert report["conclusion"]["confidence"] == "low"
    assert any(round_["status"] == "warn" for round_ in report["validation_rounds"])
    assert report["calculations"] and report["risk"] and report["execution"]
    assert report["known_gaps"]
    assert datetime.fromisoformat(report["as_of"]) <= datetime.fromisoformat(
        "2026-07-29T23:59:59+08:00"
    )
    quote_sources = [
        source for source in report["sources"] if source["id"].startswith("illustrative_quote")
    ]
    assert len(quote_sources) == 2
    assert len({source["independent_group"] for source in quote_sources}) == 2
    assert all(
        urlsplit(source["url"]).scheme == "https"
        and urlsplit(source["url"]).hostname.endswith(".invalid")
        for source in report["sources"]
    )
    fixture_text = json.dumps(report, ensure_ascii=False)
    for marker in ("固定示例", "非实时行情", "非预测", "不得交易使用"):
        assert fixture_text.count(marker) >= 2
