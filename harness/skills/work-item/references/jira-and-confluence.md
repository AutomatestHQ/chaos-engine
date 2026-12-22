# Jira and Confluence Intake

Supported inputs:
- Issue key: `PROJ-123` (with `JIRA_BASE_URL` env/config)
- Browse or API URL: `https://org.atlassian.net/browse/PROJ-123`

Auth & failsafe:
- Uses `JIRA_BASE_URL`, `JIRA_EMAIL`, and `JIRA_API_TOKEN` from environment variables.
- Never echoes credentials or tokens into raw artifacts; secrets pass through `secret_guard.scrub`.
- Missing credentials emit structured `needs-auth` remediation without crashing.

Normalization:
- Converts Atlassian Document Format (ADF) trees into clean Markdown headings, bullets, code fences, and inline links via `adf_to_markdown`.
- Maps linked Confluence pages and issue links inside `<overlay>/wiki/requirements/<slug>.md`.
