---
name: launch-video
description: Use when someone wants a short launch or showcase video of a project or website they built, with a poster frame and share copy.
---

# D22 Launch video

## Use when

"Make a launch video", "show off what we built", a release teaser, or a
showcase clip after delivery. Longer tutorials use the technical-video
pipeline instead; persuasive explainers use [D21](explainer-arc.md).

## Inputs

The source: a project directory (read the code, styles, README, routes) or a
website URL (render JavaScript sites in a headless browser, dismiss overlays,
scroll section by section, see [D11](screen-capture.md)). Optional: tone,
format (16:9, 9:16, 1:1), duration, and one feature or version to focus on.

## Rules

- Short: 15-25 s, 18-22 s is the sweet spot. Shape: hook (2-3 s), reveal
  (2-4 s), two or three highlights, punchline or call to action (2-4 s).
- Plan the hook first. A stranger must know what it is, who it is for, and
  how to get it after one viewing.
- Show the real thing: reuse the product's own components, CSS, fonts,
  copy, captures, and animations; rebuild only what cannot be reused. The
  working product in use (entry, key action, result) beats a page that
  describes it.
- Specific, not generic: the project's own claims and wording. No invented
  numbers or testimonials, no stock "streamline your workflow" lines.
- Public-asset hygiene: never carry secrets, tokens, internal hosts or URLs,
  real customer or user names, or email addresses into the plan, frames, or
  copy. Swap in fictional stand-ins and say so in the plan.
- Readable: a line meant to be read stays settled about 0.3 s per word,
  counted from when the whole line is visible. Pace comes from cuts and
  motion, not from pulling text early.
- Alive: staged reveals, simulated clicks, typing, and swipes beat static
  slides. Every frozen frame should be worth posting.
- Tone presets set pacing: `default` (4-5 scenes, soft transitions),
  `polished` (3-4, long holds, fades), `deadpan` (3-4, empty space, slow
  fades), `cinematic` (4-5, big type, wipes), `app-store` (4-6 feature
  cards, slides). Freeform direction overrides a preset.
- Music and effects are one mix: effects in key, under the music
  ([D15](audio-mix-loudness.md)).
- Price and PII check: OCR every frame at 1 fps and grep every ASR pass for
  price, currency and date terms. Music lowers ASR confidence: use the clean
  narration track or several ASR models.

## Workflow

1. Answer in the plan: what it is (one sentence), audience, differentiator,
   strongest claim with evidence, visual hook, the real flow to show, tone,
   one-line caption.
