# Reusable GitHub project documentation template

This template is the default starting point for future open-source projects in
this workspace. It follows GitHub's practical README order: what the project
does, why it is useful, how to start, where the code lives, how it is tested,
how to contribute, and what boundaries apply.

## README structure

```markdown
# ProjectName

One-line positioning statement.

[![CI](...)](...)
[![License](...)](...)

<p align="center"><img src="docs/assets/project-cover.png" alt="Project cover"></p>

## What it is
Short explanation for a first-time visitor.

## Why it is useful
Three to five concrete user outcomes.

## Features
Keep each feature factual and verifiable.

## Quick start
The shortest supported install and first successful command.

## Usage
Copyable commands with expected outputs or links to examples.

## Architecture
One small diagram and a link to the detailed design.

## Repository map
Explain the important directories and ownership boundaries.

## Configuration and data
List sources, freshness, licenses, environment variables, and retention rules.

## Safety and limitations
State what the project never does and how failure is reported.

## Testing and release
Give the exact lint, test, build, and clean-install commands.

## Contributing
Link to CONTRIBUTING.md and the pull request template.

## Security
Link to SECURITY.md and explain what must never be pasted into issues.

## License
Name the license and link to LICENSE.
```

## Repository defaults

- Keep the public README concise; move deep reference material into `docs/`.
- Use relative links and repository-local images so GitHub renders them on every
  branch.
- Keep installation, first-run, test, and build commands copyable.
- Add a repository map for projects with more than a few runtime modules.
- Add issue templates and a pull request template before inviting contributors.
- Name data cut-offs, source hosts, freshness, license status, and failure modes.
- For report-producing projects, state the mandatory final format, explain domain
  terms in everyday language, and document real-browser acceptance checks.
- Never describe a plan, mock, fixture, or local check as a production claim.
- Never include credentials, raw private data, generated reports, caches, or
  build products in a public repository.

## AShareTrace adaptation

AShareTrace uses this template with a stricter research-only boundary:
`insufficient_data` is preferred to fabricated certainty, the risk veto cannot
be overridden by consensus, and no broker/order/payment capability exists. Each
analysis must also finish with browser-verified standalone HTML whose stock
terms are explained in language an ordinary user can understand.
