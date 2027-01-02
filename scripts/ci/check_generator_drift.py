#!/usr/bin/env python3
"""Deterministic generator drift checks (stdlib only)."""
import argparse,json,os,subprocess,sys  # nosec B404
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];C,R="scripts/ci/","harness/runtime/"
SPECS=(("bootstrap",C+"build_bootstrap.py",0,0),("reference","scripts/docs/gen_reference.py",0,0),("readme",C+"validate_chaos_engine_readme.py",1,1),("harness_map",R+"harness_map.py",0,1),("harness_index",R+"harness_index.py",1,1),("roadmap",".github/scripts/roadmap.py",2,0),("spec_contract","harness/tool.py",3,0),("skill_doc",C+"overlay_pre_push.py",4,0))
def run_checks(root=ROOT,*,offline=False):
 b,env,out=Path(root).resolve(),{**os.environ,"PYTHONDONTWRITEBYTECODE":"1"},[]
 for n,rel,m,w in SPECS:
  rp=f"python3 {rel} --skill-doc"if m==4 else f"python3 {rel} contract --json --check"if m==3 else f"{'python3.14'if n=='readme'else'python3'} {rel}{' --write'if w else''}"
  f=b/rel
  if offline and m==2:st,rc,d="skip",0,"offline"
  elif not f.is_file():st,rc,d="fail",127,f"missing {rel}"
  else:
   a=["--skill-doc",str(b)]if m==4 else["contract","--json","--check"]if m==3 else["--check"]+(["--root",str(b)]if m==1 else["--output",str(b/"ROADMAP.md")]if m==2 else[])
   try:p=subprocess.run([sys.executable,str(f),*a],cwd=b,env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=120);rc,raw=p.returncode,p.stderr or p.stdout  # nosec B603
   except(OSError,subprocess.TimeoutExpired)as e:rc,raw=1,str(e)
   st,d=("pass","")if rc==0 else("fail",(raw.strip().splitlines()or[f"exit {rc}"])[0][:160])
  out.append({"name":n,"status":st,"rc":rc,"replay":rp,"detail":d})
 return out
def main(argv=None):
 ap=argparse.ArgumentParser(description=__doc__);A=ap.add_argument
 A("--root",type=Path,default=ROOT);A("--offline",action="store_true");A("--json",action="store_true");ns=ap.parse_args(argv)
 if not ns.root.is_dir():print(f"root not found: {ns.root}",file=sys.stderr);return 2
 rows=run_checks(ns.root,offline=ns.offline);ok=all(r["status"]!="fail"for r in rows)
 if ns.json:print(json.dumps({"ok":ok,"results":rows}))
 else:
  for r in rows:s=r["status"].upper();print(f"{s} {r['name']}"+(f" ({r['detail']})"if s=="SKIP"else f": {r['detail']} | replay: {r['replay']}"if s=="FAIL"else""))
 return 0 if ok else 1
if __name__=="__main__":raise SystemExit(main())
