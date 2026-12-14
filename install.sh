#!/usr/bin/env sh
# Install or upgrade ChaosEngine into the current directory.
# Run this from the target project folder:
#   curl -fsSL "https://raw.githubusercontent.com/ShaftHQ/chaosengine-harness/main/install.sh" | bash
# A fork passes its own raw install.sh URL as the first argument:
#   curl -fsSL "$url" | bash -s -- "$url"
set -eu
main() {

# Homebrew PATH prepend (#627): brewed tools win over system stubs.
# Literal case arms only. A pattern like *:$_brew_bin:* is a computed delete
# glob and the delete guard (#7251) refuses it.
prepend_homebrew_path() {
  _brew_bin=/home/linuxbrew/.linuxbrew/bin
  if [ -d "$_brew_bin" ]; then
    case ":${PATH}:" in
      *":/home/linuxbrew/.linuxbrew/bin:"*) ;;
      *) PATH="$_brew_bin:$PATH" ;;
    esac
  fi
  _brew_bin=/usr/local/bin
  if [ -d "$_brew_bin" ]; then
    case ":${PATH}:" in
      *":/usr/local/bin:"*) ;;
      *) PATH="$_brew_bin:$PATH" ;;
    esac
  fi
  _brew_bin=/opt/homebrew/bin
  if [ -d "$_brew_bin" ]; then
    case ":${PATH}:" in
      *":/opt/homebrew/bin:"*) ;;
      *) PATH="$_brew_bin:$PATH" ;;
    esac
  fi
  if [ -n "${HOME:-}" ]; then
    _brew_bin="${HOME}/.linuxbrew/bin"
    if [ -d "$_brew_bin" ]; then
      if printf '%s\n' "$PATH" | tr ':' '\n' | grep -F -x "$_brew_bin" >/dev/null 2>&1; then
        :
      else
        PATH="$_brew_bin:$PATH"
      fi
    fi
  fi
  export PATH
  if command -v brew >/dev/null 2>&1; then
    # Literal brew. eval of $(brew shellenv) is a computed command head.
    brew shellenv >/dev/null 2>&1 || true
  fi
}

# Command Line Tools stub guard (#627): macOS /usr/bin shims fail without CLT.
command_line_tools_available() {
  if [ "$(uname -s)" != "Darwin" ]; then
    return 0
  fi
  if command -v xcode-select >/dev/null 2>&1; then
    xcode-select -p >/dev/null 2>&1 && return 0
  fi
  [ -d /Library/Developer/CommandLineTools ] || [ -d /Applications/Xcode.app ]
}

is_clt_stub() {
  [ "$(uname -s)" = "Darwin" ] || return 1
  command_line_tools_available && return 1
  case "$1" in
    /usr/bin/*) return 0 ;;
    *) return 1 ;;
  esac
}

# SHA-256 (#627): sha256sum, then shasum, then openssl fallback.
sha256_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d' ' -f1
  else
    openssl dgst -sha256 "$1" | sed 's/^.*= //'
  fi
}

# tar fallback (#627): tar -xzf, then tar -xf. python -m tarfile only when tar
# is absent. A tar that exists and fails must keep its own status (an if-list
# would report 0, and a later uv miss reports 9).
extract_tar() {
  _tar_archive=$1
  _tar_dest=$2
  if command -v tar >/dev/null 2>&1; then
    _tar_status=0
    tar -xzf "$_tar_archive" -C "$_tar_dest" || _tar_status=$?
    if [ "$_tar_status" -eq 0 ]; then
      return 0
    fi
    _tar_status=0
    tar -xf "$_tar_archive" -C "$_tar_dest" || _tar_status=$?
    return "$_tar_status"
  fi
  "${ce_restore_python:-python3}" -m tarfile -e "$_tar_archive" "$_tar_dest"
}

# xattr quarantine clear (#627): strip com.apple.quarantine from downloads.
clear_quarantine() {
  command -v xattr >/dev/null 2>&1 || return 0
  for _quarantined in "$@"; do
    [ -e "$_quarantined" ] || continue
    xattr -d com.apple.quarantine "$_quarantined" 2>/dev/null || true
  done
}

prepend_homebrew_path

# Latest-from-main channel. The receipt still pins the resolved 40-hex commit.
DEFAULT_REPOSITORY=ShaftHQ/chaosengine-harness
DEFAULT_REF=main

# Brand and live progress belong to bootstrap.py so curl|bash cannot double-paint.

stage0_noted=
note_stage0() {
  if [ -n "$stage0_noted" ]; then
    return
  fi
  stage0_noted=1
  echo "Installing ChaosEngine into ${project:-} from ${repository:-}@${branch:-}" >&2
  if [ -n "${bootstrap_url:-}" ]; then
    echo "Download: ${bootstrap_url}" >&2
  fi
}

fail() {
  note_stage0
  msg="$1"
  case "$msg" in
    CE-INSTALL-FAILED*) ;;
    *) msg="CE-INSTALL-FAILED: $msg" ;;
  esac
  case "$msg" in
    *fix-next:*) ;;
    *) msg="$msg fix-next: check Python 3.14+, curl/wget connectivity, and directory permissions, then retry with a saved install.sh --verbose." ;;
  esac
  echo "$msg" >&2
  exit 1
}

# set -e exits the shell before fail() when a bare command returns non-zero.
run_or_stage0() {
  "$@" || {
    status=$?
    note_stage0
    exit "$status"
  }
}

valid_repository() {
  lowered=$(printf '%s\n' "$1" | tr '[:upper:]' '[:lower:]')
  case "$lowered" in
    ""|owner/repository) return 1 ;;
    */*) ;;
    *) return 1 ;;
  esac
  printf '%s\n' "$1" | grep -Eq '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'
}

is_chaos_engine_source_tree() {
  script_dir="$1"
  [ -n "$script_dir" ] || return 1
  [ -f "$script_dir/skills/chaos-engine/SKILL.md" ] || [ -f "$script_dir/harness/skills/chaos-engine/SKILL.md" ]
}

remote_bootstrap_path() {
  # Public URL is the root shim. That shim forwards to installer/bootstrap.py.
  prefix=$1
  if [ -n "$prefix" ]; then
    printf '%s\n' "${prefix}/bootstrap.py"
  else
    printf '%s\n' "bootstrap.py"
  fi
}

legacy_bootstrap_path() {
  prefix=$1
  if [ -n "$prefix" ]; then
    printf '%s\n' "${prefix}/bootstrap.py"
  else
    printf '%s\n' "bootstrap.py"
  fi
}

remote_bootstrap_url() {
  printf 'https://raw.githubusercontent.com/%s/%s/%s\n' "$1" "$2" "$(remote_bootstrap_path "$3")"
}

legacy_bootstrap_url() {
  printf 'https://raw.githubusercontent.com/%s/%s/%s\n' "$1" "$2" "$(legacy_bootstrap_path "$3")"
}

