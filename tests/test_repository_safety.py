import email
import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "a-share-super-agent"
REFERENCES = {
    "workflow.md",
    "risk-policy.md",
    "report-contract.md",
    "mirofish-scenario.md",
    "upstream-projects.md",
}
PRODUCT_FILES = {
    "README.md",
    "README.zh-CN.md",
    ".env.example",
    "UPSTREAM_LOCK.json",
    "LICENSE",
    ".github/workflows/ci.yml",
    "docs/architecture.md",
    "docs/mirofish-setup.md",
    "docs/security.md",
    "docs/api-contract.md",
    "skills/a-share-super-agent/SKILL.md",
    "skills/a-share-super-agent/agents/openai.yaml",
    *(f"skills/a-share-super-agent/references/{name}" for name in REFERENCES),
}

PINNED_UPSTREAMS = {
    "TradingAgents": (
        "https://github.com/TauricResearch/TradingAgents.git",
        "a33fd4c0f134485a43553a2c23a63cb14adbd88f",
        "Apache-2.0",
    ),
    "daily_stock_analysis": (
        "https://github.com/ZhuLinsen/daily_stock_analysis.git",
        "e1e042096d31cb741929347d984186c70df89605",
        "MIT",
    ),
    "a-stock-data": (
        "https://github.com/simonlin1212/a-stock-data.git",
        "de6ee598db76f9414c55659775ad105eefee7776",
        "Apache-2.0",
    ),
    "UZI-Skill": (
        "https://github.com/wbh604/UZI-Skill.git",
        "fce996c33e70eddce8e375f53cd252b549eb3d7c",
        "MIT",
    ),
    "MiroFish": (
        "https://github.com/666ghj/MiroFish.git",
        "60757b3c825d577a1d7a86ab1ba6d5c21f51c261",
        "AGPL-3.0",
    ),
}
PINNED_UPSTREAM_DIRECTORY_KEYS = {
    re.sub(r"[^a-z0-9]+", "", name.casefold())
    for name in PINNED_UPSTREAMS
}
PINNED_UPSTREAM_EXPORT_SUFFIX = re.compile(
    r"(?:main|master|release|v?\d[a-z0-9]*|[0-9a-f]{7,40})\Z"
)
ARCHIVE_SUFFIXES = (
    ".tar.bz2",
    ".tar.gz",
    ".tar.zst",
    ".tar.xz",
    ".tgz",
    ".zip",
    ".tar",
)
BINARY_ASSET_SUFFIXES = {".gif", ".ico", ".jpeg", ".jpg", ".png", ".webp"}

