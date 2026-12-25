"""Offline install from a checksum-verified bundle (#6415) and the shared download cache (#6416)."""
from __future__ import annotations
import sys
import hashlib
import io
import os
import socket
import tempfile
import unittest
import unittest.mock as mock
import zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
_HARNESS=ROOT/"harness"
if _HARNESS.is_dir()and str(_HARNESS)not in sys.path:
 sys.path.insert(0,str(_HARNESS))
if str(ROOT)not in sys.path:
 sys.path.insert(0,str(ROOT))
from runtime.repo_layout import installer_entry,runtime_root # noqa: E402
SOURCE=ROOT
COMMIT="1"*40
from harness.hooks._part_loader import load_module as _lm
load=lambda p,n:_lm(n,p)
INSTALL=load(installer_entry(SOURCE,"install.py"),"ce_install_offline_6415")
DEPENDENCIES=load(runtime_root(SOURCE)/"dependencies.py","ce_dependencies_cache_6416")
def _no_network(*_args,**_kwargs):
 raise OSError("network blocked by test guard")
class OfflineBundleTest(unittest.TestCase):
 def test_bundle_installs_with_network_blocked(self):
  with tempfile.TemporaryDirectory()as temporary:
   bundle=INSTALL.build_bundle(SOURCE,COMMIT,Path(temporary)/"ce.zip")
   project=Path(temporary)/"consumer"
   project.mkdir()
   with mock.patch.object(socket.socket,"connect",_no_network),mock.patch("urllib.request.urlopen",_no_network):
    source,commit=INSTALL.extract_bundle(bundle,Path(temporary)/"unpacked")
    target=INSTALL.install(project,source,commit)
    manifest=INSTALL.verify_install(target)
   self.assertEqual(COMMIT,commit)
   self.assertEqual(COMMIT,manifest["source"]["commit"])
 def test_tampered_file_aborts(self):
  with tempfile.TemporaryDirectory()as temporary:
   bundle=INSTALL.build_bundle(SOURCE,COMMIT,Path(temporary)/"ce.zip")
   tampered=Path(temporary)/"tampered.zip"
   with zipfile.ZipFile(bundle)as original,zipfile.ZipFile(tampered,"w")as copy:
    for item in original.infolist():
     data=original.read(item)
     if item.filename=="install.py":
      data+=b"\n# tampered\n"
     copy.writestr(item,data)
   with self.assertRaisesRegex(ValueError,"checksum"):
    INSTALL.extract_bundle(tampered,Path(temporary)/"unpacked")
   self.assertFalse((Path(temporary)/"unpacked").exists())
 def test_unlisted_member_aborts(self):
  with tempfile.TemporaryDirectory()as temporary:
   bundle=INSTALL.build_bundle(SOURCE,COMMIT,Path(temporary)/"ce.zip")
   with zipfile.ZipFile(bundle,"a")as archive:
    archive.writestr("../escape.py","x")
   with self.assertRaises(ValueError):
    INSTALL.extract_bundle(bundle,Path(temporary)/"unpacked")
 def test_cli_accepts_from_bundle_without_source(self):
  args=INSTALL.parser().parse_args(["install","--project",".","--from-bundle","ce.zip"])
  self.assertEqual(Path("ce.zip"),args.from_bundle)
  self.assertIsNone(args.source)
  bundle_args=INSTALL.parser().parse_args(["bundle","--source","s","--commit",COMMIT,"--output","o.zip"])
  self.assertEqual("bundle",bundle_args.command)
 def test_bundle_inside_source_dist_avoids_self_inclusion(self):
  import json,shutil
  with tempfile.TemporaryDirectory()as temporary:
   src_copy=Path(temporary)/"src"
   src_copy.mkdir()
   (src_copy/"harness").mkdir()
   shutil.copytree(SOURCE/"harness"/"skills",src_copy/"harness"/"skills")
   shutil.copytree(SOURCE/"harness"/"references",src_copy/"harness"/"references")
   shutil.copytree(SOURCE/"harness"/"manifests",src_copy/"harness"/"manifests")
   shutil.copytree(SOURCE/"harness"/"runtime",src_copy/"harness"/"runtime")
   shutil.copytree(SOURCE/"harness"/"hooks",src_copy/"harness"/"hooks")
   shutil.copytree(SOURCE/"harness"/"rules",src_copy/"harness"/"rules")
   shutil.copytree(SOURCE/"harness"/"packs",src_copy/"harness"/"packs")
   shutil.copytree(SOURCE/"harness"/"profiles",src_copy/"harness"/"profiles")
   shutil.copytree(SOURCE/"harness"/"companions",src_copy/"harness"/"companions")
   for f in("AGENTS.md","VERSION","tool.py","install.py","bootstrap.py"):
    if(SOURCE/f).is_file():
     shutil.copy2(SOURCE/f,src_copy/f)
   if(SOURCE/"harness"/"identity.md").is_file():
    shutil.copy2(SOURCE/"harness"/"identity.md",src_copy/"harness"/"identity.md")
   out_zip=src_copy/"dist"/"self.zip"
   bundle=INSTALL.build_bundle(src_copy,COMMIT,out_zip)
   self.assertEqual(out_zip.resolve(),bundle)
   with zipfile.ZipFile(bundle)as zf:
    manifest=json.loads(zf.read("chaos-engine-bundle.json"))
   self.assertFalse(any(k.startswith("dist/")for k in manifest["files"]))
   _,commit=INSTALL.extract_bundle(bundle,Path(temporary)/"unpacked")
   self.assertEqual(COMMIT,commit)
 def test_bundle_and_user_manifest_stamp_derived_version(self):
  import json
  from runtime import upgrade_manifest
  with tempfile.TemporaryDirectory()as temporary:
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_DERIVED_VERSION":"2.20261225.7"}):
    bundle=INSTALL.build_bundle(SOURCE,COMMIT,Path(temporary)/"ver.zip")
   with zipfile.ZipFile(bundle)as zf:
    manifest=json.loads(zf.read("chaos-engine-bundle.json"))
    self.assertEqual("2.20261225.7",manifest["version"])
    self.assertEqual("2.20261225.7",zf.read("VERSION").decode("utf-8").strip())
   unpacked,_=INSTALL.extract_bundle(bundle,Path(temporary)/"out")
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_DERIVED_VERSION":""}):
    self.assertEqual("2.20261225.7",INSTALL.resolved_source_version(unpacked))
   ov=Path(temporary)/"overlay"
   ov.mkdir()
   (ov/"VERSION").write_text("2.20261223.22\n",encoding="utf-8")
   (ov/"manifest.json").write_text(json.dumps({"source":{"version":"2.20261225.7"}}),encoding="utf-8")
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_DERIVED_VERSION":""}):
    self.assertEqual("2.20261225.7",INSTALL.resolved_source_version(ov))
   self.assertEqual("2.20261225.7",upgrade_manifest._detect_installed_version(ov))
   self.assertLess(upgrade_manifest.parse_version_tuple("0.4.20261231.1"),upgrade_manifest.parse_version_tuple("0.1.20270101.1"))
   self.assertIsNone(upgrade_manifest.parse_version_tuple("2.²0261225.1"))
   from runtime import user_layer
   for bad in("","../x","a"*39,"Z"*40):
    with self.assertRaises(ValueError):user_layer._checked_payload_dir(Path(temporary),bad)
