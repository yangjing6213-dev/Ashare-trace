import argparse
import tomllib
from pathlib import Path

import pytest

from ashare_ai_agent import __version__
from ashare_ai_agent.cli import build_parser, main
from ashare_ai_agent.errors import AshareAgentError, ExitCode


COMMANDS = (
    "validate",
    "seed",
    "report",
    "quote",
    "source-check",
    "collect",
    "research",
    "mirofish",
)
COMMANDS_REQUIRING_ARGUMENTS = tuple(
    command for command in COMMANDS if command != "source-check"
)


def test_package_exposes_version_and_commands():
    assert __version__ == "0.1.0"
    parser = build_parser()
    assert parser.prog == "ashare-agent"

    subparsers = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert tuple(subparsers.choices) == COMMANDS


def test_exit_codes_are_stable():
    assert [(code.name, code.value) for code in ExitCode] == [
        ("OK", 0),
        ("USAGE_OR_SCHEMA", 2),
        ("EVIDENCE_REJECTED", 3),
        ("ENDPOINT_POLICY_OR_NETWORK", 4),
        ("MIROFISH_UPSTREAM", 5),
        ("SCENARIO_REJECTED", 6),
        ("REPORT_FAILED", 7),
    ]


def test_agent_error_defaults_to_usage_or_schema():
    assert AshareAgentError().exit_code == ExitCode.USAGE_OR_SCHEMA


@pytest.mark.parametrize("command", COMMANDS_REQUIRING_ARGUMENTS)
def test_bare_implemented_command_reports_required_arguments(command, capsys):
    assert main([command]) == ExitCode.USAGE_OR_SCHEMA

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"usage: ashare-agent {command}")
    assert "the following arguments are required:" in captured.err
    assert "not implemented" not in captured.err


def test_missing_command_returns_usage_error(capsys):
    assert main([]) == ExitCode.USAGE_OR_SCHEMA

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "usage: ashare-agent [-h] "
        "{validate,seed,report,quote,source-check,collect,research,mirofish} ...\n"
    )


def test_console_entry_point_is_declared():
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject_path.open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert (
        pyproject["project"]["scripts"]["ashare-agent"]
        == "ashare_ai_agent.cli:main"
    )


def test_runtime_dependencies_have_tested_minimum_versions():
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject_path.open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert set(pyproject["project"]["dependencies"]) == {
        "jsonschema>=4.26.0",
        "referencing>=0.37.0",
        "httpx>=0.28.1",
        "html5lib>=1.1",
        "Jinja2>=3.1.6",
        "pypdf>=6.10.0,<7",
        "tzdata>=2025.2; platform_system == 'Windows'",
    }
    assert set(pyproject["project"]["optional-dependencies"]["test"]) == {
        "pytest",
        "ruff",
    }


def test_snapshot_schema_is_in_source_distribution():
    manifest = (
        Path(__file__).resolve().parents[1] / "MANIFEST.in"
    ).read_text(encoding="utf-8").splitlines()
    assert "include schemas/data-snapshot-v1.json" in manifest


def test_ci_runs_pinned_packaged_skill_validator():
    ci_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"
    ci = ci_path.read_text(encoding="utf-8")

    assert '"skills-ref==0.1.1"' in ci
    assert "agentskills validate skills/a-share-super-agent" in ci
