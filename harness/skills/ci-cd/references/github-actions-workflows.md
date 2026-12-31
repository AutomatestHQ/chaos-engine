# GitHub Actions CI/CD Workflows & Matrix Patterns

Load when writing, optimizing, or auditing `.github/workflows/*.yml` and composite actions under `.github/actions/`.

## 1. Speed & Cost Controls

- **Path filtering:** run heavy test/build workflows only when relevant paths change (`on.pull_request.paths` or changed-file gate—never skip required branch-protection checks).
- **Concurrency:** cancel obsolete PR runs (`group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}`, `cancel-in-progress: true` on PRs; `false` on `main`), including superseded Dependabot runs.
- **Dependabot single-runner guardrail:** repos on a single self-hosted runner MUST set `groups` + `open-pull-requests-limit` (`<= 3`, e.g. `2-3`) per `.github/dependabot.yml` update entry to prevent runner starvation; lint with `python3 scripts/ci/check_dependabot_guardrail.py` (repo-only).
- **Matrices & Sharding:** set `strategy.fail-fast: false` across OS/browser matrices (`ubuntu-latest`, `macos-latest`, `windows-latest`); shard E2E via `--shard` or file partitions.
- **Caching & Composite Actions:** deduplicate repeated setup (`setup-python`, `setup-java` + `.m2`, Node/npm, Playwright browsers keyed by lockfile/OS) in `.github/actions/<name>/action.yml`.

## 2. Security & Credential Hygiene

- Pin every external action to a 40-char commit SHA (trailing `# vX` major track updated via Dependabot); in `.github/dependabot.yml` v2 use `package-ecosystem: "docker"` at `/` for `Dockerfile`/`docker-compose*.yml`.
- **Standalone JDK Truststores:** when `/etc/ssl/certs/java/cacerts` is absent, import `$SSL_CERT_FILE` PEMs into `$JAVA_HOME/lib/security/cacerts` (`keytool -importcert -noprompt`) and set proxy `httpHeaders` in `~/.m2/settings.xml`.
- Default `permissions: contents: read`; use OIDC (`id-token: write`) for cloud deploys instead of static secrets.
- **`pull_request_target` / `workflow_run` iron rule:** never check out or run untrusted PR head code in a privileged workflow context.
- **Untrusted PR metadata via `env:`:** pass `github.event.pull_request.title`, `body`, `head.ref`, commit messages, and comments through step `env:` and quoted `"$VAR"`, never inline `${{ ... }}` in `run:`.
- **Cache & artifact trust boundaries:** never restore untrusted PR/fork caches in default-branch/release workflows; validate cross-privilege artifacts against a strict schema/allow-list ([ci-cd-playbook.md](ci-cd-playbook.md)).
- **Self-hosted runners & public repos:** never attach persistent self-hosted runners to public repos or untrusted fork PRs; use GitHub-hosted ephemeral runners or single-use VMs.
- **AI review jobs in CI:** load reviewer instructions/scripts from `github.base_ref`, grant read-only tools/minimal permissions, withhold secrets on fork PRs, enforce `timeout-minutes`, and fail closed on timeout/incomplete runs.
- **Install hooks & package confusion:** use `--ignore-scripts` where practical, verify lockfiles, and protect private scopes against public-registry confusion.
- **All-workflow static build `vars.*` parity:** every static-site workflow (`deploy.yml`, `pr-build.yml`, `a11y-nightly.yml`, `update-sitemap.yml`) and edge builder (Workers Builds env vars, never hardcoded in `wrangler.toml`) must inject identical public feature/auth `vars.*`, backed by a workflow parity contract test.

## 3. Test Evidence & Artifacts (`if: always()`)

Upload reports (`target/surefire-reports/`, `target/allure-results/`, `playwright-report/`) under `if: always()` with `retention-days: 7` and write concise `$GITHUB_STEP_SUMMARY` tables.

## Linked Skills

- [pr-ci-triage.md](pr-ci-triage.md) | [release-and-dependency-hygiene.md](release-and-dependency-hygiene.md) | [maven-surefire.md](../../test-engineering/references/maven-surefire.md)
