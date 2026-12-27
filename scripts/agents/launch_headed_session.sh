#!/usr/bin/env bash
# Headed agent CLI session launcher (#1349).
# Keep a dated backup before replacing an existing local launcher:
#   cp ~/orchestrator/launch.sh ~/orchestrator/launch.sh.bak-$(date +%F)
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
Usage: launch_headed_session.sh [options] <name> <workdir> <brief-file>
Options:
  --cmd <command>          CLI command to start inside tmux (default: grok --yolo -m grok-4.7 --effort xhigh)
  --ready-marker <text>    TUI ready marker to wait for before pasting (default: always-approve)
  --timeout <seconds>      Ready-marker timeout in seconds (default: 120)
  --poll <seconds>         Poll interval in seconds (default: 2)
  --verify-wait <seconds>  Delay before verifying brief delivery (default: 3)
  --max-sessions <n>       Max concurrent gs-* tmux sessions (default: CE_MAX_HEADED_SESSIONS or 3)
  --desktop-lock <file>    Optional flock file serializing desktop terminal attach/paste
  --load1 <float>          Override 1-minute loadavg reading (tests/diagnostics)
  --cores <int>            Override CPU core count reading (tests/diagnostics)
  --no-terminal            Do not spawn gnome-terminal (tmux session only)
  --skip-load-check        Bypass host load/concurrency preflight (tests only)
EOF
  exit 2
}

cli_cmd="grok --yolo -m grok-4.7 --effort xhigh"
ready_marker="always-approve"
timeout_s=120
poll_s=2
verify_wait_s=3
max_sessions="${CE_MAX_HEADED_SESSIONS:-3}"
desktop_lock="${CE_DESKTOP_LOCK:-}"
override_load1=""
override_cores=""
no_terminal=0
skip_load_check=0

while [ $# -gt 0 ]; do
  case "$1" in
    --cmd) cli_cmd="${2:-}"; shift 2 ;;
    --ready-marker) ready_marker="${2:-}"; shift 2 ;;
    --timeout) timeout_s="${2:-}"; shift 2 ;;
    --poll) poll_s="${2:-}"; shift 2 ;;
    --verify-wait) verify_wait_s="${2:-}"; shift 2 ;;
    --max-sessions) max_sessions="${2:-}"; shift 2 ;;
    --desktop-lock) desktop_lock="${2:-}"; shift 2 ;;
    --load1) override_load1="${2:-}"; shift 2 ;;
    --cores) override_cores="${2:-}"; shift 2 ;;
    --no-terminal) no_terminal=1; shift ;;
    --skip-load-check) skip_load_check=1; shift ;;
    -h|--help) usage ;;
    --) shift; break ;;
    -*) usage ;;
    *) break ;;
  esac
done

[ $# -eq 3 ] || usage
name="$1"; workdir="$2"; brief="$3"
case "$name" in
  ""|*[!A-Za-z0-9._-]*) echo "INVALID_SESSION_NAME: $name" >&2; exit 2 ;;
esac
[ -d "$workdir" ] || { echo "MISSING_WORKDIR: $workdir" >&2; exit 2; }
[ -s "$brief" ] || { echo "MISSING_BRIEF: $brief" >&2; exit 2; }

sess="gs-$name"

# Pre-launch host load and concurrency check (Child 5).
if [ "$skip_load_check" -eq 0 ]; then
  cores="${override_cores:-$(nproc 2>/dev/null || echo 1)}"
  load1="${override_load1:-$(cut -d' ' -f1 /proc/loadavg 2>/dev/null || echo 0)}"
  running="$(tmux ls -F '#{session_name}' 2>/dev/null | grep -c '^gs-' || true)"
  if awk -v l="$load1" -v c="$cores" 'BEGIN { exit !(l > c) }'; then
    echo "LOAD_HIGH: load $load1 on $cores cores (refusing launch; wait for host to cool down)" >&2
    exit 3
  fi
  if [ "$running" -ge "$max_sessions" ]; then
    echo "CAP_REACHED: $running/$max_sessions gs-* sessions running (wait or tune CE_MAX_HEADED_SESSIONS)" >&2
    exit 4
  fi
fi

# Start CLI with no brief argument so first-run/folder-trust prompts cannot swallow it (Child 1).
tmux new-session -d -s "$sess" -c "$workdir" "$cli_cmd"
if [ "$no_terminal" -eq 0 ] && command -v gnome-terminal >/dev/null 2>&1; then
  if [ -n "$desktop_lock" ] && command -v flock >/dev/null 2>&1; then
    (flock -w 30 9 && gnome-terminal -- tmux attach -t "$sess" >/dev/null 2>&1 &) 9>"$desktop_lock"
  else
    gnome-terminal -- tmux attach -t "$sess" >/dev/null 2>&1 &
  fi
fi

# 1. Wait for TUI ready marker before pasting.
deadline=$(( $(date +%s) + timeout_s ))
until tmux capture-pane -p -t "$sess" | grep -qF -- "$ready_marker"; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "LAUNCH_TIMEOUT: $sess never showed '$ready_marker'" >&2
    tmux capture-pane -p -t "$sess" >&2 || true
    exit 1
  fi
  sleep "$poll_s"
done

# 2. Deliver brief via tmux buffer paste + Enter (never argv).
paste_brief() {
  tmux load-buffer -b "brief-$name" "$brief"
  tmux paste-buffer -b "brief-$name" -t "$sess"
  sleep 1
  tmux send-keys -t "$sess" Enter
}
if [ -n "$desktop_lock" ] && command -v flock >/dev/null 2>&1; then
  (flock -w 30 9 && paste_brief) 9>"$desktop_lock"
else
  paste_brief
fi

# 3. Verify the brief landed in the pane.
sleep "$verify_wait_s"
first_line="$(head -n 1 "$brief" | cut -c1-40)"
if tmux capture-pane -p -J -t "$sess" -S -200 | grep -qF -- "$first_line"; then
  echo "BRIEF_DELIVERED: $sess"
else
  echo "BRIEF_NOT_SEEN: $sess (inspect the pane)" >&2
  exit 2
fi
