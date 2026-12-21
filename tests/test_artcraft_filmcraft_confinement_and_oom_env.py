"""#1113 #1137 models folder, confinement, and Linux OOM env."""
import importlib.util, os, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "addons/artcraft-suite/scripts/artcraft_ctl.py"

def _ctl():
    spec = importlib.util.spec_from_file_location("artcraft_ctl", CTL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class ArtcraftGuardTests(unittest.TestCase):
    def test_models_folder_mount_and_confinement(self):
        ctl = _ctl()
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["CRAFT_AI_DIR"] = tmp
            code, doc = ctl.models_folder("set", tmp)
            self.assertEqual(0, code)
            self.assertTrue((Path(tmp) / "connections.json").is_file())
            self.assertEqual(0o600, (Path(tmp) / "connections.json").stat().st_mode & 0o777)
            bad, _ = ctl.models_folder(require_mount="/media/ce-missing-volume")
            self.assertEqual(2, bad)
            inside = Path(tmp) / "proj.fcproj"
            inside.write_text("{}", encoding="utf-8")
            self.assertEqual(inside.resolve(), ctl.confine_path(str(inside), tmp))
            with self.assertRaises(PermissionError):
                ctl.confine_path("/etc/passwd", tmp)
            env = ctl.filmcraft_env(tmp)
            if os.name != "nt":
                self.assertEqual("2", env.get("MALLOC_ARENA_MAX"))
                self.assertEqual("7", env.get("RAYON_NUM_THREADS"))
                self.assertEqual("10", env.get("CHAOS_NICE"))
            with self.assertRaises(PermissionError):
                ctl.confine_args(["/etc/passwd"], tmp, tmp)

if __name__ == "__main__":
    unittest.main()
