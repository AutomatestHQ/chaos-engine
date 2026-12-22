"""A2A v1.0.1 card validation and JWS (#1193)."""
from __future__ import annotations
import hashlib, hmac, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_a2a_card as a2a

KEY = b"test-key"

def signed(card):
    body = dict(card)
    card = dict(card)
    card["signatures"] = [{"sig": hmac.new(KEY, a2a.jcs(body), hashlib.sha256).hexdigest()}]
    return card

class A2ATests(unittest.TestCase):
    def test_valid_and_v03_reject(self):
        card = {
            "supportedInterfaces": [{"protocolBinding": "JSONRPC", "protocolVersion": "1.0", "url": "https://example.test/a2a"}],
            "capabilities": {"extendedAgentCard": True},
            "securitySchemes": {"oauth": {"flows": {"authorizationCode": {"pkceRequired": True}}}},
        }
        self.assertEqual(a2a.validate(signed(card), KEY), [])
        bad = dict(card)
        bad["supportsAuthenticatedExtendedCard"] = True
        self.assertTrue(a2a.validate(bad))
