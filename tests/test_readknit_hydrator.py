import sys,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"harness/skills/explore/scripts"))
import readknit_hydrator as h
class T(unittest.TestCase):
 def test_all(s):
  ok=h.is_safe_crawl_url("https://d.t/a","/b")
  assert isinstance(ok,bool) and ok
  for u in ("https://e.t/x","http://127.0.0.1/a","http://[::1]/a"):assert not h.is_safe_crawl_url("https://d.t/",u)
  for bad_host in ("http://localhost./","http://x.localhost/","http://a.internal/","http://1.in-addr.arpa/","http://2130706433/","http://0x7f000001/","http://127.1/","http://2852039166/","https://@d.t/","http://224.0.0.1/","http://[64:ff9b::127.0.0.1]/"):
   r=h.is_safe_crawl_url(bad_host,"/a");assert isinstance(r,bool) and not r,bad_host
  nav=''.join(('<nav class="sidebar">','<a href="/a"></a>','<a href="/b">B</a>','</nav>'))
  assert [e["title"] for e in h.discover_toc_clusters("https://d.t/",nav)]==["A","B"]
  assert h.plan_incremental_delta([{"url":"1","etag":"a"},{"url":"2","etag":"b"}],{"1":{"etag":"a"}})=={"fetch":["2"],"skip":["1"]}
  assert h.detect_challenge_or_spa(403,{"CF-Mitigated":"1"},"","")=="refuse_challenge" and h.detect_challenge_or_spa(200,{},'<div id="root"></div>',"x")=="escalate_shaft_renderer"
  doc="\n".join((
   '<article><h1>H</h1>',
   '<script >alert(1)</script >',
   '<noscript><img alt="p" src="a.png">',
   '<img alt="x" src="javascript:alert(1)">',
   '<img alt="d" src="data:text/html,hi"></noscript>',
   '<p>Hi, <a href="https://d.t/b#s">B</a>',
   '<a href="javascript:void(0)">J</a></p>',
   '<pre><code class="language-py">x=1</code></pre>',
   '<table><tr><th>K</th></tr>',
   '<tr><td>1</td></tr>',
   '</table></article>',
  ))
  m=h.extract_clean_markdown(doc,"https://d.t/a",{"https://d.t/b":"b"})
  assert "[[b#s]]" in m and "```py" in m and "alert(1)" not in m and "javascript:" not in m and "data:" not in m and h.normalize_search_tokens("py go rs id x")==["py","go","rs","id"]
  t0=time.monotonic();h.extract_clean_markdown("<pre><code>"*4000+"<a>"*4000+"<div>"*4000,"https://d.t/a",{});h.discover_toc_clusters("https://d.t/","<div>"*2000+'<a href="/a">A</a>'+"</div>"*2000);assert time.monotonic()-t0<1.0
  c=h.chunk_markdown_book("# T\n\n#\n\n| K |\n| --- |\n| r1 |\n| r2 |\n\n```py\n1\n```",max_tokens=6,overlap_tokens=4)
  assert c[0]["breadcrumb"]=="T" and any(x["text"].startswith("| K |\n| --- |") for x in c)
  ov1=h.chunk_markdown_book("one two three four five\n\nsix seven eight nine ten",max_tokens=4,overlap_tokens=1)
  assert len(ov1)==2 and "one" not in ov1[1]["text"]
  assert h.classify_brain_arm("Refund","Customer")["arm"]=="product_domain"
  gates=[p["spdx_gate"] for p in h.plan_dependency_hydration([{"ecosystem":"pypi","name":"d","version":"1","spdx":"MIT"},{"ecosystem":"cargo","name":"b","version":"1","spdx":"GPL-3.0"},{"ecosystem":"npm","name":"@org/pkg","version":"1.0.0","spdx":"MIT AND GPL-3.0-only"},{"ecosystem":"golang","name":"github.com/a/b","version":"v1.2.3","spdx":"(GPL-3.0-only)"},{"ecosystem":"maven","name":"g:a","version":"1.0","spdx":"LicenseRef-Proprietary"},{"ecosystem":"pypi","name":"n","version":"1","spdx":None}],"/o",["/c"])]
  assert gates==["allow","reject","reject","reject","reject","quarantine"],gates
  for bad in ({"ecosystem":"pypi","name":"../etc","version":"1"},{"ecosystem":"pypi","name":"a\\b","version":"1"},{"ecosystem":"pypi","name":"/abs","version":"1"},{"ecosystem":"pypi","name":"a\x00b","version":"1"},{"ecosystem":"pypi","name":"a","version":".."},{"ecosystem":"..","name":"a","version":"1"}):
   with s.assertRaises(ValueError):h.plan_dependency_hydration([bad],"/o",["/c"])
  assert h.extract_source_symbols("def run(): pass\nclass App: pass","pypi")==["run","App"]
if __name__=="__main__":unittest.main()
