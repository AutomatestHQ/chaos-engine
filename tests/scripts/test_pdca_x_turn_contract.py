"""Contract checks for X-turn PDCA loop."""
import json,re,sys
from pathlib import Path
R=Path(__file__).resolve().parents[2]
if str(R) not in sys.path:sys.path.insert(0,str(R))
from runtime.repo_layout import manifest_path as mp,references_root as rr,skills_root as sr  # noqa: E402
U,T="delivery-cycle.md#x-turn-pdca-loop","X-turn PDCA loop"
Q=("1. **P (Plan):**","2. **D+C (Do + Check):**","3. **A (Act):**","4. **Loop:**","unlimited delegation to `implementer` subagents","(under `--orchestrated` and delegation-ladder receipt rules)","strictly disjoint file sets","one consolidated mega PR** where applicable","max 2 per PR","never parallel","never arm `gh pr merge --auto`","gh pr merge --merge","no strategy flag and no `-d`","fast-forward primary checkout first","Zero-noise convergence","PDCA cap = 3","Two-Strike replan","capped at 2 sequential rounds","closing keywords")
def _rd(p):return p.read_text("utf-8")
def test_delivery_cycle_defines_x_turn_pdca_loop():
  c=_rd(rr(R)/"delivery-cycle.md");_,m,t=c.partition(f"## {T}\n");assert m;s=t.partition("\n## ")[0]
  o=c.partition("## Order\n")[2].partition("\n## ")[0];assert "one consolidated mega PR** where applicable" in next(l for l in o.splitlines() if l.startswith("2. "))
  b=next(l for l in c.splitlines() if l.startswith("- **Consolidated implementation batch:**"));assert "deliver it in one consolidated mega PR where applicable" in b
  for q in Q:assert q in s,q
  hs=list(re.finditer(r"gh\s+pr\s+merge\s+--auto",c,re.I));assert hs
  for h in hs:
    ls=c.rfind("\n",0,h.start())+1
    assert re.search(r"\b(?:never\s+arm|do\s+not\s+arm|no)\s+`?$",c[ls:h.start()],re.I),c[ls:h.end()+20]
def test_x_turn_pdca_cross_references_and_glossary():
  d=rr(R);cl=_rd(d/"design-review-video-checklist.md");assert U in cl;assert "`Cap: 3`" in cl
  sb=(sr(R)/"chaos-engine/SKILL.md").read_bytes();sk=sb.decode();assert U in sk
  for i in("one consolidated mega PR per cycle where applicable","PDCA cap is 3","Learning Session","Two-Strike","blocking: unverifiable"):assert i in sk,i
  ov=_rd(R/"docs/guides/overview.md");assert len(sb)<=2544;assert f"../../harness/references/{U}" in ov;assert "one consolidated mega PR where applicable" in ov
  bid={x["id"]:x for x in json.loads(_rd(d/"keywords.json"))["keywords"]};assert "x-turn-pdca-loop" in bid
  e=bid["x-turn-pdca-loop"]
  assert e["phrases"]==[T,"consecutive PDCA turns"]
  assert e["kind"]=="ritual";assert e["scope"]=="status";assert e["enforced_by"]=="prose";assert e["prose_refs"]==[f"references/{U}"]
  kr=[l for l in _rd(R/"docs/reference/keywords.md").splitlines() if T in l]
  assert kr and any(U in l for l in kr);assert T in _rd(R/"docs/agents/reference.md")
def test_bot_entry_and_always_loaded_budget_preserved():
  assert json.loads(_rd(mp(R,"always-loaded-budget.json")))["bytes"]==7083
  assert T not in _rd(rr(R)/"bot-entry.md")
