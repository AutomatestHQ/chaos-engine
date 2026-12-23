#!/bin/sh
# Static ChaosEngine hook locator/launcher (#1211, #7667).
# Keeps registered host hook commands <= 300 chars while preserving parent walk,
# linked-worktree adopt, consumer Stop, hook-python, WindowsApps skip, and
# Antigravity user-layer fallback.
set -u
host=${1-}
if [ "$host" = "agy" ]; then
    host="antigravity"
    shift
    set -- antigravity ${1+"$@"}
fi
event=${2-}
ce=".chaos-engine"
rel="$ce/hooks/launch.py"
block='{"decision":"block","reason":"no Python 3.14+; reinstall"}'
no_py="no Python 3.14+; reinstall"
agy_json() {
    reason=$1
    case "$event" in
        PreInvocation)
            printf '{"injectSteps":[{"errorMessage":{"userMessage":"%s"}}],"terminationBehavior":"terminate"}\n' "$reason"
            ;;
        Stop|stop)
            printf '{"decision":"continue","reason":"%s"}\n' "$reason"
            ;;
        PostToolUse|SessionStart|PostInvocation)
            printf '{}\n'
            ;;
        *)
            printf '{"decision":"deny","reason":"%s"}\n' "$reason"
            ;;
    esac
}
is_stop=0
case "$event" in
    [Ss][Tt][Oo][Pp]) is_stop=1 ;;
esac
has_ce_dir() {
    p_cur=$1
    while [ -n "$p_cur" ]; do
        [ -d "$p_cur/$ce" ] && return 0
        p_next=${p_cur%/*}
        [ "$p_next" = "$p_cur" ] && break
        p_cur=$p_next
    done
    return 1
}
w=$(pwd 2>/dev/null || printf '')
d=$w
while [ -n "$d" ] && [ ! -f "$d/$rel" ]; do
    n=${d%/*}
    [ "$n" = "$d" ] && d="" && break
    d=$n
done
if [ -z "$d" ] || [ ! -f "$d/$rel" ]; then
    if [ "$host" = "gemini" ] && [ -n "${GEMINI_PROJECT_DIR-}" ]; then
        d=$GEMINI_PROJECT_DIR
    elif [ -n "${CLAUDE_PROJECT_DIR-}" ]; then
        d=$CLAUDE_PROJECT_DIR
    fi
fi
if [ -z "$d" ] || [ ! -f "$d/$rel" ]; then
    [ -n "$d" ] && [ -d "$d" ] && cd "$d" 2>/dev/null || true
    g=$(git rev-parse --git-common-dir 2>/dev/null || true)
    p=""
    if [ -n "$g" ]; then
        p=$(CDPATH= cd -- "$g/.." 2>/dev/null && pwd || true)
    fi
    if [ -n "$p" ]; then
        for n in "$ce" chaos-engine .; do
            for r in runtime/ ""; do
                s="$p/$n/${r}worktree_overlay.py"
                if [ -f "$s" ]; then
                    for x in python3 python py; do
                        py=$(command -v "$x" 2>/dev/null || true)
                        case "$py" in
                            ""|*WindowsApps*) continue ;;
                        esac
                        if [ "$x" = "py" ]; then
                            if "$py" -3 "$s" adopt </dev/null >/dev/null 2>&1; then
                                break 3
                            fi
                        else
                            if "$py" "$s" adopt </dev/null >/dev/null 2>&1; then
                                break 3
                            fi
                        fi
                    done
                fi
            done
        done
    fi
    d=$(git rev-parse --show-toplevel 2>/dev/null || printf '%s' "$w")
    if [ ! -f "$d/$rel" ] && [ -n "$p" ] && [ -f "$p/$rel" ]; then
        d=$p
    fi
fi
ce_present=0
if [ -n "$d" ] && has_ce_dir "$d"; then
    ce_present=1
elif [ -n "$w" ] && has_ce_dir "$w"; then
    ce_present=1
fi
f=""
if [ -n "$d" ] && [ -f "$d/$rel" ]; then
    f="$d/$rel"
elif [ "$host" = "antigravity" ] && [ "$ce_present" -eq 0 ]; then
    home_dir=${HOME-}
    u=""
    if [ -n "${CHAOS_ENGINE_USER_DIR-}" ]; then
        u="$CHAOS_ENGINE_USER_DIR/current/launch.py"
    elif [ -n "${XDG_DATA_HOME-}" ]; then
        u="$XDG_DATA_HOME/chaos-engine/current/launch.py"
    elif [ -n "$home_dir" ]; then
        u="$home_dir/.local/share/chaos-engine/current/launch.py"
    fi
    if [ -z "$u" ] || [ ! -f "$u" ]; then
        if [ -n "$home_dir" ] && [ -f "$home_dir/Library/Application Support/chaos-engine/current/launch.py" ]; then
            u="$home_dir/Library/Application Support/chaos-engine/current/launch.py"
        fi
    fi
    if [ -n "$u" ] && [ -f "$u" ]; then
        f=$u
        set -- ${1+"$@"} --layer user
    fi
fi
if [ -z "$f" ]; then
    if [ "$host" = "antigravity" ]; then
        if [ "$is_stop" -eq 1 ] && [ "$ce_present" -eq 0 ]; then
            printf 'no-harness-runtime\n' >&2
            printf '{}\n'
            exit 0
        fi
        agy_json "missing $rel"
        exit 0
    fi
    if [ "$is_stop" -eq 1 ] && [ "$ce_present" -eq 0 ]; then
        printf 'no-harness-runtime\n' >&2
        exit 0
    fi
    printf 'missing %s\n' "$rel" >&2
    exit 2
fi
if [ -n "${BASH_VERSION-}" ]; then
    shopt -s execfail 2>/dev/null || true
fi
if [ -n "$d" ] && [ -f "$d/$ce-state/hook-python" ]; then
    i=$(cat "$d/$ce-state/hook-python" 2>/dev/null || true)
    [ -n "$i" ] && [ -x "$i" ] && exec "$i" "$f" ${1+"$@"}
fi
if [ -n "${ce_managed_py-}" ] && [ -x "$ce_managed_py" ]; then
    if "$ce_managed_py" -c "import sys;exit(sys.version<'3')" >/dev/null 2>&1; then
        exec "$ce_managed_py" "$f" ${1+"$@"}
    fi
fi
for x in python3 python py; do
    p=$(command -v "$x" 2>/dev/null || true)
    case "$p" in
        ""|*WindowsApps*) continue ;;
    esac
    if [ "$x" = "py" ]; then
        if "$p" -3 -c "import sys;exit(sys.version<'3')" >/dev/null 2>&1; then
            exec "$p" -3 "$f" ${1+"$@"}
        fi
    else
        if "$p" -c "import sys;exit(sys.version<'3')" >/dev/null 2>&1; then
            exec "$p" "$f" ${1+"$@"}
        fi
    fi
done
if [ "$host" = "antigravity" ]; then
    agy_json "$no_py"
    exit 0
fi
printf '%s\n' "$block"
exit 2
