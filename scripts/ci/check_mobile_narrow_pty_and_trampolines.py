#!/usr/bin/env python3
"""Wave MOB-INS CI gate (ADR-MOB-ARCH-001..003)."""
from __future__ import annotations
import argparse, hashlib, io, json, os, re, shutil, stat, subprocess, sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WIDTHS, MODES = (44, 54, 69, 80, 120), ("live_cursor_tty", "tmux_log_tty", "pipe_non_tty")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
HEX40, HEX64 = re.compile(r"^[0-9a-f]{40}$"), re.compile(r"^[0-9a-f]{64}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_META_BYTES = 8192
REQ_CURL = ("--connect-timeout", "--speed-time", "--speed-limit")
TRANS_RE = re.compile(r"(probing hooks:|fetching\.\.\.|downloading\.\.\.)", re.I)

def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)

def _read_nofollow(path: Path, cap: int) -> bytes:
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError(f"{path.name}: symlink")
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{path.name}: not regular")
        if st.st_size > cap:
            raise ValueError(f"{path.name}: >{cap}B ({st.st_size}B)")
        b = os.read(fd, cap + 1)
        if len(b) > cap:
            raise ValueError(f"{path.name}: >{cap}B")
        return b
    finally:
        os.close(fd)

class StageMetaV1Validator:
    """ADR-MOB-ARCH-002: .ce-stage-meta.json v1 & trampoline parity."""
    KEYS = ("repo", "ref", "commit", "sha256")

    @classmethod
    def validate_payload(cls, d: Any) -> list[str]:
        if not isinstance(d, dict):
            return ["must be JSON object"]
        e = [f"missing:{k}" for k in cls.KEYS if not isinstance(d.get(k), str) or not d[k].strip()]
        if e:
            return e
        if not REPO_RE.match(d["repo"]): e.append("bad repo")
        if not HEX40.match(d["commit"]): e.append("bad commit")
        if not HEX64.match(d["sha256"]): e.append("bad sha256")
        return e

    @classmethod
    def validate_file(cls, path: Path) -> list[str]:
        try:
            return cls.validate_payload(json.loads(_read_nofollow(path, MAX_META_BYTES).decode("utf-8")))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return [str(exc)]

    @staticmethod
    def trampoline_manifest(root: Path = ROOT) -> dict[str, dict[str, Any]]:
        out = {}
        for n in ("install", "install.sh", "install.ps1"):
            p = root / n
            if p.is_file():
                b = p.read_bytes()
                out[n] = {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
        return out

    @classmethod
    def audit_trampolines(cls, root: Path = ROOT, *, strict: bool = False) -> dict[str, Any]:
        errs, warns, sh = [], [], shutil.which("sh")
        for n in ("install", "install.sh"):
            p = root / n
            if not p.is_file():
                errs.append(f"missing:{n}"); continue
            if sh and subprocess.run([sh, "-n", str(p)], capture_output=True).returncode:
                errs.append(f"sh -n:{n}")
            t = p.read_text(encoding="utf-8", errors="replace")
            errs += [f"{n}:no {f}" for f in REQ_CURL if f not in t]
            if strict:
                if "0<&2" not in t and "COLUMNS" not in t: errs.append(f"{n}:no 0<&2/COLUMNS")
                if "--branch" not in t: errs.append(f"{n}:no --branch")
                if "ChaosEngine:" not in t: errs.append(f"{n}:no ChaosEngine:")
            elif "0<&2" not in t:
                warns.append(f"{n}:pending 0<&2")
        if not (root / "install.ps1").is_file(): errs.append("missing:install.ps1")
        return {"ok": not errs, "errors": errs, "warnings": warns, "manifest": cls.trampoline_manifest(root)}

class _Stream(io.StringIO):
    def __init__(self, tty: bool) -> None:
        super().__init__(); self._tty = tty
    def isatty(self) -> bool:
        return self._tty

class NarrowPtyGeometryGate:
    """ADR-MOB-ARCH-001: 15-cell narrow-PTY + tmux matrix."""
    def __init__(self, root: Path = ROOT) -> None:
        if str(root) not in sys.path: sys.path.insert(0, str(root))

    def run(self, *, strict: bool = False) -> dict[str, Any]:
        import installer.bootstrap as boot
        sha, cells, errs = "a" * 40, [], []
        for w in WIDTHS:
            bl = boot.brand_lines(width=w, color=False, unicode=True, repository="AutomatestHQ/chaos-engine", ref="main", sha=sha, tty=True)
            bmax = max((len(strip_ansi(x)) for x in bl), default=0)
            if bmax > w: errs.append(f"brand w={w}:{bmax}>{w}")
            for m in MODES:
                env = {"COLUMNS": str(w), "TERM": "xterm-256color"}
                if m == "tmux_log_tty": env["TMUX"] = "/tmp/tmux/d,1,0"
                buf = _Stream(m != "pipe_non_tty")
                rep = boot.InstallReporter(stream=buf, environ=env)
                rep.note_commit(sha); rep.announce(Path("/tmp/p"), "AutomatestHQ/chaos-engine", "main")
                rep.start("verify"); rep.note_substep("verify", "probing hooks: claude")
                rep.complete("verify"); rep.close()
                raw = buf.getvalue(); plain = strip_ansi(raw)
                vmax = max((len(r) for r in plain.splitlines() if r.strip() and sha not in r), default=0)
                ok_sha = (sha[:12] in plain) if m == "live_cursor_tty" else (sha in plain)
                if not ok_sha: errs.append(f"{m}@{w}:no sha")
                if strict and m == "tmux_log_tty" and vmax > w - 1: errs.append(f"{m}@{w}:{vmax}>{w-1}")
                if strict and m == "live_cursor_tty" and "\x1b[K" not in raw and "\r\x1b[2K" not in raw: errs.append(f"{m}@{w}:no erase")
                cells.append({"w": w, "mode": m, "brand_max": bmax, "max_vis": vmax, "sha": ok_sha})
        return {"ok": not errs, "cells": len(cells), "matrix": cells, "errors": errs}

class ReporterChannelContract:
    """ADR-MOB-ARCH-003: ephemeral substep vs DONE channel."""
    @staticmethod
    def audit_done_scrollback(lines: list[str]) -> list[str]:
        return [f"{i}:{strip_ansi(s).strip()}" for i, s in enumerate(lines) if TRANS_RE.search(strip_ansi(s))]

    @staticmethod
    def partition(lines: list[str]) -> tuple[list[str], list[str]]:
        tr, tm = [], []
        for s in lines: (tr if TRANS_RE.search(strip_ansi(s)) else tm).append(s)
        return tr, tm

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict-wave-mob-ins", action="store_true")
    ap.add_argument("--emit-manifest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.emit_manifest:
        print(json.dumps(StageMetaV1Validator.trampoline_manifest(ROOT), indent=2, sort_keys=True)); return 0
    tr = StageMetaV1Validator.audit_trampolines(ROOT, strict=a.strict_wave_mob_ins)
    gm = NarrowPtyGeometryGate(ROOT).run(strict=a.strict_wave_mob_ins)
    ok = tr["ok"] and gm["ok"]
    if a.json:
        print(json.dumps({"ok": ok, "strict": a.strict_wave_mob_ins, "trampolines": tr, "geometry": gm}, indent=2, sort_keys=True))
    else:
        print(f"mobile-narrow-pty-gate: {'PASS' if ok else 'FAIL'} ({gm['cells']} cells, strict={a.strict_wave_mob_ins})")
        for e in tr["errors"] + gm["errors"]: print(f"  ERROR: {e}")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
