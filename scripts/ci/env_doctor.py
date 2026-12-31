#!/usr/bin/env python3
"""Read-only test-environment doctor.

Probes local binaries, versions, caches, env vars, and optional loopback
status URLs. Never installs packages, pulls images, downloads SDKs, or boots
devices. Every probe argv must pass ``command_allowed`` first.
"""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess  # nosec B404 - allowlisted argv, shell is never used.
import sys
import urllib.request
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_GRID_URL = "http://127.0.0.1:4444/status"
DEFAULT_APPIUM_URL = "http://127.0.0.1:4723/status"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
CHECK_IDS = (
 "python",
 "node",
 "java",
 "mvn",
 "docker",
 "grid",
 "appium",
 "appium-drivers",
 "android-sdk",
 "android-accel",
 "android-avd",
 "android-device",
 "ios-sim",
 "xtool",
 "playwright",
 "testcontainers",
)
PROFILES = {
 "web": ("node", "playwright"),
 "grid": ("docker", "grid"),
 "mobile-android": (
  "node",
  "java",
  "appium",
  "appium-drivers",
  "android-sdk",
  "android-accel",
  "android-avd",
  "android-device",
 ),
 "mobile-ios": ("node", "appium", "appium-drivers", "ios-sim"),
 "mobile-ios-xtool": ("xtool",),
 "api": ("python", "java", "mvn"),
 "ecosystem": (
  "chaos-engine",
  "chaos-control",
  "chaos-terminal",
  "shaft-engine",
  "xtool",
  "chaos-hub",
 ),
 "all": CHECK_IDS,
}
ECOSYSTEM_SCHEMA_VERSION = 1
MIN_PROBE_TIMEOUT = 0.2
MAX_PROBE_TIMEOUT = 30.0
DEFAULT_PROBE_TIMEOUT = 3.0
ECOSYSTEM_PRODUCT_NAMES = {
 "chaos-engine": "Chaos Engine",
 "chaos-control": "Chaos Control",
 "chaos-terminal": "Chaos Terminal",
 "chaos-vr": "Chaos VR",
 "chaos-cut": "Chaos Cut",
 "chaos-hub": "Chaos Hub",
 "shaft-engine": "SHAFT Engine",
 "xtool": "xtool",
}
ECOSYSTEM_CHECK_IDS = PROFILES["ecosystem"]
_AUTOMATEST_REMOTE_PREFIXES = (
 "automatesthq/",
 "shafthq/",
)
_FAIL_STATES = frozenset({"absent", "unready"})
_HTTP_URL = re.compile(
 r"^(https?)://(\[[0-9A-Fa-f:.]+\]|[^:/@?#\s]+)(?::(\d+))?(/[^?#\s]*)?$"
)
_VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_NULL_PACKAGE = re.compile(
 r"null[- ]package|missing tarball|cannot read properties of null",
 re.IGNORECASE,
)
_SAFE_SERIAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
_CONTEXT = re.compile(r"context=(\S+)")
_ROOTLESS = re.compile(r"rootless=(true|false)")
_SYSTEMD_ECO_UNITS = frozenset({
 "chaos-control-relay.service",
 "chaos-terminal.service",
 "chaos-vr-companion.service",
 "chaos-hub-tunnel.service",
})
_RELEASE_CADENCE_IDS = frozenset({"shaft-engine"})
_EXACT = frozenset(
 {
  ("python", "--version"),
  ("python3", "--version"),
  ("node", "--version"),
  ("java", "-version"),
  ("mvn", "--version"),
  ("mvn", "-version"),
  ("docker", "info"),
  ("adb", "version"),
  ("adb", "devices"),
  ("emulator", "-version"),
  ("emulator", "-accel-check"),
  ("emulator", "-list-avds"),
  ("sdkmanager", "--version"),
  ("xcode-select", "-p"),
  ("xtool", "--version"),
  ("xtool", "auth", "status"),
  ("xtool", "devices", "--no-wait"),
  ("chaos-control", "doctor", "--json"),
  ("chaos-control", "doctor", "--skip-systemd", "--json"),
  ("chaos-control", "--version"),
  ("chaos-terminal", "--version"),
  ("chaos-terminal", "doctor", "--json"),
  ("chaos-daemon", "--version"),
  ("chaos-vr", "--version"),
  ("chaos-vr-companion", "--version"),
  ("chaos-cut", "--version"),
  ("shaft-mcp", "--version"),
  ("shaft-cli", "--version"),
  ("mit-client", "--version"),
  *(("systemctl", "--user", "is-active", u) for u in _SYSTEMD_ECO_UNITS),
  *(("systemctl", "--user", "show", "-p", "ExecStart", "--value", u) for u in _SYSTEMD_ECO_UNITS),
 }
)
GRID_FIX = (
 "After owner approval, run Selenium Grid pinned to 4.54.0-20261124 "
 "with shm_size: 2gb. On arm64 prefer node-chromium and node-firefox images."
)
NODE_FIX = (
 "Ask before installing Node. Appium 4 needs ^22.22.2 || ^24.15 || >=26. "
 "Appium 3 needs ^20.19 || ^22.12 || >=24."
)
DOCKER_FIX = "Ask before installing Docker. Image pulls wait for an explicit owner yes."
DRIVER_FIX = (
 "Ask before installing an Appium driver. A null-package npm error is handled in "
 "references/appium-driver-npm-recover.md."
)
NULL_FIX = (
 "Null-package npm error. Follow references/appium-driver-npm-recover.md: "
 "uninstall the driver, then reinstall with --source=npm at the pinned version. Ask first."
)
SDK_FIX = (
 "Ask before installing Android command-line tools. Set ANDROID_HOME. "
 "Keep ANDROID_SDK_ROOT identical when it is set. Accept `android sdk` / "
 "`android emulator` or legacy `sdkmanager` / `avdmanager`, plus adb and emulator."
)
ACCEL_FIX = (
 "emulator -accel-check must exit 0. Linux needs /dev/kvm, macOS needs HVF, "
 "Windows needs WHPX."
)
AVD_FIX = (
 "After owner approval, create a suite-owned AVD (google_apis, x86_64 or arm64-v8a). "
 "Boot it only after a separate yes."
)
DEVICE_FIX = (
 "No online device. After owner approval, boot a suite-owned AVD headless: "
 "emulator -avd <name> -no-window -no-audio -no-boot-anim -no-snapshot-save; "
 "adb wait-for-device; poll adb shell getprop sys.boot_completed until it prints 1."
)
PLAYWRIGHT_FIX = (
 "Ask before installing Playwright and its browser cache. "
 "The --with-deps OS-package step fails as root or when apt/dnf cannot see the proxy."
)
TC_HINT = (
 "Colima/OrbStack/rootless: set DOCKER_HOST and TESTCONTAINERS_RYUK_DISABLED=true "
 "when the engine is not the default socket"
)
XTOOL_FIX = "Ask before installing xtool (MIT), zip, unzip (+ running usbmuxd or USBMUXD_SOCKET_ADDRESS, APPIMAGE_EXTRACT_AND_RUN=1 without FUSE on Linux). See references/mobile-build-sign-sideload.md."
_LINUX_USBMUXD_PATHS = ("/usr/sbin/usbmuxd", "/sbin/usbmuxd", "/var/run/usbmuxd", "/run/usbmuxd")
_XTOOL_UDID = re.compile(r"\b(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{16}|[0-9a-fA-F]{40})\b")
_XTOOL_NO_DEV = re.compile(r"\bno\b.*\bdevices?\b", re.I)
_XTOOL_UNAUTH = re.compile(r"\b(?:not (?:logged|signed) in|not authenticated|unauthenticated|no (?:account|signed in)|(?:logged|signed) out|(?:authenticated|logged in|signed in) (?:false|no|0)|status none|expired|revoked|invalid|please run|usage|error)\b")
_XTOOL_AUTH_OK = re.compile(r"\b(?:logged in|signed in|authenticated(?:\s+as|\s+true)?)\b")

class ReadOnlyViolation(RuntimeError):
 """A probe argv is outside the read-only allowlist."""

def _flat(text: str) -> str:
 return " ".join(text.split())

def _clip(text: str, limit: int = 180) -> str:
 flat = _flat(text)
 if len(flat) <= limit:
  return flat
 return flat[: limit - 3] + "..."

def _row(check_id: str, state: str, evidence: str, fix_next: str = "") -> dict[str, str]:
 return {
  "id": check_id,
  "state": state,
  "evidence": _clip(evidence, 300),
  "fixNext": _flat(fix_next),
 }

def parse_version(text: str) -> tuple[int, int, int] | None:
 match = _VERSION.search(text)
 if not match:
  return None
 return int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)

def _caret(version: tuple[int, int, int], major: int, minor: int, patch: int) -> bool:
 """npm caret for major >= 1: >=X.Y.Z and <(X+1).0.0."""
 return (major, minor, patch) <= version < (major + 1, 0, 0)

def classify_node(text: str) -> str:
 """Return appium4, appium3, or unsupported.

    Appium 4: ^22.22.2 || ^24.15 || >=26. Appium 3: ^20.19 || ^22.12 || >=24.
    A version that satisfies both is appium4.
    """
 version = parse_version(text)
 if version is None:
  return "unsupported"
 if (
  _caret(version, 22, 22, 2)
  or _caret(version, 24, 15, 0)
  or version >= (26, 0, 0)
 ):
  return "appium4"
 if (
  _caret(version, 20, 19, 0)
  or _caret(version, 22, 12, 0)
  or version >= (24, 0, 0)
 ):
  return "appium3"
 return "unsupported"

def parse_http_url(url: str) -> tuple[str, str, str, str] | None:
 match = _HTTP_URL.fullmatch(url.strip())
 if not match:
  return None
 raw_host = match.group(2)
 if raw_host.startswith("[") and raw_host.endswith("]"):
  host = raw_host[1:-1]
 else:
  host = raw_host
 host = host.lower()
 if not host:
  return None
 return match.group(1).lower(), host, match.group(3) or "", match.group(4) or ""

