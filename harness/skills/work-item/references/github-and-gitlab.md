# GitHub and GitLab Intake

Supported inputs:
- GitHub shorthand or URL: `gh#123`, `owner/repo#123`, `https://github.com/owner/repo/issues/123`
- GitLab shorthand or URL: `gl#45`, `https://gitlab.com/group/project/-/issues/45`

Provider routing:
- GitHub prefers `gh issue view --json` / `gh api`, falling back to `GITHUB_TOKEN` REST API.
- GitLab prefers `glab issue view -F json`, falling back to `GITLAB_TOKEN` REST API.
- Non-200 or auth failures produce `needs-auth` or `blocked` diagnostics rather than silent empty specs.

Artifact output:
- Saves immutable scrubbed JSON under `<overlay>/raw/intake/<slug>.json` and Markdown requirement brief under `<overlay>/wiki/requirements/<slug>.md`.