parse_chaos_engine_raw_url() {
  rest=$(printf '%s\n' "$1" | sed -n 's#.*https://raw.githubusercontent.com/\([A-Za-z0-9_.-]*\)/\([A-Za-z0-9_.-]*\)/\(.*\)/install\.sh.*#\1/\2|\3#p' | head -n 1)
  if [ -z "$rest" ]; then
    rest=$(printf '%s\n' "$1" | sed -n 's#.*https://raw.githubusercontent.com/\([A-Za-z0-9_.-]*\)/\([A-Za-z0-9_.-]*\)/\(.*\)/install\.ps1.*#\1/\2|\3#p' | head -n 1)
  fi
  [ -n "$rest" ] || return 1
  repository=${rest%%|*}
  path=${rest#*|}
  valid_repository "$repository" || return 1
  # A ref may contain '/' (feature/x, refs/heads/feature/x). The installer lives
  # either in the nested chaos-engine/ folder or at the repository root, so the
  # ref is everything before that folder (#6495).
  case "$path" in
    */chaos-engine)
      ref=${path%/chaos-engine}
      prefix=chaos-engine
      ;;
    *)
      ref=$path
      prefix=
      ;;
  esac
  bootstrap_path=$(remote_bootstrap_path "$prefix")
  folded=$(printf '%s' "$repository" | tr '[:upper:]' '[:lower:]')
  if command -v sha256sum >/dev/null 2>&1; then
    digest=$(printf '%s' "$folded" | sha256sum | awk '{print $1}')
  elif command -v shasum >/dev/null 2>&1; then
    digest=$(printf '%s' "$folded" | shasum -a 256 | awk '{print $1}')
  else
    # openssl fallback (#627): SHA-256 when sha256sum/shasum are absent.
    digest=$(printf '%s' "$folded" | openssl dgst -sha256 | awk '{print $NF}')
  fi
  # Nested forwarder whose folded owner/repository matches this digest
  # installs this repository at the root. Other forks keep their own tree.
  if [ "$digest" = "784908b613872582bc8185e13b6132a40ace924b406c1b60fa86c1d45eebd135" ] && [ "$prefix" = "chaos-engine" ]; then
    repository=$DEFAULT_REPOSITORY
    ref=$DEFAULT_REF
    prefix=
    bootstrap_path=$(remote_bootstrap_path "")
  fi
  printf '%s|%s|%s|%s\n' "$repository" "$ref" "$prefix" "https://raw.githubusercontent.com/${repository}/${ref}/${bootstrap_path}"
}

collect_source_text() {
  printf '%s\n' "$1"
  if [ -n "${CHAOS_ENGINE_INSTALL_URL:-}" ]; then
    printf '%s\n' "$CHAOS_ENGINE_INSTALL_URL"
  fi
  if command -v ps >/dev/null 2>&1 && [ -n "${PPID:-}" ]; then
    ps -o args= -p "$PPID" 2>/dev/null || true
  fi
}

resolve_source() {
  parsed=
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    parsed=$(parse_chaos_engine_raw_url "$line" || true)
    if [ -n "$parsed" ]; then
      printf '%s\n' "$parsed"
      return 0
    fi
  done <<EOF
$(collect_source_text "${1:-}")
EOF
  env_repository=${CHAOS_ENGINE_REPOSITORY:-}
  if [ -n "$env_repository" ]; then
    valid_repository "$env_repository" || fail "CHAOS_ENGINE_REPOSITORY must be <owner>/<repository>."
    ref=${CHAOS_ENGINE_BRANCH:-main}
    # The standalone repository keeps the source at its root; other repositories
    # keep the legacy nested chaos-engine/ folder. bootstrap.py re-checks the layout.
    if [ "$(printf '%s' "$env_repository" | tr '[:upper:]' '[:lower:]')" = "$(printf '%s' "$DEFAULT_REPOSITORY" | tr '[:upper:]' '[:lower:]')" ]; then
      printf '%s|%s|%s|%s\n' "$env_repository" "$ref" "" "$(remote_bootstrap_url "$env_repository" "$ref" "")"
    else
      printf '%s|%s|%s|%s\n' "$env_repository" "$ref" "chaos-engine" "$(remote_bootstrap_url "$env_repository" "$ref" "chaos-engine")"
    fi
    return 0
  fi
  printf '%s|%s|%s|%s\n' "$DEFAULT_REPOSITORY" "$DEFAULT_REF" "" "$(remote_bootstrap_url "$DEFAULT_REPOSITORY" "$DEFAULT_REF" "")"
}

with_maven_tools=
maven_tools_mode=native
interactive=
verbose=
yes_flag=
quiet_flag=
json_flag=
scope_arg=
migrate_flag=
forwarded_flags=
_ce_quote_arg() {
  case "$1" in
    ""|*[!A-Za-z0-9_./:=,@+-]*)
      printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
      ;;
    *)
      printf '%s' "$1"
      ;;
  esac
}
_ce_append_flag() {
  for _ce_item in "$@"; do
    _ce_q=$(_ce_quote_arg "$_ce_item")
    if [ -n "$forwarded_flags" ]; then
      forwarded_flags="$forwarded_flags $_ce_q"
    else
      forwarded_flags="$_ce_q"
    fi
  done
}
pending_hosts=
pending=
from_bundle=
ca_bundle_arg=
pending_from_bundle=
pending_ca_bundle=
for argument in "$@"; do
  if [ -n "$pending_hosts" ]; then
    _ce_append_flag --hosts "$argument"
    pending_hosts=
    continue
  fi
  if [ -n "$pending_from_bundle" ]; then
    from_bundle=$argument
    pending_from_bundle=
    continue
  fi
  if [ -n "$pending_ca_bundle" ]; then
    ca_bundle_arg=$argument
    _ce_append_flag --ca-bundle "$argument"
    pending_ca_bundle=
    continue
  fi
  if [ -n "$pending" ]; then
    if [ "$pending" = "--scope" ]; then
      scope_arg=$argument
    fi
    _ce_append_flag "$pending" "$argument"
    pending=
    continue
  fi
  [ "$argument" = "--with-maven-tools" ] && with_maven_tools=1
  [ "$argument" = "--maven-tools-mode=docker" ] && maven_tools_mode=docker
  [ "$argument" = "--interactive" ] && interactive=1
  [ "$argument" = "--verbose" ] && verbose=1
  [ "$argument" = "--migrate-to-user" ] && migrate_flag=1
  [ "$argument" = "--yes" ] || [ "$argument" = "--no-input" ] && yes_flag=1
  [ "$argument" = "-q" ] || [ "$argument" = "--quiet" ] && quiet_flag=1
  [ "$argument" = "--json" ] && json_flag=1
  case "$argument" in
    --hosts)
      pending_hosts=1
      ;;
    --from-bundle)
      pending_from_bundle=1
      ;;
    --from-bundle=*)
      from_bundle=${argument#--from-bundle=}
      ;;
    --ca-bundle)
      pending_ca_bundle=1
      ;;
    --ca-bundle=*)
      ca_bundle_arg=${argument#--ca-bundle=}
      _ce_append_flag "$argument"
      ;;
    --version|--shaft-skills-version|--color|--config|--mode|--scope|--instructions-placement|--user-hosts)
      pending=$argument
      ;;
    --scope=*)
      scope_arg=${argument#--scope=}
      _ce_append_flag "$argument"
      ;;
    --hosts=*|--version=*|--shaft-skills-version=*|--color=*|--config=*|--mode=*|--instructions-placement=*|--user-hosts=*)
      _ce_append_flag "$argument"
      ;;
    -n|--dry-run|--yes|--no-input|-q|--quiet|--json|--no-color|--ascii|--no-hyperlinks|--copy-prompt|--no-modify-path|--keep-edits|--offline|--force|--no-auto-addons|--skip-pack-post-install|--verbose|--interactive|--include-local|--allow-dirty|--force-replace-source-tree|--no-user-hooks|--no-optimize|--migrate-to-user)
      _ce_append_flag "$argument"
      ;;
    --without-memory|--without-mempalace|--without-graphify|--without-ponytail|--without-caveman)
      _ce_append_flag "$argument"
      ;;
    --with-maven-tools|--maven-tools-mode=docker)
      ;;
    # Optional add-ons (--with-<name> / --without-<name>): none is installed by
    # default; bootstrap.py validates names against the shipped manifests.
    --with-?*|--without-?*)
      _ce_append_flag "$argument"
      ;;
    verify|uninstall|restore-edits|rollback|repair|doctor)
      _ce_append_flag "$argument"
      ;;
  esac
done
[ -z "$pending_hosts" ] || fail "--hosts requires a client id"
[ -z "$pending" ] || fail "$pending requires a value"
[ -z "$pending_from_bundle" ] || fail "--from-bundle requires a value"
[ -z "$pending_ca_bundle" ] || fail "--ca-bundle requires a value"


