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

is_uint() { [[ "$1" =~ ^[0-9]+$ ]]; }
is_pos_int() { [[ "$1" =~ ^[1-9][0-9]*$ ]]; }
is_nonneg_num() { [[ "$1" =~ ^[0-9]+(\.[0-9]+)?$ ]]; }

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
    --cmd) [ $# -ge 2 ] || usage; cli_cmd="$2"; shift 2 ;;
    --ready-marker) [ $# -ge 2 ] || usage; ready_marker="$2"; shift 2 ;;
    --timeout) [ $# -ge 2 ] || usage; timeout_s="$2"; shift 2 ;;
    --poll) [ $# -ge 2 ] || usage; poll_s="$2"; shift 2 ;;
    --verify-wait) [ $# -ge 2 ] || usage; verify_wait_s="$2"; shift 2 ;;
    --max-sessions) [ $# -ge 2 ] || usage; max_sessions="$2"; shift 2 ;;
    --desktop-lock) [ $# -ge 2 ] || usage; desktop_lock="$2"; shift 2 ;;
    --load1) [ $# -ge 2 ] || usage; override_load1="$2"; shift 2 ;;
    --cores) [ $# -ge 2 ] || usage; override_cores="$2"; shift 2 ;;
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
  ""|.|..|*[!A-Za-z0-9._-]*) echo "INVALID_SESSION_NAME: $name" >&2; exit 2 ;;
esac
[ -n "$ready_marker" ] || { echo "INVALID_READY_MARKER: must be non-empty" >&2; exit 2; }
is_uint "$timeout_s" || { echo "INVALID_TIMEOUT: $timeout_s" >&2; exit 2; }
is_nonneg_num "$poll_s" || { echo "INVALID_POLL: $poll_s" >&2; exit 2; }
is_nonneg_num "$verify_wait_s" || { echo "INVALID_VERIFY_WAIT: $verify_wait_s" >&2; exit 2; }
is_pos_int "$max_sessions" || { echo "INVALID_MAX_SESSIONS: $max_sessions" >&2; exit 2; }
[ -d "$workdir" ] || { echo "MISSING_WORKDIR: $workdir" >&2; exit 2; }
[ -s "$brief" ] || { echo "MISSING_BRIEF: $brief" >&2; exit 2; }

first_line="$(awk '{ sub(/\r$/, ""); sub(/[[:space:]]+$/, ""); if ($0 ~ /[^[:space:]]/) { print substr($0, 1, 40); exit } }' < "$brief")"
[ -n "$first_line" ] || { echo "EMPTY_BRIEF: $brief has no non-whitespace content" >&2; exit 2; }

sess="gs-$name"
tmux_target="=$sess"

detect_cores() {
  nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 1
}
detect_load1() {
  if [ -r /proc/loadavg ]; then
    cut -d' ' -f1 /proc/loadavg 2>/dev/null || echo 0
  else
    sysctl -n vm.loadavg 2>/dev/null | awk '{ gsub(/[{}]/, ""); print $1 }' || echo 0
  fi
}

preflight_and_create() {
  if [ "$skip_load_check" -eq 0 ]; then
    local cores load1 running
    cores="${override_cores:-$(detect_cores)}"
    load1="${override_load1:-$(detect_load1)}"
    is_pos_int "$cores" || { echo "INVALID_CORES: $cores" >&2; return 2; }
    is_nonneg_num "$load1" || { echo "INVALID_LOAD1: $load1" >&2; return 2; }
    running="$(tmux ls -F '#{session_name}' 2>/dev/null | grep -c '^gs-' || true)"
    if awk -v l="$load1" -v c="$cores" 'BEGIN { exit !((l + 0) > (c + 0)) }'; then
      echo "LOAD_HIGH: load $load1 on $cores cores (refusing launch; wait for host to cool down)" >&2
      return 3
    fi
    if [ "$running" -ge "$max_sessions" ]; then
      echo "CAP_REACHED: $running/$max_sessions gs-* sessions running (wait or tune CE_MAX_HEADED_SESSIONS)" >&2
      return 4
    fi
  fi
  # Start CLI with no brief argument so first-run/folder-trust prompts cannot swallow it (Child 1).
  tmux new-session -d -s "$sess" -c "$workdir" "$cli_cmd"
  if [ "$no_terminal" -eq 0 ] && command -v gnome-terminal >/dev/null 2>&1; then
    gnome-terminal -- tmux attach -t "$tmux_target" >/dev/null 2>&1 9>&- &
  fi
}

with_desktop_lock() {
  if [ -n "$desktop_lock" ] && command -v flock >/dev/null 2>&1; then
    (
      flock -w 30 9 || { echo "DESKTOP_LOCK_TIMEOUT: $desktop_lock" >&2; exit 5; }
      "$@"
    ) 9>"$desktop_lock"
  else
    "$@"
  fi
}

with_desktop_lock preflight_and_create

# 1. Wait for TUI ready marker before pasting (fail fast if session dies).
deadline=$(( $(date +%s) + timeout_s ))
while true; do
  if ! tmux has-session -t "$tmux_target" 2>/dev/null; then
    echo "SESSION_EXITED: $sess terminated before showing '$ready_marker'" >&2
    exit 1
  fi
  pane="$(tmux capture-pane -p -t "$tmux_target" 2>/dev/null || true)"
  if printf '%s\n' "$pane" | grep -F -- "$ready_marker" >/dev/null; then
    break
  fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "LAUNCH_TIMEOUT: $sess never showed '$ready_marker'" >&2
    printf '%s\n' "$pane" >&2
    exit 1
  fi
  sleep "$poll_s"
done

# 2. Deliver brief via tmux buffer paste + Enter (never argv).
paste_brief() {
  tmux load-buffer -b "brief-$name" -- "$brief"
  tmux paste-buffer -d -b "brief-$name" -t "$tmux_target"
  sleep 1
  tmux send-keys -t "$tmux_target" Enter
}
with_desktop_lock paste_brief

# 3. Verify the brief landed in the pane.
sleep "$verify_wait_s"
final_pane="$(tmux capture-pane -p -J -t "$tmux_target" -S -200 2>/dev/null | tr -d '\r' || true)"
if printf '%s\n' "$final_pane" | grep -F -- "$first_line" >/dev/null; then
  echo "BRIEF_DELIVERED: $sess"
else
  echo "BRIEF_NOT_SEEN: $sess (inspect the pane)" >&2
  exit 2
fi
