# Caliber Design System v2.0 (caliber-v1) TUI Emblem Demo
Output docs/assets/chaos-safety-and-portability.gif
Output docs/assets/chaos-safety-and-portability.webm

Set Shell "bash"
Set Theme "Catppuccin Mocha"
Set FontSize 14
Set Width 960
Set Height 540
Set Padding 20
Set TypingSpeed 32ms

Type "# 1. Zero-git-noise user install + Caliber TUI emblem + 10-host doctor check"
Enter
Sleep 400ms
Type "python3 -c 'import harness.runtime.ce_ui as u; print(\"\\n\".join(u.paint_mark_lines(u.BRAND_MARK_WIDE, level=\"truecolor\")))'"
Enter
Sleep 1600ms
Type "curl -fsSL https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh | bash"
Enter
Sleep 2500ms
Type "python3 .chaos-engine/install.py doctor --project ."
Enter
Sleep 1800ms

Type "# 2. Always-loaded L0/L1 context budget <= 9.5 KiB (vs ~50 KB monolithic rules)"
Enter
Sleep 400ms
Type "cat harness/manifests/always-loaded-budget.json"
Enter
Sleep 1600ms

Type "# 3. Mechanical PreToolUse guard (exit 2) blocks unapproved destructive mutations"
Enter
Sleep 400ms
Type "printf '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"git push --force origin main"}}' | python3 harness/hooks/guard.py"
Enter
Sleep 2400ms
