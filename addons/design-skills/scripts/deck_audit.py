#!/usr/bin/env python3
"""Audit a PPTX with stdlib zip and XML. Solid fills only.

Gradients and pictures behind text are unknown, not a guessed contrast.
TEXT_OVERFLOW_EST is an estimate and does not fail a run by itself.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
FAILING = {"OFF_SLIDE", "OVERLAP", "LOW_CONTRAST", "ASSET_MISSING"}

def _channel(value: float) -> float:
    value = value / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

def _luminance(hex6: str) -> float:
    red, green, blue = (_channel(int(hex6[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue

def _contrast(foreground: str, background: str) -> float:
    lighter, darker = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)

def _boxes_overlap(left: dict, right: dict) -> bool:
    return (
        left["x"] < right["x"] + right["cx"]
        and right["x"] < left["x"] + left["cx"]
        and left["y"] < right["y"] + right["cy"]
        and right["y"] < left["y"] + left["cy"]
    )

def _shapes(slide_xml: bytes) -> list[dict]:
    root = ET.fromstring(slide_xml)
    found = []
    for shape in root.iter(P + "sp"):
        xfrm = shape.find(f"{P}spPr/{A}xfrm")
        if xfrm is None:
            continue
        off = xfrm.find(A + "off")
        ext = xfrm.find(A + "ext")
        if off is None or ext is None:
            continue
        name_node = shape.find(f"{P}nvSpPr/{P}cNvPr")
        run = shape.find(f".//{A}rPr")
        size = int(run.get("sz") or "1800") if run is not None else 1800
        text = "".join(node.text or "" for node in shape.iter(A + "t"))
        props = shape.find(P + "spPr")
        kind = "solid"
        background = ""
        if props is not None and (
            props.find(A + "gradFill") is not None or props.find(A + "blipFill") is not None
        ):
            kind = "unknown"
        elif props is not None:
            solid = props.find(f"{A}solidFill/{A}srgbClr")
            if solid is None:
                kind = "unknown"
            else:
                background = solid.get("val") or ""
        foreground = ""
        if run is not None:
            ink = run.find(f"{A}solidFill/{A}srgbClr")
            if ink is not None:
                foreground = ink.get("val") or ""
        found.append({
            "name": name_node.get("name") if name_node is not None else "",
            "x": int(off.get("x") or 0),
            "y": int(off.get("y") or 0),
            "cx": int(ext.get("cx") or 0),
            "cy": int(ext.get("cy") or 0),
            "text": text,
            "sz": size,
            "bold": run is not None and run.get("b") == "1",
            "kind": kind,
            "background": background,
            "foreground": foreground,
        })
    return found

def _allowed(pairs: list[list[str]], left: str, right: str) -> bool:
    key = {left, right}
    return any(set(pair) == key for pair in pairs)

def audit(path: Path, allow_pairs: list[list[str]], manifest: list[dict]) -> tuple[list[dict], int, int]:
    findings: list[dict] = []
    with zipfile.ZipFile(path) as archive:
        try:
            pres = ET.fromstring(archive.read("ppt/presentation.xml"))
        except KeyError:
            pres = None
        size = pres.find(P + "sldSz") if pres is not None else None
        slide_cx = int(size.get("cx") or 9144000) if size is not None else 9144000
        slide_cy = int(size.get("cy") or 6858000) if size is not None else 6858000
        names = sorted(name for name in archive.namelist() if name.startswith("ppt/slides/slide") and name.endswith(".xml"))
        for index, name in enumerate(names, 1):
            shapes = _shapes(archive.read(name))
            texts = [shape for shape in shapes if shape["text"]]
            for shape in shapes:
                if (
                    shape["x"] < 0
                    or shape["y"] < 0
                    or shape["x"] + shape["cx"] > slide_cx
                    or shape["y"] + shape["cy"] > slide_cy
                ):
                    findings.append({"code": "OFF_SLIDE", "slide": index, "name": shape["name"]})
            for left_i, left in enumerate(texts):
                for right in texts[left_i + 1:]:
                    if _boxes_overlap(left, right) and not _allowed(allow_pairs, left["name"], right["name"]):
                        findings.append({
                            "code": "OVERLAP",
                            "slide": index,
                            "pair": [left["name"], right["name"]],
                        })
            for shape in texts:
                if shape["kind"] != "solid" or not shape["foreground"] or not shape["background"]:
                    findings.append({
                        "code": "CONTRAST_UNKNOWN",
                        "slide": index,
                        "name": shape["name"],
                        "detail": "unknown",
                    })
                else:
                    large = shape["sz"] >= 2400 or (shape["bold"] and shape["sz"] >= 1800)
                    minimum = 3.0 if large else 4.5
                    ratio = _contrast(shape["foreground"], shape["background"])
                    if ratio < minimum:
                        findings.append({
                            "code": "LOW_CONTRAST",
                            "slide": index,
                            "name": shape["name"],
                            "ratio": round(ratio, 2),
                            "minimum": minimum,
                        })
                estimate = len(shape["text"]) * (shape["sz"] / 100) * 12700 * 0.5
                if estimate > shape["cx"]:
                    findings.append({
                        "code": "TEXT_OVERFLOW_EST",
                        "slide": index,
                        "name": shape["name"],
                        "estimate": True,
                    })
        media = {}
        for info in archive.infolist():
            if info.filename.startswith("ppt/media/"):
                media[hashlib.sha256(archive.read(info)).hexdigest()] = info.filename
        for claim in manifest:
            digest = str(claim.get("source_file_sha256") or "")
            if digest not in media:
                findings.append({
                    "code": "ASSET_MISSING",
                    "claim_id": claim.get("claim_id", ""),
                    "source_file_sha256": digest,
                })
    failing = sum(1 for item in findings if item["code"] in FAILING)
    return findings, len(names), failing

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pptx")
    parser.add_argument("--allow", help="JSON {pairs: [[name, name]]} overlap exemptions")
    parser.add_argument("--manifest", help="JSON list of {claim_id, source_file_sha256}")
    args = parser.parse_args(argv)
    pairs = json.loads(Path(args.allow).read_text(encoding="utf-8")).get("pairs", []) if args.allow else []
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8")) if args.manifest else []
    findings, slides, failing = audit(Path(args.pptx), pairs, manifest)
    status = "fail" if failing else "pass"
    print(json.dumps({"check": "deck-audit", "findings": findings, "slides": slides, "status": status}, sort_keys=True))
    return 1 if failing else 0

if __name__ == "__main__":
    sys.exit(main())