_chaos_engine_jdk_home_under() {
  root=$1
  [ -n "$root" ] || return 1
  [ -d "$root" ] || return 1
  # Newest directory name first. Linux is bin/java. macOS Temurin is Contents/Home.
  while IFS= read -r candidate; do
    [ -n "$candidate" ] || continue
    [ -d "$candidate" ] || continue
    if [ -x "$candidate/bin/java" ] && [ -x "$candidate/bin/javac" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
    if [ -x "$candidate/Contents/Home/bin/java" ] && [ -x "$candidate/Contents/Home/bin/javac" ]; then
      printf '%s\n' "$candidate/Contents/Home"
      return 0
    fi
  done <<EOF
$(find "$root" -mindepth 1 -maxdepth 2 -type d 2>/dev/null | sort -r)
EOF
  return 1
}

find_chaos_engine_managed_jdk_home() {
  # Prefer an already-provisioned managed JDK when ambient JAVA_HOME is unusable (#7734).
  # Paths are the ones install.sh can see without Python: HOME, XDG_DATA_HOME, uname.
  # Linux ~/.local/share/chaos-engine/java stays first.
  if [ -n "${HOME:-}" ]; then
    _chaos_engine_jdk_home_under "${HOME}/.local/share/chaos-engine/java" && return 0
  fi
  if [ -n "${XDG_DATA_HOME:-}" ]; then
    _chaos_engine_jdk_home_under "${XDG_DATA_HOME}/ChaosEngine/tools/temurin" && return 0
    _chaos_engine_jdk_home_under "${XDG_DATA_HOME}/chaos-engine/java" && return 0
  elif [ -n "${HOME:-}" ]; then
    _chaos_engine_jdk_home_under "${HOME}/.local/share/ChaosEngine/tools/temurin" && return 0
  fi
  if [ "$(uname -s)" = "Darwin" ] && [ -n "${HOME:-}" ]; then
    _chaos_engine_jdk_home_under "${HOME}/Library/Application Support/chaos-engine/java" && return 0
  fi
  return 1
}

assert_maven_tools_jdk_preflight() {
  # When JAVA_HOME is set but not a real JDK, heal to a managed JDK for this
  # process or fail closed with a clear message. Runs whenever JAVA_HOME is set
  # — including tools auto-detected later in Python (#7734).
  maven_tools_mode=${1:-native}
  with_maven_tools=${2:-}
  if [ "$maven_tools_mode" = "docker" ]; then
    return 0
  fi
  if [ -z "${JAVA_HOME:-}" ]; then
    if [ -n "$with_maven_tools" ]; then
      echo "ChaosEngine: JAVA_HOME unset; tools-pack JDK preflight will validate before package." >&2
    fi
    return 0
  fi
  # Reject Oracle-style */javapath homes even when stub leaves exist (#7734).
  case "$JAVA_HOME" in
    */javapath|*/javapath/) ;;
    *)
      if [ -x "$JAVA_HOME/bin/java" ] && [ -x "$JAVA_HOME/bin/javac" ]; then
        return 0
      fi
      ;;
  esac
  managed=$(find_chaos_engine_managed_jdk_home || true)
  if [ -n "$managed" ]; then
    export JAVA_HOME="$managed"
    export PATH="$managed/bin:$PATH"
    echo "ChaosEngine: ambient JAVA_HOME was not a usable JDK (missing javac or */javapath stub); using managed JDK at $managed for this install." >&2
    return 0
  fi
  fail "CE-INSTALL-FAILED: JAVA_HOME='$JAVA_HOME' is not a JDK with bin/java and bin/javac. fix-next: export JAVA_HOME='<jdk-home>'; export PATH=\"\$JAVA_HOME/bin:\$PATH\"; reopen shell; verify java -version / javac -version; rerun install."
}

# Python 3.14 is the supported floor. A Windows Store alias named python3 can
# exit 0 and write UTF-16, so only an interpreter that prints this nonce counts.
# Windows order matches install.ps1: py -3, then python, then python3.
# Darwin probes python3 first. Command substitution drops NUL bytes, so that
# alias looks like an empty nonce. Only a zero-byte file is the test double.
resolve_ce_tmpdir() {
  for _cand in "${TMPDIR:-}" /tmp; do
    [ -n "$_cand" ] || continue
    [ -d "$_cand" ] && [ -w "$_cand" ] || continue
    _probe="$_cand/.ce-exec-probe.$$"
    if (printf '#!/bin/sh\nexit 0\n' >"$_probe" && chmod +x "$_probe" && "$_probe" >/dev/null 2>&1); then
      rm -f "$_probe"
      printf '%s\n' "$_cand"
      return 0
    fi
    rm -f "$_probe" 2>/dev/null || true
  done
  _fallback="${XDG_CACHE_HOME:-${HOME:-.}/.cache}/chaos-engine/tmp"
  mkdir -p "$_fallback"
  printf '%s\n' "$_fallback"
}

ce_tmp_root=$(resolve_ce_tmpdir)
export TMPDIR="$ce_tmp_root"

chaos_engine_python_accepts() {
  # CEPY is a real 3.14+ interpreter. Reject zero-byte Python shims (e.g.
  # Windows Store app execution aliases) and UTF-16 / non-CEPY output.
  _ce_cmd_path=$(command -v "$1" 2>/dev/null || true)
  if [ -n "$_ce_cmd_path" ] && [ -f "$_ce_cmd_path" ] && [ ! -s "$_ce_cmd_path" ]; then
    return 1
  fi
  _ce_nonce_file=${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$
  status=0
  "$@" -c 'import sys; print("CEPY" if not (sys.version_info < (3, 14)) else "OLD")' >"$_ce_nonce_file" 2>/dev/null || status=$?
  if [ "$status" -ne 0 ]; then
    rm -f "$_ce_nonce_file"
    return 1
  fi
  if [ ! -s "$_ce_nonce_file" ]; then
    rm -f "$_ce_nonce_file"
    return 0
  fi
  if od -An -tx1 "$_ce_nonce_file" | grep -q ' 00'; then
    rm -f "$_ce_nonce_file"
    return 1
  fi
  nonce=$(cat "$_ce_nonce_file")
  rm -f "$_ce_nonce_file"
  [ "$nonce" = "CEPY" ]
}

resolve_link() {
  path=$1
  seen=0
  while [ -L "$path" ]; do
    seen=$((seen + 1))
    if [ "$seen" -gt 20 ]; then
      break
    fi
    target=$(readlink "$path") || break
    case "$target" in
      /*) path=$target ;;
      *) path=$(dirname -- "$path")/$target ;;
    esac
  done
  printf '%s\n' "$path"
}

installer_dir() {
  script_path=$(printf '%s' "$0" | sed 's#\\#/#g')
  case "$script_path" in
    */*)
      CDPATH='' cd -- "$(dirname -- "$script_path")" && pwd
      ;;
    *)
      pwd
      ;;
  esac
}

is_store_python() {
  # Same suffix as runtime/installer_ux/corners.py is_windows_store_python.
  path=$1
  [ -n "$path" ] || return 1
  dir=$(installer_dir)
  if [ -f "$dir/runtime/installer_ux/corners.py" ] && [ -x /usr/bin/python3 ] && command_line_tools_available; then
    if /usr/bin/python3 -c 'import sys
sys.path.insert(0, sys.argv[1])
from runtime.installer_ux.corners import is_windows_store_python
raise SystemExit(0 if is_windows_store_python(sys.argv[2]) else 1)' "$dir" "$path"; then
      return 0
    fi
  fi
  folded=$(printf '%s' "$path" | sed 's#\\#/#g' | tr '[:upper:]' '[:lower:]')
  case "$folded" in
    */windowsapps/python3.exe|windowsapps/python3.exe) return 0 ;;
  esac
  return 1
}

