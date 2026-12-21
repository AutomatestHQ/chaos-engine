"""#1113 models-folder mount gate and connections.json permissions."""
import importlib.util, os, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "addons/artcraft-suite/scripts/artcraft_ctl.py"

def _ctl():
    spec = importlib.util.spec_from_file_location("artcraft_ctl_models", CTL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class ArtcraftModelsFolderTests(unittest.TestCase):
    def test_models_folder_writes_private_config_and_fails_closed_when_unmounted(self):
        ctl = _ctl()
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["CRAFT_AI_DIR"] = tmp
            code, doc = ctl.models_folder("set", tmp)
            self.assertEqual(0, code)
            cfg = Path(tmp) / "connections.json"
            self.assertTrue(cfg.is_file())
            self.assertEqual(0o600, cfg.stat().st_mode & 0o777)
            self.assertEqual(32 * 1024 * 1024, doc["inline_ipc_max"])
            bad, info = ctl.models_folder(require_mount="/media/ce-missing-volume")
            self.assertEqual(2, bad)
            self.assertFalse(info["ok"])

if __name__ == "__main__":
    unittest.main()
