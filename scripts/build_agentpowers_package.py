"""Build the AgentPowers-compatible public package from the Codex Skill source."""

from __future__ import annotations

import argparse
import shutil
import tempfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL_SOURCE = ROOT / "skills" / "a-share-super-agent"
PACKAGE_TITLE = "AShareTrace"
PACKAGE_DESCRIPTION = (
    "Plain-language, research-only China A-share research with source tracking, "
    "freshness checks, three validation rounds, readable reports, and honest "
    "missing-data explanations."
)
PACKAGE_CATEGORY = "data"
PACKAGE_VERSION = "1.0.0"
PACKAGE_FILES = (
    "agents/openai.yaml",
    "references/mirofish-scenario.md",
    "references/report-contract.md",
    "references/risk-policy.md",
    "references/upstream-projects.md",
    "references/workflow.md",
    "scripts/calculate_scenario_weights.py",
)


def platform_skill_markdown() -> str:
    source = (SKILL_SOURCE / "SKILL.md").read_text(encoding="utf-8")
    _, _, body = source.split("---", 2)
    body = body.replace(
        "python skills/a-share-super-agent/scripts/calculate_scenario_weights.py",
        "python scripts/calculate_scenario_weights.py",
    )
    frontmatter = (
        "---\n"
        f"title: {PACKAGE_TITLE}\n"
        f'description: "{PACKAGE_DESCRIPTION}"\n'
        f"category: {PACKAGE_CATEGORY}\n"
        "---"
    )
    return frontmatter + body


def write_package(output_path: Path, version: str) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary_directory:
        staging = Path(temporary_directory)
        (staging / "SKILL.md").write_text(
            platform_skill_markdown(), encoding="utf-8", newline="\n"
        )
        (staging / "VERSION").write_text(
            f"{version}\n", encoding="utf-8", newline="\n"
        )
        shutil.copy2(ROOT / "LICENSE", staging / "LICENSE.md")

        for relative_path in PACKAGE_FILES:
            source_path = SKILL_SOURCE / relative_path
            destination_path = staging / relative_path
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, destination_path)

        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(staging).as_posix())
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an AgentPowers-compatible AShareTrace Skill ZIP."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "dist" / f"AShareTrace-AgentPowers-v{PACKAGE_VERSION}.zip",
    )
    parser.add_argument("--version", default=PACKAGE_VERSION)
    args = parser.parse_args()
    print(write_package(args.output, args.version).resolve())


if __name__ == "__main__":
    main()