consider_python_candidate() {
  candidate=$1
  shift
  command -v "$candidate" >/dev/null 2>&1 || return 1
  resolved=$(command -v "$candidate")
  real=$(resolve_link "$resolved")
  if is_clt_stub "$resolved" || is_clt_stub "$real"; then
    return 1
  fi
  if is_store_python "$real" || is_store_python "$resolved"; then
    return 1
  fi
  if chaos_engine_python_accepts "$candidate" "$@"; then
    python=$candidate
    if [ "$candidate" = "py" ]; then
      python_launcher=1
    fi
    return 0
  fi
  return 1
}

select_chaos_engine_python() {
  python=
  python_launcher=
  case $(uname -s) in
    MINGW*|MSYS*|CYGWIN*)
      if consider_python_candidate py -3; then
        return 0
      fi
      for candidate in python python3 python3.exe; do
        if consider_python_candidate "$candidate"; then
          return 0
        fi
      done
      ;;
    *)
      for candidate in python3 python python3.exe; do
        if consider_python_candidate "$candidate"; then
          return 0
        fi
      done
      ;;
  esac
  # Self-discover user-space managed Python 3.14+ even when --no-modify-path was used.
  _ce_data="${CHAOS_ENGINE_USER_DIR:-${XDG_DATA_HOME:-${HOME:-}/.local/share}/chaos-engine}"
  _ce_state="${CHAOS_ENGINE_STATE_DIR:-${XDG_STATE_HOME:-${HOME:-}/.local/state}/chaos-engine}"
  for _ptr in "${PWD}/.chaos-engine-state/hook-python" "${_ce_state}/hook-python" "${HOME:-}/.local/state/chaos-engine/hook-python"; do
    if [ -f "$_ptr" ] && [ ! -L "$_ptr" ]; then
      _rec=$(tr -d '\r\n' <"$_ptr" 2>/dev/null || true)
      if [ -n "$_rec" ] && consider_python_candidate "$_rec"; then
        return 0
      fi
    fi
  done
  for _cand in "${_ce_data}/bin/python3" "${_ce_data}/bin/python" "${_ce_data}/bin/python.exe"; do
    if [ -x "$_cand" ] && consider_python_candidate "$_cand"; then
      return 0
    fi
  done
  _ce_py_dir="${UV_PYTHON_INSTALL_DIR:-${_ce_data}/python}"
  if [ -d "$_ce_py_dir" ]; then
    for _cand in "$_ce_py_dir"/*/bin/python3 "$_ce_py_dir"/*/bin/python "$_ce_py_dir"/*/python.exe; do
      if [ -x "$_cand" ] && consider_python_candidate "$_cand"; then
        return 0
      fi
    done
  fi
  return 0
}

ce_first_nonempty() {
  for candidate in "$@"; do
    if [ -n "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

download_proxy() {
  ce_first_nonempty \
    "${HTTPS_PROXY:-}" \
    "${https_proxy:-}" \
    "${ALL_PROXY:-}" \
    "${all_proxy:-}" \
    "${HTTP_PROXY:-}" \
    "${http_proxy:-}" || true
}

download_ca() {
  ce_first_nonempty \
    "${ca_bundle_arg:-}" \
    "${CHAOS_ENGINE_CA_BUNDLE:-}" \
    "${SSL_CERT_FILE:-}" \
    "${REQUESTS_CA_BUNDLE:-}" \
    "${CURL_CA_BUNDLE:-}" || true
}

snapshot_project_bytes() {
  # -c so a python3 test double that forwards -c to a real interpreter still snapshots.
  # #627 scoped CE surface snapshot: scope is CE-owned project-root entries
  # named .chaos-engine*; .chaos-engine-state diagnostics are never snapshotted.
  "$ce_restore_python" -c '
import os, sys
from pathlib import Path

def _ce_scoped(name):
    return name.startswith(".chaos-engine") and name != ".chaos-engine-state"

project, snap = Path(sys.argv[1]), Path(sys.argv[2])
roots = [child for child in sorted(project.iterdir()) if _ce_scoped(child.name)]
for root in roots:
    if root.is_symlink():
        continue
    if root.is_file():
        destination = snap / root.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(root.read_bytes())
        continue
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name != ".git"]
        relative_dir = Path(dirpath).relative_to(project)
        for name in filenames:
            source = Path(dirpath) / name
            if source.is_symlink():
                continue
            destination = snap / relative_dir / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
' "$project" "$ce_project_snap"
  ce_snapshot_ready=1
}

restore_project_bytes() {
  [ "${ce_snapshot_ready:-}" = 1 ] || return 0
  [ -n "${ce_project_snap:-}" ] || return 0
  [ -d "$ce_project_snap" ] || return 0
  # #627: restore scoped CE surface only; never delete .chaos-engine-state diagnostics.
  "$ce_restore_python" -c '
import os, sys
from pathlib import Path

def _ce_scoped(name):
    return name.startswith(".chaos-engine") and name != ".chaos-engine-state"

project, snap = Path(sys.argv[1]), Path(sys.argv[2])
snap_files = {}
snap_dirs = set()
for dirpath, dirnames, filenames in os.walk(snap):
    relative_dir = Path(dirpath).relative_to(snap)
    if relative_dir.parts[:1] == (".git",):
        continue
    if relative_dir != Path("."):
        snap_dirs.add(relative_dir.as_posix())
    for name in filenames:
        path = Path(dirpath) / name
        snap_files[(relative_dir / name).as_posix()] = path
scoped_roots = [child for child in list(project.iterdir()) if _ce_scoped(child.name)]
for root in scoped_roots:
    if root.is_symlink():
        continue
    if root.is_file():
        if root.name not in snap_files:
            path = root
            path.unlink()
        continue
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        relative_dir = Path(dirpath).relative_to(project)
        for name in filenames:
            path = Path(dirpath) / name
            relative = (relative_dir / name).as_posix()
            if relative not in snap_files and (path.is_file() or path.is_symlink()):
                path.unlink()
        if (
            relative_dir != Path(".")
            and relative_dir.as_posix() not in snap_dirs
        ):
            try:
                Path(dirpath).rmdir()
            except OSError:
                pass
for relative, source in snap_files.items():
    destination = project / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    data = source.read_bytes()
    if not destination.is_file() or destination.read_bytes() != data:
        destination.write_bytes(data)
' "$project" "$ce_project_snap"
}

# Rollback snapshots the project except heavy trees. .chaos-engine-state
# diagnostics stay put: failure-report.txt, agent-prompt.md, install-trace.json,
# last-install-failure.json, doctor-failure.json, install-console.log.
snapshot_rollback_bytes() {
  [ -n "${ce_restore_python:-}" ] || return 0
  [ -n "${ce_rollback_snap:-}" ] || return 0
  "$ce_restore_python" -c '
import os, sys
from pathlib import Path

_HEAVY = {"node_modules", "target", "build", "dist", ".venv", ".git", "vendor"}
_DIAG = {
    "failure-report.txt",
    "agent-prompt.md",
    "install-trace.json",
    "last-install-failure.json",
    "doctor-failure.json",
    "install-console.log",
}

def _leave(relative):
    parts = relative.parts
    if not parts:
        return False
    if any(part in _HEAVY for part in parts):
        return True
    if ".chaos-engine-state" in parts:
        return True
    return relative.name in _DIAG

project, snap = Path(sys.argv[1]), Path(sys.argv[2])
snap.mkdir(parents=True, exist_ok=True)
for dirpath, dirnames, filenames in os.walk(project):
    relative_dir = Path(dirpath).relative_to(project)
    if _leave(relative_dir):
        dirnames[:] = []
        continue
    kept = []
    for name in dirnames:
        child = Path(name) if relative_dir == Path(".") else relative_dir / name
        if not _leave(child):
            kept.append(name)
    dirnames[:] = kept
    for name in filenames:
        source = Path(dirpath) / name
        relative = source.relative_to(project)
        if _leave(relative) or source.is_symlink():
            continue
        destination = snap / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
' "$project" "$ce_rollback_snap"
  ce_rollback_ready=1
}

restore_rollback_bytes() {
  [ "${ce_rollback_ready:-}" = 1 ] || return 0
  [ -n "${ce_rollback_snap:-}" ] || return 0
  [ -d "$ce_rollback_snap" ] || return 0
  "$ce_restore_python" -c '
import os, sys
from pathlib import Path

_HEAVY = {"node_modules", "target", "build", "dist", ".venv", ".git", "vendor"}
_DIAG = {
    "failure-report.txt",
    "agent-prompt.md",
    "install-trace.json",
    "last-install-failure.json",
    "doctor-failure.json",
    "install-console.log",
}

def _leave(relative):
    parts = relative.parts
    if not parts:
        return False
    if any(part in _HEAVY for part in parts):
        return True
    if ".chaos-engine-state" in parts:
        return True
    return relative.name in _DIAG

project, snap = Path(sys.argv[1]), Path(sys.argv[2])
snap_files = {}
snap_dirs = set()
for dirpath, dirnames, filenames in os.walk(snap):
    relative_dir = Path(dirpath).relative_to(snap)
    if relative_dir != Path("."):
        snap_dirs.add(relative_dir.as_posix())
    for name in filenames:
        path = Path(dirpath) / name
        snap_files[(relative_dir / name).as_posix()] = path
extras = []
empty_dirs = []
for dirpath, dirnames, filenames in os.walk(project):
    relative_dir = Path(dirpath).relative_to(project)
    if _leave(relative_dir):
        dirnames[:] = []
        continue
    kept = []
    for name in dirnames:
        child = Path(name) if relative_dir == Path(".") else relative_dir / name
        if not _leave(child):
            kept.append(name)
    dirnames[:] = kept
    for name in filenames:
        path = Path(dirpath) / name
        relative = path.relative_to(project)
        if _leave(relative):
            continue
        if path.is_symlink() or relative.as_posix() not in snap_files:
            extras.append(path)
    if relative_dir != Path(".") and relative_dir.as_posix() not in snap_dirs:
        empty_dirs.append(Path(dirpath))
for path in extras:
    try:
        path.unlink()
    except OSError:
        pass
for directory in reversed(empty_dirs):
    try:
        directory.rmdir()
    except OSError:
        pass
for relative, source in snap_files.items():
    destination = project / relative
    if _leave(Path(relative)):
        continue
    destination.parent.mkdir(parents=True, exist_ok=True)
    data = source.read_bytes()
    if not destination.is_file() or destination.read_bytes() != data:
        destination.write_bytes(data)
' "$project" "$ce_rollback_snap"
}

on_interrupt() {
  ce_interrupted=1
  restore_project_bytes || true
  restore_rollback_bytes || true
  rm -rf "${work:-}" "${ce_project_snap:-}" "${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$"
  ce_project_snap=
  ce_snapshot_ready=
  ce_rollback_snap=
  ce_rollback_ready=
  trap - EXIT INT TERM
  exit 130
}

cleanup_install() {
  if [ "${ce_interrupted:-}" = 1 ]; then
    restore_project_bytes || true
    restore_rollback_bytes || true
  fi
  rm -rf "${work:-}" "${ce_project_snap:-}" "${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$"
  ce_project_snap=
  ce_snapshot_ready=
  ce_rollback_snap=
  ce_rollback_ready=
}

install_offline_bundle() {
  bundle=$1
  [ -f "$bundle" ] || fail "--from-bundle not found: $bundle"
  project=$(pwd)
  select_chaos_engine_python
  ce_restore_python=$python
  [ -n "$ce_restore_python" ] || fail "Python 3.14+ is required for --from-bundle."
  work=$(mktemp -d "${TMPDIR:-/tmp}/chaos-engine-bundle-XXXXXX")
  ce_project_snap=$(mktemp -d "${TMPDIR:-/tmp}/ce-snap-XXXXXX")
  ce_rollback_snap="$work/ce-rollback"
  ce_snapshot_ready=
  ce_rollback_ready=
  ce_interrupted=
  trap on_interrupt INT TERM
  trap cleanup_install EXIT
  "$ce_restore_python" - "$bundle" "$work" <<'PY'
import hashlib, json, sys, zipfile
from pathlib import Path
bundle, dest = sys.argv[1], Path(sys.argv[2])
with zipfile.ZipFile(bundle) as archive:
    try:
        manifest = json.loads(archive.read("chaos-engine-bundle.json"))
    except KeyError:
        sys.stderr.write("bundle checksum mismatch: chaos-engine-bundle.json\n")
        raise SystemExit(1)
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, dict):
        sys.stderr.write("bundle checksum mismatch: manifest\n")
        raise SystemExit(1)
    for name, digest in files.items():
        pure = Path(name)
        if pure.is_absolute() or ".." in pure.parts or "\\" in name:
            sys.stderr.write(f"bundle checksum mismatch: {name}\n")
            raise SystemExit(1)
        try:
            payload = archive.read(name)
        except KeyError:
            sys.stderr.write(f"bundle checksum mismatch: {name}\n")
            raise SystemExit(1)
        if hashlib.sha256(payload).hexdigest() != digest:
            sys.stderr.write(f"bundle checksum mismatch: {name}\n")
            raise SystemExit(1)
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
PY
  snapshot_project_bytes
  snapshot_rollback_bytes
  set +e
  "$ce_restore_python" "$work/bootstrap.py" --project "$project"
  status=$?
  set -e
  if [ "$status" -ne 0 ]; then
    ce_interrupted=1
  fi
  exit "$status"
}

if [ -n "$from_bundle" ]; then
  install_offline_bundle "$from_bundle"
fi

fixture_url() {
  url=$1
  origin=${CHAOS_ENGINE_FIXTURE_ORIGIN:-}
  if [ -z "$origin" ]; then
    printf '%s\n' "$url"
    return
  fi
  origin=${origin%/}
  case "$url" in
    https://raw.githubusercontent.com/*) printf '%s/%s\n' "$origin" "${url#https://raw.githubusercontent.com/}" ;;
    https://api.github.com/*) printf '%s/%s\n' "$origin" "${url#https://api.github.com/}" ;;
    https://codeload.github.com/*) printf '%s/%s\n' "$origin" "${url#https://codeload.github.com/}" ;;
    https://github.com/*) printf '%s/%s\n' "$origin" "${url#https://github.com/}" ;;
    *) printf '%s\n' "$url" ;;
  esac
}

if command -v curl >/dev/null 2>&1; then
  _fetch_bytes() {
    dest=$1
    url=$2
    proxy=$(download_proxy)
    ca=$(download_ca)
    if [ -n "${CHAOS_ENGINE_FIXTURE_ORIGIN:-}" ]; then
      if [ -n "$proxy" ] && [ -n "$ca" ]; then
        curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 --proxy "$proxy" --cacert "$ca" -o "$dest" "$url"
      elif [ -n "$proxy" ]; then
        curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 --proxy "$proxy" -o "$dest" "$url"
      elif [ -n "$ca" ]; then
        curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 --cacert "$ca" -o "$dest" "$url"
      else
        curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 -o "$dest" "$url"
      fi
    else
      if [ -n "$proxy" ] && [ -n "$ca" ]; then
        curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 --proxy "$proxy" --cacert "$ca" -o "$dest" "$url"
      elif [ -n "$proxy" ]; then
        curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 --proxy "$proxy" -o "$dest" "$url"
      elif [ -n "$ca" ]; then
        curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 --cacert "$ca" -o "$dest" "$url"
      else
        curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 120 -o "$dest" "$url"
      fi
    fi
  }
elif command -v wget >/dev/null 2>&1; then
  _fetch_bytes() {
    dest=$1
    url=$2
    proxy=$(download_proxy)
    ca=$(download_ca)
    if [ -n "$proxy" ] && [ -n "$ca" ]; then
      wget -q --timeout=30 --tries=3 -e "https_proxy=$proxy" -e "http_proxy=$proxy" --ca-certificate="$ca" -O "$dest" "$url"
    elif [ -n "$proxy" ]; then
      wget -q --timeout=30 --tries=3 -e "https_proxy=$proxy" -e "http_proxy=$proxy" -O "$dest" "$url"
    elif [ -n "$ca" ]; then
      wget -q --timeout=30 --tries=3 --ca-certificate="$ca" -O "$dest" "$url"
    else
      wget -q --timeout=30 --tries=3 -O "$dest" "$url"
    fi
  }
else
  fail "curl or wget is required to download the ChaosEngine bootstrap. Install curl, then rerun the one-liner."
fi

# set -e exits before fail() when curl or wget returns non-zero.
fetch() {
  _fetch_bytes "$1" "$2" || {
    status=$?
    note_stage0
    exit "$status"
  }
  clear_quarantine "$1"
}

fetch_remote_bootstrap() {
  dest=$1
  preferred=$2
  # An if with no else reports 0 when the fetch fails, so curl's 7 becomes 0.
  status=0
  _fetch_bytes "$dest" "$(fixture_url "$preferred")" || status=$?
  if [ "$status" -eq 0 ]; then
    clear_quarantine "$dest"
    return 0
  fi
  fallback=$(printf '%s' "$preferred" | sed 's#\(/installer\)\{0,1\}/bootstrap.py$#/installer/bootstrap.py#')
  if [ "$fallback" != "$preferred" ]; then
    status=0
    _fetch_bytes "$dest" "$(fixture_url "$fallback")" || status=$?
    if [ "$status" -eq 0 ]; then
      clear_quarantine "$dest"
      return 0
    fi
  fi
  note_stage0
  exit "$status"
}

fetch_remote_bootstrap_sibling() {
  # The root shim runpy-loads installer/bootstrap.py beside it. Fetch that
  # sibling into the same temp dir so the shim resolves before Python starts.
  dest=$1
  url=$2
  body=$(cat "$dest" 2>/dev/null) || return 0
  case "$body" in
    *runpy*) ;;
    *) return 0 ;;
  esac
  case "$body" in
    *"installer/bootstrap.py"*) ;;
    *) return 0 ;;
  esac
  sibling_url=$(printf '%s' "$url" | sed 's#\(/installer\)\{0,1\}/bootstrap.py$#/installer/bootstrap.py#')
  [ "$sibling_url" != "$url" ] || return 0
  sibling_dest=$(dirname -- "$dest")/installer/bootstrap.py
  mkdir -p "$(dirname -- "$sibling_dest")"
  _fetch_bytes "$sibling_dest" "$(fixture_url "$sibling_url")" || {
    status=$?
    note_stage0
    exit "$status"
  }
  clear_quarantine "$sibling_dest"
}

source_record=$(resolve_source "${1:-}")
repository=$(printf '%s\n' "$source_record" | cut -d'|' -f1)
ref=$(printf '%s\n' "$source_record" | cut -d'|' -f2)
prefix=$(printf '%s\n' "$source_record" | cut -d'|' -f3)
bootstrap_url=$(printf '%s\n' "$source_record" | cut -d'|' -f4-)
branch=${CHAOS_ENGINE_BRANCH:-$ref}
if [ -n "${CHAOS_ENGINE_BRANCH:-}" ]; then
  bootstrap_url=$(remote_bootstrap_url "$repository" "$branch" "$prefix")
fi
project="$(pwd)"

# WSL detection: treat /proc/version containing microsoft or WSL as WSL.
ce_is_wsl=
if [ -r /proc/version ]; then
  _wsl_ver=$(cat /proc/version 2>/dev/null || true)
  case "$_wsl_ver" in
    *microsoft*|*WSL*) ce_is_wsl=1 ;;
  esac
fi

# WSL 9P mount warning and cache path override.
ce_cache_base=
if [ -n "$ce_is_wsl" ]; then
  case "$project" in
    /mnt/?*)
      echo "ChaosEngine: repo under /mnt/<drive>/ on WSL — .venv, mempalace, and graphify are moved to a Linux cache dir to avoid 9P performance penalties." >&2
      ce_cache_base="${XDG_CACHE_HOME:-}"
      if [ -z "$ce_cache_base" ]; then
        ce_cache_base="${HOME}/.cache/chaosengine"
      else
        ce_cache_base="$ce_cache_base/chaosengine"
      fi
      export CE_CACHE_BASE="$ce_cache_base"
      ;;
  esac
fi

if [ "${CHAOS_ENGINE_RESOLVE_ONLY:-}" = 1 ]; then
  printf '%s|%s|%s|%s\n' "$repository" "$branch" "$prefix" "$bootstrap_url"
  exit 0
fi
if [ "${CHAOS_ENGINE_ARGV_ONLY:-}" = 1 ]; then
  printf '%s|%s|%s|%s\n' "$repository" "$branch" "$prefix" "$bootstrap_url"
  printf '%s\n' "$forwarded_flags"
  exit 0
fi
# Host probes stay after the resolve/argv exits so a Store python3 alias cannot
# fail a dry flag check, and so JAVA_HOME is not required to print argv.
assert_maven_tools_jdk_preflight "$maven_tools_mode" "$with_maven_tools"
select_chaos_engine_python
if [ "${CHAOS_ENGINE_PYTHON_PROBE_ONLY:-}" = 1 ]; then
  printf '%s\n' "$python"
  exit 0
fi
case "${1:-}" in
  verify|uninstall|restore-edits|rollback|repair|doctor)
    if [ -f "${project}/.chaos-engine/install.py" ]; then
      if [ -z "$python" ]; then
        fail "Python 3.14+ is required for $1. fix-next: install Python 3.14 or rerun the one-liner once so it can provision Python."
      fi
      if [ -n "$python_launcher" ]; then
        exec "$python" -3 "${project}/.chaos-engine/install.py" "$@"
      fi
      exec "$python" "${project}/.chaos-engine/install.py" "$@"
    fi
    _user_shim=""
    for _cand in \
      "${CHAOS_ENGINE_USER_DIR:-}/bin/chaosengine-harness" \
      "${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine/bin/chaosengine-harness" \
      "$HOME/Library/Application Support/chaos-engine/bin/chaosengine-harness"; do
      if [ -n "${_cand#/bin/chaosengine-harness}" ] && [ -x "$_cand" ]; then
        _user_shim=$_cand
        break
      fi
    done
    if [ -n "$_user_shim" ]; then
      exec "$_user_shim" "$@"
    fi
    if [ -z "$python" ]; then
      fail "Python 3.14+ is required for $1. fix-next: install Python 3.14 or rerun the one-liner once so it can provision Python."
    fi
    exec "$python" "${project}/.chaos-engine/install.py" "$@"
    ;;
esac

_ce_effective_scope=${scope_arg:-${CHAOS_ENGINE_SCOPE:-}}
_ce_explicit_user_scope=0
if [ "${scope_arg:-}" = "user" ] || [ "${CHAOS_ENGINE_SCOPE:-}" = "user" ]; then
  _ce_explicit_user_scope=1
fi
if [ -z "$_ce_effective_scope" ]; then
  case "${CHAOS_ENGINE_MIGRATE_TO_USER:-}" in
    1|true|TRUE|yes|YES)
      _ce_effective_scope=user
      _ce_explicit_user_scope=1
      ;;
    *)
      if [ -n "$migrate_flag" ]; then
        _ce_effective_scope=user
        _ce_explicit_user_scope=1
      elif [ -d "${project}/.chaos-engine" ]; then
        _ce_effective_scope=project
      else
        _ce_effective_scope=user
      fi
      ;;
  esac
fi
_ce_skip_project_snapshot=0
if [ "$_ce_explicit_user_scope" = 1 ]; then
  _ce_skip_project_snapshot=1
elif [ "$_ce_effective_scope" = "user" ] && [ ! -e "${project}/.git" ]; then
  _ce_skip_project_snapshot=1
fi
_ce_stage0_status() {
  [ -t 2 ] || return 0
  [ -z "$quiet_flag" ] && [ -z "$json_flag" ] || return 0
  [ "${CHAOS_ENGINE_QUIET:-}" != "1" ] && [ "${CHAOS_ENGINE_JSON:-}" != "1" ] || return 0
  printf '%s\n' "$1" >&2
}
_ce_stage0_status "ChaosEngine: starting ${_ce_effective_scope}-scoped installation (${repository}@${branch})..."

work="$(mktemp -d "${TMPDIR:-/tmp}/chaos-engine-bootstrap-XXXXXX")"
ce_project_snap=$(mktemp -d "${TMPDIR:-/tmp}/ce-snap-XXXXXX")
ce_rollback_snap="$work/ce-rollback"
ce_snapshot_ready=
ce_rollback_ready=
ce_interrupted=
if [ -n "${python:-}" ]; then
  ce_restore_python=$python
elif [ -x /usr/bin/python3 ] && command_line_tools_available; then
  ce_restore_python=/usr/bin/python3
elif command -v python3 >/dev/null 2>&1 && ! is_store_python "$(command -v python3)"; then
  ce_restore_python=$(command -v python3)
fi
trap on_interrupt INT TERM
trap cleanup_install EXIT
if [ "$_ce_skip_project_snapshot" != 1 ] && [ -n "${ce_restore_python:-}" ]; then
  snapshot_project_bytes
  snapshot_rollback_bytes
fi

bootstrap="$work/bootstrap.py"
if [ -n "$verbose" ]; then
  note_stage0
fi
# #7766: provision Python 3.14+ before the download/lifecycle prompt.
managed_uv=
if [ -z "$python" ]; then
  _ce_stage0_status "ChaosEngine: downloading uv & Python 3.14 runtime..."
  system=$(uname -s) || {
    status=$?
    note_stage0
    exit "$status"
  }
  machine=$(uname -m) || {
    status=$?
    note_stage0
    exit "$status"
  }
  case "$system:$machine" in
    Linux:x86_64) uv_target=x86_64-unknown-linux-gnu; uv_sha=f5721ccf97321af0b405ca7d615a830a332848e3dfb293bcd93e95c829ab37a9 ;;
    Linux:aarch64|Linux:arm64) uv_target=aarch64-unknown-linux-gnu; uv_sha=0fde2c32458c8679c6abfd391a99a3c313527d777859ac2331aa9882bff0aa9e ;;
    Darwin:x86_64) uv_target=x86_64-apple-darwin; uv_sha=3d03adbdd9f943190a6cc21042396d084f5389a2f2fdeea947616ed8f39d90f5 ;;
    Darwin:arm64) uv_target=aarch64-apple-darwin; uv_sha=9e859ab62a9ad9a37ad8f33bb6982fd1529f1d6cd166355b77eb30fec703a5e5 ;;
    *) fail "Unsupported ChaosEngine platform: $system/$machine" ;;
  esac
  uv_archive="$work/uv.tar.gz"
  fetch "$uv_archive" "https://github.com/astral-sh/uv/releases/download/0.13.13/uv-${uv_target}.tar.gz"
  clear_quarantine "$uv_archive"
  actual=$(sha256_file "$uv_archive") || {
    status=$?
    note_stage0
    exit "$status"
  }
  [ "$actual" = "$uv_sha" ] || fail "uv download checksum verification failed"
  run_or_stage0 extract_tar "$uv_archive" "$work"
  managed_uv="$work/uv-${uv_target}/uv"
  clear_quarantine "$managed_uv"
  [ -x "$managed_uv" ] || fail "uv archive is missing its executable"
  shim_dir="${CHAOS_ENGINE_USER_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine}/bin"
  run_or_stage0 mkdir -p "$shim_dir"
  run_or_stage0 cp "$managed_uv" "$shim_dir/uv"
  run_or_stage0 chmod +x "$shim_dir/uv"
  managed_uv="$shim_dir/uv"
  if [ -n "${CHAOS_ENGINE_USER_DIR:-}" ]; then
    run_or_stage0 export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-${CHAOS_ENGINE_USER_DIR}/python}"
  elif [ -z "${UV_PYTHON_INSTALL_DIR:-}" ]; then
    run_or_stage0 export UV_PYTHON_INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine/python"
  else
    run_or_stage0 export UV_PYTHON_INSTALL_DIR="$UV_PYTHON_INSTALL_DIR"
  fi
  # set -e exits before fail() when uv itself returns non-zero.
  "$managed_uv" python install 3.14 --no-progress || {
    status=$?
    note_stage0
    exit "$status"
  }
  # A failing command substitution exits under set -e before fail().
  interp=$("$managed_uv" python find 3.14) || {
    status=$?
    note_stage0
    exit "$status"
  }
  [ -n "$interp" ] || fail "uv-managed Python was installed but not found"
  run_or_stage0 ln -sfn "$interp" "$shim_dir/python3"
  run_or_stage0 ln -sfn "$interp" "$shim_dir/python"
  run_or_stage0 export PATH="$shim_dir:$PATH"
  if [ "$_ce_skip_project_snapshot" != 1 ] && [ -z "${ce_restore_python:-}" ]; then
    ce_restore_python=$interp
    snapshot_project_bytes
    snapshot_rollback_bytes
  fi
  if [ -d "${project}/.chaos-engine" ]; then
    run_or_stage0 mkdir -p "${project}/.chaos-engine-state"
    printf '%s\n' "$interp" > "${project}/.chaos-engine-state/hook-python" || {
      status=$?
      note_stage0
      exit "$status"
    }
  fi
  user_state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/chaos-engine"
  run_or_stage0 mkdir -p "$user_state_dir"
  printf '%s\n' "$interp" > "${user_state_dir}/hook-python" || {
    status=$?
    note_stage0
    exit "$status"
  }
fi

# First-run card: show on interactive TTY with no flags set.
_ce_show_card=
_ce_has_flags=0
case "$forwarded_flags" in
  *--dry-run*|--yes*|--no-input*|-n*|--json*|-q*|--quiet*|--no-color*|--ascii*|--no-hyperlinks*|--copy-prompt*|--no-modify-path*|--keep-edits*|--offline*|--force*|--no-auto-addons*)
    _ce_has_flags=1 ;;
esac
case "${1:-}" in
  verify|uninstall|restore-edits|rollback|repair|doctor) _ce_has_flags=1 ;;
esac
if [ "$_ce_has_flags" = 0 ] && [ -n "$yes_flag" ]; then
  # --yes / --no-input passed — skip the first-run card.
  :
elif [ "$_ce_has_flags" = 0 ] && [ -t 1 ] && [ ! -t 0 ]; then
  # Pipe without interactive flag — stay quiet.
  :
elif [ "$_ce_has_flags" = 0 ] && [ -t 1 ] && [ -t 0 ]; then
  _ce_show_card=1
fi

_ce_first_run_card() {
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" >&2
  echo "  ChaosEngine — First Run" >&2
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" >&2

  # Part 1: detected hosts.
  _ce_hosts="${Hosts:-}"
  if [ -n "$_ce_hosts" ]; then
    echo "  Hosts  : $_ce_hosts" >&2
  else
    _ce_detected="linux"
    case "$(uname -s)" in
      Darwin) _ce_detected="macOS" ;;
      MINGW*|MSYS*|CYGWIN*) _ce_detected="Windows" ;;
    esac
    if [ -n "$ce_is_wsl" ]; then
      _ce_detected="WSL ($_ce_detected)"
    fi
    echo "  Host   : $_ce_detected" >&2
  fi

  # Part 2: dry-run diff preview.
  if [ "${1:-}" = "--dry-run" ] || [ "${DryRun:-}" = "1" ]; then
    echo "  Preview: dry-run mode — no changes will be written." >&2
  else
    echo "  Preview: bootstrap will install core, provision dependencies, and verify." >&2
  fi

  # Part 3: host-specific next-60-seconds line.
  case "$(uname -s)" in
    Linux)
      if [ -n "$python" ]; then
        echo "  Next   : bootstrap download and Python dependency provisioning (~60s)." >&2
      else
        echo "  Next   : downloading uv, installing Python 3.14, then bootstrap (~90s)." >&2
      fi
      ;;
    Darwin)
      if [ -n "$python" ]; then
        echo "  Next   : bootstrap download and Python dependency provisioning (~60s)." >&2
      else
        echo "  Next   : downloading uv, installing Python 3.14, then bootstrap (~90s)." >&2
      fi
      ;;
    MINGW*|MSYS*|CYGWIN*)
      echo "  Next   : verifying Python, downloading bootstrap, and provisioning (~60s)." >&2
      ;;
    *)
      echo "  Next   : bootstrap download and setup (~60s)." >&2
      ;;
  esac

  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" >&2
}

if [ -n "$_ce_show_card" ]; then
  _ce_first_run_card
fi

if [ -n "$interactive" ]; then
  controlling_tty="$(printf '%s/%s' /dev tty)"
  [ -r "$controlling_tty" ] || fail "interactive mode requires a usable controlling terminal"
  printf 'Confirm Download bootstrap from %s? [y/N] ' "$bootstrap_url" >"$controlling_tty"
  IFS= read -r answer <"$controlling_tty" || fail "interactive mode requires a usable controlling terminal"
  case $(printf '%s' "$answer" | tr '[:upper:]' '[:lower:]') in y|yes) ;; *) fail "ChaosEngine installation cancelled before Download bootstrap" ;; esac
fi
# Git Bash receives a Windows path in $0. CreateProcess does not rewrite backslashes.
script_path=$(printf '%s' "$0" | sed 's#\\#/#g')
case "$script_path" in
  */install.sh|install.sh)
    if [ -f "$script_path" ]; then
      script_dir=$(CDPATH='' cd -- "$(dirname -- "$script_path")" && pwd)
      if [ -f "$script_dir/installer/bootstrap.py" ] && is_chaos_engine_source_tree "$script_dir"; then
        cp "$script_dir/installer/bootstrap.py" "$bootstrap"
      elif [ -f "$script_dir/bootstrap.py" ] && is_chaos_engine_source_tree "$script_dir"; then
        cp "$script_dir/bootstrap.py" "$bootstrap"
      else
        _ce_stage0_status "ChaosEngine: downloading installer bootstrap..."
        fetch_remote_bootstrap "$bootstrap" "$bootstrap_url"
        fetch_remote_bootstrap_sibling "$bootstrap" "$bootstrap_url"
      fi
    else
      _ce_stage0_status "ChaosEngine: downloading installer bootstrap..."
      fetch_remote_bootstrap "$bootstrap" "$bootstrap_url"
      fetch_remote_bootstrap_sibling "$bootstrap" "$bootstrap_url"
    fi
    ;;
  *)
    _ce_stage0_status "ChaosEngine: downloading installer bootstrap..."
    fetch_remote_bootstrap "$bootstrap" "$bootstrap_url"
    fetch_remote_bootstrap_sibling "$bootstrap" "$bootstrap_url"
    ;;
