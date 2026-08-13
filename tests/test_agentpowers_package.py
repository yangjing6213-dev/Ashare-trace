import subprocess
import sys
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "build_agentpowers_package.py"
MIGRATION_GUIDE = ROOT / "docs" / "migration" / "github-account-migration.md"


def test_agentpowers_package_uses_the_verified_platform_layout(tmp_path):
    output_path = tmp_path / "AShareTrace-AgentPowers-v1.0.0.zip"

    subprocess.run(
        [sys.executable, str(BUILDER), "--output", str(output_path)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    with zipfile.ZipFile(output_path) as archive:
        names = set(archive.namelist())
        skill_markdown = archive.read("SKILL.md").decode("utf-8")
        version = archive.read("VERSION").decode("utf-8").strip()

    assert "SKILL.md" in names
    assert "LICENSE.md" in names
    assert "VERSION" in names
    assert "agents/openai.yaml" in names
    assert "scripts/calculate_scenario_weights.py" in names
    assert all(not name.startswith("ashare-trace/") for name in names)
    assert all(not name.startswith("assets/") for name in names)
    assert skill_markdown.startswith(
        "---\ntitle: AShareTrace\n"
        "description: \"Plain-language, research-only China A-share research "
    )
    assert "category: data\n---\n" in skill_markdown
    assert "\nname: ashare-trace\n" not in skill_markdown.split("---", 2)[1]
    assert "python scripts/calculate_scenario_weights.py" in skill_markdown
    assert "skills/a-share-super-agent/scripts/" not in skill_markdown
    assert version == "1.0.0"


def test_github_account_migration_uses_the_canonical_skill_source():
    guide = MIGRATION_GUIDE.read_text(encoding="utf-8")

    for value in (
        "<workspace-root>\\ashare-ai-agent",
        "skills/a-share-super-agent/",
        "<codex-home>\\skills\\a-share-super-agent",
        "scripts/build_agentpowers_package.py",
        "README.md",
        "README.zh-CN.md",
        "pyproject.toml",
        "CITATION.cff",
        "docs/migration/repository-rename.md",
    ):
        assert value in guide

    assert "C:\\Users\\HU" not in guide


def test_public_docs_do_not_contain_machine_specific_paths():
    for path in (ROOT / "docs").rglob("*"):
        if path.is_file() and path.suffix in {".md", ".json"}:
            content = path.read_text(encoding="utf-8")
            assert "C:\\Users\\HU" not in content
            assert "C:\\path\\to\\" not in content
