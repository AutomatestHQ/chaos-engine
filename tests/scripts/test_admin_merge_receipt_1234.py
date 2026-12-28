"""#1234: fail-closed gh pr merge strategy & auditable --admin receipt checks."""
from __future__ import annotations
from tests.support import ROOT, _TD, hooks_root, load_mod as _load, _mk
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
RECEIPT=_load("ce_admin_receipt_1234",hooks_root(ROOT)/"guard_policies"/"admin_receipt.py")
GUARD=_load("ce_guard_admin_1234",hooks_root(ROOT)/"guard.py")
REPO="AutomatestHQ/chaos-engine"
ISSUE_URL=f"https://github.com/{REPO}/issues/1235"
ADM="gh pr merge 1234 --merge --admin"
M_R=f"gh pr merge 1234 -R {REPO} --merge --admin"
def _valid_doc(**overrides):
 return{"repo":REPO,"pr_number":1234,"review_rounds":2,"ci_rounds":2,"p1_failures":0,"followup_issues":[ISSUE_URL],**overrides}
def _ok_verifier(owner:str,name:str,number:int,url:str):return True,""
def _bad_verifier(owner:str,name:str,number:int,url:str):return False,f"followup issue unreachable: {url}."
def _write_receipt(root:Path,payload:object,*,rel:str=".chaos-engine-state/admin-merge-receipt.json")->Path:
 path=root/rel
 _mk(path.parent)
 raw=payload if isinstance(payload,bytes)else(payload if isinstance(payload,str)else json.dumps(payload)).encode("utf-8")
 path.write_bytes(raw)
 return path
