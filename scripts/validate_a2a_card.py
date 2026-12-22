#!/usr/bin/env python3
"""Static A2A v1.0.1 agent-card validator with JCS RFC 8785 and HS256 JWS."""
from __future__ import annotations
import base64, hashlib, hmac, json, os, sys
from pathlib import Path

def jcs(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)

def sign_jws(card: dict, key: bytes) -> str:
    body = {k: v for k, v in card.items() if k != "signatures"}
    header = _b64url(jcs({"alg": "HS256", "typ": "JOSE"}))
    payload = _b64url(jcs(body))
    signing = f"{header}.{payload}".encode("ascii")
    sig = _b64url(hmac.new(key, signing, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"

def verify_jws(card: dict, key: bytes) -> bool:
    sigs = card.get("signatures") or []
    if not sigs:
        return False
    body = {k: v for k, v in card.items() if k != "signatures"}
    expected_payload = _b64url(jcs(body))
    for item in sigs:
        token = str(item.get("jws") or item.get("sig") or "")
        parts = token.split(".")
        if len(parts) != 3:
            continue
        header_b64, payload_b64, sig_b64 = parts
        try:
            header = json.loads(_b64url_decode(header_b64))
        except (ValueError, json.JSONDecodeError):
            continue
        if header.get("alg") != "HS256" or payload_b64 != expected_payload:
            continue
        signing = f"{header_b64}.{payload_b64}".encode("ascii")
        expect = _b64url(hmac.new(key, signing, hashlib.sha256).digest())
        if hmac.compare_digest(expect, sig_b64):
            return True
    return False

def validate(card: dict, key: bytes | None = None) -> list[str]:
    errors = []
    if "supportsAuthenticatedExtendedCard" in card or "kind" in card:
        errors.append("v0.3 fields rejected")
    ifaces = card.get("supportedInterfaces") or []
    if not ifaces:
        errors.append("supportedInterfaces required")
    for iface in ifaces:
        if iface.get("protocolVersion") != "1.0":
            errors.append("protocolVersion must be 1.0")
        if not str(iface.get("url", "")).startswith("https://"):
            errors.append("https url required")
        if not iface.get("protocolBinding"):
            errors.append("protocolBinding required")
    caps = card.get("capabilities") or {}
    if "extendedAgentCard" not in caps:
        errors.append("capabilities.extendedAgentCard required")
    for flow in ((card.get("securitySchemes") or {}).get("oauth") or {}).get("flows", {}).values():
        if flow.get("type") in {"implicit", "password"} or flow.get("authorizationCode"):
            pass
        if "authorizationCode" in ((card.get("securitySchemes") or {}).get("oauth") or {}).get("flows", {}):
            ac = card["securitySchemes"]["oauth"]["flows"]["authorizationCode"]
            if ac.get("pkceRequired") is not True:
                errors.append("pkceRequired true")
            break
    flows = ((card.get("securitySchemes") or {}).get("oauth") or {}).get("flows") or {}
    if "implicit" in flows or "password" in flows:
        errors.append("implicit/password rejected")
    sigs = card.get("signatures") or []
    if not sigs:
        errors.append("signatures required")
    elif key is None:
        errors.append("signature key required")
    elif not verify_jws(card, key):
        errors.append("jws verification failed")
    return errors

def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    card = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    raw = os.environ.get("A2A_CARD_KEY", "")
    key = raw.encode("utf-8") if raw else None
    errors = validate(card, key)
    for e in errors:
        print(e)
    return 1 if errors else 0

if __name__ == "__main__":
    raise SystemExit(main())
