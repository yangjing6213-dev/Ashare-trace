import argparse
import json
import math
import re
import sys
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from ashare_ai_agent.data_collection import DataCollector
from ashare_ai_agent.errors import AshareAgentError, ExitCode
from ashare_ai_agent.evidence import EvidenceGate, EvidenceRejected
from ashare_ai_agent.mirofish_client import (
    EndpointPolicyError,
    MiroFishClient,
    MiroFishUpstreamError,
)
from ashare_ai_agent.market_data import (
    InstrumentIdentityError,
    collect_quote_evidence,
    quote_evidence_to_dict,
    resolve_instrument,
)
from ashare_ai_agent.orchestrator import (
    MiroFishOrchestrator,
    RunStatus,
    validate_resume_manifest,
)
from ashare_ai_agent.report import render_html
from ashare_ai_agent.readiness import inspect_config, inspect_simulation
from ashare_ai_agent.research_orchestrator import ResearchOrchestrator
from ashare_ai_agent.scenario_seed import build_seed


class _ParserExit(Exception):
    def __init__(self, status: int):
        self.status = status


class _WideHelpFormatter(argparse.HelpFormatter):
    def __init__(self, prog):
        super().__init__(prog, width=120)


class _ArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        kwargs.setdefault("formatter_class", _WideHelpFormatter)
        super().__init__(*args, **kwargs)

    def _print_message(self, message, file=None):
        if message:
            _write_stream(file or sys.stderr, message, end="")

    def exit(self, status=0, message=None):
        if message:
            if status:
                message = (_sanitize_parser_error(message) or "argument parsing failed") + "\n"
            self._print_message(message, sys.stderr)
        raise _ParserExit(status)


class _UsageError(AshareAgentError):
    pass


class _ConstructorFailureClient:
    def __init__(self, error: EndpointPolicyError):
        self._error = error

    def health(self, *, timeout=None):
        raise self._error

    def close(self):
        pass


_SECRET = re.compile(
    r"(?:sk-(?:proj-)?[A-Za-z0-9._-]+|github_pat_[A-Za-z0-9_]+|"
    r"bearer\s+\S+|(?:api[_ -]?key|password|token|secret)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_TERMINAL_ESCAPE = re.compile(
    r"(?:"
    r"(?:\x1b\]|\x9d)[\s\S]*?(?:\x07|\x1b\\|\x9c)"
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])[\s\S]*?(?:\x1b\\|\x9c)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|(?:\x1b(?:\[|\]|[PX^_])|[\x90\x98\x9b\x9d\x9e\x9f])[\s\S]*\Z"
    r"|\x1b[ -/]*[0-~]"
    r")"
)
_TERMINAL_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _write_stream(stream, value: object, *, end: str = "\n") -> None:
    text = f"{value}{end}"
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        safe = text.encode(encoding, errors="backslashreplace").decode(encoding)
    except LookupError:
        safe = text.encode("ascii", errors="backslashreplace").decode("ascii")
    stream.write(safe)


def _strip_terminal_interleaving(value: object) -> str:
    text = _TERMINAL_ESCAPE.sub("", str(value))
    return _TERMINAL_CONTROL.sub("", text)


def _sanitize_parser_error(message: str) -> str:
    clean = _strip_terminal_interleaving(message)
    clean = _SECRET.sub("[REDACTED]", clean)
    return " ".join(clean.split())


def _public_text(value: object, *, limit: int = 512) -> str:
    text = _TERMINAL_ESCAPE.sub("", str(value))
    text = _TERMINAL_CONTROL.sub(" ", text)
    return " ".join(text.split())[:limit]


def _public_error(error: AshareAgentError) -> str:
    clean = _strip_terminal_interleaving(error)
    message = re.split(
        r"\btraceback\b", clean, maxsplit=1, flags=re.IGNORECASE
    )[0]
    message = _SECRET.sub("[REDACTED]", message)
    return _public_text(message) or "command failed"


