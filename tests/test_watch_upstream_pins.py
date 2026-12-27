import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _wt  # noqa: E402
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ci import watch_upstream_pins as wup


class WatchUpstreamPinsCooldownAndLicenseTests(unittest.TestCase):
    def test_five_day_quarantine_cooldown_and_cve_bypass(self) -> None:
        self.assertEqual(wup.MIN_RELEASE_AGE_DAYS, 5)
        q_new, reason_new = wup.is_release_quarantined("2026-12-22T00:00:00Z", now="2026-12-24T00:00:00Z")
        self.assertTrue(q_new)
        self.assertIn("quarantined_release_age", reason_new)

        q_old, _ = wup.is_release_quarantined("2026-12-18T00:00:00Z", now="2026-12-24T00:00:00Z")
        self.assertFalse(q_old)

        q_cve, reason_cve = wup.is_release_quarantined("2026-12-24T00:00:00Z", now="2026-12-24T00:00:00Z", cve_emergency=True)
        self.assertFalse(q_cve)
        self.assertEqual(reason_cve, "cve_emergency_bypass")

        q_bad, reason_bad = wup.is_release_quarantined("not-a-timestamp", now="2026-12-24T00:00:00Z")
        self.assertTrue(q_bad)
        self.assertEqual(reason_bad, "invalid_published_at")

    def test_scan_subdirectory_license_splits_detects_fsl_gpl_and_mismatch(self) -> None:
        with _TD() as tmp:
            root = Path(tmp)
            _wt(root / "LICENSE", "Apache License 2.0\n")
            _wt(root / "package.json", json.dumps({"name": "demo", "license": "MIT"}))
            pro = root / "src" / "pro"
            pro.mkdir(parents=True)
            _wt(pro / "LICENSE", "Functional Source License, Version 1.1, Apache 2.0 Future License (FSL-1.1-ALv2)\n")
            crate = root / "crates" / "collab"
            crate.mkdir(parents=True)
            _wt(crate / "Cargo.toml", '[package]\nname = "collab"\nlicense = "GPL-3.0-or-later"\n')

            findings = wup.scan_subdirectory_license_splits(root, declared_root_license="Apache-2.0")
            self.assertTrue(any("FSL-1.1" in f for f in findings))
            self.assertTrue(any("license_manifest_mismatch" in f for f in findings))
            self.assertTrue(any("restricted_cargo_license:GPL" in f for f in findings))


if __name__ == "__main__":
    unittest.main()
