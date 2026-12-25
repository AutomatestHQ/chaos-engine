import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"harness/skills/explore/scripts"))
import readknit_hydrator as h
class T(unittest.TestCase):
 def test_all(s):
  assert h.is_safe_crawl_url("https://d.t/a","/b")and not h.is_safe_crawl_url("https://d.t/","https://e.t/x")and not h.is_safe_crawl_url("http://127.0.0.1/","/a")and not h.is_safe_crawl_url("http://[::1]/","/a")
  assert[e["title"]for e in h.discover_toc_clusters("https://d.t/",'<nav class="sidebar"><a href="/a"></a><a href="/b">B</a></nav>')]==["A","B"]
  assert h.plan_incremental_delta([{"url":"1","etag":"a"},{"url":"2","etag":"b"}],{"1":{"etag":"a"}})=={"fetch":["2"],"skip":["1"]}
  assert h.detect_challenge_or_spa(403,{"CF-Mitigated":"1"},"","")=="refuse_challenge"and h.detect_challenge_or_spa(200,{},'<div id="root"></div>',"x")=="escalate_shaft_renderer"
  m=h.extract_clean_markdown('<article><h1>H</h1><noscript><img alt="p" src="a.png"></noscript><p>Hi, <a href="https://d.t/b#s">B</a></p><pre><code class="language-py">x=1</code></pre><table><tr><th>K</th></tr><tr><td>1</td></tr></table></article>',"https://d.t/a",{"https://d.t/b":"b"})
  assert"[[b#s]]"in m and"```py"in m and h.normalize_search_tokens("py go rs id x")==["py","go","rs","id"]
  c=h.chunk_markdown_book("# T\n\n| K |\n| --- |\n| r1 |\n| r2 |\n\n```py\n1\n```",max_tokens=6,overlap_tokens=4)
  assert all(x["breadcrumb"]=="T"for x in c)and c[1]["text"].startswith("| K |\n| --- |")
  assert h.classify_brain_arm("Refund","Customer")["arm"]=="product_domain"and[p["spdx_gate"]for p in h.plan_dependency_hydration([{"ecosystem":"pypi","name":"d","version":"1","spdx":"MIT"},{"ecosystem":"cargo","name":"b","version":"1","spdx":"GPL-3.0"}],"/o",["/c"])]==["allow","reject"]
  assert h.extract_source_symbols("def run(): pass\nclass App: pass","pypi")==["run","App"]
if __name__=="__main__":unittest.main()