2. Storyboard with [D01](design-brief-storyboard.md); durations sum to target.
   Copy the logo from `addons/design-skills/brand/` (symbol or lockup) and
   record that file's sha256 from `MANIFEST.json` in the claims table.
   Copy active hard bans (`HB1..HBn`) and brand-supplied exceptions verbatim
   into `BRIEF.md` and pass `BRIEF.md` directly to blind reviewers; check
   [delivery-qc.md#anti-slop-video--ui-tells](delivery-qc.md#anti-slop-video--ui-tells).
3. Build with [D09](html-motion-graphics.md) or [D12](edit-assembly.md).
   Check stills of every scene and mid-transition ([D08](motion-principles.md)).
4. Deliver per [D20](delivery-qc.md): poster as frame 0, plus
   `share-copy.txt` (1-3 postable, specific sentences in the tone; no
   "excited to share").

## Verify

- `design_qc.py brief storyboard.json` and `design_qc.py holds storyboard.json` pass.
- `design_qc.py unslop` passes on the build source.
- `design_qc.py delivery` passes on the final file; duration 15-25 s.
- Manual: frame grep for secrets, emails, and internal hosts is clean.

## Sources

Ideas re-expressed from latent-spaces/brag (MIT, see
[INVENTORY](../INVENTORY.md)); no prompts, code, music, or effects copied.

## ChaosEngine harness storyboard

Storyboard only, against commit `4a426af33fa75140ed3533b670d92b28962551eb`.
No frame, recording, voice render, or caption is produced here. The eight
planned timings sum to 86 s. They are not a measured cut. On-screen text is
English. No metric number is on screen: none was recomputed from `git`,
`gh`, or a test run. This section does not change the 15-25 s rule above.

### Shot 1 — What it is (12 s)

- On-screen text: ChaosEngine. A portable, provider-neutral working contract
  so coding agents research, plan, implement, verify, review, and learn the
  same way. Hosts: Claude Code, Codex, Gemini CLI, Grok, GitHub Copilot,
  OpenCode, Cursor, Antigravity, and Grok Bot. Install: `install.sh`
  (details in `docs/install.md`).
- Voice: ChaosEngine is a portable, provider-neutral working contract so
  coding agents research, plan, implement, verify, review, and learn the
  same way. It supports Claude Code, Codex, Gemini CLI, Grok, GitHub
  Copilot, OpenCode, Cursor, Antigravity, and Grok Bot. Install with
  install.sh. The steps are in docs/install.md.
- Source: `README.md` (opening description and supported-hosts line);
  `install.sh`; `docs/install.md`. Root `tool.py` is the forwarder for
  `harness/tool.py`.
- Claim: Those sentences are the repository's own description and host
  list. Install is the script named in the README quick start.

### Shot 2 — Delete-check (12 s)

- On-screen text: `tool.py delete-check`. Inside git, a target must be
  tracked, clean, and pushed. Outside git, it must be on the scratch
  allow-list. An unparseable command is refused. The owner may override a
  refusal with a one-time code bound to the exact path list. A never-touch
  path is refused even with a code.
- Voice: Delete-check refuses a delete that is not safe to lose. Inside
  git the file must be tracked, clean, and pushed. Outside git it must be
  on the scratch allow-list. If the command cannot be parsed, it is
  refused. The owner can allow one refusal with a one-time code tied to
  those exact paths. A never-touch path stays refused even with a code.
- Source: `harness/runtime/delete_guard_parts/00.py` (module contract);
  `harness/runtime/delete_guard.py` (loader); `tool.py delete-check`
  mapped in `harness/tool.py`.
- Claim: That contract is what the guard states. It does not say the owner
  pastes the deleted text back, and it does not ban every delete.

### Shot 3 — Secret guard (10 s)

- On-screen text: Install wires `secret_guard.py` into git pre-commit and
  pre-push. It is not live until doctor prints a passing secret-guard row.
  It blocks secret files, secret values, JWT-like tokens, and secret
  assignments, and it never prints a value. A direct push to main or master
  is refused unless the owner opts in.
- Voice: After install, the secret guard sits on pre-commit and pre-push.
  It is not live until doctor prints a passing secret-guard row. It blocks
  secret files, their values, JWT-like tokens, and secret assignments, and
  it never prints a value. A direct push to main or master is refused
  unless the owner opts in.
- Source: `docs/install.md` (Secret guard git hooks);
  `harness/runtime/secret_guard.py`.
- Claim: Hook wiring and the block list are those two files. The guard is
  not claimed live before that doctor row passes.

### Shot 4 — Review loop (14 s)

- On-screen text: A PASS needs the checklist (missing tests, hidden scope,
  unverified claims, reader-cost, safety) and a SHA of at least 7
  characters. There is no zero-review path. Self-accept comes before
  adversarial review. One review by default. Two for a public contract,
  irreversible work, outbound, or money, auth, or secrets. Max adversarial
  reviews is 2. A missing second CLI logs "second lens unavailable" and
  spawns nothing. Delegation-ladder default cap is 2. An owner lift can
  raise it.
- Voice: LGTM alone is not a pass. The review names missing tests, hidden
  scope, unverified claims, reader-cost, and safety, and it cites a SHA.
  There is no zero-review path. Self-accept is not the last step. A public
  contract, irreversible work, outbound, or money, auth, or secrets takes
  two reviews, and the max is two. If the second tool is missing, the log
  says second lens unavailable and nothing is spawned. The delegation
  ladder starts at a cap of two. The owner can raise that cap.
- Source: `harness/runtime/review_packet.py` (`CHECKLIST`, `is_pass`,
  `review_sequence`, `required_reviews`, `budget`, `resolve_reviewer`,
  `review_model_problems`); `harness/hooks/delegation_gate.py`
  (`REVIEW_CHAIN_CAP` is 2, `REVIEW_CAP_LIFT_ENV` is
  `CHAOS_ENGINE_REVIEW_CAP_LIFT`, `check_review_chain`, `_review_cap`).
- Claim: A pass is that checklist plus a SHA. Same-model text must include
  the line "second lens unavailable" or "same-model review", and the word
  independent is refused unless `same_model_as_writer` is false. The
  default chain cap is 2. A receipt `review_cap` or
  `CHAOS_ENGINE_REVIEW_CAP_LIFT` can raise it. The author is not barred
  from the self-accept step.

### Shot 5 — Plan evidence and pre-done (12 s)

- On-screen text: Plan approval is advisory until
  `CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL` is on. Enforcement then needs the
  one-use owner code from `tool.py plan approve TASK --request-code`. A
  done step with verify and no evidence fails, unless the step note starts
  with `no-evidence:`. File evidence whose recordedAt or mtime is earlier
  than the task start fails. `tool.py pre-done`: every Blocked or Skipped
  row cites `rule:` and `alt:`.
- Voice: The plan gate stays advisory until enforcement is turned on. Then
  the owner pastes a one-use code. A finished step that claims verify and
  has no evidence fails, unless the note starts with no-evidence. File
  evidence dated before the task started also fails. A blocked or skipped
  row has to cite rule and alt.
- Source: `harness/runtime/plan_gate.py` (`ENFORCE_ENV`,
  `plan_approval_block`, `approve`, `evidence_findings`,
  `_file_evidence_problems`); `harness/runtime/plan_cli.py` (`tool.py plan`);
  `harness/runtime/pre_done_review.py`; `tool.py pre-done` mapped in
  `harness/tool.py`.
- Claim: Default enforcement is off. The evidence failures and the `rule:`
  / `alt:` requirement are what those files implement. A `no-evidence:`
  note skips the missing-evidence failure. This does not claim a separate
  state-file audit.

### Shot 6 — Ethics check (8 s)

- On-screen text: `tool.py ethics-check`. Person-only attestation. Do not
  sit the assessment, do not answer as the user would, and do not feed
  answers live. The receipt has only counterpart, decision, and live_feed.
- Voice: The ethics check is a person-only attestation. Do not sit the
  assessment, do not answer as the user would, and do not feed answers
  live. The receipt may hold only counterpart, decision, and live feed.
- Source: `harness/rules/ethics_check.py` (`DENY_REASON`, `RECEIPT_KEYS`,
  `ASSESSMENT_SHAPES`); `tool.py ethics-check` mapped in `harness/tool.py`.
- Claim: The tool checks that receipt and rejects assessment shapes
  including closed-book, hiring-quiz, and certification-exam. It is not a
  moral score of the diff.

### Shot 7 — Resume after a budget stop (10 s)

- On-screen text: `tool.py checkpoint TASK --budget`. Default budget is 35
  minutes. Exit 3 when it is spent, after the stop is recorded. An owner
  finish-delivery goal stays on exit 0 and warns. `tool.py resume` prints
  the brief.
- Voice: Long work is checkpointed. The default budget is 35 minutes. When
  it is spent, checkpoint with --budget exits 3 so the session stops,
  unless an owner finish-delivery goal is active, which only warns and
  exits 0. Resume reads the ledger instead of the old transcript.
- Source: `harness/runtime/task_ledger.py` (`DEFAULT_BUDGET_MINUTES` is 35,
  `session_gate`, the `--budget` branch of `main`); `tool.py checkpoint`
  and `tool.py resume` mapped in `harness/tool.py`.
- Claim: Exit 3 is the budget stop, except when an owner finish-delivery
  goal is active. The command is `tool.py checkpoint TASK --budget`.

### Shot 8 — Design checks (8 s)

- On-screen text: `design_qc.py`: objective, zero-LLM checks. One JSON
  object. Exit 0 pass, 1 fail, 2 usage, 4 skipped. Media checks call
  ffmpeg or ffprobe. `craft_qc.py`: motion grammar, copy, layout, and
  edit rhythm.
- Voice: Design QC is a zero-LLM check. It prints one JSON result. Media
  checks call ffmpeg or ffprobe. Craft QC checks motion, copy, layout, and
  edit rhythm.
- Source: `addons/design-skills/scripts/design_qc.py` loading
  `addons/design-skills/scripts/design_qc_pkg/engine.py`;
  `addons/design-skills/scripts/craft_qc.py` loading
  `addons/design-skills/scripts/craft_qc_pkg/engine.py`.
- Claim: The zero-LLM sentence is the design_qc engine's own description,
  including those exit codes. craft_qc is the craft checker named in its
  module doc. Neither tool is run here, and no rendered video is claimed
  to have passed them.