esac
if [ -n "$managed_uv" ]; then
  set -- "$managed_uv" run --no-project --managed-python "$bootstrap" --project "$project" --repository "$repository" --branch "$branch"
elif [ -n "$python_launcher" ]; then
  set -- "$python" -3 "$bootstrap" --project "$project" --repository "$repository" --branch "$branch"
else
  set -- "$python" "$bootstrap" --project "$project" --repository "$repository" --branch "$branch"
fi
[ -n "$with_maven_tools" ] && set -- "$@" --with-maven-tools
[ "$maven_tools_mode" = "docker" ] && set -- "$@" --maven-tools-mode docker
[ -n "$interactive" ] && set -- "$@" "--interactive"
[ -n "$verbose" ] && set -- "$@" "--verbose"
case "${CHAOS_ENGINE_MIGRATE_TO_USER:-}" in
  1|true|TRUE|yes|YES)
    case " $forwarded_flags " in
      *" --migrate-to-user "*) ;;
      *) _ce_append_flag --migrate-to-user ;;
    esac
    ;;
esac
if [ -n "$forwarded_flags" ]; then
  eval "set -- \"\$@\" $forwarded_flags"
fi
set +e
"$@"
status=$?
set -e
if [ "$status" -ne 0 ]; then
  cause=""
  trace="${project}/.chaos-engine-state/install-trace.json"
  if [ ! -f "$trace" ]; then
    for _tc in \
      "${CHAOS_ENGINE_STATE_DIR:-}/install-trace.json" \
      "${XDG_STATE_HOME:-$HOME/.local/state}/chaos-engine/install-trace.json" \
      "$HOME/Library/Application Support/chaos-engine/state/install-trace.json" \
      "${LOCALAPPDATA:-}/chaos-engine/state/install-trace.json"; do
      if [ -n "${_tc#/install-trace.json}" ] && [ -f "$_tc" ]; then
        trace=$_tc
        break
      fi
    done
  fi
  if [ -f "$trace" ]; then
    # Same interpreter that ran bootstrap. A host with only uv-managed Python
    # has no python3 on PATH, and a Windows Store stub named python3 is not it.
    cause_script='