def _max_rounds(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer from 1 to 20") from None
    if not 1 <= parsed <= 20:
        raise argparse.ArgumentTypeError("must be from 1 to 20")
    return parsed


def _timeout_seconds(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a number greater than 0 and at most 1800") from None
    if not math.isfinite(parsed) or not 0 < parsed <= 1800:
        raise argparse.ArgumentTypeError("must be finite, greater than 0, and at most 1800")
    return parsed


def _json_dumps(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    if isinstance(value, Path):
        return json.dumps(str(value), ensure_ascii=True)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise _UsageError("unable to serialize a non-finite JSON number")
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _UsageError("unable to serialize a non-finite JSON number")
        return json.dumps(value, allow_nan=False)
    if isinstance(value, Mapping):
        fields = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise _UsageError("JSON object keys must be strings")
            fields.append(
                f"{json.dumps(key, ensure_ascii=True)}:{_json_dumps(item)}"
            )
        return "{" + ",".join(fields) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_json_dumps(item) for item in value) + "]"
    raise _UsageError(f"unable to serialize JSON value of type {type(value).__name__}")


def _print_json(value: object) -> None:
    _write_stream(sys.stdout, _json_dumps(value))


def _emit(payload: Mapping[str, object], as_json: bool, human: str) -> None:
    if as_json:
        _print_json(payload)
    else:
        _write_stream(sys.stdout, _public_text(human))


def _atomic_write_text(output: Path, contents: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=output.parent,
            prefix=f".{output.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(contents)
        temporary_path.replace(output)
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _publish_run_artifacts(
    output_dir: Path, report: Mapping[str, object]
) -> tuple[Path, Path, tuple[str, ...]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"
    targets = (analysis_path, report_path)
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    original_exists: dict[Path, bool] = {}
    publish_intent: set[Path] = set()
    failure: BaseException | None = None
    rollback_errors: list[BaseException] = []
    staged_cleanup_errors: list[BaseException] = []

    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=output_dir,
            prefix=f".{analysis_path.name}.",
            suffix=".stage",
            delete=False,
        ) as temporary:
            staged[analysis_path] = Path(temporary.name)
            temporary.write(_json_dumps(report) + "\n")

        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=output_dir,
            prefix=f".{report_path.name}.",
            suffix=".stage",
            delete=False,
        ) as temporary:
            staged[report_path] = Path(temporary.name)
        render_html(report, staged[report_path])

        original_exists = {target: target.exists() for target in targets}
        for target in targets:
            if not original_exists[target]:
                continue
            with NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=output_dir,
                prefix=f".{target.name}.",
                suffix=".bak",
                delete=False,
            ) as temporary:
                backup = Path(temporary.name)
            backup.unlink()
            backups[target] = backup
            target.replace(backup)

        for target in targets:
            publish_intent.add(target)
            staged[target].replace(target)
    except BaseException as error:
        failure = error
        for target in reversed(targets):
            try:
                if original_exists.get(target, False):
                    backup = backups.get(target)
                    if backup is not None and backup.exists():
                        try:
                            backup.replace(target)
                        except BaseException as rollback_error:
                            if backup.exists() or not target.exists():
                                rollback_errors.append(rollback_error)
                    elif not target.exists():
                        rollback_errors.append(
                            OSError(f"unable to restore {target.name}")
                        )
                elif target in publish_intent and target.exists():
                    try:
                        target.unlink()
                    except BaseException as rollback_error:
                        if target.exists():
                            rollback_errors.append(rollback_error)
            except BaseException as rollback_error:
                rollback_errors.append(rollback_error)

    for staged_path in staged.values():
        try:
            staged_path.unlink(missing_ok=True)
        except BaseException as cleanup_error:
            try:
                if staged_path.exists():
                    staged_cleanup_errors.append(cleanup_error)
            except OSError as status_error:
                staged_cleanup_errors.extend((cleanup_error, status_error))

    if failure is not None:
        if rollback_errors or staged_cleanup_errors:
            details = ["unable to publish run artifacts"]
            if rollback_errors:
                details.append(
                    f"rollback incomplete ({len(rollback_errors)} recovery errors)"
                )
                try:
                    backup_retained = any(
                        backup.exists() for backup in backups.values()
                    )
                except OSError:
                    backup_retained = True
                if backup_retained:
                    details.append("recovery backup retained")
            if staged_cleanup_errors:
                details.append(
                    "staged cleanup incomplete "
                    f"({len(staged_cleanup_errors)} cleanup errors)"
                )
            raise _UsageError("; ".join(details)) from failure
        raise failure

    backup_cleanup_errors: list[OSError] = []
    for backup in backups.values():
        try:
            backup.unlink(missing_ok=True)
        except OSError as cleanup_error:
            try:
                backup_retained = backup.exists()
            except OSError as status_error:
                backup_cleanup_errors.extend((cleanup_error, status_error))
            else:
                if backup_retained:
                    backup_cleanup_errors.append(cleanup_error)

    warnings = ()
    if backup_cleanup_errors:
        warnings = (
            "run artifacts published; backup cleanup incomplete; "
            "recovery backup retained",
        )

    return analysis_path, report_path, warnings


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="ashare-agent")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate")
    validate.add_argument("input", type=Path)
    validate.add_argument("--require-independent", action="store_true")
    validate.add_argument("--json", action="store_true")

    seed = subparsers.add_parser("seed")
    seed.add_argument("input", type=Path)
    seed.add_argument("--output", type=Path, required=True)
    seed.add_argument("--json", action="store_true")

    report = subparsers.add_parser("report")
    report.add_argument("input", type=Path)
    report.add_argument("--format", choices=("html",), required=True)
    report.add_argument("--output", type=Path, required=True)

    quote = subparsers.add_parser("quote")
    quote.add_argument("code")
    quote.add_argument("--json", action="store_true")

    source_check = subparsers.add_parser("source-check")
    source_check.add_argument("--json", action="store_true")

    collect = subparsers.add_parser("collect")
    collect.add_argument("code")
    collect.add_argument("--as-of", type=date.fromisoformat)
    collect.add_argument("--output", type=Path, required=True)
    collect.add_argument("--json", action="store_true")

    research = subparsers.add_parser("research")
    research.add_argument("input", type=Path)
    research.add_argument("--output", type=Path, required=True)
    research.add_argument("--json", action="store_true")

    mirofish = subparsers.add_parser("mirofish")
    mirofish_commands = mirofish.add_subparsers(dest="mirofish_command", required=True)
    health = mirofish_commands.add_parser("health")
    health.add_argument("--base-url", default="http://127.0.0.1:5001")
    health.add_argument("--allow-remote", action="store_true")
    health.add_argument("--config-file", type=Path)
    health.add_argument("--project-id")
    health.add_argument("--simulation-id")
    health.add_argument("--json", action="store_true")

    validate_resume = mirofish_commands.add_parser("validate-resume")
    validate_resume.add_argument("input", type=Path)
    validate_resume.add_argument("manifest", type=Path)
    validate_resume.add_argument("--json", action="store_true")

    run = mirofish_commands.add_parser("run")
    run.add_argument("input", type=Path)
    run.add_argument("--output-dir", type=Path, default=Path(".ashare-agent/run"))
    run.add_argument("--execute", action="store_true")
    run.add_argument("--require-scenario", action="store_true")
    run.add_argument("--resume", type=Path)
    run.add_argument("--base-url", default="http://127.0.0.1:5001")
    run.add_argument("--allow-remote", action="store_true")
    run.add_argument("--confirm-external-data", action="store_true")
    run.add_argument("--max-rounds", type=_max_rounds, default=5)
    run.add_argument("--timeout-seconds", type=_timeout_seconds, default=1800.0)
    run.add_argument("--json", action="store_true")
    return parser


