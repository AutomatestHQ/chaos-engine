"""#1127 SCIP TLV typed_range and EBNF tokenizer."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.scip_ingestor import decode_fields, tokenize_symbol, typed_range

def _var(n):
    out = bytearray()
    while n >= 0x80:
        out.append((n & 0x7F) | 0x80); n >>= 7
    out.append(n)
    return bytes(out)

class ScipTokenizerTests(unittest.TestCase):
    def test_bracket_method_and_typed_range(self):
        tok = tokenize_symbol("scip-python python pkg 1.0 impl#[Store]put().")
        self.assertTrue(tok["ok"])
        names = [d["name"] for d in tok["descriptors"]]
        self.assertIn("Store", names)
        self.assertIn("put", names)
        buf = b"".join(_var((f << 3) | 0) + _var(v) for f, v in ((8, 1), (9, 2), (10, 3), (11, 4)))
        self.assertEqual({"start_line": 1, "start_character": 2, "end_line": 3, "end_character": 4}, typed_range(decode_fields(buf)))
        self.assertFalse(tokenize_symbol("y.")["ok"])

if __name__ == "__main__":
    unittest.main()
