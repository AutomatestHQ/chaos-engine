#!/usr/bin/env python3
"""Static A2A v1.0.1 agent-card validator with JCS + detached HMAC JWS."""
from __future__ import annotations
import hashlib, hmac, json, sys
from pathlib import Path

def jcs(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")

def verify_jws(card: dict, key: bytes) -> bool:
    sigs = card.get("signatures") or []
    if not sigs:
        return False
    body = {k: v for k, v in card.items() if k != "signatures"}
    digest = hmac.new(key, jcs(body), hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(str(s.get("sig", "")), digest) for s in sigs)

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
    if key is not None and not verify_jws(card, key):
        errors.append("jws verification failed")
    return errors

def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    card = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    errors = validate(card)
    for e in errors:
        print(e)
    return 1 if errors else 0

if __name__ == "__main__":
    raise SystemExit(main())