def url_block_reason(url: str, allow_remote: bool) -> str:
 parsed = parse_http_url(url)
 if parsed is None:
  return "status URL must be http(s) with a host"
 host = parsed[1]
 if allow_remote or host in LOOPBACK_HOSTS:
  return ""
 return "refusing non-loopback status URL without --allow-remote-status"

def status_fallback_url(url: str) -> str:
 parsed = parse_http_url(url)
 if parsed is None:
  return url
 scheme, host, port, path = parsed
 if path.rstrip("/") == "/wd/hub/status":
  return url
 shown = f"[{host}]" if ":" in host else host
 port_bit = f":{port}" if port else ""
 return f"{scheme}://{shown}{port_bit}/wd/hub/status"

def _basename(argv0: str) -> str:
 name = os.path.basename(argv0.replace("\\", "/")).lower()
 for ext in (".exe", ".cmd", ".bat"):
  if name.endswith(ext):
   return name[:-len(ext)]
 return name

def command_allowed(argv: list[str]) -> bool:
 """True only for version, list, status, and boot-completed probes."""
 if not argv or not argv[0]:
  return False
 name = _basename(argv[0])
 rest = tuple(argv[1:])
 if (name, *rest) in _EXACT:
  return True
 if (
  name == "adb"
  and len(rest) == 5
  and rest[0] == "-s"
  and rest[2:] == ("shell", "getprop", "sys.boot_completed")
  and _SAFE_SERIAL.fullmatch(rest[1])
 ):
  return True
 if name == "appium" and rest == ("driver", "list", "--installed", "--json"):
  return True
 if name == "npx" and rest == ("--no-install", "appium", "driver", "list", "--installed", "--json"):
  return True
 if name == "npx" and rest == ("--no-install", "playwright", "--version"):
  return True
 if name == "android" and rest in {("sdk", "--version"), ("emulator", "list")}:
  return True
 if name == "avdmanager" and rest == ("list", "avd"):
  return True
 if name == "xcrun" and rest == ("simctl", "list", "devices", "available", "-j"):
  return True
 return False

def run_probe(argv: list[str], timeout: float, *, include_stderr: bool = True) -> tuple[int, str]:
 if not command_allowed(argv):
  raise ReadOnlyViolation("refused read-only probe: " + " ".join(argv))
 try:
  completed = subprocess.run(  # nosec B603 - allowlisted read-only argv, shell is never used.
   argv,
   stdin=subprocess.DEVNULL,
   capture_output=True,
   text=True,
   encoding="utf-8",
   errors="replace",
   timeout=timeout,
   check=False,
  )
 except subprocess.TimeoutExpired:
  return 124, f"timeout after {timeout:g}s"
 except OSError as exc:
  return 127, f"{exc.__class__.__name__}: {exc}"
 parts = (completed.stdout or "", completed.stderr or "") if include_stderr else (completed.stdout or "",)
 output = "\n".join(part for part in parts if part)
 return int(completed.returncode), output.strip()

class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
 def redirect_request(self, req, fp, code, msg, headers, newurl):
  return None

def http_get(url: str, timeout: float = 3.0, *, follow_redirects: bool = True, bypass_proxy: bool = False) -> tuple[int | None, bytes, str]:
 request = urllib.request.Request(url, method="GET")
 try:
  if not follow_redirects or bypass_proxy:
   handlers: list[urllib.request.BaseHandler] = []
   if not follow_redirects:
    handlers.append(_NoRedirectHandler())
   if bypass_proxy:
    handlers.append(urllib.request.ProxyHandler({}))
   opener = urllib.request.build_opener(*handlers)
   ctx = opener.open(request, timeout=timeout)
  else:
   ctx = urllib.request.urlopen(request, timeout=timeout)  # nosec B310 - loopback unless --allow-remote-status
  with ctx as response:
   status = getattr(response, "status", None)
   if status is None:
    status = getattr(response, "code", 200)
   return int(status), response.read(65536), ""
 except Exception as exc:
  code = getattr(exc, "code", None)
  if isinstance(code, int):
   try:
    reader = getattr(exc, "read", None)
    raw = reader(65536) if callable(reader) else b""
   finally:
    closer = getattr(exc, "close", None)
    if callable(closer):
     closer()
   if isinstance(raw, str):
    raw = raw.encode("utf-8", "replace")
   return code, raw or b"", ""
  return None, b"", f"{exc.__class__.__name__}: {exc}"

def parse_json_bytes(body: bytes) -> object | None:
 if not body:
  return None
 try:
  return json.loads(body.decode("utf-8", "replace"))
 except json.JSONDecodeError:
  return None

def parse_embedded_json(text: str) -> object | None:
 """Parse the first JSON value. Trailing warnings must not fail the probe."""
 starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
 if not starts:
  return None
 try:
  payload, _end = json.JSONDecoder().raw_decode(text[min(starts):])
 except json.JSONDecodeError:
  return None
 return payload

def norm_path(value: str) -> str:
 return os.path.normcase(os.path.normpath(os.path.expanduser(value.strip())))

def sdk_root_choice() -> tuple[str, str, str, bool]:
 """Return ANDROID_HOME, ANDROID_SDK_ROOT, the chosen root, and mismatch."""
 home = os.environ.get("ANDROID_HOME", "").strip()
 root = os.environ.get("ANDROID_SDK_ROOT", "").strip()
 mismatch = bool(home and root and norm_path(home) != norm_path(root))
 chosen = "" if mismatch else (home or root)
 return home, root, chosen, mismatch

def sdk_bin_dirs(sdk_root: str) -> list[Path]:
 root = Path(sdk_root)
 return [
  root / "platform-tools",
  root / "emulator",
  root / "cmdline-tools" / "latest" / "bin",
  root / "cmdline-tools" / "bin",
  root / "tools" / "bin",
  root / "tools",
 ]

def which(name: str, sdk_root: str = "") -> str | None:
 found = shutil.which(name)
 if found:
  return found
 if not sdk_root:
  return None
 for directory in sdk_bin_dirs(sdk_root):
  for candidate in (directory / name, directory / f"{name}.exe"):
   if candidate.is_file():
    return str(candidate)
 return None

def check_version_tool(check_id: str, names: tuple[str, ...], args: tuple[str, ...], fix: str) -> dict[str, str]:
 last = ""
 seen = False
 for name in names:
  path = which(name)
  if not path:
   continue
  seen = True
  code, output = run_probe([path, *args], timeout=8)
  if code == 0 and output.strip():
   return _row(check_id, "ready", _clip(output, 160), "")
  last = f"{name} exited {code}: {_clip(output)}"
 if not seen:
  return _row(check_id, "absent", f"{' or '.join(names)} not on PATH", fix)
 return _row(check_id, "unready", last or "version probe failed", fix)

def check_python() -> dict[str, str]:
 return check_version_tool("python", ("python3", "python"), ("--version",), "Ask before installing Python 3.14 or newer.")

def check_java() -> dict[str, str]:
 return check_version_tool("java", ("java",), ("-version",), "Ask before installing a JDK on PATH.")

def check_mvn() -> dict[str, str]:
 return check_version_tool("mvn", ("mvn",), ("--version",), "Ask before installing Maven.")

def check_node() -> dict[str, str]:
 path = which("node")
 if not path:
  return _row("node", "absent", "node not on PATH", NODE_FIX)
 code, output = run_probe([path, "--version"], timeout=8)
 if code != 0:
  return _row("node", "unready", f"node --version exited {code}: {_clip(output)}", NODE_FIX)
 version = parse_version(output)
 kind = classify_node(output)
 shown = f"v{version[0]}.{version[1]}.{version[2]}" if version else _clip(output, 40)
 evidence = f"{shown} class={kind}"
 if kind == "unsupported":
  return _row("node", "unready", evidence, NODE_FIX)
 return _row("node", "ready", evidence, "")

def node_kind(check: dict[str, str]) -> str:
 if "class=appium4" in check["evidence"]:
  return "appium4"
 if "class=appium3" in check["evidence"]:
  return "appium3"
 return "unsupported"

def appium_fix(kind: str) -> str:
 if kind == "appium4":
  package = "appium@4"
 elif kind == "appium3":
  package = "appium@3"
 else:
  package = (
   "appium@4 (Node must meet ^22.22.2 || ^24.15 || >=26) or "
   "appium@3 (Node must meet ^20.19 || ^22.12 || >=24)"
  )
 return f"Ask before installing {package}. Keep the server base path at /."

def check_docker() -> dict[str, str]:
 path = which("docker")
 if not path:
  return _row("docker", "absent", "docker not on PATH", DOCKER_FIX)
 code, output = run_probe([path, "info"], timeout=3)
 if code == 124:
  return _row("docker", "unready", "docker info timeout after 3s", DOCKER_FIX)
 context, rootless = parse_docker_info(output)
 evidence = f"context={context} rootless={str(rootless).lower()}"
 if code != 0:
  return _row("docker", "unready", f"exit {code} {evidence} {_clip(output)}", DOCKER_FIX)
 return _row("docker", "ready", evidence, "")

def parse_docker_info(output: str) -> tuple[str, bool]:
 context = "unknown"
 rootless = "rootless" in output.casefold()
 host = os.environ.get("DOCKER_HOST", "")
 if "rootless" in host.casefold():
  rootless = True
 for line in output.splitlines():
  if "Context:" in line:
   parsed = line.split("Context:", 1)[1].strip()
   if parsed:
    context = parsed.split()[0]
   break
 return context, rootless

def testcontainers_hint(context: str, rootless: bool) -> str:
 host = os.environ.get("DOCKER_HOST", "")
 blob = f"{context} {host}".casefold()
 detected: list[str] = []
 if "colima" in blob:
  detected.append("Colima")
 if "orbstack" in blob:
  detected.append("OrbStack")
 if rootless or "rootless" in blob:
  detected.append("rootless")
 prefix = f"detected {'/'.join(detected)}; " if detected else ""
 return prefix + TC_HINT