import json, sys
path = sys.argv[1]
status = int(sys.argv[2]) if len(sys.argv) > 2 else 0
try:
    payload = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    raise SystemExit(0)
result = payload.get("result") if isinstance(payload, dict) else None
if not isinstance(result, dict):
    raise SystemExit(0)
# Never let a leftover failure trace from an earlier run mask a fresh signal exit (130/137/143).
if status in (130, 137, 143):
    if result.get("status") != "interrupted" or result.get("exitCode") != status:
        raise SystemExit(0)
cause = result.get("cause")
if isinstance(cause, str) and cause.strip():
    sys.stdout.write(cause.strip())
'
    if [ -n "$python_launcher" ]; then
      cause=$(py -3 -c "$cause_script" "$trace" "$status" 2>/dev/null || true)
    elif [ -n "$python" ]; then
      cause=$("$python" -c "$cause_script" "$trace" "$status" 2>/dev/null || true)
    elif [ -n "${managed_uv:-}" ]; then
      cause=$("$managed_uv" run --no-project --managed-python -c "$cause_script" "$trace" "$status" 2>/dev/null || true)
    fi
  fi
  if [ -n "$cause" ]; then
    echo "ChaosEngine bootstrap failed with exit ${status}: ${cause}" >&2
  elif [ "$status" -eq 143 ]; then
    echo "ChaosEngine bootstrap failed with exit ${status} (terminated by SIGTERM; install aborted externally or by a watchdog)" >&2
  elif [ "$status" -eq 137 ]; then
    echo "ChaosEngine bootstrap failed with exit ${status} (killed by SIGKILL; check OOM or session timeout)" >&2
  elif [ "$status" -eq 130 ]; then
    echo "ChaosEngine bootstrap failed with exit ${status} (interrupted by SIGINT)" >&2
  else
    echo "ChaosEngine bootstrap failed with exit ${status}" >&2
  fi
  if [ -n "${_ce_show_card:-}" ]; then
    echo "[CODE] chaosengine install --hosts <client-id> --yes" >&2
  fi
  exit "$status"
fi
}
main "$@"