def _validate(args) -> int:
    result = EvidenceGate().load(
        args.input, require_independent=args.require_independent
    )
    warnings = [
        {
            "code": warning.code,
            "path": warning.path,
            "message": warning.message,
            "critical": warning.critical,
        }
        for warning in result.warnings
    ]
    payload = {
        "contract_valid": result.contract_valid,
        "scenario_eligible": result.scenario_eligible,
        "warnings": warnings,
        "recalculated": result.thaw_recalculated(),
    }
    if args.json:
        _print_json(payload)
    else:
        _write_stream(
            sys.stdout,
            f"contract valid; scenario eligible: {str(result.scenario_eligible).lower()}; "
            f"warnings: {len(warnings)}"
        )
    return int(ExitCode.OK)


def _seed(args) -> int:
    try:
        result = EvidenceGate().load(args.input, require_independent=False)
    except EvidenceRejected as error:
        if any(issue.code == "io_error" for issue in error.issues):
            raise _UsageError("unable to read evidence input") from error
        raise
    package = build_seed(result)
    try:
        _atomic_write_text(args.output, package.markdown)
    except (OSError, UnicodeError) as error:
        raise _UsageError("unable to write seed output") from error
    payload = {
        "evidence_hash": package.evidence_hash,
        "output": args.output,
        "not_independently_verified": result.report["verification"][
            "not_independently_verified"
        ],
    }
    if args.json:
        _print_json(payload)
    else:
        _write_stream(sys.stdout, _public_text(f"seed written: {args.output}"))
    return int(ExitCode.OK)