def check_testcontainers(docker: dict[str, str]) -> dict[str, str]:
 context = "unknown"
 rootless = False
 match = _CONTEXT.search(docker["evidence"])
 if match:
  context = match.group(1)
 rootless_match = _ROOTLESS.search(docker["evidence"])
 if rootless_match:
  rootless = rootless_match.group(1) == "true"
 hint = testcontainers_hint(context, rootless)
 if docker["state"] == "ready":
  return _row("testcontainers", "ready", f"context={context}; {hint}", "")
 if docker["state"] == "absent":
  return _row("testcontainers", "absent", f"docker absent; {hint}", DOCKER_FIX)
 return _row("testcontainers", "unready", f"docker {docker['state']}; context={context}; {hint}", DOCKER_FIX)

def check_grid(url: str) -> dict[str, str]:
 status, body, err = http_get(url)
 used = url
 if status == 404:
  fallback = status_fallback_url(url)
  if fallback != url:
   status, body, err = http_get(fallback)
   used = fallback
 if status is None:
  return _row("grid", "absent", f"no response from {used}: {_clip(err)}", GRID_FIX)
 payload = parse_json_bytes(body)
 value = payload.get("value") if isinstance(payload, dict) else None
 ready = isinstance(value, dict) and value.get("ready") is True
 if ready:
  return _row("grid", "ready", f"value.ready=true via {used}", "")
 return _row("grid", "unready", f"HTTP {status} from {used} value.ready is not true", GRID_FIX)

def check_appium(url: str, kind: str) -> dict[str, str]:
 fix = appium_fix(kind)
 status, body, err = http_get(url)
 if status is None:
  return _row("appium", "absent", f"no response from {url}: {_clip(err)}", fix)
 payload = parse_json_bytes(body)
 value = payload.get("value") if isinstance(payload, dict) else None
 version = ""
 ready_flag = None
 if isinstance(value, dict):
  ready_flag = value.get("ready")
  build = value.get("build")
  if isinstance(build, dict) and build.get("version"):
   version = str(build["version"])
 if status == 200 and version and ready_flag is not False:
  return _row("appium", "ready", f"version={version}", "")
 return _row("appium", "unready", f"HTTP {status} from {url} version={version or 'missing'}", fix)

def driver_count(payload: object) -> int:
 if isinstance(payload, list):
  return len(payload)
 if not isinstance(payload, dict):
  return 0
 total = 0
 for key, value in payload.items():
  if str(key).startswith("$"):
   continue
  if isinstance(value, dict):
   if value.get("installed") is False:
    continue
   total += 1
  elif isinstance(value, list):
   total += len(value)
 return total

def check_appium_drivers() -> dict[str, str]:
 appium = which("appium")
 npx = which("npx")
 if appium:
  argv = [appium, "driver", "list", "--installed", "--json"]
 elif npx:
  argv = [npx, "--no-install", "appium", "driver", "list", "--installed", "--json"]
 else:
  return _row("appium-drivers", "absent", "appium and npx not on PATH", DRIVER_FIX)
 code, output = run_probe(argv, timeout=15)
 if _NULL_PACKAGE.search(output):
  return _row("appium-drivers", "unready", f"null-package: {_clip(output)}", NULL_FIX)
 payload = parse_embedded_json(output)
 if code == 0 and payload is not None:
  count = driver_count(payload)
  if count >= 1:
   return _row("appium-drivers", "ready", f"installed={count}", "")
  return _row("appium-drivers", "absent", "driver list empty", DRIVER_FIX)
 return _row("appium-drivers", "unready", f"exit {code}: {_clip(output)}", DRIVER_FIX)

def check_android_sdk() -> dict[str, str]:
 home, root, chosen, mismatch = sdk_root_choice()
 if mismatch:
  return _row(
   "android-sdk",
   "unready",
   f"ANDROID_HOME={home} ANDROID_SDK_ROOT={root} differ",
   "Set ANDROID_HOME and ANDROID_SDK_ROOT to the same SDK root.",
  )
 adb = which("adb", chosen)
 emulator = which("emulator", chosen)
 android = which("android", chosen)
 sdkmanager = which("sdkmanager", chosen)
 avdmanager = which("avdmanager", chosen)
 styles: list[str] = []
 if android:
  code, output = run_probe([android, "sdk", "--version"], timeout=10)
  if code == 0 and output.strip():
   styles.append("modern")
  else:
   code, output = run_probe([android, "emulator", "list"], timeout=10)
   if code == 0:
    styles.append("modern")
 if sdkmanager:
  code, output = run_probe([sdkmanager, "--version"], timeout=10)
  if code == 0 and output.strip():
   styles.append("legacy")
 elif avdmanager:
  code, _output = run_probe([avdmanager, "list", "avd"], timeout=10)
  if code == 0:
   styles.append("legacy")
 adb_ok = False
 emu_ok = False
 if adb:
  code, output = run_probe([adb, "version"], timeout=8)
  adb_ok = code == 0 and bool(output.strip())
 if emulator:
  code, output = run_probe([emulator, "-version"], timeout=8)
  emu_ok = code == 0 and bool(output.strip())
 evidence = f"sdk={chosen or 'unset'} adb={adb_ok} emulator={emu_ok} style={','.join(styles) or 'none'}"
 present = any((chosen, adb, emulator, android, sdkmanager, avdmanager))
 if adb_ok and emu_ok and styles:
  return _row("android-sdk", "ready", evidence, "")
 if present:
  return _row("android-sdk", "unready", evidence, SDK_FIX)
 return _row("android-sdk", "absent", evidence, SDK_FIX)

def accel_note() -> str:
 system = platform.system()
 if system == "Linux":
  kvm = "present" if os.path.exists("/dev/kvm") else "missing"
  return f"/dev/kvm={kvm}"
 if system == "Darwin":
  return "accel=HVF"
 if system == "Windows":
  return "accel=WHPX"
 return ""

def check_android_accel() -> dict[str, str]:
 _home, _root, chosen, _mismatch = sdk_root_choice()
 emulator = which("emulator", chosen)
 if not emulator:
  return _row("android-accel", "absent", "emulator not on PATH", ACCEL_FIX)
 code, output = run_probe([emulator, "-accel-check"], timeout=8)
 note = accel_note()
 if code == 0:
  return _row("android-accel", "ready", f"exit 0 {_clip(output)} {note}", "")
 return _row("android-accel", "unready", f"exit {code} {_clip(output)} {note}", ACCEL_FIX)

def avd_names(text: str) -> list[str]:
 names: list[str] = []
 for raw in text.splitlines():
  line = raw.strip()
  if not line:
   continue
  lower = line.casefold()
  if lower.startswith(("list of", "available ", "error", "usage", "warning", "info:", "the following", "parsing")):
   continue
  if lower.startswith("name:"):
   name = line.split(":", 1)[1].strip()
   if name:
    names.append(name)
   continue
  if " " not in line and not line.startswith("-") and not line.endswith(":"):
   names.append(line)
 return names

def check_android_avd() -> dict[str, str]:
 _home, _root, chosen, _mismatch = sdk_root_choice()
 android = which("android", chosen)
 emulator = which("emulator", chosen)
 if android:
  code, output = run_probe([android, "emulator", "list"], timeout=10)
  if code == 0:
   names = avd_names(output)
   if names:
    return _row("android-avd", "ready", f"avds={len(names)} via android emulator list", "")
 if emulator:
  code, output = run_probe([emulator, "-list-avds"], timeout=10)
  if code != 0:
   return _row("android-avd", "unready", f"emulator -list-avds exited {code}: {_clip(output)}", AVD_FIX)
  names = avd_names(output)
  if names:
   return _row("android-avd", "ready", f"avds={len(names)} via emulator -list-avds", "")
  return _row("android-avd", "absent", "emulator -list-avds returned no AVD", AVD_FIX)
 if android:
  return _row("android-avd", "unready", "android emulator list returned no AVD", AVD_FIX)
 return _row("android-avd", "absent", "android and emulator not on PATH", AVD_FIX)

def online_serials(text: str) -> list[str]:
 found: list[str] = []
 for raw in text.splitlines():
  line = raw.strip()
  if not line or line.lower().startswith("list of devices"):
   continue
  parts = line.split()
  if len(parts) >= 2 and parts[1] == "device" and _SAFE_SERIAL.fullmatch(parts[0]):
   found.append(parts[0])
 return found

def check_android_device() -> dict[str, str]:
 _home, _root, chosen, _mismatch = sdk_root_choice()
 adb = which("adb", chosen)
 if not adb:
  return _row("android-device", "absent", "adb not on PATH", DEVICE_FIX)
 code, output = run_probe([adb, "devices"], timeout=8)
 if code != 0:
  return _row("android-device", "unready", f"adb devices exited {code}: {_clip(output)}", DEVICE_FIX)
 serials = online_serials(output)
 if not serials:
  return _row("android-device", "absent", "adb devices has no online device", DEVICE_FIX)
 booted: list[str] = []
 pending: list[str] = []
 for serial in serials[:5]:
  probe_code, probe_out = run_probe(
   [adb, "-s", serial, "shell", "getprop", "sys.boot_completed"],
   timeout=8,
  )
  if probe_code == 0 and probe_out.strip() == "1":
   booted.append(serial)
  else:
   pending.append(serial)
 if booted:
  return _row("android-device", "ready", f"boot_completed=1 serials={','.join(booted)}", "")
 return _row(
  "android-device",
  "unready",
  f"online but boot incomplete: {','.join(pending)}",
  DEVICE_FIX,
 )

def sim_device_count(payload: object) -> int:
 if not isinstance(payload, dict):
  return 0
 devices = payload.get("devices")
 if not isinstance(devices, dict):
  return 0
 total = 0
 for entries in devices.values():
  if isinstance(entries, list):
   total += len(entries)
 return total

