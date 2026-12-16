---
name: test-env-setup
description: "Web, grid, mobile, or API host setup (doctor first)."
license: MIT
---

# Test environment setup

On demand. The hub is [test-engineering](../test-engineering/SKILL.md). Load this file only when a test host needs setup.

## 1. Doctor first

Run `scripts/ci/env_doctor.py` (`<python> <harness>/scripts/ci/env_doctor.py`) before you suggest or run any setup command. Read states in [test-env-doctor](../../references/execution-workflows.md#test-environment-doctor). `ready` needs nothing. `absent` and `unready` need a fix. `skipped` does not apply on this OS.

## 2. Ask before change

Iron Law 7: get an explicit yes from the owner before installing a tool, pulling a Docker image, downloading an SDK or AVD image, or booting an emulator or simulator. A `fixNext` line is not approval.

## 3. OS commands

Load [env-matrix](references/env-matrix.md) for pinned Linux, macOS, and Windows setup (plus cross-OS macOS/Windows portability rules `#879`). Cloud grids: [BrowserStack](references/browserstack.md) and [LambdaTest](references/lambdatest.md). Run only the rows the owner approved, then re-run doctor and report new states.

## 4. Self-healing setup UI (#880)

When building local runner setup UIs, expose structured `GET /api/system` `diagnostics` (`{id, severity, scope, title, detail, fixType, fixAction, fixLabel, fixCommand}`), idempotent `POST /api/setup/action` 1-click fixes (privileged commands like `sudo xcode-select` stay `fixType: "command"`), a dismissible `role="alert"` top-of-shell banner with SSE auto-clear, and a copyable one-line AI agentic setup prompt (`LOCAL-SETUP-GUIDE.md`). See [env-matrix](references/env-matrix.md#self-healing-diagnostics--1-click-setup-880).