class _Response(io.BytesIO):
 headers:dict={}
 def __enter__(self):
  return self
 def __exit__(self,*_):
  self.close()
class DownloadCacheTest(unittest.TestCase):
 def test_second_project_downloads_nothing_and_purge_empties(self):
  payload=b"runtime-archive"
  expected=hashlib.sha256(payload).hexdigest()
  calls=[]
  def opener(url,timeout=None):
   calls.append(url)
   return _Response(payload)
  with tempfile.TemporaryDirectory()as temporary,mock.patch.dict(os.environ,{"CHAOS_ENGINE_CACHE_DIR":str(Path(temporary)/"cache")}):
   for project in("one","two"):
    destination=Path(temporary)/project/"runtime.zip"
    destination.parent.mkdir()
    DEPENDENCIES._download_artifact("https://example.invalid/runtime.zip",destination,expected,opener)
    self.assertEqual(payload,destination.read_bytes())
   self.assertEqual(1,len(calls))
   self.assertEqual(1,DEPENDENCIES.download_cache_status()["artifacts"])
   self.assertEqual(1,DEPENDENCIES.purge_download_cache()["removed"])
   self.assertEqual(0,DEPENDENCIES.download_cache_status()["artifacts"])
 def test_corrupt_cache_entry_is_redownloaded(self):
  payload=b"runtime-archive"
  expected=hashlib.sha256(payload).hexdigest()
  with tempfile.TemporaryDirectory()as temporary,mock.patch.dict(os.environ,{"CHAOS_ENGINE_CACHE_DIR":str(Path(temporary)/"cache")}):
   entry=DEPENDENCIES.download_cache_root()/expected
   entry.parent.mkdir(parents=True)
   entry.write_bytes(b"corrupt")
   destination=Path(temporary)/"runtime.zip"
   DEPENDENCIES._download_artifact("u",destination,expected,lambda url,timeout=None:_Response(payload))
   self.assertEqual(payload,destination.read_bytes())
   self.assertEqual(payload,entry.read_bytes())
 def test_cache_root_defaults_to_user_cache(self):
  with mock.patch.dict(os.environ,{},clear=True):
   root=DEPENDENCIES.download_cache_root()
  self.assertEqual("chaos-engine",root.parent.name)
if __name__=="__main__":
 unittest.main()