def _report(args) -> int:
    result = EvidenceGate().load(args.input, require_independent=False)
    render_html(result.thaw_report(), args.output)
    _write_stream(sys.stdout, _public_text(f"report written: {args.output}"))
    return int(ExitCode.OK)


def _quote(args, collector) -> int:
    try:
        evidence = collector(args.code)
    except InstrumentIdentityError as error:
        raise _UsageError(str(error)) from error
    payload = quote_evidence_to_dict(evidence)
    if args.json:
        _print_json(payload)
    else:
        prices = ", ".join(
            f"{item['provider']}={item['price']} {item['unit']}"
            for item in payload["observations"]
        )
        _write_stream(
            sys.stdout,
            _public_text(
                f"{payload['code']} {payload['name'] or 'name unavailable'}; "
                f"status={payload['status']}; {prices}; "
                f"cutoff={payload['cutoff']}; research_only"
            ),
        )
    if evidence.status == "insufficient_data":
        _write_stream(
            sys.stderr,
            "warning: quote evidence insufficient_data; inspect public issue codes",
        )
        return int(ExitCode.EVIDENCE_REJECTED)
    return int(ExitCode.OK)


def _source_check(args, collector_factory) -> int:
    with collector_factory() as collector:
        result = collector.source_check()
    payload = result.to_public_dict()
    _emit(
        payload,
        args.json,
        f"source readiness: {payload['status']}; checks={len(payload['checks'])}",
    )
    return int(result.exit_code)


def _collect(args, collector_factory) -> int:
    try:
        resolve_instrument(args.code)
    except InstrumentIdentityError as error:
        raise _UsageError(str(error)) from error
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    as_of = args.as_of or today
    if as_of > today:
        raise _UsageError("--as-of cannot be a future Asia/Shanghai date")

    with collector_factory() as collector:
        result = collector.collect(args.code, as_of)
    try:
        _atomic_write_text(args.output, result.snapshot.canonical_json + "\n")
    except (OSError, UnicodeError) as error:
        raise _UsageError("unable to write snapshot output") from error
    payload = result.to_public_dict(output=args.output)
    _emit(
        payload,
        args.json,
        f"collection status: {payload['status']}; "
        f"snapshot={payload['snapshot_hash']}; output: {args.output}",
    )
    return int(result.exit_code)


def _research(args) -> int:
    result = ResearchOrchestrator().load(args.input)
    envelope = result.thaw_envelope()
    try:
        _atomic_write_text(args.output, _json_dumps(envelope) + "\n")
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
        _write_stream(
            sys.stdout,
            _public_text(
                f"research status: {payload['status']}; "
                f"veto={str(payload['veto']).lower()}; output: {args.output}"
            ),
        )
    if payload["veto"]:
        _write_stream(
            sys.stderr,
            "warning: research result vetoed; inspect public veto reason codes",
        )
        return int(ExitCode.EVIDENCE_REJECTED)
    return int(ExitCode.OK)


def _health(args) -> int:
    client = MiroFishClient(base_url=args.base_url, allow_remote=args.allow_remote)
    try:
        payload = client.health()
        if not isinstance(payload, Mapping):
            raise MiroFishUpstreamError("MiroFish health check returned invalid data")
        status = _public_text(payload.get("status", ""))
        service = _public_text(payload.get("service", ""))
        if status != "ok" or not service:
            raise MiroFishUpstreamError("MiroFish health check returned invalid data")

        configuration = inspect_config(args.config_file)
        has_project = bool(args.project_id)
        has_simulation = bool(args.simulation_id)
        if has_project and has_simulation:
            simulation = inspect_simulation(
                client.run_status(args.simulation_id),
                client.graph_project(args.project_id),
                project_id=args.project_id,
            )
        elif has_project or has_simulation:
            simulation = {
                "status": "not_checked",
                "reason": "project_id_and_simulation_id_required_together",
            }
        else:
            simulation = {
                "status": "not_checked",
                "reason": "project_id_and_simulation_id_not_supplied",
            }
        public_payload = {
            "liveness": {"status": "ready", "service": service},
            "configuration_readiness": configuration,
            "simulation_readiness": simulation,
        }
    finally:
        client.close()

    if args.json:
        _print_json(public_payload)
    else:
        _write_stream(
            sys.stdout,
            _public_text(
                "MiroFish readiness: "
                f"liveness={public_payload['liveness']['status']}; "
                f"configuration={public_payload['configuration_readiness']['status']}; "
                f"simulation={public_payload['simulation_readiness']['status']}"
            ),
        )
    if public_payload["configuration_readiness"]["status"] == "not_ready":
        return int(ExitCode.USAGE_OR_SCHEMA)
    if public_payload["simulation_readiness"]["status"] == "not_ready":
        return int(ExitCode.USAGE_OR_SCHEMA)
    return int(ExitCode.OK)


