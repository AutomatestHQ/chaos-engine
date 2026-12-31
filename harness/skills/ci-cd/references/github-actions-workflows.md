# GitHub Actions CI/CD Workflows & Matrix Patterns

Load when writing, optimizing, or auditing `.github/workflows/*.yml` and composite actions under `.github/actions/`.

## 1. Speed & Cost Controls

- **Path filtering:** run heavy test/build workflows only when relevant paths change (`on.pull_request.paths` or changed-file gate job—careful not to skip required status checks needed for branch protection!).
- **Concurrency:** cancel obsolete PR runs (`group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}`, `cancel-in-progress: true` on PRs; `false` on `main`!), including superseded Dependabot PR runs.
- **Dependabot single-runner self-hosted guardrail:** repositories targeting a single self-hosted runner MUST configure `groups` AND a bounded `open-pull-requests-limit` (`<= 3`, e.g. `2-3`) on every `.github/dependabot.yml` update entry (missing limits default to 5 per ecosystem and can queue 40+ runs, starving human PR CI); verify with `python3 scripts/ci/check_dependabot_guardrail.py`.
- **Matrices & Sharding:** use `strategy.fail-fast: false` for cross-OS/browser matrices (`ubuntu-latest`, `macos-latest`, `windows-latest`) so one OS error never hides another; shard E2E via `--shard` or test file partitions.
- **Caching & Composite Actions:** deduplicate repeated setup (`actions/setup-python` + pip, `setup-java` + Maven `.m2`, Node/npm, Playwright browser binaries keyed by lockfile + OS/version) into `.github/actions/<name>/action.yml`.

## 2. Security & Credential Hygiene

- Pin every external action to its full 40-char commit SHA (with the human-readable major track as a trailing `# vX` comment, e.g., Node-24 major tracks updated via Dependabot) to prevent supply-chain drift and Node-20 deprecation warnings; in `.github/dependabot.yml` v2, use `package-ecosystem: "docker"` at `/` to cover `Dockerfile` and `docker-compose*.yml` files.
- **User-Space Standalone JDK Truststores:** when provisioning standalone JDK tarballs inside containers where `/etc/ssl/certs/java/cacerts` is absent, import `$SSL_CERT_FILE` PEM blocks into `$JAVA_HOME/lib/security/cacerts` via `keytool -importcert -noprompt` and configure proxy `httpHeaders` in `~/.m2/settings.xml` before running Maven.
- Default job permissions to least privilege (`permissions: contents: read`); use OIDC (`id-token: write`) for cloud deployments instead of static long-lived secrets.
- **`pull_request_target` / `workflow_run` iron rule:** never check out or execute untrusted PR head code inside a privileged workflow token context!
- **Untrusted PR metadata via `env:` (no script injection):** values outsiders control (`github.event.pull_request.title`, `body`, `head.ref`, commit messages, comment bodies) must pass through step `env:` bindings and quoted shell variables (`"$PR_TITLE"`), never inline `${{ ... }}` inside `run:` scripts (GitHub Docs: *Security hardening for GitHub Actions — Script injections*).
- **Cache & artifact trust boundaries:** never restore caches written by untrusted PR/fork jobs inside trusted default-branch or release workflows; validate artifacts crossing from unprivileged to privileged workflows against a strict schema and allow-list (paired with [ci-cd-playbook.md](ci-cd-playbook.md)).
- **Self-hosted runners & public repositories:** never attach persistent self-hosted runners to public repositories or untrusted fork PRs; use GitHub-hosted ephemeral runners or single-use disposable VMs wiped after each job (GitHub Docs: *Self-hosted runner security*).
- **AI review jobs in CI:** load reviewer instructions/scripts strictly from the trusted base branch (`github.base_ref`), grant read-only tools and minimal permissions, withhold secrets on fork PRs, enforce `timeout-minutes`, and fail closed (non-zero status, never green) when a run times out or is incomplete.
- **Install hooks & package confusion:** disable lifecycle install scripts where practical (`--ignore-scripts`), verify lockfiles, and protect private package scopes against public-registry name confusion.
- **All-workflow static build `vars.*` parity:** require every static-site build workflow (`deploy.yml`, `pr-build.yml`, `a11y-nightly.yml`, `update-sitemap.yml`) and edge preview/production builder (Workers Builds environment variables, never hardcoded in `wrangler.toml`) to inject the identical public feature/auth `vars.*` set, backed by a static workflow parity contract test so nightly `axe-core` WCAG 2.2 AA scans audit the true production DOM.

## 3. Test Evidence & Artifacts (`if: always()`)

Always upload test reports (`target/surefire-reports/`, `target/allure-results/`, `playwright-report/`) under `if: always()` with short `retention-days: 7` and write concise markdown summaries to `$GITHUB_STEP_SUMMARY`.

## Linked Skills

- [pr-ci-triage.md](pr-ci-triage.md) | [release-and-dependency-hygiene.md](release-and-dependency-hygiene.md) | [maven-surefire.md](../../test-engineering/references/maven-surefire.md)