def check_ios_sim() -> dict[str, str]:
 if platform.system() != "Darwin":
  return _row("ios-sim", "skipped", "ios-sim is checked on Darwin only", "")
 xcode = which("xcode-select")
 xcrun = which("xcrun")
 if not xcode or not xcrun:
  return _row("ios-sim", "absent", "xcode-select or xcrun not on PATH", "Install full Xcode after owner approval.")
 code, output = run_probe([xcode, "-p"], timeout=8)
 if code != 0 or not output.strip():
  return _row("ios-sim", "absent", f"xcode-select -p exited {code}: {_clip(output)}", "Select a full Xcode after owner approval.")
 developer = _clip(output, 120)
 sim_code, sim_out = run_probe([xcrun, "simctl", "list", "devices", "available", "-j"], timeout=15)
 if sim_code != 0:
  return _row("ios-sim", "unready", f"xcode={developer} simctl exited {sim_code}", "Ask before booting a simulator.")
 count = sim_device_count(parse_embedded_json(sim_out))
 if count >= 1:
  return _row("ios-sim", "ready", f"xcode={developer} devices={count}", "")
 return _row("ios-sim", "absent", f"xcode={developer} devices=0", "Ask before creating a simulator.")

def _xtool_authenticated(code: int, out: str) -> bool:
 if code != 0 or not out.strip(): return False
 obj = parse_embedded_json(out)
 if isinstance(obj, dict):
  for k in ("authenticated", "loggedIn", "logged_in"):
   if isinstance(obj.get(k), bool): return bool(obj[k])
 scrubbed = re.sub(r"\S+@\S+", "", out.casefold())
 norm = re.sub(r"[\"'=:\s]+", " ", scrubbed).strip()
 return not _XTOOL_UNAUTH.search(norm) and bool(_XTOOL_AUTH_OK.search(norm))
def _xtool_device_count(out: str) -> int:
 if out.lstrip().startswith(("[", "{")):
  obj = parse_embedded_json(out)
  if isinstance(obj, list) and all(isinstance(x, (dict, str)) for x in obj): return len(obj)
  if isinstance(obj, dict): return len(obj["devices"]) if isinstance(obj.get("devices"), list) else 0
 lines = [s for r in out.splitlines() if (s := r.strip())]
 udids = {m.group(0).lower() for s in lines if (m := _XTOOL_UDID.search(s))}
 if udids: return len(udids)
 sk = ("0 devices", "found ", "connected ", "connecting ", "searching", "waiting", "devices:", "udid", "error", "warning", "note:", "info:", "usage:", "dyld:", "objc[", "---")
 return sum(1 for s in lines if s[0] not in "{[=" and not _XTOOL_NO_DEV.search(s) and not s.casefold().startswith(sk))
def _linux_usbmuxd_present() -> bool:
 return bool(which("usbmuxd") or any(Path(p).exists() for p in _LINUX_USBMUXD_PATHS))
def check_xtool(timeout: float = 5.0) -> dict[str, str]:
 lin = platform.system() == "Linux"
 xt, hz, hu = which("xtool"), bool(which("zip")), bool(which("unzip"))
 hm, ha = (_linux_usbmuxd_present(), bool(os.environ.get("USBMUXD_SOCKET_ADDRESS", "").strip())) if lin else (False, False)
 deps = f"zip={str(hz).lower()} unzip={str(hu).lower()}" + (f" usbmuxd={str(hm).lower()}" + (" usbmuxd_addr=true" if ha else "") if lin else "")
 if not xt: return _row("xtool", "absent", f"xtool not on PATH {deps}", XTOOL_FIX)
 vc, vo = run_probe([xt, "--version"], timeout=timeout)
 if vc != 0: return _row("xtool", "unready", f"xtool --version exited {vc} {deps}", XTOOL_FIX)
 v = parse_version(vo)
 ac, ao = run_probe([xt, "auth", "status"], timeout=timeout)
 dc, do = run_probe([xt, "devices", "--no-wait"], timeout=timeout, include_stderr=False)
 ev = f"version={f'{v[0]}.{v[1]}.{v[2]}' if v else 'unknown'} authenticated={str(_xtool_authenticated(ac, ao)).lower()} devices={_xtool_device_count(do) if dc == 0 else 'unknown'} {deps}"
 return _row("xtool", "ready", ev, "") if hz and hu and (not lin or hm or ha) else _row("xtool", "unready", ev, XTOOL_FIX)

def playwright_cache_dir() -> Path:
 override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
 if override and override != "0":
  return Path(override)
 system = platform.system()
 home = Path.home()
 if system == "Darwin":
  return home / "Library" / "Caches" / "ms-playwright"
 if system == "Windows":
  local = os.environ.get("LOCALAPPDATA", "").strip()
  base = Path(local) if local else home / "AppData" / "Local"
  return base / "ms-playwright"
 return home / ".cache" / "ms-playwright"

def cache_nonempty(path: Path) -> bool:
 if not path.is_dir():
  return False
 for _child in path.iterdir():
  return True
 return False

def check_playwright() -> dict[str, str]:
 npx = which("npx")
 if not npx:
  return _row("playwright", "absent", "npx not on PATH", PLAYWRIGHT_FIX)
 code, output = run_probe([npx, "--no-install", "playwright", "--version"], timeout=15)
 if code != 0:
  return _row("playwright", "absent", f"playwright CLI missing: {_clip(output)}", PLAYWRIGHT_FIX)
 cache = playwright_cache_dir()
 if cache_nonempty(cache):
  return _row("playwright", "ready", f"version={_clip(output, 80)} cache={cache}", "")
 return _row("playwright", "unready", f"version={_clip(output, 80)} cache empty at {cache}", PLAYWRIGHT_FIX)

def collect_checks(grid_url: str, appium_url: str) -> list[dict[str, str]]:
 node = check_node()
 kind = node_kind(node)
 docker = check_docker()
 return [
  check_python(),
  node,
  check_java(),
  check_mvn(),
  docker,
  check_grid(grid_url),
  check_appium(appium_url, kind),
  check_appium_drivers(),
  check_android_sdk(),
  check_android_accel(),
  check_android_avd(),
  check_android_device(),
  check_ios_sim(),
  check_xtool(),
  check_playwright(),
  check_testcontainers(docker),
 ]

def build_report(grid_url: str, appium_url: str, profile: str | None) -> dict[str, object]:
 report: dict[str, object] = {
  "schemaVersion": SCHEMA_VERSION,
  "mode": "strict" if profile else "report",
  "platform": platform.system(),
 }
 if profile:
  report["profile"] = profile
 report["checks"] = collect_checks(grid_url, appium_url)
 return report

def render_text(report: dict[str, object]) -> str:
 header = f"Chaos Engine Environment Doctor | schemaVersion={report['schemaVersion']} mode={report['mode']} platform={report['platform']}"
 if "profile" in report:
  header += f" profile={report['profile']}"
 lines = [header, f"{'id':<18} {'state':<10} evidence"]
 checks = report["checks"]
 if isinstance(checks, list):
  for check in checks:
   lines.append(f"{check['id']:<18} {check['state']:<10} {check['evidence']}")
 return "\n".join(lines) + "\n"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_PEM_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:.*?-----END [A-Z0-9 ]*PRIVATE KEY-----|.*)", re.S)
_TOK_PATS = (
 ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
 ("api-key", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{35}|AKIA[0-9A-Z]{16})\b")),
 ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
 ("oauth", re.compile(r"\b(?:ya29|AQ)\.[0-9A-Za-z._-]{8,}")),
)
_BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/-]+=*")
_HDR_SECRET_RE = re.compile(r"(?im)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|x-auth-token|x-ce-mcp-token|x-chaoshub-signature)\s*:\s*[^\r\n]+")
_URL_CRED_RE = re.compile(r"(?i)(https?://)[^/@\s]+@")
_QS_SECRET_RE = re.compile(r"(?i)([?&](?:token|access_token|api_key|key|secret|password|passwd|sig|signature|auth)=)[^&\s\"']+")
_KV_SECRET_RE = re.compile(r"(?i)\b((?:authorization|proxy_authorization|auth|auth_token|auth_secret|auth_key|auth_pass)|[A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|CREDENTIAL|COOKIE)[A-Z0-9_]*)[\"']?\s*([:=])\s*[\"']?[^\s,\"'&;]+[\"']?")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PRIV_IP_RE = re.compile(r"(?i)(?:\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|169\.254\.\d{1,3}\.\d{1,3}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b|\b(?:f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):[0-9a-f:]+\b)")
_HOME_RE = re.compile(r"(?:(?<![:\w])/(?:home|Users)/[^/\s\"'`<>\[\]{},;:]+|[A-Za-z]:[/\\]Users[/\\][^/\\\s\"'`<>\[\]{},;:]+|\\\\wsl(?:\$|\.localhost)\\[^\\]+\\(?:home|Users)\\[^\\\s]+)", re.I)
_SECRET_ENV_KEY_RE = re.compile(r"(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|CREDENTIAL|COOKIE|AUTHORIZATION|SIGNING|AUTH_KEY|AUTH_PASS)", re.I)
_SAFE_ENV_LITERALS = frozenset({"true", "false", "none", "null", "auto", "http", "https", "ready", "absent", "unready", "skipped"})
_CALVER_CHAOS_RE = re.compile(r"\bv?([1-9]\d*\.(\d{8})\.\d+)\b")
_CALVER_SHAFT_RE = re.compile(r"\bv?([1-9]\d*\.\d+\.(\d{8}))\b")
_GIT_ORIGIN_RE = re.compile(r"(?ms)^\[remote\s+\"origin\"\]\s*(.*?)(?=^\[|\Z)")
_GIT_URL_RE = re.compile(r"(?m)^\s*url\s*=\s*(.+?)\s*$")
_REMOTE_SLUG_RE = re.compile(r"(?i)^(?:https?://(?:[^@/\s]+@)?|ssh://(?:[^@/\s]+@)?|git@)(?:github\.com|gitlab\.com|bitbucket\.org)(?::\d+)?[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$")
_ECO_SAFE_STR_KEYS = ("status", "state")
_ECO_ALLOWED_STATUSES = frozenset({"ok", "healthy", "ready", "alive", "running", "warn", "warning", "degraded", "unhealthy", "error", "failed", "down", "unready"})
_ECO_LICENSE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_ECO_VER_KEYS = ("version", "calver", "app_version", "daemon_version", "engine_version")
_ECO_TIMEOUT_RE = re.compile(r"timed?\s*out|timeout", re.I)

