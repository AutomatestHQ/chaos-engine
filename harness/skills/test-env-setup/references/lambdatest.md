# LambdaTest Cloud Grid & HyperExecute

Load when executing Web or Appium suites on LambdaTest Automate, setting up LT Tunnel for internal environments, or running HyperExecute orchestration.

## 1. W3C `LT:Options` & Secrets Hygiene

Read `LT_USERNAME` and `LT_ACCESS_KEY` solely from environment/CI secrets:

```json
{
  "browserName": "Chrome",
  "browserVersion": "latest",
  "LT:Options": {
    "platformName": "Windows 11",
    "build": "web-e2e-ci",
    "name": "checkout-smoke",
    "w3c": true,
    "visual": false,
    "console": true,
    "network": true
  }
}
```

Endpoint: `https://<LT_USERNAME>:<LT_ACCESS_KEY>@hub.lambdatest.com/wd/hub` (or `@mobile-hub.lambdatest.com/wd/hub` for App Automation). Mark `lambda-status=passed|failed` via JavascriptExecutor cleanly on teardown.

## 2. LambdaTest Tunnel (`--tunnelName`) & App Upload (`lt://APP...`)

- Pass unique `--tunnelName` per CI job/matrix leg (`"$GITHUB_RUN_ID-${{ matrix.os }}"`) matching `"tunnel": true, "tunnelName": "..."` inside `LT:Options` to isolate concurrent runs cleanly.
- Upload mobile builds to `manual-api.lambdatest.com/app/upload/realDevice` to receive `lt://APP...` app IDs.

## 3. HyperExecute (`hyperexecute.yaml`)

For high-speed orchestrated splitting on LambdaTest runners:
- Configure `autosplit: true` with `concurrency` matching license limits.
- Set `cacheKey` (`checksum pom.xml` / `package-lock.json`) and `cacheDirectories` (`.m2`, `~/.cache/ms-playwright`) cleanly.
- Declare `pre:` install steps, `testDiscovery:` command (`grep`/`mvn`/`npx`), `testRunnerCommand:`, and `report: true` for Surefire/Allure/Playwright outputs.

## Linked Skills

- [browserstack.md](browserstack.md) | [env-matrix.md](env-matrix.md) | [selenium-grid.md](../../test-engineering/references/selenium-grid.md) | [github-actions-workflows.md](../../ci-cd/references/github-actions-workflows.md)
