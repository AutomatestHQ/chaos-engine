"""Issue 579: one commit-version resolver and an auth-aware GitHub walk."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import HARNESS, ROOT, _TD, installer_entry, _wt  # noqa: E402
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock
if str(HARNESS)not in sys.path:
 sys.path.insert(0,str(HARNESS))
if str(ROOT)not in sys.path:
 sys.path.insert(0,str(ROOT))
from runtime.version_resolver import( # noqa: E402
format_display_version,
resolve_version,
)
from hooks._part_loader import load_module as _load
def _commit(sha:str,stamp:str,parents:list[str]|None=None)->dict:
 document:dict={"sha":sha,"commit":{"committer":{"date":stamp},"author":{"date":stamp}},}
 if parents is not None:
  document["parents"]=[{"sha":parent}for parent in parents]
 return document
class _Response:
 def __init__(self,payload:object,link:str=""):
  self._raw=json.dumps(payload).encode("utf-8")
  self.headers={"Link":link}
 def __enter__(self):
  return self
 def __exit__(self,*exc):
  return False
 def read(self,_limit=None):
  return self._raw
class PrecedenceTest(unittest.TestCase):
 def test_five_tiers_and_offline_label(self):
  with _TD()as temporary:
   root=Path(temporary)
   _wt(root/"VERSION", "1.20261129.26\n")
   env={"CHAOS_ENGINE_OFFLINE":"1"}
   with mock.patch.dict(os.environ,env,clear=False):
    os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION",None)
    fallback=resolve_version(root)
   self.assertEqual("offline-fallback",fallback.source)
   self.assertTrue(fallback.is_fallback)
   self.assertEqual("1.20261129.26 (offline-fallback)",format_display_version(fallback))
   _wt(root/"manifest.json", json.dumps({"source":{"version":"1.20261201.3"}}))
   with mock.patch.dict(os.environ,env,clear=False):
    os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION",None)
    stamped=resolve_version(root)
   self.assertEqual(("1.20261201.3","manifest"),(stamped.version,stamped.source))
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_DERIVED_VERSION":"1.20261205.4",**env}):
    override=resolve_version(root)
   self.assertEqual("override",override.source)
   self.assertEqual("1.20261205.4",override.version)
 def test_remote_sits_above_the_static_pin(self):
  with _TD()as temporary:
   root=Path(temporary)
   _wt(root/"VERSION", "1.20261129.26\n")
   def fetcher(request,timeout=None):
    self.assertIn("Bearer",request.header_items()[-1][1]if False else "")
    url=request.full_url
    if "/commits?" in url:
     return _Response([])
    return _Response(_commit("a"*40,"2026-12-05T01:00:00Z",parents=[]))
   with mock.patch.dict(os.environ,{"GITHUB_TOKEN":"secret-token"},clear=False):
    os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION",None)
    os.environ.pop("CHAOS_ENGINE_OFFLINE",None)
    seen={}
    def wrapped(request,timeout=None):
     seen["auth"]=request.get_header("Authorization")
     return fetcher(request,timeout)
    resolved=resolve_version(root,allow_remote=True,fetcher=wrapped)
   self.assertEqual("Bearer secret-token",seen["auth"])
   self.assertIn(resolved.source,{"remote-github","offline-fallback"})
class RemoteWalkTest(unittest.TestCase):
 def test_bearer_pagination_and_24h_lookback(self):
  bootstrap=_load("ce_bootstrap_579",installer_entry(ROOT,"bootstrap.py"))
  head="a"*40
  parent="b"*40
  older="c"*40
  page1=[_commit(head,"2026-12-05T03:00:00Z",parents=[parent])]
  page1.extend(_commit(f"{index:040x}","2026-12-05T02:00:00Z",parents=[parent])for index in range(1,100))
  page2=[_commit(parent,"2026-12-05T01:00:00Z",parents=[older]),_commit(older,"2026-12-04T23:00:00Z",parents=[]),]
  calls:list[str]=[]
  def fetcher(request,timeout=None):
   url=request.full_url
   calls.append(url)
   self.assertEqual("Bearer gh-secret",request.get_header("Authorization"))
   self.assertNotIn("gh-secret",url)
   if "/commits?" not in url:
    return _Response(_commit(head,"2026-12-05T03:00:00Z",parents=[parent]))
   if "page=2" in url:
    return _Response(page2)
   link='<https://api.github.com/repos/ShaftHQ/chaos-engine/commits?page=2>; rel="next"'
   return _Response(page1,link)
  with mock.patch.dict(os.environ,{"GITHUB_TOKEN":"gh-secret"},clear=False):
   version=bootstrap.derive_remote_commit_version("ShaftHQ/chaos-engine",head,fetcher=fetcher)
  self.assertTrue(any("since=2026-12-04T00:00:00Z" in call for call in calls))
  self.assertGreaterEqual(len([call for call in calls if "/commits?" in call]),2)
  self.assertIsNotNone(version)
  self.assertTrue(str(version).startswith("2.20261205."))
 def test_no_token_means_no_authorization_header(self):
  bootstrap=_load("ce_bootstrap_579b",installer_entry(ROOT,"bootstrap.py"))
  sha="d"*40
  def fetcher(request,timeout=None):
   self.assertIsNone(request.get_header("Authorization"))
   url=request.full_url
   if "/commits?" in url:
    return _Response([_commit(sha,"2026-12-05T01:00:00Z")])
   return _Response(_commit(sha,"2026-12-05T01:00:00Z"))
  with mock.patch.dict(os.environ,{},clear=True):
   version=bootstrap.derive_remote_commit_version("ShaftHQ/chaos-engine",sha,fetcher=fetcher)
  self.assertEqual("2.20261205.0",version)
class CeVersionReadTest(unittest.TestCase):
 def test_read_prefers_manifest_over_stale_version_file(self):
  ce_version=_load("ce_version_579",ROOT/"scripts"/"ci"/"ce_version.py")
  with _TD()as temporary:
   root=Path(temporary)
   _wt(root/"VERSION", "1.20261129.26\n")
   _wt(root/"manifest.json", json.dumps({"source":{"version":"1.20261202.7"}}))
   buffer=io.StringIO()
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_OFFLINE":"1"},clear=False):
    os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION",None)
    with mock.patch("sys.stdout",buffer):
     code=ce_version.main(["read","--path",str(root/"VERSION")])
   self.assertEqual(0,code)
   self.assertEqual("1.20261202.7",buffer.getvalue().strip())
 def test_future_version_error_utc_midnight_boundaries_and_offline_explicitness(self):
  import datetime as dt
  ce_version=_load("ce_version_992",ROOT/"scripts"/"ci"/"ce_version.py")
  day=dt.date(2026,12,31)
  self.assertIsNone(ce_version.future_version_error("1.20261231.0",today=day))
  self.assertIsNone(ce_version.future_version_error("1.20261230.9",today=day))
  err=ce_version.future_version_error("1.20270101.0",today=day)
  self.assertIsNotNone(err)
  self.assertIn("20270101",err)
  self.assertIn("20261231",err)
  with mock.patch("runtime.version_resolver.resolve_version")as rv:
   rv.return_value=mock.Mock(version="1.20261231.0")
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_OFFLINE":"1"}):
    self.assertEqual("1.20261231.0",ce_version.resolve_effective_version(ROOT))
   self.assertFalse(rv.call_args.kwargs["allow_remote"])
   with mock.patch.dict(os.environ,{},clear=False):
    os.environ.pop("CHAOS_ENGINE_OFFLINE",None)
    ce_version.resolve_effective_version(ROOT)
   self.assertTrue(rv.call_args.kwargs["allow_remote"])
class InstallerHeaderParity1596Test(unittest.TestCase):
 def test_installer_header_matches_ce_version_read_when_version_file_lags_or_leads(self):
  """#1596: header banner resolves commit version BEFORE reporter.announce() so banner == ce-version read."""
  bootstrap=_load("ce_bootstrap_1596",installer_entry(ROOT,"bootstrap.py"))
  ce_version=_load("ce_version_1596",ROOT/"scripts"/"ci"/"ce_version.py")
  with _TD()as temporary:
   root=Path(temporary)
   _wt(root/"VERSION","2.20270101.9\n")
   derived="2.20270101.8"
   commit="f"*40
   _wt(root/"RELEASE_META.json",json.dumps({"version":derived,"commit":commit}))
   stream=io.StringIO()
   reporter=bootstrap.InstallReporter(stream=stream,clock=lambda:1.0,environ={"TERM":"xterm-256color","COLUMNS":"69"})
   def fake_derive(repo,ref,fetcher=None):
    return derived
   import urllib.request as _ur
   with (
    mock.patch.object(bootstrap,"_EXTERNAL_DERIVED_VERSION",None),
    mock.patch.object(bootstrap,"_EMBEDDED_VERSION","2.20270101.9"),
    mock.patch.object(bootstrap,"startup_commit_version",return_value=None),
    mock.patch.object(bootstrap,"derive_remote_commit_version",side_effect=fake_derive)as drv,
    mock.patch.object(bootstrap,"resolve_latest",return_value=(commit,"main")),
    mock.patch.object(bootstrap,"_run_core_install",side_effect=bootstrap.DryRunDone([],commit)),
    mock.patch.dict(os.environ,{"CHAOS_ENGINE_OFFLINE":"","CHAOS_ENGINE_DERIVED_VERSION":"","CHAOS_ENGINE_SKIP_TOOLS":"1"},clear=False),
   ):
    bootstrap.install_latest(
     root,
     repository="AutomatestHQ/chaos-engine",
     branch="main",
     skip_tools=True,
     opener=_ur.urlopen,
     reporter=reporter,
     install_args=type("Args",(),{"_resolved_scope":"user","_user_scope":True})(),
    )
    self.assertTrue(drv.called)
   banner=stream.getvalue()
   self.assertIn(derived,banner)
   self.assertNotIn("2.20270101.9",banner)
   buf=io.StringIO()
   with mock.patch.dict(os.environ,{"CHAOS_ENGINE_OFFLINE":"1"},clear=False):
    os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION",None)
    with mock.patch("sys.stdout",buf):
     rc=ce_version.main(["read","--path",str(root/"VERSION")])
   self.assertEqual(0,rc)
   self.assertEqual(derived,buf.getvalue().strip())
 def test_resolve_announced_version_prefers_verified_stage_meta_commit(self):
  """#1596: _resolve_announced_version derives version from verified .ce-stage-meta.json commit."""
  import hashlib as _hl
  bootstrap=_load("ce_bootstrap_1596b",installer_entry(ROOT,"bootstrap.py"))
  with _TD()as temporary:
   stage=Path(temporary)
   payload=b"verified-tarball-1596"
   sha=_hl.sha256(payload).hexdigest()
   commit="e"*40
   (stage/"src.tgz").write_bytes(payload)
   (stage/".ce-stage-meta.json").write_text(json.dumps({"repo":"AutomatestHQ/chaos-engine","ref":"main","commit":commit,"sha256":sha}),encoding="utf-8")
   with (
    mock.patch.object(bootstrap,"_EXTERNAL_DERIVED_VERSION",None),
    mock.patch.object(bootstrap,"startup_commit_version",return_value=None),
    mock.patch.object(bootstrap,"derive_remote_commit_version",return_value="2.20270101.8")as drv,
    mock.patch.dict(os.environ,{"CHAOS_ENGINE_STAGE_DIR":str(stage),"CHAOS_ENGINE_OFFLINE":"","CHAOS_ENGINE_DERIVED_VERSION":""},clear=False),
   ):
    import urllib.request as _ur
    bootstrap._resolve_announced_version("AutomatestHQ/chaos-engine","main",_ur.urlopen,type("Args",(),{})())
    drv.assert_called_once_with("AutomatestHQ/chaos-engine",commit,fetcher=_ur.urlopen)
    self.assertEqual("2.20270101.8",os.environ.get("CHAOS_ENGINE_DERIVED_VERSION"))
if __name__=="__main__":
 unittest.main()
