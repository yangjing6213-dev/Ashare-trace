# Repository Rename: `ashare-ai-agent` to `ashare-trace`

AShareTrace is the public project brand for the repository formerly published
under an earlier account and project slug.

The current canonical repository URL is:

`https://github.com/yangjing6213-dev/Ashare-trace`

## What changed

- Public brand: `AShareTrace`
- Chinese brand: `A股循证研究`
- Repository slug: `ashare-trace`
- Public description: `Auditable, evidence-first research for China A-shares.`

## What did not change

The rename does not change the Python distribution, import path, CLI, Skill machine name, protocol identifiers, or research-only safety boundary:

- Distribution: `ashare-ai-agent`
- Import package: `ashare_ai_agent`
- CLI: `ashare-agent`
- Skill: `a-share-super-agent` and `$a-share-super-agent`
- State directory: `.ashare-agent`
- Output contract: `insufficient_data` on critical evidence failure
- No broker connectivity, order submission, account credentials, or guaranteed returns

Existing clones should update `origin` to the current URL. Downstream integrations should continue using the technical identifiers above.
