"""Linux ELF DT_NEEDED allowlist and GLIBC <= 2.35 symbol floor (#1116)."""
from __future__ import annotations
import re, subprocess
from pathlib import Path
ALLOW = frozenset({"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libgcc_s.so.1", "ld-linux-x86-64.so.2", "ld-linux-aarch64.so.1", "libstdc++.so.6"})
GLIBC = re.compile(r"GLIBC_(\d+)\.(\d+)")
def parse_needed(text: str) -> list[str]:
  return re.findall(r"Shared library: \[([^\]]+)\]", text)
def parse_glibc(text: str) -> list[tuple[int, int]]:
  return [(int(a), int(b)) for a, b in GLIBC.findall(text)]
def check_outputs(needed_text: str, symbols_text: str) -> list[str]:
  bad = [f"DT_NEEDED:{lib}" for lib in parse_needed(needed_text) if lib not in ALLOW]
  for major, minor in parse_glibc(symbols_text):
    if (major, minor) > (2, 35):
      bad.append(f"GLIBC_{major}.{minor}")
  return bad
def scan_file(path: Path) -> list[str]:
  import os
  path, env = Path(path), {**os.environ, "LC_ALL": "C"}
  try:
    needed = subprocess.run(["readelf", "-d", str(path)], capture_output=True, text=True, check=False, timeout=10, env=env)
    syms = subprocess.run(["objdump", "-T", str(path)], capture_output=True, text=True, check=False, timeout=10, env=env)
  except (OSError, subprocess.TimeoutExpired):
    return [f"elf-tools-missing:{path}"]
  if needed.returncode != 0 or syms.returncode != 0:
    return [f"elf-inspect-failed:{path}"]
  return [f"{path}:{item}" for item in check_outputs(needed.stdout, syms.stdout)]
def main(argv: list[str] | None = None) -> int:
  import sys
  root = Path(argv[0]) if argv else Path(".")
  bad = scan_tree(root)
  for item in bad:
    print(item)
  return 1 if bad else 0
def scan_tree(root: Path) -> list[str]:
  bad = []
  for path in Path(root).rglob("*"):
    if ".git" in path.parts or path.is_symlink() or not path.is_file():
      continue
    try:
      with path.open("rb") as fh:
        magic = fh.read(4)
    except OSError:
      continue
    if magic == b"\x7fELF":
      bad.extend(scan_file(path))
  return bad
if __name__ == "__main__":
  import sys
  raise SystemExit(main(sys.argv[1:]))
