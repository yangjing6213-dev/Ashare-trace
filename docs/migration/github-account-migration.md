# GitHub account migration

## Purpose

Prepare AShareTrace for publication under a new GitHub account without mixing
public project files with local research archives, installed Skill copies,
credentials, reports, or marketplace packages.

This document does not authorize a remote change, repository creation, commit,
or push. It is a local handoff record.

## Authoritative source

Use `<workspace-root>\ashare-ai-agent` as the only project
repository to migrate. Its Git branch is `main` and its tracked files are the
candidate public manifest.

Do not use `<workspace-root>` as the new project repository. It
is an uncommitted research workspace containing upstream clones, audit caches,
temporary files, and a duplicate Skill. It must remain outside the public
manifest.

## Skill layout

The canonical Skill source is:

```text
skills/a-share-super-agent/
```

The installed local copy at `<codex-home>\skills\a-share-super-agent`
is a runtime copy, not the Git source. Before any local installation update,
compare it with the canonical source. The outer workspace copy at
`<workspace-root>\skills\a-share-super-agent` currently matches
the canonical source but is a compatibility duplicate; do not publish it a
second time.

The AgentPowers ZIP is a separate marketplace artifact. Build it from the
canonical Skill only:

```powershell
python scripts/build_agentpowers_package.py
```

The generated ZIP belongs under ignored `dist/`; it is not repository source
and it is not proof that AgentPowers accepted an upload.

## Keep out of the new repository

- `<workspace-root>\.audit\`
- `<workspace-root>\sources\`
- `<workspace-root>\reports\`
- `<workspace-root>\tmp\`
- local virtual environments, `.env` files, `.ashare-agent/`, `dist/`,
  browser data, provider responses, generated reports, and uploaded packages
- `skills/a-share-super-agent.backup-20260731-195216/`

These locations may contain upstream copies, generated artifacts, non-public
research material, or obsolete Skill content. Their presence does not make
them safe to publish.

## New repository URL replacement registry

The historical remote was `https://github.com/hqwzhu/ashare-trace.git`. The
verified current target is `https://github.com/yangjing6213-dev/Ashare-trace.git`.
Update these files in one reviewed change before changing `origin`:

| File | What to update |
| --- | --- |
| `README.md` | CI badge and clone commands |
| `README.zh-CN.md` | Clone commands |
| `pyproject.toml` | Homepage, Repository, Issues, Documentation URLs |
| `CITATION.cff` | `repository-code` and `url` |
| `docs/migration/repository-rename.md` | Canonical repository URL and migration history |
| `.git/config` | `origin` only after the target is confirmed |

Keep package name `ashare-ai-agent`, import name `ashare_ai_agent`, CLI
`ashare-agent`, and Skill name `a-share-super-agent`. A GitHub account change
does not require changing those compatibility identifiers.

## Required checks before any push

Run the checks from the project root after the new URL is known, before staging
or changing `origin`:

```powershell
python -m pytest -q
python -m ruff check src tests scripts
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-creator\scripts\quick_validate.py" skills/a-share-super-agent
git status --short
git diff --check
```

Then verify the exact target owner/repository, the target is empty or its
history is intentionally compatible, the authenticated account matches that
owner, and GitHub Actions workflow permission is available for the credential
that will push `.github/workflows/ci.yml`. Do not force-push, overwrite a
non-empty target, or upload a marketplace package as a substitute for GitHub
publication.

## Handoff inputs still required

The verified target remote URL is:

```text
https://github.com/yangjing6213-dev/Ashare-trace.git
```

The later write request must explicitly authorize changing this repository's
remote and pushing the reviewed manifest. A GitHub login and target URL alone
do not authorize publication.
