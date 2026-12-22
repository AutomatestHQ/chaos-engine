# Azure DevOps Work Item Intake

Supported inputs:
- Work item ID: `AB#456` (requires org/project config or env)
- Web or REST URL: `https://dev.azure.com/<org>/<project>/_workitems/edit/456`

Auth & CLI order:
- Prefers `az boards work-item show` when authenticated, then REST v7.1 using `AZURE_DEVOPS_EXT_PAT` or `ADO_PAT`.
- Emits structured `needs-auth` status with exact `az login` / env var instructions when unauthenticated.

Normalization:
- Strips legacy HTML tags (`<p>`, `<li>`, `<div>`, `<code>`, entities) into Markdown via `html_to_markdown`.
- Preserves repro steps, acceptance criteria field (`Microsoft.VSTS.Common.AcceptanceCriteria`), and parent feature links cleanly.
