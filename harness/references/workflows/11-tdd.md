## Tdd

### Test-driven development

Features, fixes, refactors, and behavior changes use strict
RED-GREEN-REFACTOR:

1. RED: add one focused test of observable behavior and run it. Accept only an
   expected assertion failure caused by missing behavior; a pass or setup,
   syntax, or environment error is not RED. If production code was written
   first, revert that new code and restart.
2. GREEN: write only enough production code to pass. Rerun the focused test,
   then the nearest plausible regression check. Fix code, not a valid test.
3. REFACTOR: improve names or duplication only while green, then rerun checks.

Prefer real code; mock only an unavoidable external boundary. A test that
asserts nothing, prints instead of asserting, or mocks the behavior under test
is not a test. Never backfill tests after implementation and call it TDD, or
claim an unrun check. Documentation, guidance, configuration, generated code,
and discarded prototypes may skip test-first; validate their structure or
affected flow instead. If RED or GREEN cannot run, report the blocker and do
not claim verified behavior.

Mocks, or the urge to skip RED: [TDD failure modes](11-tdd.md#tdd-failure-modes).

This TDD adaptation keeps its MIT notice in
[test-driven-development.LICENSE](../test-driven-development.LICENSE).

### Workflow

See [execution workflows](../execution-workflows.md). Focused RED-GREEN-REFACTOR
runs occur during PDCA Do; consolidated Check begins only after the
implementation batch and final scope commit.

## TDD failure modes

Load this when a test involves a mock, when you are about to add a method to a
production class for a test's benefit, or when you catch yourself building an
argument for writing the code first.

The entrypoint states the cycle and lists the red-flag phrases. It does not
answer them, and it does not say how to catch any of this while you can still
act on it. That is what is here: a rebuttal per excuse, and a gate per failure.

### Rationalizations, answered

Recognizing the phrase is not enough, because each one arrives wearing a
reason. These are the reasons and what is wrong with them.

| Excuse | Answer |
| --- | --- |
| "Tests after achieve the same thing" | Tests-after answer "what does this do?" Tests-first answer "what should this do?" The order decides what the test asserts. |
| "I will verify it works afterwards" | A test written against finished code passes on its first run. You never saw it fail, so you know nothing about what it catches. |
| "I already tested the edge cases by hand" | Ad-hoc, unrecorded, not repeatable. It cannot re-run when the code changes, which is the moment it would have earned its keep. |
| "Deleting hours of work is wasteful" | The hours are gone either way. The waste is keeping code no check covers. |
| "Keep it as a reference and write the tests first" | You will adapt what is on screen. That is testing after, with extra steps. |
| "I need to explore first" | Fine. Exploration is a prototype, and a prototype is thrown away before the first real test. |
| "It is too simple to break" | Simple code breaks. The test costs less than the argument about whether it was needed. |
| "This one is hard to write a test for" | Listen to it. Hard to test is hard to use, and the design is what is wrong. |
| "TDD is dogma, I am being pragmatic" | Test-first finds the defect before the commit instead of after the deploy. Pragmatism is the argument for it. |
| "The code around this has no tests either" | You are improving that area. Cover what you touch. |
| "This case is different because..." | Finish the sentence out loud. If it does not name a rule, it is the excuse, not a case. |

### Test-only methods in production

A method that only tests call is production surface with no production caller. It
reads as real API to everyone downstream, it can be invoked by mistake, and it
usually parks a resource's teardown on a class that does not own that
resource's lifecycle. Test cleanup belongs in test utilities.

**Gate, before adding any method to a production class.** Is it called only
from tests? Then do not add it. Does this class own the lifecycle of what the
method disposes? If not, it is the wrong class even for production code.

### Mocking without understanding

Mocking broadly to be safe is how a test starts passing for the wrong reason.
The usual shape: the mocked call carried a side effect the test's premise
depended on, so the condition under test can no longer arise and the assertion
proves nothing. Mocking the slow thing at too high a level removes the
behavior along with the slowness.

**Gate, before mocking anything.** Name the real method's side effects, then
say which of them this test depends on. If it depends on any, mock further down
— the external or slow operation itself — never the call the test's premise
runs through. If you cannot say what the test depends on, run it against the
real implementation first and watch what has to happen, then add the least
mocking that keeps it honest. "I will mock this to be safe" and "this might be
slow" are the phrasings that precede this failure.

### Incomplete mocks

A mock assembled from the fields your assertion reads encodes your assumptions
about a structure rather than the structure. Code downstream consumes a field
you did not know about, and the mock is silent about it: the suite stays green
and the integration fails. Mirror the whole structure as it really exists, not
the part this one test looks at.

**Gate, before writing a mock response.** Find the real shape, from a live
example or the contract that defines it, and include every field the system may
read downstream. If you are unsure, include all documented fields. Building a
mock at all means owning the entire structure.

### Asserting on a mock

The entrypoint already rules this out, so treat an assertion on a mock as a
symptom and go after the cause: you arrive here by adding mocks without first
watching the test fail against real code, which means the fix is upstream of
the assertion rather than in it. Delete the assertion or unmock the collaborator
and test the real behavior.

Tells: an assertion matching a mock's own identifier, a mock whose removal turns
the test red for no behavioral reason, a mock you cannot justify out loud.

### When the mock is the problem

Warning signs: setup longer than the test, another mock added for every
collaborator on the way to green, a mock missing methods the real component
has, or a test that breaks whenever the mock changes.

Ask whether the mock is needed at all. A test against real collaborators is
often smaller than the mock it would have replaced.

## Static-analysis ACTION_REQUIRED gate

Permanent rule: any static-analysis check in `ACTION_REQUIRED` for a ≥medium finding, in any category (security/Bandit, error-prone, unused code, style, complexity), is a hard merge blocker equal to a failing unit test. Portable across Codex, Claude, Grok CLI, Gemini, Copilot, and Grok Bot; no host-only memory exception.

### Iron rule

1. Static-analysis `ACTION_REQUIRED` (≥medium, any category) ≡ unit red. Do not wait for other jobs to finish before acting.
2. Never arm auto-merge (`gh pr merge --auto`), and never merge while static analysis is `ACTION_REQUIRED` ([delivery cycle](../delivery-cycle.md)).
3. Triage from the check-run annotations (pattern id + file:line), not from a full log: `gh api repos/<owner>/<repo>/check-runs/<id>/annotations`.
4. Fix the code. Do not weaken the analyzer, delete findings, or admin-merge.
5. Status and RAG: report `red` / `Blocked` with the pattern id; never bury it under "pending checks". The `watch_pr_checks.py --digest` field `static_analysis_action_required` carries it ([CI status economy](../execution-workflows.md#ci-status-economy)).

### Categories

- Complexity / NPath: keep the [Complexity checklist](../complexity-gate.md) (kind-family helpers, rule tables).
- Security / Bandit B607 and friends: local preflight in [tip-churn preflight](10-pr-scope-check-h-pr-scope.md#tip-churn-preflight-batch-micro-fixes).
- Python complexity, empty `except`, needless lambda, placeholder-free f-string: caught before push by `scripts/ci/code_quality_preflight.py` (wired into the overlay pre-push hook; bots run it themselves).
- NPath over 200 (PMD `NPathComplexity`): the same preflight flags changed JVM-source methods with `scripts/ci/java_npath.py`, a stdlib estimate that matches PMD 7. A method already over the gate is flagged only when its NPath grows.
- Everything else ≥medium: same urgency; fix in the tip already in flight.

### Boundaries

- This gate owns babysit and merge behavior only; it does not change org-level analyzer config. `scripts/agents/watch_pr_checks.py` already classifies `ACTION_REQUIRED` as RED; agent behavior matches it.

## Test environment doctor

Read-only probe of the local test host. It checks binaries, versions, env vars, browser caches, and optional loopback `/status` URLs. It does not install packages, pull images, download SDKs, or boot emulators or simulators.

### Run

`python3 .chaos-engine/scripts/ci/env_doctor.py`

Add `--text` for a table. JSON is the default (`--json` is the same). `--strict web|grid|mobile-android|mobile-ios|api|all` exits 1 when a required check is `absent` or `unready`, and 0 otherwise. Report mode exits 0 even when tools are absent. Bad arguments exit 2.

Defaults: Grid `http://127.0.0.1:4444/status`, Appium `http://127.0.0.1:4723/status`. Override with `--grid-url` and `--appium-url`. A non-loopback URL is refused unless you pass `--allow-remote-status`. A Grid 404 retries `/wd/hub/status`.

JSON shape: `schemaVersion` 1, `mode` (`report` or `strict`), `platform`, `checks[]` of `id`, `state`, `evidence`, `fixNext`. Strict mode adds `profile`.

### States

| State | Meaning |
| --- | --- |
| ready | The probe met the bar |
| absent | The tool, service, or device is missing |
| unready | Present but failing (version, path mismatch, status false, boot incomplete) |
| skipped | Not applicable here (`ios-sim` off macOS) |

`node` records Appium compatibility. Appium 3 is `^20.19 || ^22.12 || >=24`. Appium 4 is `^22.22.2 || ^24.15 || >=26`. Evidence shows `class=appium4`, `class=appium3`, or `class=unsupported`. A version that meets both floors is `appium4`. `unsupported` is `unready`.

`android-sdk` is `unready` when `ANDROID_HOME` and `ANDROID_SDK_ROOT` are both set and differ.

### Profiles

| Profile | Required ids |
| --- | --- |
| web | node, playwright |
| grid | docker, grid |
| mobile-android | node, java, appium, appium-drivers, android-sdk, android-accel, android-avd, android-device |
| mobile-ios | node, appium, appium-drivers, ios-sim |
| api | python, java, mvn |
| all | every id |

`skipped` does not fail `--strict`.

### Ask before install

`fixNext` is a hint. Install tools, pull images, download SDKs or system images, or boot a device only after the owner says yes. Then run the doctor again. Grid hints name pin `4.54.0-20261124`, `shm_size: 2gb`, and arm64 `node-chromium` / `node-firefox`. Appium hints name `appium@4` or `appium@3` from the Node class.

## Mobile client automation (portable)

On-demand card for mobile UI automation against a real backend. Generalized
from field retros; **no client, host, or product names**.

### Rule

1. **Read-only vs production:** never tap final submit / pay / delete / cancel;
   never fire state-changing APIs. Assert the final control is present and
   enabled; do not activate it. Never tap in-app force-update; dismiss-only.
2. **Evidence:** compose framework results **with** attachment files; never
   tip-only merge in scratch temp. Secret-scan the composed report before
   attach; redact session tokens from screenshots/videos.
3. **Secrets:** live credentials only in gitignored property files. Never print
   tokens, passwords, keys, session IDs, or JWTs to chat, logs, or commits.
   Secret-scan every commit in the push range; never `--no-verify`.
4. **Branches / PRs:** no force-push to the default branch. Do not push or open
   a client-repo PR without the owner's explicit OK when that charter applies.
5. **Session helpers:** if renewal fails, report HTTP status + response **keys
   only** (no values).
6. **Device farm / emulator:** bound memory; install one heavy artifact at a
   time; prefer module-scoped runs.
7. **Assertions must be able to fail** — no tautologies. Upstream engine gaps
   become tracked issues with a minimal repro; do not paper over them in the
   client suite.
8. Pair with [mobile-retro harness](../mobile-retro-harness.md) (green freeze,
   backend→Blocked, primary time-cap, tracked NO_PUSH, evidence pin,
   NamedBlock by gap id).

### Why

Mobile suites that mutate production or leak session material create real
incidents. Tip-only results merges lose attachments; unscanned HTML embeds keys.

### Check

Doctor/secret-guard pass before push. Dry-run: final submit control asserted
but not clicked. Green run freezes results; mismatched build pin rejects
evidence. Attachment-count check on composed HTML.

### Follow-up

`mobile_retro.py`, `scripts/ci/no_push_guard.py`, delete-check before cleanup.

description: Use when a Windows host starts a mobile or Android emulator session with Appium. Bound every prerequisite check, fail loud on Linux-only tools, and set MSYS2 path conversion per command.