class AdminReceiptPolicy1234Test(unittest.TestCase):
 def _check(self,cmd:str,cwd:Path,**kw)->str:
  kw.setdefault("issue_verifier",_ok_verifier)
  kw.setdefault("repo_resolver",lambda _p:REPO)
  return RECEIPT.admin_merge_block((cmd,),cwd,**kw)
 def test_allowed_merge_and_non_merge_commands(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   for cmd in(
"gh pr merge 1234 --merge","gh pr merge 1234","gh pr merge 1234 --squash=false --rebase=0 --admin=false",
"gh pr merge 1234 --body '--squash --rebase --admin'","gh pr merge -- -s --admin","gh pr view 1234 --json body",
'git commit -m "document gh pr merge --admin"','echo "gh pr merge 1234 --squash"',
):
    with self.subTest(cmd=cmd):self.assertEqual("",self._check(cmd,root))
 def test_valid_receipt_allows_admin_variants(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc(repo=REPO.lower(),review_rounds=1,ci_rounds=3))
   for cmd in(
ADM,"gh pr merge 1234 --admin","gh pr merge 1234 --admin=true --merge",M_R,f"gh -R {REPO} pr merge 1234 --merge --admin",
f"gh pr merge https://github.com/{REPO}/pull/1234 --merge --admin",f'cd "{root}" && {ADM}',
f"{ADM} >/dev/null",f"{ADM} --body 'a > b'",f"gh.exe {ADM[3:]}",f"env {ADM}",
):
    with self.subTest(cmd=cmd):self.assertEqual("",self._check(cmd,root))
   custom=_write_receipt(root,_valid_doc(),rel="custom.json")
   self.assertEqual("",self._check(f'CHAOS_ENGINE_ADMIN_RECEIPT="{custom}" {ADM}',root))
 def test_squash_and_rebase_always_denied_even_with_valid_receipt(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc())
   for cmd in(
"gh pr merge 1234 --squash","gh pr merge 1234 --squash=true","gh pr merge 1234 -s","gh pr merge 1234 -ds",
"gh pr merge 1234 --squash --admin","gh pr merge 1234 --rebase","gh pr merge 1234 --rebase=1","gh pr merge 1234 -r",
"gh pr merge 1234 -dr","gh pr merge 1234 --rebase --admin","gh.exe pr merge 1234 --squash",'bash -c "gh pr merge 1234 --rebase"',
):
    with self.subTest(cmd=cmd):self.assertIn("forbidden",self._check(cmd,root))
 def test_unreceipted_admin_and_wrappers_denied(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   for cmd in(
"gh pr merge 1234 --admin",ADM,"gh pr merge 1234 --admin=1","gh.exe pr merge 1234 --admin",
"env gh pr merge 1234 --admin",'env -S "gh pr merge 1234 --admin"','bash -c "gh pr merge 1234 --admin"','eval "gh pr merge 1234 --admin"',
):
    with self.subTest(cmd=cmd):self.assertIn("receipt",self._check(cmd,root))
 def test_malformed_and_invalid_receipt_payloads_fail_closed(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   for idx,raw in enumerate((b"{not json",b"[]",b"",b'{"repo":"a/b","p1_failures":1,"p1_failures":0}',b'{"repo":"a/b","review_rounds":NaN}',b"\xff\xfe",b" "*(RECEIPT.MAX_RECEIPT_BYTES+1))):
    with self.subTest(idx=idx):
     _write_receipt(root,raw)
     self.assertNotEqual("",self._check(ADM,root))
   base=_valid_doc()
   bad_docs=[{k:v for k,v in base.items()if k!=drop}for drop in("repo","review_rounds","ci_rounds","p1_failures","followup_issues")]
   bad_docs+=[
_valid_doc(review_rounds=0),_valid_doc(review_rounds=3),_valid_doc(review_rounds=True),_valid_doc(ci_rounds=1),_valid_doc(ci_rounds=2.0),
_valid_doc(p1_failures=1),_valid_doc(p1_failures=False),_valid_doc(pr_number=999),_valid_doc(pr_number=True),_valid_doc(repo="other/repo"),
_valid_doc(followup_issues=[]),_valid_doc(followup_issues=ISSUE_URL),
*[_valid_doc(followup_issues=[u])for u in(
f"http://github.com/{REPO}/issues/1235",f"file://github.com/{REPO}/issues/1235",f"https://github.com.evil.test/{REPO}/issues/1235",
f"https://user@github.com/{REPO}/issues/1235",f"https://github.com:8443/{REPO}/issues/1235",f"https://github.com/{REPO}/issues/1235?x=1",
f"https://github.com/{REPO}/pull/1235","https://github.com/other/repo/issues/1235",f"https://github.com/{REPO}/issues/01",
)],
]
   for doc in bad_docs:
    with self.subTest(doc=doc):
     _write_receipt(root,doc)
     self.assertNotEqual("",self._check(ADM,root))
 def test_unreachable_and_gh_issue_verification_fail_closed(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc())
   self.assertIn("unreachable",self._check(ADM,root,issue_verifier=_bad_verifier))
   def _boom(*_a):raise RuntimeError("boom")
   self.assertIn("failed",self._check(ADM,root,issue_verifier=_boom))
   lbl=[{"name":"ci-followup"}]
   responses=[
(1,"","404"),(0,"{bad",""),
(0,json.dumps({"state":"open","pull_request":{},"labels":lbl}),""),
(0,json.dumps({"state":"closed","labels":lbl}),""),
(0,json.dumps({"state":"open","labels":[{"name":"bug"}]}),""),
]
   for rc,out,err in responses:
    with self.subTest(rc=rc,out=out),mock.patch("shutil.which",return_value="/usr/bin/gh"),mock.patch.object(RECEIPT.subprocess,"run",return_value=subprocess.CompletedProcess(["gh"],rc,out,err)):
     self.assertFalse(RECEIPT._verify_issue_gh("AutomatestHQ","chaos-engine",1235,ISSUE_URL)[0])
   ok_done=subprocess.CompletedProcess(["gh"],0,json.dumps({"state":"open","labels":lbl}),"")
   with mock.patch("shutil.which",return_value="/usr/bin/gh"),mock.patch.object(RECEIPT.subprocess,"run",return_value=ok_done):
    ok,detail=RECEIPT._verify_issue_gh("AutomatestHQ","chaos-engine",1235,ISSUE_URL)
    self.assertTrue(ok)
    self.assertEqual("",detail)
   with mock.patch("shutil.which",return_value=None):
    self.assertFalse(RECEIPT._verify_issue_gh("AutomatestHQ","chaos-engine",1235,ISSUE_URL)[0])
 def test_symlink_receipt_and_symlink_dir_fail_closed(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   real=_write_receipt(root,_valid_doc(),rel="real.json")
   sdir=root/".chaos-engine-state"
   sdir.mkdir()
   link=sdir/RECEIPT.ADMIN_RECEIPT_FILENAME
   try:link.symlink_to(real)
   except(OSError,NotImplementedError):self.skipTest("symlinks unavailable on this platform")
   self.assertIn("symlink",self._check(ADM,root))
   link.unlink()
   sdir.rmdir()
   alt=root/"alt_state"
   _write_receipt(alt,_valid_doc(),rel=RECEIPT.ADMIN_RECEIPT_FILENAME)
   sdir.symlink_to(alt)
   self.assertIn("symlink",self._check(ADM,root))
 def test_shell_injection_and_repo_mismatch_fail_closed(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc())
   for cmd in(
f"{ADM} $(echo hi)",f"{ADM} `id`",f"{ADM} <(cat x)",f"{ADM}; echo done",f"{ADM} && echo done",f"{ADM} | cat",
'env -S "gh pr merge 1234 --admin; id"',f"{ADM} > out.txt",f'{ADM} "unclosed',f"{ADM}\x00",
f"{ADM} --repo other/repo",f"gh pr merge https://github.com/other/repo/pull/1234 --repo {REPO} --merge --admin",
f"gh pr merge http://github.com/{REPO}/pull/1234 --merge --admin",f'CHAOS_ENGINE_ADMIN_RECEIPT="/tmp/a;id" {ADM}',
):
    with self.subTest(cmd=cmd):self.assertNotEqual("",self._check(cmd,root))
   self.assertNotEqual("",self._check(ADM,root,repo_resolver=lambda _p:""))
 def test_explicit_env_receipt_does_not_fallback(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc())
   missing=root/"missing.json"
   with mock.patch.dict(os.environ,{RECEIPT.RECEIPT_ENV_VAR:str(missing)},clear=False):
    self.assertIn("missing.json",self._check(ADM,root))
 def test_guard_wiring_and_missing_policy_fail_closed(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   self.assertIn("forbidden",GUARD._operation_boundary_block(("gh pr merge 1234 --squash",),root))
   self.assertIn("forbidden",GUARD._operation_boundary_block(("gh pr merge 1234 --rebase",),root))
   self.assertNotEqual("",GUARD._operation_boundary_block((ADM,),root))
   copy_dir=root/"hooks_copy"
   shutil.copytree(hooks_root(ROOT),copy_dir,ignore=shutil.ignore_patterns("__pycache__"))
   (copy_dir/"guard_policies"/"admin_receipt.py").unlink()
   copied_guard=_load("ce_guard_missing_policy_1234",copy_dir/"guard.py")
   self.assertIn("missing",copied_guard._operation_boundary_block(("gh pr merge 1234 --admin",),root))
   self.assertEqual("",copied_guard._operation_boundary_block(("git status",),root))
 def test_verified_admin_receipt_allows_blocked_and_non_p1_ci_but_keeps_threads_closed(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc())
   fb={"mergeStateStatus":"BLOCKED","unresolved":0,"checks":[{"name":"lint","conclusion":"FAILURE","isRequired":True}]}
   ok_done=subprocess.CompletedProcess(["gh"],0,json.dumps({"state":"open","labels":[{"name":"ci-followup"}]}),"")
   fn=GUARD.merge_before_ready_reason
   def _p(ov=None):return lambda*_a,**_k:fb if ov is None else{**fb,**ov}
   with mock.patch("shutil.which",return_value="/usr/bin/gh"),mock.patch("subprocess.run",return_value=ok_done):
    self.assertEqual("",fn(M_R,probe=_p(),cwd=root))
    self.assertIn("open",fn(M_R,probe=_p({"unresolved":1}),cwd=root))
    self.assertIn("DRAFT",fn(M_R,probe=_p({"mergeStateStatus":"DRAFT"}),cwd=root))
    self.assertIn("DIRTY",fn(M_R,probe=_p({"mergeStateStatus":"DIRTY"}),cwd=root))
    self.assertIn("bot",fn(M_R,probe=_p({"actionableBotComments":[{"author":"coderabbit","body":"fix"}]}),cwd=root))
    self.assertIn("delete-branch",fn(f"{M_R} -d",probe=_p({"baseHasMergeQueue":True}),cwd=root))
    self.assertNotEqual("",fn(f"gh pr merge 1234 -R {REPO} --squash --admin",probe=_p(),cwd=root))
    self.assertNotEqual("",fn(f"gh pr merge 1234 -R {REPO} --rebase --admin",probe=_p(),cwd=root))
   self.assertEqual("",GUARD.merge_readiness_reason({"mergeStateStatus":"BLOCKED","unresolved":0,"checks":[]},admin_receipt_verified=True))
   self.assertIn("boom",GUARD.merge_readiness_reason({"error":"boom"},admin_receipt_verified=True))
   self.assertIn("open",GUARD.merge_readiness_reason({"mergeStateStatus":"BLOCKED","unresolved":1,"checks":[]},admin_receipt_verified=True))
   (root/".chaos-engine-state"/RECEIPT.ADMIN_RECEIPT_FILENAME).unlink()
   self.assertIn("BLOCKED",fn(M_R,probe=_p(),cwd=root))
 def test_r1_wrapper_and_subshell_bypasses_blocked(self)->None:
  with _TD()as tmp:
   root=Path(tmp)
   _write_receipt(root,_valid_doc())
   ok_v=lambda*_a:(True,"")
   for bad in(
'env --split-string="gh pr merge 123 --squash"',
'env --split-string="gh pr merge 123 --admin"',
'bash -ce "gh pr merge 123 --squash"',
'sh -cx "gh pr merge 123 --admin"',
'nice -n 10 gh pr merge 123 --squash',
'timeout -s KILL 10 gh pr merge 123 --admin',
'timeout 10.5 gh pr merge 123 --squash',
'timeout .5 gh pr merge 123 --admin',
'timeout inf gh pr merge 123 --squash',
'exec -a fake gh pr merge 123 --squash',
'/usr/bin/time -o /dev/null gh pr merge 123 --admin',
'bash -c -e "gh pr merge 123 --admin"',
'bash -c -- "gh pr merge 123 --squash"',
f'bash -c "{M_R}" && echo hi',
f'bash -c "{M_R}" > /tmp/leak',
):
    self.assertNotEqual("",RECEIPT.admin_merge_block((bad,),cwd=root,issue_verifier=ok_v,repo_resolver=lambda _p:REPO),bad)
 def test_admin_merge_receipt_cli_validates_and_writes_0600(self)->None:
  cli=_load("ce_admin_receipt_cli_1405",hooks_root(ROOT)/"guard_policies"/"admin_receipt_cli.py")
  with _TD()as tmp:
   root=Path(tmp)
   out=root/".chaos-engine-state"/"admin-merge-receipt.json"
   rc=cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL],cwd=root,issue_verifier=_ok_verifier)
   self.assertEqual(0,rc)
   self.assertTrue(out.is_file())
   if os.name!="nt":self.assertEqual(0o600,out.stat().st_mode&0o777)
   self.assertEqual("",RECEIPT.validate_admin_receipt_file(out,target_repo=REPO,target_pr=1234,issue_verifier=_ok_verifier))
   bad_rc=cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","1","--followup-issue",ISSUE_URL],cwd=root,issue_verifier=_ok_verifier)
   self.assertEqual(2,bad_rc)
   unverified_rc=cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL],cwd=root,issue_verifier=_bad_verifier)
   self.assertEqual(2,unverified_rc)
   sym_dir=root/"sym";sym_dir.mkdir()
   sym=sym_dir/"admin-merge-receipt.json";sym.symlink_to(out)
   self.assertEqual(2,cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL,"--out",str(sym)],cwd=root,issue_verifier=_ok_verifier))
   sym_anc=root/"sym_anc";sym_anc.symlink_to(sym_dir)
   self.assertEqual(2,cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL,"--out",str(sym_anc/"sub"/"admin-merge-receipt.json")],cwd=root,issue_verifier=_ok_verifier))
   self.assertEqual(2,cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL,"--out",str(sym_anc/".."/"escape"/"admin-merge-receipt.json")],cwd=root,issue_verifier=_ok_verifier))
   file_parent=root/"not_a_dir";file_parent.write_text("x",encoding="utf-8")
   self.assertEqual(2,cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL,"--out",str(file_parent/"admin-merge-receipt.json")],cwd=root,issue_verifier=_ok_verifier))
   self.assertEqual(2,cli.main(["--repo",REPO,"--pr-number","1234","--review-rounds","2","--ci-rounds","2","--p1-failures","0","--followup-issue",ISSUE_URL,"--out",""],cwd=root,issue_verifier=_ok_verifier))
   tool=_load("ce_tool_1405",ROOT/"harness"/"tool.py")
   self.assertEqual("hooks/guard_policies/admin_receipt_cli.py",tool.SCRIPT_TOOLS["admin-merge-receipt"])
if __name__=="__main__":unittest.main()
