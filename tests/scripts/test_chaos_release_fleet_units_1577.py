"""Regression tests for #1577: FLEET_APP_DEFAULTS deployed systemd units & overrides."""
from __future__ import annotations
import json, subprocess, sys, unittest
from pathlib import Path
from tests.support import ROOT, _TD, load_path_mod

CR = load_path_mod(ROOT / "scripts" / "release" / "chaos_release.py", "ce_chaos_release_1577")
EXPECTED_UNITS = {
 "chaos-control": "chaos-control-desktop.service",
 "chaos-vr": "chaos-vr-companion.service",
 "chaos-terminal": "chaos-terminal.service",
 "chaos-hub": "chaos-hub-tunnel.service",
}


def _cp(rc: int, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
 return subprocess.CompletedProcess(args=[], returncode=rc, stdout=out, stderr=err)


class ChaosReleaseFleetUnits1577Test(unittest.TestCase):
 def test_defaults_resolve_exact_deployed_systemd_units_with_zero_misses(self) -> None:
  defaults = {e["app"]: e["service"] for e in CR.FLEET_APP_DEFAULTS}
  self.assertEqual(defaults, EXPECTED_UNITS)
  probed: list[str] = []

  def fake_systemctl(cmd: list[str], **_kw):
   unit = cmd[-1]
   probed.append(unit)
   if unit in set(EXPECTED_UNITS.values()):
    return _cp(0, "LoadState=loaded\nActiveState=active\nSubState=running\nUnitFileState=enabled\n")
   return _cp(0, "LoadState=not-found\nActiveState=inactive\nUnitFileState=\n")

  status = CR.collect_fleet_status(
   platform_name="linux",
   runner=fake_systemctl,
   which=lambda b: "/usr/bin/systemctl" if b == "systemctl" else None,
  )
  self.assertTrue(status["ok"])
  self.assertTrue(status["readOnly"])
  self.assertEqual(status["idleResidentRamMb"], 0)
  self.assertEqual(status["newSpofCount"], 0)
  for row in status["apps"]:
   self.assertEqual(row["unit"]["unit"], EXPECTED_UNITS[row["app"]])
   self.assertTrue(row["unit"]["installed"], row)
   self.assertTrue(row["unit"]["active"], row)
  self.assertEqual(set(probed), set(EXPECTED_UNITS.values()))

  doctor = CR.run_fleet_doctor(
   platform_name="linux",
   runner=fake_systemctl,
   which=lambda b: "/usr/bin/systemctl" if b == "systemctl" else None,
  )
  self.assertTrue(doctor["ok"])
  self.assertEqual(doctor["findings"], [])
  self.assertEqual(doctor["idleResidentRamMb"], 0)
  self.assertEqual(doctor["newSpofCount"], 0)

 def test_manifest_and_cli_unit_overrides_and_fail_closed_validation(self) -> None:
  probed: list[str] = []

  def fake_systemctl(cmd: list[str], **_kw):
   probed.append(cmd[-1])
   return _cp(0, "LoadState=loaded\nActiveState=active\nSubState=running\nUnitFileState=enabled\n")

  overrides = CR._parse_unit_overrides(
   ["chaos-hub=chaos-hub-runner.service", "chaos-control=chaos-control-tunnel.service"],
   platform_name="linux",
  )
  report = CR.collect_fleet_status(
   [{"app": "chaos-hub", "service": "manifest-unit.service"}],
   platform_name="linux",
   unit_overrides=overrides,
   runner=fake_systemctl,
   which=lambda b: "/usr/bin/systemctl" if b == "systemctl" else None,
  )
  units = {row["app"]: row["unit"]["unit"] for row in report["apps"]}
  self.assertEqual(units["chaos-hub"], "chaos-hub-runner.service")
  self.assertEqual(units["chaos-control"], "chaos-control-tunnel.service")
  self.assertEqual(units["chaos-vr"], "chaos-vr-companion.service")
  self.assertEqual(units["chaos-terminal"], "chaos-terminal.service")

  # Cross-OS override targets launchAgent on darwin and scheduledTask on win32
  mac_targets = CR._resolve_fleet_targets(
   None,
   unit_overrides=CR._parse_unit_overrides(["chaos-vr=org.custom.vr"], platform_name="darwin"),
   platform_name="darwin",
  )
  self.assertEqual(next(t for t in mac_targets if t["app"] == "chaos-vr")["launchAgent"], "org.custom.vr")
  win_targets = CR._resolve_fleet_targets(
   None,
   unit_overrides=CR._parse_unit_overrides(["chaos-hub=CustomHubTask"], platform_name="win32"),
   platform_name="win32",
  )
  self.assertEqual(next(t for t in win_targets if t["app"] == "chaos-hub")["scheduledTask"], "CustomHubTask")

  for bad in ("no-equals", "../evil=a.service", "chaos-hub=--system", "chaos-hub="):
   with self.assertRaises(ValueError, msg=bad):
    CR._parse_unit_overrides([bad], platform_name="linux")
  for bad_win in ("chaos-hub=..\\evil", "chaos-hub=\\"):
   with self.assertRaises(ValueError, msg=bad_win):
    CR._parse_unit_overrides([bad_win], platform_name="win32")
  with self.assertRaises(ValueError):
   CR._resolve_fleet_targets(None, unit_overrides={"chaos-hub": "--system"}, platform_name="linux")

  # Real subprocess E2E for both `status` and `fleet-doctor` with `--unit-override`
  with _TD() as td:
   md_path = Path(td) / "fleet.md"
   for mode in ("status", "fleet-doctor"):
    cmd = [
     sys.executable,
     str(ROOT / "scripts" / "release" / "chaos_release.py"),
     mode,
     "--unit-override", "chaos-hub=chaos-hub-runner.service",
    ]
    if mode == "fleet-doctor":
     cmd.extend(["--markdown-out", str(md_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=20)
    self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
    doc = json.loads(proc.stdout.strip().splitlines()[-1])
    self.assertEqual(doc["mode"], mode)
    self.assertTrue(doc["ok"])
    self.assertTrue(doc["readOnly"])
    self.assertEqual(doc["idleResidentRamMb"], 0)
    self.assertEqual(doc["newSpofCount"], 0)
    hub = next(a for a in doc["apps"] if a["app"] == "chaos-hub")
    self.assertEqual(hub["unit"]["unit"], "chaos-hub-runner.service")
   self.assertIn("chaos-hub-runner.service", md_path.read_text(encoding="utf-8"))

 def test_always_loaded_budget_preserved(self) -> None:
  budget = json.loads((ROOT / "harness/manifests/always-loaded-budget.json").read_text(encoding="utf-8"))
  self.assertEqual(budget["bytes"], 7083)


if __name__ == "__main__":
 unittest.main()
