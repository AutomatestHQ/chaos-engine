# Frozen procedure

Score with `score.py`. The heuristics live in that file.

- One machine for every run. Host recorded as `<user>@<host>`.
- Client: `grok` on `PATH`, `--model grok-4.7`, `--permission-mode bypassPermissions`, `--verbatim --prompt-file`.
- Max turns per invocation: 40 in this procedure. The measured runs used 400. No run hit 400 turns or the 45-minute cap.
- Arm C install pin: `a74873e53754f130ae0841459b0229575a4d6c14`, `--hosts grok`.
- `~/.m2` stayed warm and shared. Raw dumps are not in git.