def validate_timeout(value: float) -> str:
 """Enforce CE-CMD-BOUND-001 finite bounded timeout in [0.2, 30.0]s."""
 if isinstance(value, bool) or not isinstance(value, (int, float)):
  return f"CE-CMD-BOUND-001: probe timeout must be numeric in {MIN_PROBE_TIMEOUT:g}..{MAX_PROBE_TIMEOUT:g}s"
 if value != value or value == float("inf") or value == float("-inf") or value < MIN_PROBE_TIMEOUT or value > MAX_PROBE_TIMEOUT:
  return f"CE-CMD-BOUND-001: probe timeout {value!r} outside {MIN_PROBE_TIMEOUT:g}..{MAX_PROBE_TIMEOUT:g}s"
 return ""

def _valid_yyyymmdd(date_str: str) -> bool:
 if len(date_str) != 8 or not date_str.isdigit(): return False
 y, m, d = int(date_str[:4]), int(date_str[4:6]), int(date_str[6:8])
 if not (2020 <= y <= 2100 and 1 <= m <= 12): return False
 mdays = (31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
 return 1 <= d <= mdays[m - 1]

def parse_calver(text: str) -> tuple[str, str]:
 """Extract (version, YYYYMMDD) from Chaos or SHAFT CalVer strings."""
 if not text: return "", ""
 for pat in (_CALVER_CHAOS_RE, _CALVER_SHAFT_RE):
  for m in pat.finditer(text):
   if _valid_yyyymmdd(m.group(2)): return m.group(1), m.group(2)
 return "", ""

def _load_denylist_tokens(project: Path | None, *, read_project_file: bool = True) -> tuple[str, ...]:
 raw_tokens: list[str] = []
 if env_raw := os.environ.get("CHAOS_ENGINE_CLIENT_NAME_DENYLIST", "").strip():
  raw_tokens.extend(p.strip() for p in env_raw.split(","))
 if read_project_file and project is not None:
  try:
   st_dir = Path(project) / ".chaos-engine-state"
   deny_file = st_dir / "client-name-denylist.txt"
   if st_dir.is_dir() and not st_dir.is_symlink() and deny_file.is_file() and not deny_file.is_symlink() and deny_file.stat().st_size <= 65536:
    raw_tokens.extend(s for ln in deny_file.read_text(encoding="utf-8", errors="replace").splitlines() if (s := ln.strip()) and not s.startswith("#"))
  except OSError:
   pass
 out, seen = [], set()
 for tok in raw_tokens:
  if len(tok) >= 3 and (k := tok.casefold()) not in seen:
   seen.add(k); out.append(tok)
 return tuple(out)

def _read_git_origin_url(project: Path) -> str:
 try:
  dot_git, cfg = project / ".git", None
  if dot_git.is_dir() and not dot_git.is_symlink():
   cfg = dot_git / "config"
  elif dot_git.is_file() and not dot_git.is_symlink() and dot_git.stat().st_size <= 4096:
   line = dot_git.read_text(encoding="utf-8", errors="replace").strip()
   if line.startswith("gitdir:"):
    raw = Path(line.split(":", 1)[1].strip())
    gdir = raw if raw.is_absolute() else (project / raw)
    if gdir.is_symlink(): return ""
    cand = gdir / "config"
    if cand.is_file() and not cand.is_symlink():
     cfg = cand
    else:
     cd = gdir / "commondir"
     if cd.is_file() and not cd.is_symlink() and cd.stat().st_size <= 4096:
      c_raw = cd.read_text(encoding="utf-8", errors="replace").strip()
      c_dir = (gdir / c_raw) if c_raw else None
      c_path = (c_dir / "config") if (c_dir is not None and not c_dir.is_symlink()) else None
      if c_path is not None and c_path.is_file() and not c_path.is_symlink(): cfg = c_path
  if cfg is None or not cfg.is_file() or cfg.is_symlink() or cfg.stat().st_size > 65536: return ""
  sec = _GIT_ORIGIN_RE.search(cfg.read_text(encoding="utf-8", errors="replace"))
  um = _GIT_URL_RE.search(sec.group(1)) if sec else None
  return um.group(1).strip() if um else ""
 except OSError:
  return ""

def check_workspace_exclusion(project: Path | None) -> tuple[dict[str, object], tuple[str, ...]]:
 """Enforce Automatest-only workspace policy; never scan non-Automatest client repos."""
 base: dict[str, object] = {"policy": "automatest-only", "nonAutomatestWorkspacesScanned": 0, "currentWorkspaceAllowed": True, "excludedReason": ""}
 if project is None: return base, ()
 p = Path(project); name = p.name
 try: res = p.resolve()
 except OSError: res = p
 raw_str = f"{str(p)} {str(res)}".casefold()
 for tok in _load_denylist_tokens(None, read_project_file=False):
  if tok.casefold() in raw_str:
   base["currentWorkspaceAllowed"], base["excludedReason"] = False, "client-denylist"
   return base, tuple({x for x in (name, res.name, tok) if len(x) >= 3})
 if origin := _read_git_origin_url(res):
  sm = _REMOTE_SLUG_RE.search(origin)
  slug = sm.group(1).casefold() if sm else ""
  if not slug or not any(slug.startswith(pref) for pref in _AUTOMATEST_REMOTE_PREFIXES):
   base["currentWorkspaceAllowed"], base["excludedReason"] = False, "non-automatest-remote"
   return base, tuple({x for x in (name, res.name) if len(x) >= 3})
 return base, ()

def redact_ecosystem_text(text: str, *, project: Path | None = None, read_project_denylist: bool = True, excluded_names: tuple[str, ...] = ()) -> str:
 """Strictly scrub secrets, tokens, emails, UDIDs, private IPs, home paths, and client names."""
 s = _PEM_RE.sub("<redacted:private-key>", _CTRL_RE.sub("", text if isinstance(text, str) else str(text)))
 for label, pat in _TOK_PATS: s = pat.sub(f"<redacted:{label}>", s)
 s = _BEARER_RE.sub(lambda m: f"{m.group(1)} <redacted:bearer>", s)
 s = _HDR_SECRET_RE.sub(lambda m: f"{m.group(1)}: <redacted>", s)
 s = _URL_CRED_RE.sub(r"\1<redacted:user-pass>@", s)
 s = _QS_SECRET_RE.sub(r"\1<redacted>", s)
 s = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", s)
 env_vals = [sv for k, v in os.environ.items() if isinstance(v, str) and _SECRET_ENV_KEY_RE.search(k) and len(sv := v.strip()) >= 4 and sv.casefold() not in _SAFE_ENV_LITERALS]
 for val in sorted(set(env_vals), key=len, reverse=True):
  s = re.sub(rf"(?<![A-Za-z0-9]){re.escape(val)}(?![A-Za-z0-9])", "<redacted:env>", s)
 s = _HOME_RE.sub("<home>", _PRIV_IP_RE.sub("<redacted:ip>", _XTOOL_UDID.sub("<redacted:udid>", _EMAIL_RE.sub("<redacted:email>", s))))
 for tok in sorted(_load_denylist_tokens(project, read_project_file=read_project_denylist), key=len, reverse=True):
  s = re.sub(re.escape(tok), "<redacted:client-name>", s, flags=re.I)
 for ename in sorted({x for x in excluded_names if len(x) >= 3}, key=len, reverse=True):
  s = re.sub(re.escape(ename), "<excluded-workspace>", s, flags=re.I)
 return s

def sanitize_url_for_evidence(url: str) -> str:
 parsed = parse_http_url(url)
 if parsed is None: return "<redacted:url>"
 scheme, host, port, path = parsed
 return f"{scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port else ''}{path or ''}"

def _normalize_hub_url(raw: str) -> str:
 s = raw.strip()
 parsed = parse_http_url(s) if s else None
 if parsed is None: return s
 scheme, host, port, path = parsed
 return f"{scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port else ''}/api/v1/health" if path in ("", "/") else s

def _url_with_path(url: str, new_path: str) -> str:
 parsed = parse_http_url(url)
 if parsed is None: return url
 scheme, host, port, _p = parsed
 return f"{scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port else ''}{new_path}"

def _eco_row(check_id: str, state: str, *, version: str = "", calver_date: str = "", source: str = "none", evidence: str = "", fix_next: str = "", project: Path | None = None, read_project_denylist: bool = True, excluded_names: tuple[str, ...] = ()) -> dict[str, str]:
 red = lambda t: redact_ecosystem_text(t, project=project, read_project_denylist=read_project_denylist, excluded_names=excluded_names)
 return {"id": check_id, "product": ECOSYSTEM_PRODUCT_NAMES.get(check_id, check_id), "state": state, "version": _clip(red(version), 64), "calverDate": calver_date, "calverParity": "unknown", "source": source, "evidence": _clip(red(evidence), 260), "fixNext": _flat(fix_next)}

def _extract_safe_health_fields(payload: object) -> tuple[str, str, str, bool | None]:
 """Extract only allowlisted non-secret version/health fields from JSON."""
 if not isinstance(payload, dict): return "", "", "", None
 version = next((v.strip() for k in _ECO_VER_KEYS if isinstance(v := payload.get(k), str) and v.strip()), "")
 if not version and isinstance(payload.get("build"), dict) and isinstance(bv := payload["build"].get("version"), str): version = bv.strip()
 calver_ver, calver_date = parse_calver(version)
 if calver_ver: version = calver_ver
 else:
  vt = parse_version(version); version = f"{vt[0]}.{vt[1]}.{vt[2]}" if vt else ""
 healthy_flag = next((bool(payload[bk]) for bk in ("healthy", "ok", "ready") if isinstance(payload.get(bk), bool)), None)
 raw_st = next((sv.strip().lower() for sk in _ECO_SAFE_STR_KEYS if isinstance(sv := payload.get(sk), str) and sv.strip()), "")
 status_text = raw_st if raw_st in _ECO_ALLOWED_STATUSES else ""
 if healthy_flag is None and status_text:
  healthy_flag = True if status_text in {"ok", "healthy", "ready", "alive", "running"} else (False if status_text in {"warn", "warning", "unhealthy", "error", "failed", "down", "degraded", "unready"} else None)
 bits = ([f"status={status_text}"] if status_text else [])
 if isinstance(lm := payload.get("license_mode"), str) and _ECO_LICENSE_RE.fullmatch(lm.strip()): bits.append(f"license_mode={lm.strip()}")
 if isinstance(pv := payload.get("active_policy_version"), int) and not isinstance(pv, bool): bits.append(f"policy_v={pv}")
 return version, calver_date, " ".join(bits), healthy_flag

def _fallback_urls(url: str, fallback_paths: tuple[str, ...]) -> list[str]:
 parsed = parse_http_url(url)
 if parsed is None: return []
 _s, _h, _p, path = parsed
 parent = path.rsplit("/", 1)[0] if path.count("/") > 1 else ""
 cands: list[str] = []
 for fp in fallback_paths:
  if parent and fp.count("/") == 1:
   pref = _url_with_path(url, parent + fp)
   if pref != url and pref not in cands: cands.append(pref)
  root = _url_with_path(url, fp)
  if root != url and root not in cands: cands.append(root)
 return cands

def _probe_http_daemon(check_id: str, url: str, timeout: float, *, fallback_paths: tuple[str, ...] = (), fix_next: str = "", **ctx) -> dict[str, str]:
 parsed = parse_http_url(url)
 bypass_proxy = bool(parsed and parsed[1] in LOOPBACK_HOSTS)
 status, body, err = http_get(url, timeout=timeout, follow_redirects=False, bypass_proxy=bypass_proxy); used = url
 if status == 404:
  for cand in _fallback_urls(url, fallback_paths):
   status, body, err = http_get(cand, timeout=timeout, follow_redirects=False, bypass_proxy=bypass_proxy); used = cand
   if status != 404: break
 safe_url = sanitize_url_for_evidence(used)
 if status is None:
  if _ECO_TIMEOUT_RE.search(err):
   return _eco_row(check_id, "unready", source="loopback-http", evidence=f"timeout after {timeout:g}s from {safe_url}", fix_next=fix_next, **ctx)
  return _eco_row(check_id, "absent", source="loopback-http", evidence=f"unreachable at {safe_url}: {err}", fix_next=fix_next, **ctx)
 payload = parse_json_bytes(body)
 ver, cdate, extra, healthy = _extract_safe_health_fields(payload)
 if status == 200 and isinstance(payload, dict) and (healthy is True or (healthy is None and bool(ver))):
  ev = f"http=200 via {safe_url}" + (f" version={ver}" if ver else "") + (f" {extra}" if extra else "")
  return _eco_row(check_id, "ready", version=ver, calver_date=cdate, source="loopback-http", evidence=ev, **ctx)
 ev = f"http={status} via {safe_url}" + (f" {extra}" if extra else " unhealthy-payload")
 return _eco_row(check_id, "unready", version=ver, calver_date=cdate, source="loopback-http", evidence=ev, fix_next=fix_next, **ctx)

def _probe_chaos_engine(repo_root: Path | None, **ctx) -> dict[str, str]:
 here = Path(__file__).resolve()
 cands = ([Path(repo_root) / "VERSION"] if repo_root is not None else []) + [here.parents[i] / "VERSION" for i in (2, 1) if i < len(here.parents)]
 for vp in cands:
  try:
   if vp.is_file() and not vp.is_symlink() and vp.stat().st_size <= 128:
    ver, cdate = parse_calver(vp.read_text(encoding="utf-8", errors="replace").strip())
    if ver: return _eco_row("chaos-engine", "ready", version=ver, calver_date=cdate, source="version-file", evidence=f"version={ver} calver={cdate}", **ctx)
  except OSError:
   continue
 return _eco_row("chaos-engine", "unready", source="version-file", evidence="VERSION file missing or invalid CalVer", fix_next="Verify Chaos Engine VERSION file matches <MAJOR>.<YYYYMMDD>.<INDEX>.", **ctx)

def _is_trusted_local_path(p: Path) -> bool:
 """Verify absolute resolved file & parent dir are owned by root/self and not group/world-writable."""
 try:
  if not p.is_absolute(): return False
  rp = p.resolve()
  st = os.stat(rp)
  if os.name != "nt":
   uid = os.getuid() if hasattr(os, "getuid") else 0
   if st.st_uid not in (0, uid) or (st.st_mode & 0o022): return False
   pst = os.stat(rp.parent)
   if pst.st_uid not in (0, uid) or (pst.st_mode & 0o022): return False
  return True
 except OSError:
  return False

def _version_from_execstart(exec_line: str, timeout: float) -> tuple[str, str]:
 """Safely derive a CalVer/SemVer from a trusted absolute user systemd unit ExecStart path."""
 raw = ""
 if m := re.search(r'path="([^"\n]+)"', exec_line): raw = m.group(1).strip()
 elif m := re.search(r"path=([^;\s}]+)", exec_line): raw = m.group(1).strip()
 elif exec_line.strip():
  raw = exec_line.strip().split()[0].strip("\"'")
 if not raw: return "", ""
 p = Path(raw)
 if not p.is_absolute() or _basename(str(p)) == "env": return "", ""
 try: rp = p.resolve()
 except OSError: return "", ""
 if not _is_trusted_local_path(rp): return "", ""
 for parent in (rp.parent, rp.parent.parent if len(rp.parents) > 1 else rp.parent):
  vp = parent / "VERSION"
  try:
   if vp.is_file() and not vp.is_symlink() and _is_trusted_local_path(vp) and vp.stat().st_size <= 128:
    ver, cdate = parse_calver(vp.read_text(encoding="utf-8", errors="replace").strip())
    if ver: return ver, cdate
  except OSError:
   pass
 if _basename(str(rp)) in {"chaos-control", "chaos-terminal", "chaos-daemon", "chaos-vr", "chaos-vr-companion", "chaos-cut", "mit-client"} and rp.is_file():
  code, out = run_probe([str(rp), "--version"], timeout=min(timeout, 1.5))
  if code == 0:
   ver, cdate = parse_calver(out)
   if ver: return ver, cdate
   vt = parse_version(out)
   if vt: return f"{vt[0]}.{vt[1]}.{vt[2]}", ""
 return "", ""

def _probe_user_systemd_unit(check_id: str, unit: str, timeout: float, **ctx) -> dict[str, str] | None:
 """Discover an active user systemd unit from the strict 4-unit Automatest allowlist (#1483)."""
 if unit not in _SYSTEMD_ECO_UNITS or not (sc := which("systemctl")):
  return None
 code, out = run_probe([sc, "--user", "is-active", unit], timeout=min(timeout, 1.5))
 if code != 0 or out.strip() != "active":
  return None
 _, ex_out = run_probe([sc, "--user", "show", "-p", "ExecStart", "--value", unit], timeout=min(timeout, 1.5))
 ver, cdate = _version_from_execstart(ex_out, timeout)
 ev = f"systemd={unit} active" + (f" version={ver}" if ver else "")
 return _eco_row(check_id, "ready", version=ver, calver_date=cdate, source="systemd-user", evidence=ev, **ctx)

def _probe_chaos_control(url: str, timeout: float, **ctx) -> dict[str, str]:
 fix = "Install or start Chaos Control daemon, or pass --chaos-control-url http://127.0.0.1:<port>/healthz."
 if url: return _probe_http_daemon("chaos-control", url, timeout, fallback_paths=("/healthz", "/health"), fix_next=fix, **ctx)
 path = which("chaos-control")
 if not path:
  if sd := _probe_user_systemd_unit("chaos-control", "chaos-control-relay.service", timeout, **ctx): return sd
  return _eco_row("chaos-control", "absent", source="none", evidence="chaos-control not on PATH and no loopback health URL configured", fix_next=fix, **ctx)
 code, out = run_probe([path, "doctor", "--skip-systemd", "--json"], timeout=timeout, include_stderr=False)
 payload = parse_embedded_json(out)
 if isinstance(payload, dict):
  ver, cdate, extra, healthy = _extract_safe_health_fields(payload)
  if not ver:
   vcode, vout = run_probe([path, "--version"], timeout=min(timeout, 1.5))
   if vcode == 0:
    ver, cdate = parse_calver(vout)
    if not ver and (vt := parse_version(vout)): ver = f"{vt[0]}.{vt[1]}.{vt[2]}"
  state = "ready" if code == 0 and (healthy is True or (healthy is None and bool(ver))) else "unready"
  ev = f"cli=doctor exit={code}" + (f" version={ver}" if ver else "") + (f" {extra}" if extra else "")
  return _eco_row("chaos-control", state, version=ver, calver_date=cdate, source="cli", evidence=ev, fix_next="" if state == "ready" else fix, **ctx)
 if code == 124: return _eco_row("chaos-control", "unready", source="cli", evidence=f"chaos-control doctor timeout after {timeout:g}s", fix_next=fix, **ctx)
 vcode, vout = run_probe([path, "--version"], timeout=timeout)
 ver, cdate = parse_calver(vout)
 if not ver:
  vt = parse_version(vout); ver = f"{vt[0]}.{vt[1]}.{vt[2]}" if vt else ""
 if vcode == 0 and ver: return _eco_row("chaos-control", "ready", version=ver, calver_date=cdate, source="cli", evidence=f"cli=version version={ver}", **ctx)
 return _eco_row("chaos-control", "unready", source="cli", evidence=f"chaos-control doctor exit={code}", fix_next=fix, **ctx)

def _probe_chaos_terminal(url: str, timeout: float, **ctx) -> dict[str, str]:
 fix = "Install or start Chaos Terminal daemon, or pass --chaos-terminal-url http://127.0.0.1:<port>/health."
 if url: return _probe_http_daemon("chaos-terminal", url, timeout, fallback_paths=("/health", "/healthz"), fix_next=fix, **ctx)
 for name in ("chaos-terminal", "chaos-daemon"):
  if not (path := which(name)): continue
  code, out = run_probe([path, "--version"], timeout=timeout)
  if code == 124: return _eco_row("chaos-terminal", "unready", source="cli", evidence=f"{name} --version timeout after {timeout:g}s", fix_next=fix, **ctx)
  ver, cdate = parse_calver(out)
  if not ver:
   vt = parse_version(out); ver = f"{vt[0]}.{vt[1]}.{vt[2]}" if vt else ""
  if code == 0 and ver: return _eco_row("chaos-terminal", "ready", version=ver, calver_date=cdate, source="cli", evidence=f"cli={name} version={ver}", **ctx)
  return _eco_row("chaos-terminal", "unready", source="cli", evidence=f"{name} --version exit={code}", fix_next=fix, **ctx)
 if sd := _probe_user_systemd_unit("chaos-terminal", "chaos-terminal.service", timeout, **ctx): return sd
 return _eco_row("chaos-terminal", "absent", source="none", evidence="chaos-terminal not on PATH and no loopback health URL configured", fix_next=fix, **ctx)

def _probe_shaft_engine(url: str, timeout: float, **ctx) -> dict[str, str]:
 fix = "Install shaft-mcp or shaft-cli after owner approval, or pass --shaft-mcp-url http://127.0.0.1:<port>/health."
 http_row = _probe_http_daemon("shaft-engine", url, timeout, fallback_paths=("/health", "/healthz"), fix_next=fix, **ctx) if url else None
 parts, chosen_ver, chosen_date, any_cli, any_ok, any_fail = [], "", "", False, False, False
 for bin_name in ("shaft-mcp", "shaft-cli"):
  if not (path := which(bin_name)): continue
  any_cli = True; code, out = run_probe([path, "--version"], timeout=timeout)
  if code == 0:
   ver, cdate = parse_calver(out)
   if not ver:
    vt = parse_version(out); ver = f"{vt[0]}.{vt[1]}.{vt[2]}" if vt else ""
   any_ok = True; parts.append(f"{bin_name}={ver or 'ok'}")
   if ver and not chosen_ver: chosen_ver, chosen_date = ver, cdate
  else:
   any_fail = True; parts.append(f"{bin_name}=timeout:{timeout:g}s" if code == 124 else f"{bin_name}=exit:{code}")
 if http_row is not None:
  ev = http_row["evidence"] + (f" {' '.join(parts)}" if parts else "")
  ver = http_row["version"] or chosen_ver
  cdate = http_row["calverDate"] or chosen_date
  if http_row["state"] == "ready":
   return _eco_row("shaft-engine", "ready", version=ver, calver_date=cdate, source="loopback-http", evidence=ev, **ctx)
  return _eco_row("shaft-engine", http_row["state"], version=ver, calver_date=cdate, source="loopback-http", evidence=ev, fix_next=fix, **ctx)
 if any_ok: return _eco_row("shaft-engine", "ready", version=chosen_ver, calver_date=chosen_date, source="cli", evidence=" ".join(parts), **ctx)
 if any_cli and any_fail: return _eco_row("shaft-engine", "unready", source="cli", evidence=" ".join(parts), fix_next=fix, **ctx)
 return _eco_row("shaft-engine", "absent", source="none", evidence="shaft-mcp and shaft-cli not on PATH", fix_next=fix, **ctx)

def _probe_xtool_ecosystem(timeout: float, **ctx) -> dict[str, str]:
 raw = check_xtool(timeout=timeout)
 vm = re.search(r"\bversion=(\d+\.\d+\.\d+)\b", raw["evidence"])
 row = _eco_row("xtool", raw["state"], version=vm.group(1) if vm else "", source="cli" if raw["state"] != "absent" else "none", evidence=raw["evidence"], fix_next=raw["fixNext"], **ctx)
 row["calverParity"] = "not-applicable"
 return row

def _probe_chaos_hub(url: str, timeout: float, **ctx) -> dict[str, str]:
 fix = "Optional: pass --chaos-hub-url http://127.0.0.1:<port>/api/v1/health (or set CHAOS_HUB_URL / CHAOSHUB_URL) for Chaos Hub mit-client health."
 if norm_url := _normalize_hub_url(url):
  return _probe_http_daemon("chaos-hub", norm_url, timeout, fallback_paths=("/api/v1/health", "/health"), fix_next=fix, **ctx)
 if path := which("mit-client"):
  code, out = run_probe([path, "--version"], timeout=timeout)
  ver, cdate = parse_calver(out)
  if not ver:
   vt = parse_version(out); ver = f"{vt[0]}.{vt[1]}.{vt[2]}" if vt else ""
  if code == 124: return _eco_row("chaos-hub", "unready", source="cli", evidence=f"mit-client --version timeout after {timeout:g}s", fix_next=fix, **ctx)
  if code == 0 and ver: return _eco_row("chaos-hub", "ready", version=ver, calver_date=cdate, source="cli", evidence=f"mit-client={ver}", **ctx)
  return _eco_row("chaos-hub", "unready", source="cli", evidence=f"mit-client --version exit={code}", fix_next=fix, **ctx)
 if sd := _probe_user_systemd_unit("chaos-hub", "chaos-hub-tunnel.service", timeout, **ctx):
  hp = _probe_http_daemon("chaos-hub", "https://127.0.0.1:8443/api/v1/health", min(timeout, 0.8), fallback_paths=(), fix_next=fix, **ctx)
  if hp["state"] == "ready" or (hp["state"] == "unready" and hp["evidence"].startswith("http=")):
   return hp
  return sd
 return _eco_row("chaos-hub", "skipped", source="none", evidence="optional Chaos Hub (mit-client) endpoint not configured", **ctx)

def _probe_chaos_vr(url: str, timeout: float, **ctx) -> dict[str, str]:
 fix = "Optional: start chaos-vr-companion.service or pass --chaos-vr-url http://127.0.0.1:<port>/health."
 if url: return _probe_http_daemon("chaos-vr", url, timeout, fallback_paths=("/health", "/healthz"), fix_next=fix, **ctx)
 for name in ("chaos-vr", "chaos-vr-companion"):
  if not (path := which(name)): continue
  code, out = run_probe([path, "--version"], timeout=timeout)
  ver, cdate = parse_calver(out)
  if not ver and (vt := parse_version(out)): ver = f"{vt[0]}.{vt[1]}.{vt[2]}"
  if code == 0 and ver: return _eco_row("chaos-vr", "ready", version=ver, calver_date=cdate, source="cli", evidence=f"cli={name} version={ver}", **ctx)
  return _eco_row("chaos-vr", "unready", source="cli", evidence=f"{name} --version exit={code}", fix_next=fix, **ctx)
 if sd := _probe_user_systemd_unit("chaos-vr", "chaos-vr-companion.service", timeout, **ctx): return sd
 return _eco_row("chaos-vr", "skipped", source="none", evidence="optional Chaos VR companion not detected", **ctx)

def _probe_chaos_cut(url: str, timeout: float, **ctx) -> dict[str, str]:
 fix = "Optional: install chaos-cut CLI or pass --chaos-cut-url http://127.0.0.1:<port>/health."
 if url: return _probe_http_daemon("chaos-cut", url, timeout, fallback_paths=("/health", "/healthz"), fix_next=fix, **ctx)
 if path := which("chaos-cut"):
  code, out = run_probe([path, "--version"], timeout=timeout)
  ver, cdate = parse_calver(out)
  if not ver and (vt := parse_version(out)): ver = f"{vt[0]}.{vt[1]}.{vt[2]}"
  if code == 0 and ver: return _eco_row("chaos-cut", "ready", version=ver, calver_date=cdate, source="cli", evidence=f"cli=chaos-cut version={ver}", **ctx)
  return _eco_row("chaos-cut", "unready", source="cli", evidence=f"chaos-cut --version exit={code}", fix_next=fix, **ctx)
 return _eco_row("chaos-cut", "skipped", source="none", evidence="optional Chaos Cut CLI not detected", **ctx)

def compute_calver_parity(rows: list[dict[str, str]]) -> dict[str, object]:
 eng = next((r for r in rows if r["id"] == "chaos-engine"), None)
 engine_ver, engine_date = (eng["version"], eng["calverDate"]) if eng else ("", "")
 checked, aligned, drifted, cadence_notes = 0, 0, [], []
 for r in rows:
  if r["id"] == "chaos-engine": r["calverParity"] = "baseline" if engine_date else "unknown"
  elif r["id"] == "xtool": r["calverParity"] = "not-applicable"
  elif engine_date and (cdate := r.get("calverDate", "")):
   if cdate == engine_date: checked += 1; aligned += 1; r["calverParity"] = "aligned"
   elif r["id"] in _RELEASE_CADENCE_IDS:
    r["calverParity"] = "release-cadence"
    cadence_notes.append(f"{r['product']} ({cdate} vs {engine_date}, release-cadence)")
   else: checked += 1; r["calverParity"] = "drift"; drifted.append(f"{r['product']} ({cdate} vs {engine_date})")
  else: r["calverParity"] = "unknown"
 status = "drift" if drifted else ("aligned" if checked else "insufficient-data")
 return {"engineProduct": ECOSYSTEM_PRODUCT_NAMES["chaos-engine"], "engineVersion": engine_ver, "engineDate": engine_date, "status": status, "checkedCount": checked, "alignedCount": aligned, "driftCount": len(drifted), "drifted": drifted, "releaseCadenceNotes": cadence_notes}

def resolve_ecosystem_urls(*, chaos_control_url: str = "", chaos_terminal_url: str = "", chaos_hub_url: str = "", shaft_mcp_url: str = "", chaos_vr_url: str = "", chaos_cut_url: str = "") -> dict[str, str]:
 return {
  "chaos-control": (chaos_control_url or os.environ.get("CHAOS_CONTROL_HEALTH_URL", "")).strip(),
  "chaos-terminal": (chaos_terminal_url or os.environ.get("CHAOS_TERMINAL_HEALTH_URL", "")).strip(),
  "shaft-engine": (shaft_mcp_url or os.environ.get("SHAFT_MCP_HEALTH_URL", "")).strip(),
  "chaos-hub": _normalize_hub_url((chaos_hub_url or os.environ.get("CHAOS_HUB_URL", "") or os.environ.get("CHAOSHUB_URL", "")).strip()),
  "chaos-vr": (chaos_vr_url or os.environ.get("CHAOS_VR_HEALTH_URL", "")).strip(),
  "chaos-cut": (chaos_cut_url or os.environ.get("CHAOS_CUT_HEALTH_URL", "")).strip(),
 }

def validate_ecosystem_urls(urls: dict[str, str], allow_remote: bool) -> tuple[str, str]:
 for key, url in urls.items():
  if url and (reason := url_block_reason(url, allow_remote)): return key, reason
 return "", ""

def build_ecosystem_report(*, chaos_control_url: str = "", chaos_terminal_url: str = "", chaos_hub_url: str = "", shaft_mcp_url: str = "", chaos_vr_url: str = "", chaos_cut_url: str = "", timeout: float = DEFAULT_PROBE_TIMEOUT, strict: bool = False, project: Path | None = None, repo_root: Path | None = None) -> dict[str, object]:
 if t_err := validate_timeout(timeout): raise ValueError(t_err)
 ws_excl, excluded_names = check_workspace_exclusion(project)
 allowed_ws = bool(ws_excl["currentWorkspaceAllowed"])
 ctx = {"project": project, "read_project_denylist": allowed_ws, "excluded_names": excluded_names}
 urls = resolve_ecosystem_urls(chaos_control_url=chaos_control_url, chaos_terminal_url=chaos_terminal_url, chaos_hub_url=chaos_hub_url, shaft_mcp_url=shaft_mcp_url, chaos_vr_url=chaos_vr_url, chaos_cut_url=chaos_cut_url)
 rows = [
  _probe_chaos_engine(repo_root if allowed_ws else None, **ctx),
  _probe_chaos_control(urls["chaos-control"], timeout, **ctx),
  _probe_chaos_terminal(urls["chaos-terminal"], timeout, **ctx),
  _probe_shaft_engine(urls["shaft-engine"], timeout, **ctx),
  _probe_xtool_ecosystem(timeout, **ctx),
  _probe_chaos_hub(urls["chaos-hub"], timeout, **ctx),
 ]
 for opt_row in (_probe_chaos_vr(urls["chaos-vr"], timeout, **ctx), _probe_chaos_cut(urls["chaos-cut"], timeout, **ctx)):
  if opt_row["state"] != "skipped":
   rows.append(opt_row)
 parity = compute_calver_parity(rows)
 active = [r for r in rows if r["state"] != "skipped"]
 overall = "unhealthy" if any(r["state"] == "unready" for r in active) else ("degraded" if any(r["state"] == "absent" for r in active) or parity["status"] == "drift" else "healthy")
 return {"schemaVersion": ECOSYSTEM_SCHEMA_VERSION, "kind": "ecosystem-doctor", "product": ECOSYSTEM_PRODUCT_NAMES["chaos-engine"], "mode": "strict" if strict else "report", "status": overall, "platform": platform.system(), "timeoutSeconds": float(timeout), "calverParity": parity, "workspaceExclusion": ws_excl, "products": rows}

def ecosystem_exit_code(report: dict[str, object], *, strict: bool, strict_parity: bool = False) -> int:
 if strict:
  products = report.get("products")
  if not isinstance(products, list) or any(isinstance(i, dict) and i.get("state") in _FAIL_STATES for i in products): return 1
 if strict_parity and isinstance(p := report.get("calverParity"), dict) and p.get("status") == "drift": return 1
 return 0

def render_ecosystem_text(report: dict[str, object]) -> str:
 parity = report.get("calverParity") if isinstance(report.get("calverParity"), dict) else {}
 ws = report.get("workspaceExclusion") if isinstance(report.get("workspaceExclusion"), dict) else {}
 lines = [
  f"Chaos Engine Ecosystem Doctor | status={report.get('status', 'unknown')} parity={parity.get('status', 'unknown')} platform={report.get('platform', '')} timeout={report.get('timeoutSeconds', DEFAULT_PROBE_TIMEOUT):g}s",
  f"{'PRODUCT':<16} {'STATE':<9} {'VERSION':<15} {'PARITY':<15} {'SOURCE':<14} EVIDENCE",
 ]
 for item in (report.get("products") if isinstance(report.get("products"), list) else ()):
  if isinstance(item, dict):
   lines.append(f"{str(item.get('product', '')):<16} {str(item.get('state', '')):<9} {str(item.get('version') or '-'):<15} {str(item.get('calverParity', '')):<15} {str(item.get('source', '')):<14} {str(item.get('evidence', ''))}")
 lines.append(f"CalVer Parity: {parity.get('status', 'unknown')} (engine={parity.get('engineVersion') or '-'} checked={parity.get('checkedCount', 0)} aligned={parity.get('alignedCount', 0)} drift={parity.get('driftCount', 0)}) | Workspace Policy: {ws.get('policy', 'automatest-only')} (non-Automatest scanned={ws.get('nonAutomatestWorkspacesScanned', 0)})")
 return "\n".join(lines) + "\n"

def build_parser() -> argparse.ArgumentParser:
 parser = argparse.ArgumentParser(prog="env_doctor", description="Read-only Chaos Engine test environment doctor.")
 parser.add_argument("--json", action="store_true", help="Write JSON to stdout (default).")
 parser.add_argument("--text", action="store_true", help="Write a concise table to stdout.")
 parser.add_argument("--ecosystem", action="store_true", help="Run unified Chaos Engine ecosystem & CalVer parity diagnostics.")
 parser.add_argument(
  "--strict",
  metavar="PROFILE",
  choices=tuple(PROFILES),
  help="Exit 1 when a required check is absent or unready.",
 )
 parser.add_argument("--strict-parity", action="store_true", help="Exit 1 when ecosystem CalVer parity drifts.")
 parser.add_argument("--grid-url", default=DEFAULT_GRID_URL)
 parser.add_argument("--appium-url", default=DEFAULT_APPIUM_URL)
 parser.add_argument("--chaos-control-url", default="")
 parser.add_argument("--chaos-terminal-url", default="")
 parser.add_argument("--chaos-hub-url", default="")
 parser.add_argument("--chaos-vr-url", default="")
 parser.add_argument("--chaos-cut-url", default="")
 parser.add_argument("--shaft-mcp-url", default="")
 parser.add_argument("--probe-timeout", "--timeout", dest="probe_timeout", type=float, default=DEFAULT_PROBE_TIMEOUT)
 parser.add_argument("--project", default="")
 parser.add_argument(
  "--allow-remote-status",
  action="store_true",
  help="Permit a non-loopback status URL.",
 )
 return parser

def exit_code(report: dict[str, object], profile: str | None) -> int:
 if not profile:
  return 0
 required = set(PROFILES[profile])
 checks = report["checks"]
 if not isinstance(checks, list):
  return 1
 for check in checks:
  if check["id"] in required and check["state"] in _FAIL_STATES:
   return 1
 return 0

def main(argv: list[str] | None = None) -> int:
 parser = build_parser()
 try:
  args = parser.parse_args(sys.argv[1:] if argv is None else argv)
 except SystemExit as exc:
  code = exc.code
  if code is None:
   return 0
  return code if isinstance(code, int) else 2
 if args.json and args.text:
  print("error: choose either --json or --text", file=sys.stderr)
  return 2
 eco_mode = bool(args.ecosystem or args.strict == "ecosystem" or args.strict_parity or any((args.chaos_control_url, args.chaos_terminal_url, args.chaos_hub_url, args.chaos_vr_url, args.chaos_cut_url, args.shaft_mcp_url)))
 if eco_mode:
  t_err = validate_timeout(args.probe_timeout)
  if t_err:
   print(f"error: {t_err}", file=sys.stderr)
   return 2
  urls = resolve_ecosystem_urls(
   chaos_control_url=args.chaos_control_url,
   chaos_terminal_url=args.chaos_terminal_url,
   chaos_hub_url=args.chaos_hub_url,
   chaos_vr_url=args.chaos_vr_url,
   chaos_cut_url=args.chaos_cut_url,
   shaft_mcp_url=args.shaft_mcp_url,
  )
  bad_key, bad_reason = validate_ecosystem_urls(urls, args.allow_remote_status)
  if bad_reason:
   print(f"error: {bad_key} URL: {bad_reason}", file=sys.stderr)
   return 2
  proj_path = Path(args.project.strip()) if args.project.strip() else None
  eco_report = build_ecosystem_report(
   chaos_control_url=urls["chaos-control"],
   chaos_terminal_url=urls["chaos-terminal"],
   chaos_hub_url=urls["chaos-hub"],
   chaos_vr_url=urls["chaos-vr"],
   chaos_cut_url=urls["chaos-cut"],
   shaft_mcp_url=urls["shaft-engine"],
   timeout=args.probe_timeout,
   strict=args.strict == "ecosystem",
   project=proj_path,
  )
  if args.text:
   sys.stdout.write(render_ecosystem_text(eco_report))
  else:
   json.dump(eco_report, sys.stdout, indent=2)
   sys.stdout.write("\n")
  return ecosystem_exit_code(eco_report, strict=args.strict == "ecosystem", strict_parity=bool(args.strict_parity))
 for label, url in (("grid", args.grid_url), ("appium", args.appium_url)):
  reason = url_block_reason(url, args.allow_remote_status)
  if reason:
   print(f"error: {label} URL: {reason}", file=sys.stderr)
   return 2
 report = build_report(args.grid_url, args.appium_url, args.strict)
 if args.text:
  sys.stdout.write(render_text(report))
 else:
  json.dump(report, sys.stdout, indent=2)
  sys.stdout.write("\n")
 return exit_code(report, args.strict)

if __name__ == "__main__":
 sys.exit(main())