HIGH_CONFIDENCE_SECRET_PATTERNS = (
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9][A-Za-z0-9_-]{23,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{24,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{36}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
_SECRET_OBFUSCATION_CONTROL = re.compile(r"\x1b|[\x80-\x9f]")


def is_binary_asset_path(relative: str) -> bool:
    return PurePosixPath(relative).suffix.casefold() in BINARY_ASSET_SUFFIXES

FORBIDDEN_TRACKED_DIRECTORIES = {
    ".ashare-agent",
    ".venv",
    ".pytest_cache",
    "__pycache__",
    "artifact",
    "artifacts",
    "build",
    "cache",
    "caches",
    "dist",
    "generated",
    "mirofish",
    "report",
    "reports",
    "run",
    "runs",
    "runtime",
    "runtimes",
    "source",
    "sources",
    "third_party",
    "upload",
    "uploads",
    "upstream",
    "upstreams",
    "vendor",
    "vendors",
    "venv",
}

GENERIC_GENERATED_ROOTS = {"report", "reports", "run", "runs", "source", "sources"}
MAX_SECRET_SCAN_BYTES = 4 * 1024 * 1024


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def workflow_action_references(source: str) -> list[str]:
    matches = re.finditer(
        r"""(?mx)
        (?: ^[ \t]*(?:-\s*)? | [{,][ \t]* )
        (?: "uses" | 'uses' | uses )[ \t]* : [ \t]*
        (?:
            "([^"\r\n#]+)"
            | '([^'\r\n#]+)'
            | ([^ \t\r\n,}\]]+)
        )
        """,
        source,
    )
    return [
        next(value for value in match.groups() if value is not None)
        for match in matches
    ]


def unpinned_workflow_action_references(source: str) -> list[str]:
    return [
        reference
        for reference in workflow_action_references(source)
        if not reference.startswith("./")
        and not re.fullmatch(r"[^@\s]+@[0-9a-fA-F]{40}", reference)
    ]


def tracked_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return sorted(
        os.fsdecode(path)
        for path in result.stdout.split(b"\0")
        if path
    )


def git_paths(root: Path, *arguments: str) -> list[str]:
    result = subprocess.run(
        ["git", *arguments, "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return sorted(
        os.fsdecode(path)
        for path in result.stdout.split(b"\0")
        if path
    )


def find_high_confidence_secrets(sources: dict[str, str]) -> list[str]:
    findings = set()
    for relative in sorted(sources):
        source = sources[relative]
        scanned_through = 0
        line_number = 1
        for match in _SECRET_OBFUSCATION_CONTROL.finditer(source):
            line_number += source[scanned_through : match.start()].count("\n")
            findings.add(f"{relative}:{line_number}")
            scanned_through = match.end()
        for line_number, line in enumerate(source.splitlines(), 1):
            if any(
                pattern.search(line)
                for pattern in HIGH_CONFIDENCE_SECRET_PATTERNS
            ):
                findings.add(f"{relative}:{line_number}")
    return sorted(findings)


def decode_secret_sources(content: bytes) -> list[str]:
    encodings = ["utf-8-sig"]
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.insert(0, "utf-16")
    elif len(content) >= 8 and len(content) % 2 == 0:
        for encoding in ("utf-16-le", "utf-16-be"):
            decoded = content.decode(encoding, errors="replace")
            printable = sum(
                character.isprintable() or character in "\r\n\t"
                for character in decoded
            )
            if decoded and printable / len(decoded) >= 0.7:
                encodings.append(encoding)
    return list(
        dict.fromkeys(
            content.decode(encoding, errors="replace")
            for encoding in encodings
        )
    )


def is_link_or_reparse(file_stat: os.stat_result) -> bool:
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    attributes = getattr(file_stat, "st_file_attributes", 0)
    return stat.S_ISLNK(file_stat.st_mode) or bool(attributes & reparse_flag)


def same_file_state(before, after) -> bool:
    return os.path.samestat(before, after) and all(
        getattr(before, field) == getattr(after, field)
        for field in ("st_size", "st_mtime_ns", "st_ctime_ns")
    )


def safe_worktree_file(
    root: Path, relative: str, max_file_bytes: int
) -> tuple[bytes | None, str | None]:
    path = PurePosixPath(relative)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        return None, "unsafe path"

    candidate = root.joinpath(*path.parts)
    scan_started = False

    def validate_path() -> os.stat_result | None:
        current = root
        for index, part in enumerate(path.parts):
            current /= part
            file_stat = current.lstat()
            if is_link_or_reparse(file_stat):
                return None
            if index < len(path.parts) - 1 and not stat.S_ISDIR(
                file_stat.st_mode
            ):
                return None
        if not stat.S_ISREG(file_stat.st_mode):
            return None
        return file_stat

    try:
        before = validate_path()
        if before is None:
            return None, "unsafe path"
        if before.st_size > max_file_bytes:
            return None, f"exceeds {max_file_bytes} bytes"
        scan_started = True

        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(candidate, flags)
        try:
            opened = os.fstat(descriptor)
            after = validate_path()
            if after is None or not stat.S_ISREG(opened.st_mode):
                return None, "unsafe path"
            if not os.path.samestat(before, opened) or not same_file_state(
                before, after
            ):
                return None, "changed during scan"
            if opened.st_size > max_file_bytes:
                return None, f"exceeds {max_file_bytes} bytes"

            chunks = []
            remaining = max_file_bytes + 1
            while remaining:
                chunk = os.read(descriptor, min(remaining, 64 * 1024))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            content = b"".join(chunks)
            opened_after_read = os.fstat(descriptor)
            path_after_read = validate_path()
            if path_after_read is None:
                return None, "unsafe path"
            if not same_file_state(
                opened, opened_after_read
            ) or not same_file_state(before, path_after_read):
                return None, "changed during scan"
            if len(content) > max_file_bytes:
                return None, f"exceeds {max_file_bytes} bytes"
            return content, None
        finally:
            os.close(descriptor)
    except FileNotFoundError:
        if not scan_started:
            return None, "missing path"
        return None, "changed during scan"
    except (OSError, ValueError):
        return None, "unsafe path"


def copy_tracked_worktree(repository: Path, destination: Path) -> None:
    repository = repository.resolve(strict=True)
    destination.mkdir(parents=True, exist_ok=False)
    for relative in git_paths(repository, "ls-files", "--cached"):
        content, error = safe_worktree_file(repository, relative, sys.maxsize)
        if error is not None or content is None:
            raise AssertionError(f"cannot copy tracked path {relative!r}: {error}")
        path = PurePosixPath(relative)
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def copy_release_worktree(repository: Path, destination: Path) -> None:
    repository = repository.resolve(strict=True)
    relative_paths = sorted(
        {
            *git_paths(repository, "ls-files", "--cached"),
            *git_paths(
                repository,
                "ls-files",
                "--others",
                "--exclude-standard",
            ),
        }
    )
    violations = tracked_artifact_violations(relative_paths)
    if violations:
        raise AssertionError(f"unsafe release paths: {violations}")
    destination.mkdir(parents=True, exist_ok=False)
    for relative in relative_paths:
        content, error = safe_worktree_file(
            repository, relative, MAX_SECRET_SCAN_BYTES
        )
        if error is not None or content is None:
            raise AssertionError(f"cannot copy release path {relative!r}: {error}")
        target = destination.joinpath(*PurePosixPath(relative).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def tree_digest(root: Path) -> tuple[tuple[str, str, str], ...]:
    digest = []

    def visit(path: Path, relative: str) -> None:
        try:
            file_stat = path.lstat()
        except FileNotFoundError:
            if relative == ".":
                digest.append((relative, "missing", ""))
                return
            raise AssertionError(f"tree changed while digesting {relative!r}")

        if is_link_or_reparse(file_stat):
            digest.append((relative, "link", os.readlink(path)))
            return
        if stat.S_ISREG(file_stat.st_mode):
            content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            digest.append((relative, "file", content_hash))
            return
        if stat.S_ISDIR(file_stat.st_mode):
            digest.append((relative, "directory", ""))
            for child in sorted(path.iterdir(), key=lambda candidate: candidate.name):
                child_relative = (
                    child.name if relative == "." else f"{relative}/{child.name}"
                )
                visit(child, child_relative)
            return
        digest.append((relative, "other", f"{stat.S_IFMT(file_stat.st_mode):o}"))

    visit(root, ".")
    return tuple(digest)


def repository_secret_scan(
    root: Path = ROOT, max_file_bytes: int = MAX_SECRET_SCAN_BYTES
) -> tuple[list[str], list[str]]:
    root = root.resolve(strict=True)
    secrets = set()
    unsafe_paths = []

    index = subprocess.run(
        ["git", "ls-files", "--stage", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    for record in index.stdout.split(b"\0"):
        if not record:
            continue
        metadata, encoded_path = record.split(b"\t", 1)
        mode, object_id, stage = metadata.split()
        relative = os.fsdecode(encoded_path)
        label = f"index:{relative}"
        if stage != b"0" or mode not in {b"100644", b"100755"}:
            unsafe_paths.append(f"{label}: unsafe index entry")
            continue

        size = subprocess.run(
            ["git", "cat-file", "-s", object_id.decode("ascii")],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            encoding="ascii",
        )
        if int(size.stdout.strip()) > max_file_bytes:
            unsafe_paths.append(f"{label}: exceeds {max_file_bytes} bytes")
            continue
        content = subprocess.run(
            ["git", "cat-file", "blob", object_id.decode("ascii")],
            cwd=root,
            check=True,
            capture_output=True,
        ).stdout
        if len(content) > max_file_bytes:
            unsafe_paths.append(f"{label}: exceeds {max_file_bytes} bytes")
            continue
        if is_binary_asset_path(relative):
            continue
        for source_text in decode_secret_sources(content):
            secrets.update(find_high_confidence_secrets({label: source_text}))

    working_paths = [
        ("worktree", relative)
        for relative in git_paths(root, "ls-files", "--cached")
    ]
    working_paths.extend(
        ("untracked", relative)
        for relative in git_paths(
            root, "ls-files", "--others", "--exclude-standard"
        )
    )
    for source, relative in sorted(working_paths):
        label = f"{source}:{relative}"
        content, violation = safe_worktree_file(
            root, relative, max_file_bytes
        )
        if source == "worktree" and violation == "missing path":
            continue
        if violation is not None:
            unsafe_paths.append(f"{label}: {violation}")
            continue
        if content is not None and not is_binary_asset_path(relative):
            for source_text in decode_secret_sources(content):
                secrets.update(
                    find_high_confidence_secrets({label: source_text})
                )

    return sorted(secrets), sorted(unsafe_paths)


def tracked_artifact_violations(paths: list[str]) -> list[str]:
    violations = []
    for relative in sorted(paths):
        normalized = relative.replace("\\", "/").casefold()
        path = PurePosixPath(normalized)
        parts = path.parts
        forbidden_parts = FORBIDDEN_TRACKED_DIRECTORIES - GENERIC_GENERATED_ROOTS
        has_pinned_upstream = any(
            is_pinned_upstream_artifact_part(part) for part in parts
        )
        if has_pinned_upstream or set(parts) & forbidden_parts or (
            len(parts) > 1 and parts[0] in GENERIC_GENERATED_ROOTS
        ):
            violations.append(relative)
            continue
        if path.name.startswith(".env") and normalized != ".env.example":
            violations.append(relative)
            continue
        if path.name in {"run-manifest.json", "scenario-seed.md"}:
            violations.append(relative)
            continue
        filename_tokens = set(re.split(r"[-_.]+", path.name))
        if path.suffix == ".pdf" or (
            "tushare" in filename_tokens
            and filename_tokens & {"raw", "payload"}
        ):
            violations.append(relative)
            continue
        if (
            path.name == "report.html"
            and normalized != "src/ashare_ai_agent/templates/report.html"
        ):
            violations.append(relative)
    return violations


def is_pinned_upstream_artifact_part(part: str) -> bool:
    candidate = part.casefold()
    for suffix in ARCHIVE_SUFFIXES:
        if candidate.endswith(suffix):
            candidate = candidate[: -len(suffix)]
            break
    else:
        candidate = candidate.rsplit(".", 1)[0]
    normalized = re.sub(r"[^a-z0-9]+", "", candidate)
    for upstream_key in PINNED_UPSTREAM_DIRECTORY_KEYS:
        if normalized == upstream_key:
            return True
        if (
            normalized.startswith(upstream_key)
            and PINNED_UPSTREAM_EXPORT_SUFFIX.fullmatch(
                normalized[len(upstream_key) :]
            )
        ):
            return True
    return False


def test_required_product_files_exist():
    missing = sorted(path for path in PRODUCT_FILES if not (ROOT / path).is_file())
    assert not missing, f"missing product files: {missing}"


def test_scenario_schema_copies_require_structured_reasoning_fields():
    fields = {
        "markdown",
        "supporting_mechanisms",
        "opposing_mechanisms",
        "observable_triggers",
        "invalidation_conditions",
    }
    schemas = [
        json.loads(read("schemas/scenario-v1.json")),
        json.loads(read("src/ashare_ai_agent/schemas/scenario-v1.json")),
    ]

    for schema in schemas:
        content = schema["$defs"]["content"]
        assert set(content["required"]) == fields
        for field in fields - {"markdown"}:
            definition = content["properties"][field]
            assert definition["type"] == "array"
            assert definition["minItems"] == 1
            assert definition["uniqueItems"] is True
            assert definition["items"] == {
                "type": "string",
                "minLength": 1,
                "pattern": ".*\\S.*",
            }


def test_skill_reference_documents_tiered_readiness_and_structured_content():
    reference = read("skills/a-share-super-agent/references/mirofish-scenario.md")

    for phrase in (
        "liveness",
        "configuration_readiness",
        "simulation_readiness",
        "provider_connectivity_verified",
        "supporting_mechanisms",
        "opposing_mechanisms",
        "observable_triggers",
        "invalidation_conditions",
    ):
        assert phrase in reference


def test_skill_frontmatter_and_progressive_disclosure():
    text = read("skills/a-share-super-agent/SKILL.md")
    assert len(text.splitlines()) < 500
    match = re.match(r"\A---\n(?P<header>.*?)\n---\n", text, re.DOTALL)
    assert match, "SKILL.md must start with YAML frontmatter"
    fields = {
        line.split(":", 1)[0].strip()
        for line in match.group("header").splitlines()
        if ":" in line
    }
    assert fields == {"name", "description"}
    assert "name: a-share-super-agent" in match.group("header")
    assert "A-share" in match.group("header")

    reference_dir = SKILL / "references"
    assert {path.name for path in reference_dir.iterdir() if path.is_file()} == REFERENCES
    for name in REFERENCES:
        assert f"](references/{name})" in text
    assert not any(path.is_dir() for path in reference_dir.iterdir())


def test_skill_preserves_research_and_validation_boundaries():
    corpus = "\n".join(
        [read("skills/a-share-super-agent/SKILL.md")]
        + [
            read(f"skills/a-share-super-agent/references/{name}")
            for name in sorted(REFERENCES)
        ]
    ).casefold()
    for role in (
        "data verifier",
        "fundamentals and valuation analyst",
        "technical and capital-flow analyst",
        "news and policy analyst",
        "risk auditor",
        "core adviser",
    ):
        assert role in corpus
    assert "research_only" in corpus
    assert "insufficient_data" in corpus
    assert "three validation rounds" in corpus
    assert "broker" in corpus and "move money" in corpus
    assert "guaranteed returns" in corpus
    assert "uzi task 5 safe adapter" in corpus
    assert "not as a native full uzi pipeline result" in corpus


def test_six_role_research_command_and_veto_are_documented():
    paths = (
        "README.md",
        "README.zh-CN.md",
        "docs/architecture.md",
        "docs/api-contract.md",
        "skills/a-share-super-agent/SKILL.md",
        "skills/a-share-super-agent/references/workflow.md",
        "skills/a-share-super-agent/references/risk-policy.md",
        "skills/a-share-super-agent/references/report-contract.md",
    )
    corpus = "\n".join(read(path) for path in paths).casefold()

    for path in paths:
        text = read(path).casefold()
        assert "ashare-agent research" in text, path
        assert "orchestration-v1" in text, path
    for phrase in (
        "irreversible risk veto",
        "exit code 3",
        "first-party provenance-tagged news and policy adapter",
        "not a complete fundamentals or news data product",
        "downstream of the frozen base analysis",
    ):
        assert phrase in corpus


def test_mirofish_skill_contract_is_non_authoritative_and_opt_in():
    text = read(
        "skills/a-share-super-agent/references/mirofish-scenario.md"
    ).casefold()
    for phrase in (
        "freeze the base evidence",
        "synthesized_scenario",
        "never assign a probability",
        "validate -> seed -> dry-run -> execute",
        "independent evidence",
        "confirmation gate",
        "must not alter",
        "conclusion",
        "confidence",
    ):
        assert phrase in text
    assert "order" in text


def test_openai_skill_metadata_is_minimal_and_valid():
    text = read("skills/a-share-super-agent/agents/openai.yaml")
    assert 'display_name: "AShareTrace｜A股循证研究"' in text
    assert (
        'short_description: "用看得懂的语言研究 A 股，并生成可直接打开的 HTML 报告"'
        in text
    )
    assert "$a-share-super-agent" in text
    assert "plain-language stock terms" in text
    assert "browser-verified standalone HTML report" in text
    assert "allow_implicit_invocation: true" in text
    assert "icon_" not in text and "brand_color" not in text


def test_upstream_lock_has_exact_reviewed_commits_and_boundaries():
    lock = json.loads(read("UPSTREAM_LOCK.json"))
    assert list(lock) == ["schema_version", "projects", "data_terms"]
    projects = lock["projects"]
    assert [project["name"] for project in projects] == list(PINNED_UPSTREAMS)
    for project in projects:
        url, commit, license_name = PINNED_UPSTREAMS[project["name"]]
        assert project["url"] == url
        assert project["commit"] == commit
        assert project["license"] == license_name
        assert project["use"]
        assert project["boundary"]
    mirofish = projects[-1]
    assert "separate" in mirofish["boundary"].casefold()
    assert "process" in mirofish["boundary"].casefold()
    assert "vendor" in mirofish["boundary"].casefold()
    assert "provider" in lock["data_terms"].casefold()


def test_environment_example_contains_only_safe_local_placeholders():
    lines = [
        line.strip()
        for line in read(".env.example").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    values = dict(line.split("=", 1) for line in lines)
    assert values == {
        "FLASK_HOST": "127.0.0.1",
        "FLASK_PORT": "5001",
        "LLM_API_KEY": "replace_me",
        "LLM_BASE_URL": "https://api.openai.com/v1",
        "LLM_MODEL_NAME": "gpt-4o-mini",
        "ZEP_API_KEY": "replace_me",
    }
    assert all("0.0.0.0" not in value for value in values.values())


def test_mirofish_configuration_docs_match_the_pinned_sidecar():
    documented_files = (
        ".env.example",
        "README.md",
        "README.zh-CN.md",
        "docs/mirofish-setup.md",
    )
    for relative in documented_files:
        text = read(relative)
        assert "OPENAI_API_KEY" not in text
        assert "MIROFISH_BASE_URL" not in text

    setup = read("docs/mirofish-setup.md")
    for field in (
        "FLASK_HOST",
        "FLASK_PORT",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL_NAME",
        "ZEP_API_KEY",
    ):
        assert field in setup
    assert "repository-root `.env`" in setup
    assert "--base-url" in setup
    for link in (
        "https://platform.openai.com/api-keys",
        "https://bailian.console.aliyun.com/",
        "https://app.getzep.com/",
    ):
        assert link in setup

    for phrase in (
        "Node.js 18 or newer",
        "uv --version",
        "Copy-Item .env.example .env",
        "cp .env.example .env",
        "npm run setup:backend",
        "npm run backend",
        "does not install frontend dependencies",
        "Get-NetTCPConnection",
        "ss -ltn",
        "ashare-agent mirofish health",
        "does not clone, install, configure, or start MiroFish",
    ):
        assert phrase in setup
    assert "npm run setup:all" not in setup

    for relative in ("README.md", "README.zh-CN.md"):
        text = read(relative)
        assert "LLM_API_KEY" in text
        assert "LLM_BASE_URL" in text
        assert "LLM_MODEL_NAME" in text
        assert "ZEP_API_KEY" in text
        assert "--base-url" in text
        assert "https://platform.openai.com/api-keys" in text
        assert "https://app.getzep.com/" in text


def test_mit_license_is_present_for_adapter():
    text = read("LICENSE")
    assert text.startswith("MIT License\n")
    assert "Permission is hereby granted, free of charge" in text
    assert "THE SOFTWARE IS PROVIDED \"AS IS\"" in text


def test_ci_covers_supported_platforms_and_clean_wheel_smoke():
    text = read(".github/workflows/ci.yml")
    assert (
        "actions/checkout@11d5960a326750d5838078e36cf38b85af677262"
        in text
    )
    assert (
        "actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065"
        in text
    )
    for value in (
        "ubuntu-latest",
        "windows-latest",
        '"3.11"',
        '"3.12"',
        '"3.13"',
        'pip install ".[test,build]"',
        "python -m pytest -q",
        "python -m build",
        "python -m venv",
        "& $agent --help",
        "& $agent quote --help",
        "& $agent validate",
        "& $agent report",
        "& $agent mirofish run",
        "& $agent mirofish validate-resume",
    ):
        assert value in text
    assert "dist/*.whl" in text
    assert "dist/*.tar.gz" in text
    assert text.count("python -m venv") == 2
    assert "$env:RUNNER_TEMP" in text
    assert "[guid]::NewGuid()" in text
    assert ".wheel-smoke" not in text and ".sdist-smoke" not in text
    assert "--execute" not in text
    assert "Scripts" in text and "bin" in text

    smoke_steps = re.findall(
        r"      - name: (?P<name>Install (?:wheel|sdist).*?)\n"
        r"(?P<body>.*?)(?=\n      - |\Z)",
        text,
        re.DOTALL,
    )
    assert {name for name, _ in smoke_steps} == {
        "Install wheel in a clean environment and smoke the console",
        "Install sdist in a clean environment and smoke the console",
    }
    for _, body in smoke_steps:
        assert "shell: pwsh" in body
        preference = body.index("$PSNativeCommandUseErrorActionPreference = $true")
        assert preference < body.index("python -m venv")
        assert body.count("& $agent") == 9

    workflow_files = sorted(
        path
        for pattern in ("*.yml", "*.yaml")
        for path in (ROOT / ".github" / "workflows").glob(pattern)
    )
    assert workflow_files
    for workflow in workflow_files:
        unpinned = unpinned_workflow_action_references(
            workflow.read_text(encoding="utf-8")
        )
        assert not unpinned, (
            f"{workflow.relative_to(ROOT)} has unpinned actions: {unpinned}"
        )
    reusable_workflow = """
jobs:
  delegated:
    uses: owner/repository/.github/workflows/reusable.yml@main
  local:
    uses: ./.github/workflows/local.yml
"""
    assert workflow_action_references(reusable_workflow) == [
        "owner/repository/.github/workflows/reusable.yml@main",
        "./.github/workflows/local.yml",
    ]
    assert unpinned_workflow_action_references(reusable_workflow) == [
        "owner/repository/.github/workflows/reusable.yml@main"
    ]


@pytest.mark.parametrize(
    "source",
    [
        'steps:\n  - "uses": owner/repository@main\n',
        "steps:\n  - uses : owner/repository@main\n",
        "steps: [{uses: owner/repository@main}]\n",
    ],
    ids=["quoted-key", "spaced-colon", "flow-mapping"],
)
def test_workflow_action_parser_covers_valid_yaml_key_forms(source):
    assert workflow_action_references(source) == ["owner/repository@main"]
    assert unpinned_workflow_action_references(source) == [
        "owner/repository@main"
    ]


def test_build_extra_supports_no_isolation_artifact_tests():
    config = tomllib.loads(read("pyproject.toml"))
    build_dependencies = set(config["project"]["optional-dependencies"]["build"])

    assert {"build", "setuptools>=77"} <= build_dependencies


def test_release_excludes_local_environments_and_generated_roots():
    assert "venv/" in read(".gitignore").splitlines()

    manifest_lines = set(read("MANIFEST.in").splitlines())
    for directory in (
        ".ashare-agent",
        ".venv",
        "MiroFish",
        "artifact",
        "artifacts",
        "build",
        "cache",
        "caches",
        "dist",
        "generated",
        "mirofish",
        "report",
        "reports",
        "run",
        "runs",
        "runtime",
        "runtimes",
        "source",
        "sources",
        "third_party",
        "upload",
        "uploads",
        "upstream",
        "upstreams",
        "vendor",
        "vendors",
        "venv",
    ):
        assert f"prune {directory}" in manifest_lines

    assert "graft src/ashare_ai_agent" in manifest_lines
    assert "graft src" not in manifest_lines
    assert "prune src" not in manifest_lines

    package_discovery = tomllib.loads(read("pyproject.toml"))["tool"]["setuptools"][
        "packages"
    ]["find"]
    assert package_discovery["include"] == ["ashare_ai_agent*"]


def test_copy_tracked_worktree_uses_current_indexed_files_only(tmp_path):
    repository = tmp_path / "repository"
    repository.mkdir()
    subprocess.run(
        ["git", "init", "-q"],
        cwd=repository,
        check=True,
        capture_output=True,
    )
    (repository / "docs").mkdir()
    (repository / "runtime").mkdir()
    (repository / "pyproject.toml").write_text("tracked\n", encoding="utf-8")
    public_doc = repository / "docs" / "public.md"
    public_doc.write_text("indexed content\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "--", "pyproject.toml", "docs/public.md"],
        cwd=repository,
        check=True,
        capture_output=True,
    )
    public_doc.write_text("current worktree content\n", encoding="utf-8")
    (repository / ".env.local").write_text("SECRET=sentinel\n", encoding="utf-8")
    (repository / "docs" / "private-api-key.txt").write_text(
        "private sentinel\n", encoding="utf-8"
    )
    (repository / "runtime" / "run-manifest.json").write_text(
        "runtime sentinel\n", encoding="utf-8"
    )

    source = tmp_path / "source"
    copy_tracked_worktree(repository, source)

    assert (source / "pyproject.toml").read_text(encoding="utf-8") == "tracked\n"
    assert (source / "docs" / "public.md").read_text(encoding="utf-8") == (
        "current worktree content\n"
    )
    assert not (source / ".env.local").exists()
    assert not (source / "docs" / "private-api-key.txt").exists()
    assert not (source / "runtime").exists()


def test_tree_digest_includes_relative_names_and_content_hashes(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    payload = tree / "payload.txt"
    payload.write_bytes(b"before\n")

    before = tree_digest(tree)
    payload.write_bytes(b"after\n")
    after = tree_digest(tree)

    assert before == (
        (".", "directory", ""),
        ("payload.txt", "file", hashlib.sha256(b"before\n").hexdigest()),
    )
    assert after == (
        (".", "directory", ""),
        ("payload.txt", "file", hashlib.sha256(b"after\n").hexdigest()),
    )
    assert after != before


def test_built_distributions_have_metadata_and_required_contents(tmp_path):
    root_egg_info = ROOT / "src" / "ashare_ai_agent.egg-info"
    root_egg_info_before = tree_digest(root_egg_info)
    source = tmp_path / "source"
    artifacts = tmp_path / "artifacts"
    copy_release_worktree(ROOT, source)
    injected_upstreams = (
        "Trading_Agents",
        "daily_stock_analysis",
        "a_stock_data",
        "UZI_Skill",
        "Miro_Fish",
    )
    for directory in injected_upstreams:
        package = source / "src" / directory
        package.mkdir()
        (package / "__init__.py").write_text(
            "INJECTED_UPSTREAM_SENTINEL = True\n", encoding="utf-8"
        )
    injected_modules = tuple(
        f"src/ashare_ai_agent/{name}.py"
        for name in (
            "TradingAgents",
            "daily_stock_analysis",
            "a_stock_data",
            "UZI_Skill",
            "MiroFish",
        )
    )
    for relative in injected_modules:
        (source / relative).write_text(
            "INJECTED_UPSTREAM_SENTINEL = True\n",
            encoding="utf-8",
        )
    injected_sdist_only = tuple(
        f"docs/{name}.zip"
        for name in (
            "TradingAgents",
            "daily_stock_analysis",
            "a_stock_data",
            "UZI_Skill",
            "MiroFish",
        )
    ) + (
        "docs/TradingAgents-main/module.py",
        "docs/daily_stock_analysis-master/module.py",
        "docs/TradingAgents-v1.2.3.zip",
        "docs/daily_stock_analysis-1.0.0.tar.gz",
        "docs/a_stock_data.tar.zst",
        "docs/MiroFish-release/module.py",
    )
    for relative in injected_sdist_only:
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("INJECTED_UPSTREAM_SENTINEL = True\n", encoding="utf-8")
    artifacts.mkdir()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--no-isolation",
            "--outdir",
            os.fspath(artifacts),
        ],
        cwd=source,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert tree_digest(root_egg_info) == root_egg_info_before

    wheel = next(artifacts.glob("*.whl"))
    sdist = next(artifacts.glob("*.tar.gz"))

    with zipfile.ZipFile(wheel) as archive:
        wheel_member_names = archive.namelist()
        wheel_files = set(wheel_member_names)
        wheel_contents = {
            info.filename: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir()
        }
        metadata_name = next(
            name for name in wheel_files if name.endswith(".dist-info/METADATA")
        )
        wheel_metadata = email.message_from_bytes(archive.read(metadata_name))
    assert {
        "ashare_ai_agent/announcement_events.py",
        "ashare_ai_agent/filing_extraction.py",
        "ashare_ai_agent/schemas/analysis-v1.json",
        "ashare_ai_agent/schemas/data-snapshot-v1.json",
        "ashare_ai_agent/schemas/orchestration-v1.json",
        "ashare_ai_agent/templates/report.html",
    } <= wheel_files

    with tarfile.open(sdist, "r:gz") as archive:
        sdist_member_names = [
            "/".join(PurePosixPath(member.name).parts[1:])
            for member in archive.getmembers()
            if len(PurePosixPath(member.name).parts) > 1
        ]
        members = {
            "/".join(PurePosixPath(member.name).parts[1:]): member
            for member in archive.getmembers()
            if member.isfile()
        }
        sdist_contents = {}
        for relative, member in members.items():
            extracted_member = archive.extractfile(member)
            assert extracted_member is not None
            sdist_contents[relative] = extracted_member.read()
        sdist_metadata = email.message_from_bytes(sdist_contents["PKG-INFO"])

    assert {
        ".env.example",
        "LICENSE",
        "README.md",
        "README.zh-CN.md",
        "UPSTREAM_LOCK.json",
        "docs/mirofish-setup.md",
        "examples/603266.SH/analysis.json",
        "schemas/analysis-v1.json",
        "schemas/data-snapshot-v1.json",
        "schemas/orchestration-v1.json",
        "skills/a-share-super-agent/SKILL.md",
        "src/ashare_ai_agent/announcement_events.py",
        "src/ashare_ai_agent/schemas/analysis-v1.json",
        "src/ashare_ai_agent/filing_extraction.py",
        "src/ashare_ai_agent/schemas/data-snapshot-v1.json",
        "src/ashare_ai_agent/schemas/orchestration-v1.json",
        "src/ashare_ai_agent/templates/report.html",
    } <= members.keys()
    assert "tests/test_repository_safety.py" not in members

    allowed_packaged_runtime_files = {
        "ashare_ai_agent/templates/report.html",
        "src/ashare_ai_agent/templates/report.html",
    }
    expected_injected_violations = {
        "wheel": {
            relative.removeprefix("src/")
            for relative in injected_modules
        },
        "sdist": {
            *injected_modules,
            *injected_sdist_only,
            "docs/TradingAgents-main",
            "docs/daily_stock_analysis-master",
            "docs/MiroFish-release",
        },
    }
    for label, member_names, contents in (
        ("wheel", wheel_member_names, wheel_contents),
        ("sdist", sdist_member_names, sdist_contents),
    ):
        artifact_paths = [
            relative
            for relative in member_names
            if relative.rstrip("/").casefold()
            not in allowed_packaged_runtime_files
        ]
        artifact_violations = tracked_artifact_violations(artifact_paths)
        missed_injected = sorted(
            expected_injected_violations[label] - set(artifact_violations)
        )
        assert not missed_injected, (
            f"{label} content gate missed injected upstream artifacts: "
            f"{missed_injected}"
        )
        unexpected_violations = sorted(
            set(artifact_violations) - expected_injected_violations[label]
        )
        assert not unexpected_violations, (
            f"{label} contains upstream, environment, or runtime artifacts: "
            f"{unexpected_violations}"
        )

        oversized = sorted(
            relative
            for relative, content in contents.items()
            if len(content) > MAX_SECRET_SCAN_BYTES
        )
        assert not oversized, f"{label} contains oversized members: {oversized}"

        decoded_sources = {}
        for relative, content in contents.items():
            if is_binary_asset_path(relative):
                continue
            for index, source_text in enumerate(decode_secret_sources(content)):
                decoded_sources[f"{label}:{relative}:decode-{index}"] = source_text
        secrets = find_high_confidence_secrets(decoded_sources)
        assert not secrets, f"{label} contains possible secrets: {secrets}"

    for metadata in (wheel_metadata, sdist_metadata):
        assert metadata["Summary"] == (
            "Offline-first, auditable A-share research with evidence provenance, "
            "three-round validation, and safe HTML reports."
        )
        assert metadata["Description-Content-Type"] == "text/markdown"
        assert metadata["License-Expression"] == "MIT"
        assert "# AShareTrace" in metadata.get_payload()


def test_readmes_document_complete_safe_first_run():
    clean_install_contracts = {
        "README.md": ("clean-installs the wheel", "clean-installs the sdist"),
        "README.zh-CN.md": (
            "全新虚拟环境安装 wheel",
            "全新虚拟环境安装 sdist",
        ),
    }
    for relative in ("README.md", "README.zh-CN.md"):
        text = read(relative)
        folded = text.casefold()
        assert (
            "git clone https://github.com/yangjing6213-dev/Ashare-trace.git"
            in text
        )
        for command in (
            "python -m build",
            "GetTempPath()",
            "NewGuid()",
            'Join-Path $installRoot "wheel"',
            'Join-Path $installRoot "sdist"',
            "mktemp -d",
        ):
            assert command in text, f"{relative} must document {command}"
        assert "python -m venv .wheel-install" not in text
        assert "python -m venv .sdist-install" not in text
        for phrase in (
            "python 3.11",
            "3.12",
            "3.13",
            "ashare-agent validate",
            "ashare-agent seed",
            "ashare-agent report",
            "ashare-agent mirofish health",
            "ashare-agent mirofish run",
            "603266.sh",
            "flask_host=127.0.0.1",
            "agpl",
            "research_only",
            "insufficient_data",
            "pytest",
        ):
            assert phrase in folded, f"{relative} must document {phrase}"
        for phrase in clean_install_contracts[relative]:
            assert phrase in folded, f"{relative} must document {phrase}"
        assert ".ashare-agent" in folded and "report.html" in folded
        assert "broker" in folded or "券商" in text
        assert "guarantee" in folded or "保证" in text
        assert "privacy" in folded or "隐私" in text
        assert "troubleshoot" in folded or "故障排查" in text
        assert "contribut" in folded or "贡献" in text
        assert "roadmap" in folded or "路线图" in text


def test_detailed_docs_cover_architecture_security_setup_and_api():
    architecture = read("docs/architecture.md").casefold()
    for phrase in (
        "immutable base evidence",
        "scenario namespace",
        "degradation",
        "analysis.json",
        "report.html",
        "run-manifest.json",
    ):
        assert phrase in architecture

    setup = read("docs/mirofish-setup.md").casefold()
    for phrase in (
        PINNED_UPSTREAMS["MiroFish"][1],
        "127.0.0.1",
        "confirm-external-data",
        "dry run",
        "llm",
        "zep",
        "current evidence hash",
        "pinned mirofish sha",
        "valid stage",
        "known persistent ids",
        "post submission status",
        "updated in place after each stage",
        "single-writer lock",
        "find and stop the other run",
        "ambiguous post",
        "project_id",
        "simulation_id",
        "report_id",
        ".bak",
        "temporary files",
        "incomplete rollback",
        "start a new output directory",
        "/api/graph/project/list",
        "/api/graph/project/<project_id>",
        "/api/simulation/list?project_id=<project_id>",
        "/api/simulation/<simulation_id>",
        "/api/report/check/<simulation_id>",
        "ashare-agent mirofish validate-resume",
        '"submissions"',
        '"generate_report"',
        '"status": "completed"',
        "positive proof",
        "graph_task_id",
        "prepare_task_id",
        "report_task_id",
        "backend/app/uploads/projects/<project_id>/files/",
        "remove the prior terminal timestamp",
        "/api/graph/tasks",
        '$candidateprojectid = "replace-with-verified-project-id"',
        '$candidatesimulationid = "replace-with-verified-simulation-id"',
        '"simulation_prepare"',
        '"report_generate"',
        "$_.metadata.project_id",
        "$_.metadata.simulation_id",
        "$_.metadata.report_id",
        "`paused`",
        "`stopping`",
    ):
        assert phrase in setup

    api_contract = read("docs/api-contract.md")
    for phrase in (
        "ashare-agent mirofish validate-resume INPUT MANIFEST [--json]",
        '"manifest_valid": true',
        '"manifest_path"',
        '"evidence_hash"',
        '"stage"',
        '"mirofish_commit"',
        "read-only",
        "offline",
        "does not prove sidecar resource ownership",
        "does not establish execution eligibility",
        "exit code 6",
    ):
        assert phrase in api_contract

    for relative in ("README.md", "README.zh-CN.md"):
        text = read(relative)
        assert "ashare-agent mirofish validate-resume --help" in text
        assert (
            "ashare-agent mirofish validate-resume analysis.json "
            ".ashare-agent/run/run-manifest.json --json"
        ) in text

    security = read("docs/security.md").casefold()
    for phrase in (
        "threat model",
        "secret",
        "terminal",
        "html",
        "endpoint",
        "retention",
        "0.0.0.0",
        "agpl",
        "process",
    ):
        assert phrase in security

    api = read("docs/api-contract.md").casefold()
    for phrase in (
        "decimal",
        "ascii",
        "research_only",
        "exit code",
        "0",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
    ):
        assert phrase in api
    assert "finite `0 < x <= 1800`" in api
    assert "0..1800" not in api


def test_scenario_contract_uses_the_schema_type_field_not_a_label():
    for relative in (
        "skills/a-share-super-agent/references/report-contract.md",
        "docs/api-contract.md",
    ):
        text = read(relative)
        assert "type: synthesized_scenario" in text
        assert "label:" not in text.casefold()


def test_tracked_tree_has_no_runtime_outputs_or_vendored_upstreams():
    violations = tracked_artifact_violations(tracked_files())
    assert not violations, f"tracked runtime or upstream artifacts: {violations}"


def test_tracked_artifact_variants_are_rejected_deterministically():
    forbidden = [
        ".env",
        ".ENV",
        ".env.local",
        ".env.production",
        "Config\\.Env.Local",
        "config/.env.example",
        "runtime/result.json",
        "generated/analysis.json",
        "artifact/result.json",
        "artifacts/result.json",
        "upstream/project/file.py",
        "upstreams/project/file.py",
        "sources/project/file.py",
        "vendor/project/file.py",
        "Vendor\\project\\file.py",
        "build/package.whl",
        "dist/package.tar.gz",
        "DIST\\package.tar.gz",
        "uploads/evidence.json",
        "runs/run-manifest.json",
        "reports/report.html",
        "mirofish/upstream.py",
        "tools/MiroFish/upstream.py",
        "third_party/package/file.py",
        "tools/third_party/package/file.py",
        "venv/Lib/site-packages/package.py",
        "tools/venv/Lib/site-packages/package.py",
        ".venv/Lib/site-packages/package.py",
        "tools/.venv/Lib/site-packages/package.py",
    ]
    allowed = [
        ".env.example",
        "examples/603266.SH/analysis.json",
        "src/ashare_ai_agent/templates/report.html",
        "SRC\\ASHARE_AI_AGENT\\TEMPLATES\\REPORT.HTML",
        "docs/source/selection.md",
        "src/ashare_ai_agent/report/formatter.py",
        "docs/run/operations.md",
        "run",
        "runs",
        "report",
        "reports",
        "source",
        "sources",
        "src/ashare_ai_agent/mirofish_client.py",
    ]
    assert tracked_artifact_violations(forbidden + allowed) == sorted(forbidden)


def test_official_filing_and_vendor_raw_artifacts_are_never_tracked():
    forbidden = [
        ".ashare-agent/cache/annual-report.pdf",
        "fixtures/603266-2025-annual-report.pdf",
        "fixtures/raw-tushare-income.json",
        "fixtures/tushare-payload.json",
        "fixtures/tushare_income_raw.json",
    ]

    assert tracked_artifact_violations(forbidden) == sorted(forbidden)


def test_all_pinned_upstream_directory_name_variants_are_rejected():
    variants = {
        "TradingAgents": ("TradingAgents", "trading-agents", "trading_agents"),
        "daily_stock_analysis": (
            "daily_stock_analysis",
            "daily-stock-analysis",
            "DailyStockAnalysis",
        ),
        "a-stock-data": ("a-stock-data", "a_stock_data", "AStockData"),
        "UZI-Skill": ("UZI-Skill", "uzi_skill", "UZISkill"),
        "MiroFish": ("MiroFish", "miro-fish", "miro_fish"),
    }
    paths = [
        f"src/{variant}/__init__.py"
        for upstream in PINNED_UPSTREAMS
        for variant in variants[upstream]
    ]
    paths.extend(
        f"tools/nested/{variant}/payload.py"
        for upstream in PINNED_UPSTREAMS
        for variant in variants[upstream]
    )

    assert tracked_artifact_violations(paths) == sorted(paths)


def test_pinned_upstream_single_files_archives_and_export_directories_are_rejected():
    names = (
        "TradingAgents",
        "daily_stock_analysis",
        "a_stock_data",
        "UZI_Skill",
        "MiroFish",
    )
    forbidden = [f"ashare_ai_agent/{name}.py" for name in names]
    forbidden.extend(
        f"artifacts/{name}{extension}"
        for name in names
        for extension in (".zip", ".tar.gz")
    )
    forbidden.extend(
        f"exports/{name}-{suffix}/module.py"
        for name in names
        for suffix in ("main", "master", "60757b3", "60757b3c825d577a1d7a86ab1ba6d5c21f51c261")
    )
    forbidden.extend(
        f"docs/{name}-{suffix}{extension}"
        for name in names
        for suffix in ("60757b3", "60757b3c825d577a1d7a86ab1ba6d5c21f51c261")
        for extension in (".zip", ".tar.gz")
    )
    forbidden.extend(
        (
            "docs/TradingAgents-v1.2.3.zip",
            "docs/daily_stock_analysis-1.0.0.tar.gz",
            "docs/a_stock_data.tar.zst",
            "docs/MiroFish-release/module.py",
        )
    )
    allowed = [
        "ashare_ai_agent/mirofish_client.py",
        "docs/mirofish-setup.md",
        "ashare_ai_agent/TradingAgents_adapter.py",
    ]

    assert tracked_artifact_violations(forbidden + allowed) == sorted(forbidden)


def test_secret_scanner_detects_plausible_tokens_even_in_test_assignments():
    plausible_token = "sk-" + "abcdefghijklmnop" + "qrstuvwxyz012345"
    source = "secret = '" + plausible_token + "'\n"
    assert find_high_confidence_secrets({"tests/synthetic_fixture.py": source}) == [
        "tests/synthetic_fixture.py:1"
    ]


def test_secret_scanner_detects_classic_github_tokens_but_not_placeholders():
    plausible_token = "ghp_" + "a1B2" * 9
    sources = {
        "untracked/credential.txt": "token=" + plausible_token,
        "docs/example.md": "token=ghp_your_token_here",
    }
    assert find_high_confidence_secrets(sources) == ["untracked/credential.txt:1"]


def test_secret_scanner_detects_token_split_by_c1_next_line():
    plausible_token = "ghp_" + "a1B2" * 9
    split = len(plausible_token) // 2
    source = "token=" + plausible_token[:split] + "\u0085" + plausible_token[split:]

    assert find_high_confidence_secrets({"untracked/credential.txt": source}) == [
        "untracked/credential.txt:1"
    ]


def test_secret_scanner_detects_token_split_by_c1_csi_sequence():
    plausible_token = "ghp_" + "c3D4" * 9
    split = len(plausible_token) // 2
    source = "token=" + plausible_token[:split] + "\x9b31m" + plausible_token[split:]

    assert find_high_confidence_secrets({"untracked/credential.txt": source}) == [
        "untracked/credential.txt:1"
    ]


@pytest.mark.parametrize("split", [5, 6], ids=["numeric-suffix", "alpha-suffix"])
@pytest.mark.parametrize(
    "interleaving",
    [
        "\x85",
        "\x9b31m",
        "\x9b31",
        "\x9b" + "1" * 40,
        "\x1b[31m",
        "\x1b[31",
        "\x1b[" + "1" * 40,
        "\x1b]title\x1b\\",
        "\x1b]title\x9c",
        "\x1b]title\x07",
        "\x1b]title",
        "\x1b]title\nmore\x07",
        "\x9dtitle\x1b\\",
        "\x9dtitle\x9c",
        "\x9dtitle\x07",
        "\x9dtitle",
        "\x1b]title\x1b[31mred\x1b\\",
    ],
)
def test_secret_scanner_detects_tokens_split_by_terminal_sequences(
    split, interleaving
):
    plausible_token = "ghp_" + "a1B2" * 9
    source = (
        "token="
        + plausible_token[:split]
        + interleaving
        + plausible_token[split:]
    )

    assert find_high_confidence_secrets({"untracked/credential.txt": source}) == [
        "untracked/credential.txt:1"
    ]


def test_secret_scanner_does_not_rescan_prefix_for_each_control_character():
    class CountForbiddenText(str):
        def count(self, *args, **kwargs):
            raise AssertionError("secret scanning must not repeatedly rescan prefixes")

    source = CountForbiddenText("\x1b" * 4096)

    assert find_high_confidence_secrets({"untracked/controls.txt": source}) == [
        "untracked/controls.txt:1"
    ]


def initialize_test_repository(root: Path) -> None:
    root.mkdir()
    subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
    subprocess.run(
        ["git", "config", "core.autocrlf", "false"], cwd=root, check=True
    )


def test_repository_secret_scan_covers_index_modified_and_untracked(tmp_path):
    repository = tmp_path / "repository"
    initialize_test_repository(repository)
    plausible_token = "ghp_" + "i7N6" * 9

    staged = repository / "staged.txt"
    staged.write_text("token=" + plausible_token + "\n", encoding="utf-8")
    modified = repository / "modified.txt"
    modified.write_text("token=ghp_your_token_here\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "staged.txt", "modified.txt"],
        cwd=repository,
        check=True,
    )

    staged.write_text("token=ghp_your_token_here\n", encoding="utf-8")
    modified.write_text("token=" + plausible_token + "\n", encoding="utf-8")
    untracked = repository / "untracked.txt"
    untracked.write_text("token=" + plausible_token + "\n", encoding="utf-8")

    secrets, unsafe_paths = repository_secret_scan(repository)
    assert unsafe_paths == []
    assert secrets == [
        "index:staged.txt:1",
        "untracked:untracked.txt:1",
        "worktree:modified.txt:1",
    ]


def test_repository_secret_scan_ignores_index_visibility_flags(tmp_path):
    plausible_token = "ghp_" + "f1L2" * 9
    results = {}
    for name, flag in (
        ("assume", "--assume-unchanged"),
        ("skip", "--skip-worktree"),
    ):
        repository = tmp_path / name
        initialize_test_repository(repository)
        tracked = repository / "tracked.txt"
        tracked.write_text("token=ghp_your_token_here\n", encoding="utf-8")
        subprocess.run(["git", "add", "tracked.txt"], cwd=repository, check=True)
        subprocess.run(
            ["git", "update-index", flag, "tracked.txt"],
            cwd=repository,
            check=True,
        )
        tracked.write_text("token=" + plausible_token + "\n", encoding="utf-8")
        results[name] = repository_secret_scan(repository)

    assert results == {
        "assume": (["worktree:tracked.txt:1"], []),
        "skip": (["worktree:tracked.txt:1"], []),
    }


def test_repository_secret_scan_handles_deleted_tracked_files(tmp_path):
    repository = tmp_path / "repository"
    initialize_test_repository(repository)
    tracked = repository / "tracked.txt"
    tracked.write_text("token=ghp_your_token_here\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=repository, check=True)
    tracked.unlink()

    assert repository_secret_scan(repository) == ([], [])


def test_repository_secret_scan_rejects_external_links(tmp_path):
    repository = tmp_path / "repository"
    initialize_test_repository(repository)
    plausible_token = "ghp_" + "s5T4" * 9
    external = tmp_path / "external"
    external.mkdir()
    (external / "credential.txt").write_text(
        "token=" + plausible_token + "\n", encoding="utf-8"
    )
    link = repository / "external-link"
    try:
        link.symlink_to(external, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", os.fspath(link), os.fspath(external)],
            check=True,
            capture_output=True,
        )

    secrets, unsafe_paths = repository_secret_scan(repository)
    assert secrets == []
    assert unsafe_paths
    assert all(path.startswith("untracked:external-link") for path in unsafe_paths)
    assert all(path.endswith(": unsafe path") for path in unsafe_paths)


def test_repository_secret_scan_rejects_oversized_files(tmp_path):
    repository = tmp_path / "repository"
    initialize_test_repository(repository)
    (repository / "large.txt").write_text("x" * 17, encoding="utf-8")

    secrets, unsafe_paths = repository_secret_scan(repository, max_file_bytes=16)
    assert secrets == []
    assert unsafe_paths == ["untracked:large.txt: exceeds 16 bytes"]


def test_same_file_state_requires_identity_and_stable_metadata():
    values = {
        "st_dev": 1,
        "st_ino": 2,
        "st_size": 3,
        "st_mtime_ns": 4,
        "st_ctime_ns": 5,
    }
    baseline = SimpleNamespace(**values)
    assert same_file_state(baseline, SimpleNamespace(**values))
    for field in values:
        changed = values | {field: values[field] + 1}
        assert not same_file_state(baseline, SimpleNamespace(**changed))


def test_repository_secret_scan_decodes_utf16(tmp_path):
    repository = tmp_path / "repository"
    initialize_test_repository(repository)
    plausible_token = "ghp_" + "u3V2" * 9
    content = "token=" + plausible_token + "\n"
    (repository / "utf16-le.txt").write_bytes(
        b"\xff\xfe" + content.encode("utf-16-le")
    )
    (repository / "utf16-be.txt").write_bytes(
        b"\xfe\xff" + content.encode("utf-16-be")
    )
    (repository / "utf16-no-bom.txt").write_bytes(content.encode("utf-16-le"))
    cjk_content = "中国市场研究数据" * 200 + "\n" + content
    (repository / "utf16-cjk-le.txt").write_bytes(
        cjk_content.encode("utf-16-le")
    )
    binary_content = (
        b"A\x00" * 200
        + b"\ntoken="
        + plausible_token.encode("ascii")
        + b"\n"
        + b"B\x00" * 200
    )
    (repository / "binary-ascii.txt").write_bytes(binary_content)

    secrets, unsafe_paths = repository_secret_scan(repository)
    assert unsafe_paths == []
    assert secrets == [
        "untracked:binary-ascii.txt:2",
        "untracked:utf16-be.txt:1",
        "untracked:utf16-cjk-le.txt:2",
        "untracked:utf16-le.txt:1",
        "untracked:utf16-no-bom.txt:1",
    ]


@pytest.mark.parametrize("repetitions", [1, 4, 32])
def test_utf16_guess_does_not_treat_safe_binary_as_control_obfuscation(
    repetitions
):
    decoded = decode_secret_sources(b"\x80\x00" * repetitions)

    assert not any(
        _SECRET_OBFUSCATION_CONTROL.search(source)
        for source in decoded
    )


def test_repository_secret_scan_excludes_ignored_files(tmp_path):
    repository = tmp_path / "repository"
    initialize_test_repository(repository)
    plausible_token = "ghp_" + "z9Y8" * 9
    (repository / ".gitignore").write_text(".ignored/\n", encoding="utf-8")
    ignored = repository / ".ignored"
    ignored.mkdir()
    (ignored / "credential.txt").write_text(
        "token=" + plausible_token + "\n", encoding="utf-8"
    )
    (repository / "visible.txt").write_text(
        "token=" + plausible_token + "\n", encoding="utf-8"
    )

    secrets, unsafe_paths = repository_secret_scan(repository)
    assert unsafe_paths == []
    assert secrets == ["untracked:visible.txt:1"]


def test_tracked_source_has_no_high_confidence_secrets():
    secrets, unsafe_paths = repository_secret_scan()
    assert not unsafe_paths, f"unsafe repository paths: {unsafe_paths}"
    assert not secrets, f"possible repository secrets: {secrets}"


def test_readme_skill_validation_is_portable_and_forces_utf8():
    powershell_call = (
        'python -X utf8 "$codexHome\\skills\\.system\\skill-creator\\scripts\\'
        'quick_validate.py" skills/a-share-super-agent'
    )
    bash_call = 'python -X utf8 "$validator" skills/a-share-super-agent'
    for relative in ("README.md", "README.zh-CN.md"):
        text = read(relative)
        assert r"C:\Users\HU" not in text
        assert "$env:USERPROFILE" in text
        assert "$HOME/.codex/skills/.system/skill-creator/" in text
        assert powershell_call in text
        assert bash_call in text


def test_live_quote_adapter_has_fixed_transport_and_no_execution_surface():
    market_data = read("src/ashare_ai_agent/market_data.py")
    cli = read("src/ashare_ai_agent/cli.py")

    for required in (
        "https://qt.gtimg.cn/q=",
        "https://hq.sinajs.cn/list=",
        "follow_redirects=False",
        "trust_env=False",
        "64 * 1024",
    ):
        assert required in market_data
    for prohibited in (
        "verify=False",
        "verify = False",
        "http://qt.gtimg.cn",
        "http://hq.sinajs.cn",
        "base_url",
    ):
        assert prohibited not in market_data
    for prohibited_flag in ("--provider-url", "--broker", "--order"):
        assert prohibited_flag not in cli


def test_live_quote_is_documented_but_ci_remains_offline():
    source_doc = read("docs/data-sources.md")
    api_contract = read("docs/api-contract.md")
    workflow = read("skills/a-share-super-agent/references/workflow.md")
    ci = read(".github/workflows/ci.yml")
    readme = read("README.md")
    readme_zh = read("README.zh-CN.md")

    for required in (
        "Tencent Finance",
        "Sina Finance",
        "data-provider terms",
        "availability",
        "research_only",
        "ashare-agent quote 603266.SH --json",
        "920xxx.BJ",
        "insufficient_data",
    ):
        assert required in source_doc
    for required in (
        "ashare-agent quote",
        "Tencent",
        "Sina",
        "insufficient_data",
        "factual quote evidence",
    ):
        assert required in workflow
    assert ci.count("& $agent quote --help") == 2
    assert "& $agent quote 603266" not in ci
    assert "httpx.MockTransport" in read("tests/test_market_data.py")
    assert "docs/data-sources.md" in readme
    assert "docs/data-sources.md" in readme_zh
    assert "920xxx.BJ" in api_contract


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


def test_live_probe_source_never_prints_or_serializes_secret_material():
    source = read("tests/live/source_probe.py")

    assert 'os.environ["TUSHARE_TOKEN"]' not in source
    assert "authorization" not in source.casefold()
    assert "cookie" not in source.casefold()
    assert "raw_payload" not in source.casefold()
    assert "print(" not in source


def test_live_probe_uses_production_paths_and_sanitized_atomic_manifest():
    source = read("tests/live/source_probe.py")

    for required in (
        "ASHARE_LIVE_TESTS",
        "TushareHttpClient",
        "ExchangeAnnouncementClient",
        "DataCollector",
        "httpx.MockTransport",
        '"600519.SH"',
        '"000858.SZ"',
        '"920670.BJ"',
        "secret_material_included",
        "NamedTemporaryFile",
        ".replace(",
    ):
        assert required in source
    for prohibited in ("request_body", "pdf_body", "cache_path", "full_values"):
        assert prohibited not in source.casefold()


def test_live_probe_retains_sanitized_manifest_on_unexpected_failure(monkeypatch):
    monkeypatch.setenv("ASHARE_LIVE_TESTS", "1")
    module_path = ROOT / "tests" / "live" / "source_probe.py"
    spec = importlib.util.spec_from_file_location("ashare_live_probe_test", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    captured = {}

    def fail_unexpectedly():
        raise RuntimeError("tushare-canary-" + "Z" * 32)

    monkeypatch.setattr(module, "_tushare_probes", fail_unexpectedly)
    monkeypatch.setattr(module, "_write_manifest", captured.update)

    assert module.main() == 4
    serialized = json.dumps(captured, sort_keys=True)
    assert "tushare-canary-" not in serialized
    assert captured["secret_material_included"] is False
    assert captured["probes"][0]["provider"] == "live_probe"


def test_live_probe_attributes_pdf_failures_to_attachment_host(monkeypatch):
    monkeypatch.setenv("ASHARE_LIVE_TESTS", "1")
    module_path = ROOT / "tests" / "live" / "source_probe.py"
    spec = importlib.util.spec_from_file_location("ashare_live_probe_host_test", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    records = {
        "SH": module.AnnouncementRecord(
            "sse-1",
            "600519.SH",
            "Kweichow Moutai",
            "Annual report",
            date(2026, 3, 31),
            "annual_report",
            "https://static.sse.com.cn/disclosure/test.pdf",
            "SH",
        ),
        "SZ": module.AnnouncementRecord(
            "szse-1",
            "000858.SZ",
            "Wuliangye",
            "Annual report",
            date(2026, 3, 31),
            "annual_report",
            "https://disc.static.szse.cn/disc/test.pdf",
            "SZ",
        ),
        "BJ": module.AnnouncementRecord(
            "bse-1",
            "920670.BJ",
            "Test issuer",
            "Annual report",
            date(2026, 3, 31),
            "annual_report",
            "https://www.bse.cn/disclosure/test.pdf",
            "BJ",
        ),
    }

    class FailingPdfClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def download_pdf(self, record, *, remaining_bytes):
            raise module.SourceFailure(
                record.exchange.casefold(),
                "permission_denied",
                transport_failure=False,
            )

    def fake_page(client, code, start, end, page, *, annual_only=False):
        record = records[code[-2:]]
        return SimpleNamespace(records=[record], total_pages=1, raw_hash="a" * 64)

    monkeypatch.setattr(module, "ExchangeAnnouncementClient", FailingPdfClient)
    monkeypatch.setattr(module, "_exchange_page", fake_page)

    probes, exit_code = module._exchange_probes(date(2026, 8, 2))
    failures = {
        (probe["provider"], probe["endpoint_host"])
        for probe in probes
        if probe["status"] == "failed"
    }
    passed = {
        (probe["provider"], probe["endpoint_host"])
        for probe in probes
        if probe["status"] == "passed"
    }

    assert ("sse:ordinary", "query.sse.com.cn") in passed
    assert ("szse:ordinary", "www.szse.cn") in passed
    assert ("bse:ordinary", "www.bse.cn") in passed
    assert ("sse:pdf", "static.sse.com.cn") in failures
    assert ("szse:pdf", "disc.static.szse.cn") in failures
    assert ("bse:pdf", "www.bse.cn") in failures
    assert exit_code == 3


def test_live_probe_sanitizes_official_filing_provenance(monkeypatch):
    monkeypatch.setenv("ASHARE_LIVE_TESTS", "1")
    module_path = ROOT / "tests" / "live" / "source_probe.py"
    spec = importlib.util.spec_from_file_location(
        "ashare_live_probe_filing_test", module_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    checked_fields = [
        "basic_eps",
        "total_revenue",
        "revenue",
        "operate_profit",
        "total_profit",
        "n_income",
        "n_income_attr_p",
    ]
    snapshot = {
        "cutoff_at": "2026-08-02T15:00:00+08:00",
        "observations": [
            {
                "instrument_code": "603266.SH",
                "exchange": "SH",
                "dataset_type": "official_filing_extraction",
                "retrieved_at": "2026-08-02T14:10:00+08:00",
                "provider": "Shanghai Stock Exchange",
                "source_url": "https://static.sse.com.cn/report.pdf",
                "source_status": "ok",
                "raw_hash": "a" * 64,
                "unit": "mixed",
                "report_version": {
                    "ann_date": "20260331",
                    "f_ann_date": "20260331",
                },
                "values": {
                    "fiscal_period": "2025-12-31",
                    "official_published_date": "2026-03-31",
                    "publication_date_delta_days": 0,
                    "freshness_days_at_cutoff": 124,
                    "statement_page_start": 95,
                    "statement_page_end": 96,
                    "statement_unit_text": "单位：元 币种：人民币",
                    "pdf_size_bytes": 123456,
                    "cross_checked_fields": checked_fields,
                    "cross_check_status": "matched",
                    "official_revenue": "100.00",
                    "tushare_revenue": "100.00",
                },
            }
        ],
    }

    probe, exit_code = module._official_filing_probe(snapshot, "603266.SH")

    assert exit_code == 0
    assert probe["status"] == "passed"
    assert probe["instrument_code"] == "603266.SH"
    assert probe["exchange"] == "SH"
    assert probe["fiscal_period"] == "2025-12-31"
    assert probe["endpoint_host"] == "static.sse.com.cn"
    assert probe["cutoff_at"] == "2026-08-02T15:00:00+08:00"
    assert probe["freshness_days"] == 124
    assert probe["checked_fields"] == checked_fields
    serialized = json.dumps(probe, ensure_ascii=False, sort_keys=True)
    assert "official_revenue" not in serialized
    assert "tushare_revenue" not in serialized
    assert "report.pdf" not in serialized


def test_live_probe_official_filing_metadata_fails_closed(monkeypatch):
    monkeypatch.setenv("ASHARE_LIVE_TESTS", "1")
    module_path = ROOT / "tests" / "live" / "source_probe.py"
    spec = importlib.util.spec_from_file_location(
        "ashare_live_probe_filing_failure_test", module_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    probe, exit_code = module._official_filing_probe(
        {"cutoff_at": "2026-08-02T15:00:00+08:00", "observations": []},
        "920670.BJ",
    )

    assert exit_code == 3
    assert probe["status"] == "failed"
    assert probe["instrument_code"] == "920670.BJ"


def test_live_probe_sanitizes_official_announcement_events(monkeypatch):
    monkeypatch.setenv("ASHARE_LIVE_TESTS", "1")
    module_path = ROOT / "tests" / "live" / "source_probe.py"
    spec = importlib.util.spec_from_file_location(
        "ashare_live_probe_event_test", module_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    secret_title = "SENSITIVE-TITLE-MUST-NOT-LEAK"
    snapshot = {
        "cutoff_at": "2026-08-02T15:00:00+08:00",
        "coverage": [
            {
                "dataset_id": "official_announcement_events",
                "complete": True,
            }
        ],
        "gaps": [],
        "observations": [
            {
                "observation_id": "official-event-" + "a" * 64,
                "instrument_code": "603266.SH",
                "exchange": "SH",
                "dataset_type": "official_announcement_event",
                "source_status": "ok",
                "source_url": "https://query.sse.com.cn/report.pdf",
                "raw_hash": "a" * 64,
                "values": {
                    "title": secret_title,
                    "published_date": "2026-07-31",
                    "event_types": ["governance"],
                    "classification_scope": "title_metadata_only",
                    "cutoff_at": "2026-08-02T15:00:00+08:00",
                    "freshness_days_at_cutoff": 2,
                },
            }
        ],
    }

    probe, exit_code = module._official_announcement_event_probe(
        snapshot, "603266.SH"
    )

    assert exit_code == 0
    assert probe["status"] == "passed"
    assert probe["instrument_code"] == "603266.SH"
    assert probe["exchange"] == "SH"
    assert probe["source_hosts"] == ["query.sse.com.cn"]
    assert probe["event_type_counts"] == {"governance": 1}
    assert probe["newest_publication_date"] == "2026-07-31"
    assert probe["newest_freshness_days"] == 2
    serialized = json.dumps(probe, ensure_ascii=False, sort_keys=True)
    assert secret_title not in serialized
    assert "title" not in serialized.casefold()


def test_live_probe_reports_sanitized_collector_gap_codes(monkeypatch):
    monkeypatch.setenv("ASHARE_LIVE_TESTS", "1")
    module_path = ROOT / "tests" / "live" / "source_probe.py"
    spec = importlib.util.spec_from_file_location(
        "ashare_live_probe_collector_gap_test", module_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakeCollector:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def collect(self, code, as_of):
            snapshot = {
                "cutoff_at": "2026-08-02T15:00:00+08:00",
                "observations": [],
                "gaps": [
                    {
                        "gap_id": "moneyflow.unavailable",
                        "code": "unavailable",
                        "dataset_type": "moneyflow",
                    }
                ],
            }
            return SimpleNamespace(
                exit_code=3,
                snapshot=SimpleNamespace(snapshot=snapshot, snapshot_hash="a" * 64),
            )

    monkeypatch.setattr(module, "DataCollector", FakeCollector)

    probes, exit_code = module._collector_probes(date(2026, 8, 2))
    collector_probes = [
        probe for probe in probes if probe["provider"].startswith("data_collector:")
    ]

    assert exit_code == 3
    assert len(collector_probes) == 3
    assert all(
        probe["gap_codes"] == ["moneyflow.unavailable"]
        for probe in collector_probes
    )


def test_auditable_data_commands_lineage_and_license_are_documented():
    required = (
        "data-snapshot-v1",
        "ashare-agent source-check --json",
        "ashare-agent collect 603266.SH --output snapshot.json --json",
        "ashare-agent research snapshot.json --output orchestration.json --json",
        "raw_hash -> snapshot_hash -> input_hash -> evidence_hash",
        "personal_noncommercial",
        "review_required",
        "provider_derived",
        "insufficient_data",
        "research_only",
    )
    for relative in (
        "README.md",
        "README.zh-CN.md",
        "skills/a-share-super-agent/references/workflow.md",
    ):
        contents = read(relative)
        for value in required:
            assert value in contents, f"{relative} missing {value}"


def test_release_scope_is_explicitly_incomplete():
    required = (
        "not a complete stock adviser",
        "not a forecasting system",
        "not an authoritative capital-flow source",
        "not a commercial data service",
        "not an order execution product",
    )
    for relative in (
        "README.md",
        "README.zh-CN.md",
        "docs/architecture.md",
        "skills/a-share-super-agent/SKILL.md",
    ):
        contents = read(relative)
        for value in required:
            assert value in contents, f"{relative} missing {value}"


def test_tushare_token_is_environment_only():
    assert "TUSHARE_TOKEN=" not in read(".env.example")
    assert "--token" not in read("src/ashare_ai_agent/cli.py")
    for relative in ("README.md", "README.zh-CN.md", "docs/security.md"):
        assert "TUSHARE_TOKEN" in read(relative)


def test_skill_requires_snapshot_roles_veto_report_and_license_gate():
    skill = read("skills/a-share-super-agent/SKILL.md")
    workflow = read("skills/a-share-super-agent/references/workflow.md")
    risk = read("skills/a-share-super-agent/references/risk-policy.md")
    report = read("skills/a-share-super-agent/references/report-contract.md")

    for value in (
        "source-check",
        "collect",
        "snapshot_hash",
        "six roles",
        "license gate",
    ):
        assert value in skill
    for value in (
        "exactly three validation rounds",
        "irreversible risk veto",
        "provider_derived",
        "cannot alter direction, confidence, or veto",
    ):
        assert value in workflow
    assert "official filing extraction" in risk.casefold()
    assert "historical independence" in risk.casefold()
    assert "raw_hash -> snapshot_hash -> input_hash -> evidence_hash" in report


def test_skill_and_readmes_require_plain_language_browser_verified_html():
    skill = read("skills/a-share-super-agent/SKILL.md")
    report_contract = read(
        "skills/a-share-super-agent/references/report-contract.md"
    )
    workflow = read("skills/a-share-super-agent/references/workflow.md")
    guide = read("docs/report-language-guide.md")

    assert "Every A-share analysis must end with" in skill
    assert "standalone UTF-8 HTML report" in skill
    assert "browser verification" in workflow
    assert "plain-language explanation" in report_contract
    assert "internal status codes" in report_contract
    for value in (
        "股票术语",
        "白话解释",
        "insufficient_data",
        "资料不足，暂时不能判断",
        "桌面端",
        "手机端",
    ):
        assert value in guide
    assert "Every A-share analysis ends with a standalone HTML report" in read(
        "README.md"
    )
    assert "每次 A 股分析都必须生成一份独立 HTML 报告" in read(
        "README.zh-CN.md"
    )


def test_official_filing_evidence_contract_is_documented_end_to_end():
    required_by_document = {
        "README.md": (
            "official_filing_extraction",
            "seven fields",
            "code",
            "exchange",
            "fiscal period",
            "cut-off",
            "freshness",
            "source URL",
            "insufficient_data",
            "risk veto",
            "research_only",
        ),
        "README.zh-CN.md": (
            "official_filing_extraction",
            "seven fields",
            "code",
            "exchange",
            "fiscal period",
            "cut-off",
            "freshness",
            "source URL",
            "insufficient_data",
            "risk veto",
            "research_only",
        ),
        "docs/data-sources.md": (
            "official_filing_extraction",
            "seven fields",
            "fiscal period",
            "source URL",
            "retrieved_at",
            "original unit",
            "freshness",
        ),
        "docs/architecture.md": (
            "official_filing_extraction",
            "seven fields",
            "risk veto",
            "insufficient_data",
        ),
        "docs/security.md": (
            "official PDF",
            "raw Tushare payload",
            "not be committed",
        ),
        "docs/api-contract.md": (
            "official_filing_extraction",
            "seven fields",
            "code",
            "exchange",
            "fiscal period",
            "cut-off",
            "freshness",
            "source URL",
            "retrieved_at",
            "original unit",
            "insufficient_data",
            "risk veto",
            "research_only",
        ),
        "skills/a-share-super-agent/SKILL.md": (
            "official_filing_extraction",
            "seven fields",
            "code",
            "exchange",
            "fiscal period",
            "cut-off",
            "freshness",
            "source URL",
            "insufficient_data",
            "risk veto",
            "research_only",
        ),
        "skills/a-share-super-agent/references/report-contract.md": (
            "official_filing_extraction",
            "seven fields",
            "code",
            "exchange",
            "fiscal period",
            "cut-off",
            "freshness",
            "source URL",
            "retrieved_at",
            "original unit",
            "insufficient_data",
            "risk veto",
            "research_only",
        ),
    }
    for relative, required in required_by_document.items():
        contents = read(relative)
        for value in required:
            assert value.casefold() in contents.casefold(), (
                f"{relative} missing {value}"
            )


def test_official_filing_parser_limits_and_non_fallbacks_are_documented():
    contents = read("docs/data-sources.md")
    for value in (
        "basic_eps",
        "total_revenue",
        "revenue",
        "operate_profit",
        "total_profit",
        "n_income",
        "n_income_attr_p",
        "CNY/share",
        "50 MiB",
        "400 pages",
        "20 MiB",
        "60-second",
        "one calendar day",
        "MarkItDown",
        "OCR",
        "LLM",
        "not factual extraction fallbacks",
    ):
        assert value.casefold() in contents.casefold(), f"missing {value}"


def test_official_announcement_event_contract_is_documented_end_to_end():
    required_by_document = {
        "README.md": (
            "official_announcement_event",
            "title_metadata_only",
            "code",
            "exchange",
            "cut-off",
            "freshness",
            "insufficient_data",
            "risk veto",
        ),
        "README.zh-CN.md": (
            "official_announcement_event",
            "title_metadata_only",
            "code",
            "exchange",
            "cut-off",
            "freshness",
            "insufficient_data",
            "risk veto",
        ),
        "docs/data-sources.md": (
            "official_announcement_event",
            "title_metadata_only",
            "first-party",
            "cut-off",
            "freshness",
        ),
        "docs/architecture.md": (
            "official_announcement_event",
            "first-party policy",
            "corporate_actions_status",
            "insufficient_data",
        ),
        "docs/security.md": (
            "announcement title",
            "raw payload",
            "not be committed",
        ),
        "docs/api-contract.md": (
            "official_announcement_event",
            "title_metadata_only",
            "code",
            "exchange",
            "cut-off",
            "freshness",
            "insufficient_data",
        ),
        "skills/a-share-super-agent/SKILL.md": (
            "official_announcement_event",
            "title_metadata_only",
            "first-party policy",
            "risk veto",
            "research_only",
        ),
        "skills/a-share-super-agent/references/report-contract.md": (
            "official_announcement_event",
            "title_metadata_only",
            "code",
            "exchange",
            "cut-off",
            "freshness",
            "insufficient_data",
        ),
    }
    for relative, required in required_by_document.items():
        contents = read(relative)
        for value in required:
            assert value.casefold() in contents.casefold(), (
                f"{relative} missing {value}"
            )


def test_ci_runs_ruff_and_snapshot_console_smoke():
    ci = read(".github/workflows/ci.yml")

    assert "python -m ruff check src tests scripts" in ci
    assert ci.count("& $agent source-check --help") == 2
    assert ci.count("& $agent collect --help") == 2
    assert ci.count("& $agent research --help") == 2
    assert "data-snapshot-v1.json" in ci
    assert "ASHARE_LIVE_TESTS=1" not in ci


def test_scenario_weight_and_weekly_chart_skill_contract_is_documented():
    skill_paths = (
        "skills/a-share-super-agent/SKILL.md",
        "skills/a-share-super-agent/references/report-contract.md",
        "skills/a-share-super-agent/references/risk-policy.md",
        "skills/a-share-super-agent/references/workflow.md",
    )
    combined = "\n".join(read(path) for path in skill_paths)

    for phrase in (
        "evidence-weighted scenario weights",
        "20 completed A-share trading sessions",
        "6 to 12 months",
        "five latest completed A-share trading sessions",
        "calculate_scenario_weights.py",
        "not calibrated forecast probabilities",
        "research_only",
        "insufficient_data",
        "irreversible risk veto",
    ):
        assert phrase.casefold() in combined.casefold(), f"missing {phrase}"

    assert "never connect a broker" in combined.casefold()
    assert "weekly candlestick" in read("README.md").casefold()
    assert "证据加权情景比例" in read("README.zh-CN.md")
    assert "五个交易日" in read("README.zh-CN.md")
    assert (
        ROOT
        / "skills"
        / "a-share-super-agent"
        / "scripts"
        / "calculate_scenario_weights.py"
    ).is_file()
