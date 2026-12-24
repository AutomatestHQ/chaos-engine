#!/usr/bin/env python3
"""CE-SC12 wrapper plus scanner, PG, and media license traps."""
from __future__ import annotations
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "security"))
import ce_sc12_supply_chain_lint as sc12  # noqa: E402

EXTRA = (
    ("SC12-SEMGREP", re.compile(r"\bsemgrep(?:-rules)?\b")),
    ("SC12-GITLEAKS-ACTION", re.compile(r"gitleaks/gitleaks-action@v[23]\b")),
    ("SC12-COCOINDEX-PLUS", re.compile(r"cocoindex-code-plus|COCOINDEX_PLUS_LICENSE_KEY")),
    ("SC12-PREFAB-UI", re.compile(r"prefab-ui(?:==|@)?0\.(?:[0-9]|1[0-9]|20)(?:\D|$)")),
    ("SC12-PARADEDB", re.compile(r"\b(?:paradedb|pg_search)\b", re.I)),
    ("SC12-PHOENIX", re.compile(r"\barize-phoenix\b")),
    ("SC12-LANGFUSE-EE", re.compile(r"langfuse/.*/ee/|packages/shared/src/server/ee")),
    ("SC12-PGVECTORSCALE", re.compile(r"pgvectorscale(?:==|<)0\.(?:[0-8]\.|9\.0)")),
    ("SC12-PGMQ", re.compile(r"pgmq(?:==|<)1\.(?:[0-9]|1[0-2])\.")),
    ("SC12-OPENINF-VERCEL", re.compile(r"openinference-vercel(?:==|@)(?:[0-2]\.|3\.[01]\.0)")),
    ("SC12-AGUI-UNPINNED", re.compile(r"\bag-ui\b(?![^\n]*\d+\.\d+)")),
    ("SC12-BEN3", re.compile(r"PramaLLC/BEN3|ben3\.(?:safetensors|onnx)|facebookresearch/dinov3")),
    ("SC12-F5-TTS", re.compile(r"F5-TTS")),
    ("SC12-LIVEPORTRAIT", re.compile(r"LivePortrait")),
    ("SC12-MUSETALK", re.compile(r"MuseTalk")),
    ("SC12-LATENTSYNC", re.compile(r"LatentSync")),
    ("SC12-PEDALBOARD", re.compile(r"\bpedalboard\b")),
    ("SC12-ESPEAK", re.compile(r"\b(?:espeak-ng|phonemizer)\b")),
    ("SC12-BIREFNET-HR", re.compile(r"BiRefNet_HR")),
    ("SC12-PICKLE-WEIGHTS", re.compile(r"\.(?:ckpt|pth)\b")),
)

_NEG_DOC_LINE = re.compile(
    r"(?i)\b(?:do\s+not\s+use|never\s+use|avoid\s+using|banned|prohibited|rejected)\b"
)
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
_TABLE_HEADER_RE = re.compile(r"(?i)\b(?:hazard|banned|prohibited|rejected)\b")
_TABLE_SEP_RE = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+$")

def _strip_reference_doc_examples(rel: str, text: str) -> str:
    parts = Path(rel).parts
    if Path(rel).suffix.casefold() != ".md" or "references" not in parts:
        return text
    lines = text.splitlines()
    non_fence: list[str] = []
    fence_char = ""
    fence_len = 0
    fence_buf: list[str] = []
    for line in lines:
        s = line.strip()
        m = _FENCE_RE.match(s)
        if not fence_char:
            if m and (m.group(1)[0] == "~" or "`" not in s[m.end():]):
                fence_char, fence_len = m.group(1)[0], len(m.group(1))
                fence_buf = [line]
                continue
            non_fence.append(line)
        else:
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len and not s[m.end():].strip():
                fence_char, fence_len, fence_buf = "", 0, []
            else:
                fence_buf.append(line)
    if fence_char:
        non_fence.extend(fence_buf)
    out: list[str] = []
    skip_sep = False
    for idx, line in enumerate(non_fence):
        s = line.strip()
        if skip_sep:
            skip_sep = False
            if _TABLE_SEP_RE.match(s):
                continue
        if (
            s.startswith("|")
            and _TABLE_HEADER_RE.search(s)
            and idx + 1 < len(non_fence)
            and _TABLE_SEP_RE.match(non_fence[idx + 1].strip())
        ):
            skip_sep = True
            continue
        if _NEG_DOC_LINE.search(s):
            continue
        out.append(line)
    return "\n".join(out)

def extra_findings(rel: str, text: str) -> list[str]:
    found = []
    body = _strip_reference_doc_examples(rel, text)
    for rid, rx in EXTRA:
        if rx.search(body):
            found.append(f"{rid}:{rel}")
    if "peak_vram_mib" in text:
        m = re.search(r"peak_vram_mib\"?\s*[:=]\s*(\d+)", text)
        if m and int(m.group(1)) > 4740:
            found.append(f"SC12-VRAM:{rel}:{m.group(1)}")
    return found

def scan(paths: list[Path]) -> list[str]:
    found = sc12.scan_paths(paths)
    for base in paths:
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()]
        for path in files:
            rel = path.as_posix()
            if any(part in {".git", "tests", "docs"} or part.startswith(".") for part in path.parts):
                continue
            if path.name in {"supply_chain_guard.py", "ce_sc12_supply_chain_lint.py"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            found += extra_findings(rel, text)
            if path.name in {"model_manifest.json", "PROVENANCE.md"}:
                need = ("code_spdx", "weights_spdx", "tokenizer_spdx", "backbone_spdx", "hf_commit_sha40", "file_sha256", "format")
                if any(k not in text for k in need):
                    found.append(f"SC12-TRIPLE-SPDX:{path.as_posix()}")
    return found

def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    found = scan([Path(a) for a in args or ["."]])
    for line in found:
        print(line)
    return 1 if found else 0

if __name__ == "__main__":
    raise SystemExit(main())