def _validate_resume(args) -> int:
    evidence = EvidenceGate().load(args.input, require_independent=False)
    manifest = validate_resume_manifest(evidence, args.manifest)
    payload = {
        "manifest_valid": True,
        "manifest_path": args.manifest,
        "evidence_hash": manifest["evidence_hash"],
        "stage": manifest["stage"],
        "mirofish_commit": manifest["mirofish_commit"],
    }
    if args.json:
        _print_json(payload)
    else:
        _write_stream(
            sys.stdout,
            _public_text(
                f"resume manifest valid: {args.manifest}; stage: "
                f"{manifest['stage']}"
            ),
        )
    return int(ExitCode.OK)


def _run(args) -> int:
    if args.require_scenario and not args.execute:
        raise _UsageError("--require-scenario requires --execute")
    if args.execute and not args.confirm_external_data:
        raise _UsageError(
            "--execute requires --confirm-external-data: MiroFish may persist "
            "uploaded evidence and send graph materials to external LLM/Zep services"
        )

    evidence = EvidenceGate().load(
        args.input, require_independent=args.execute
    )
    client = None
    try:
        if args.execute:
            try:
                client = MiroFishClient(
                    base_url=args.base_url, allow_remote=args.allow_remote
                )
            except EndpointPolicyError as error:
                if args.require_scenario:
                    raise
                client = _ConstructorFailureClient(error)
        orchestrator = MiroFishOrchestrator(client)
        try:
            result = orchestrator.run(
                evidence,
                args.output_dir,
                execute=args.execute,
                confirm_external_data=args.confirm_external_data,
                require_scenario=args.require_scenario,
                resume=args.resume,
                max_rounds=args.max_rounds,
                timeout_seconds=args.timeout_seconds,
            )
            analysis_path, report_path, artifact_warnings = _publish_run_artifacts(
                args.output_dir, result.report
            )
        except (OSError, UnicodeError) as error:
            raise _UsageError("unable to write run artifacts") from error
    finally:
        if client is not None:
            client.close()

    payload = {
        "status": result.status.value,
        "manifest_path": result.manifest_path,
        "analysis_path": analysis_path,
        "report_path": report_path,
    }
    for warning in artifact_warnings:
        _write_stream(sys.stderr, f"warning: {warning}")
    if result.status in {RunStatus.DEGRADED, RunStatus.REJECTED}:
        _write_stream(
            sys.stderr,
            _public_text(
                f"warning: MiroFish scenario {result.status.value}; base analysis retained"
            ),
        )
    if args.json:
        _print_json(payload)
    else:
        _write_stream(
            sys.stdout,
            _public_text(
                f"scenario status: {result.status.value}; analysis: {analysis_path}; "
                f"report: {report_path}"
            )
        )
    return int(ExitCode.OK)


def main(
    argv: list[str] | None = None,
    *,
    quote_collector=None,
    collector_factory=None,
) -> int:
    parser = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments:
        parser.print_usage(sys.stderr)
        return int(ExitCode.USAGE_OR_SCHEMA)
    try:
        args = parser.parse_args(arguments)
    except _ParserExit as error:
        return error.status
    try:
        if args.command == "validate":
            return _validate(args)
        if args.command == "seed":
            return _seed(args)
        if args.command == "report":
            return _report(args)
        if args.command == "quote":
            return _quote(args, quote_collector or collect_quote_evidence)
        if args.command == "source-check":
            return _source_check(args, collector_factory or DataCollector)
        if args.command == "collect":
            return _collect(args, collector_factory or DataCollector)
        if args.command == "research":
            return _research(args)
        if args.mirofish_command == "health":
            return _health(args)
        if args.mirofish_command == "validate-resume":
            return _validate_resume(args)
        if args.mirofish_command == "run":
            return _run(args)
        _write_stream(sys.stderr, f"{args.command}: not implemented")
        return int(ExitCode.USAGE_OR_SCHEMA)
    except AshareAgentError as error:
        _write_stream(sys.stderr, f"error: {_public_error(error)}")
        return int(error.exit_code)
