# SPDX-License-Identifier: MIT
import bisect as b, json, math, re, unicodedata as u
from collections.abc import Iterable, Mapping

_A = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": ""})
_T = re.compile(r"\w+|[^\w\s]", re.U)


def _prob(v):
  return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0.0 < v <= 1.0


def _span_ok(iv):
  return (
    isinstance(iv, (tuple, list))
    and len(iv) == 2
    and type(iv[0]) is int
    and type(iv[1]) is int
    and 0 <= iv[0] < iv[1]
  )


def fold_key(s):
  if not isinstance(s, str):
    return ""
  n = "".join(c for c in u.normalize("NFKC", s).translate(_A).lower() if u.category(c) != "Mn")
  return n[:-1] if len(n) > 3 and n.isascii() and n.endswith("s") and not n.endswith("ss") else n


def _tk(s):
  return [(k, m.start(), m.end()) for m in _T.finditer(s) if (k := fold_key(m.group(0)))]


def _lcs(sk, ek, th, md, cap):
  n, m = len(sk), len(ek)
  if not (n and m) or m > 256 or n * m * m > cap:
    return None
  R = range(m + 1)
  d, bt = [[0 if not k else -1 for k in R] for _ in R], {}
  for i, w in enumerate(sk):
    x = [[i + 1 if not k else -1 for k in R] for _ in R]
    for j in range(1, m + 1):
      for k in range(1, j + 1):
        x[j][k] = max(d[j][k], x[j - 1][k], d[j - 1][k - 1] if w == ek[j - 1] else -1)
    d = x
    for k in range(1, m + 1):
      if (s := d[m][k]) >= 0 and (k not in bt or i + 1 - s < bt[k][1] - bt[k][0]):
        bt[k] = (s, i + 1)
  return next(
    (p for k in range(m, math.ceil(m * th) - 1, -1) if (p := bt.get(k)) and p[1] > p[0] and k / (p[1] - p[0]) >= md),
    None,
  )


def align_spans_dp_lcs(src, items, threshold=0.75, min_density=1 / 3, max_ops=25_000_000):
  if not isinstance(src, str) or isinstance(items, (str, bytes)) or not isinstance(items, Iterable):
    raise ValueError("invalid src or items")
  if not _prob(threshold) or not _prob(min_density) or type(max_ops) is not int or max_ops <= 0:
    raise ValueError("invalid aligner thresholds")
  st = _tk(src)
  sk = [t[0] for t in st]
  ps = []
  for x in items:
    if not isinstance(x, Mapping):
      continue
    raw = x.get("text")
    if not isinstance(raw, str) or not raw:
      continue
    if not all(c.isspace() or u.category(c) in ("Cc", "Cf") for c in raw) and (e := [t[0] for t in _tk(raw)]):
      ps.append((x, e))
  es, ws, ns, ex = [0], [0], [None], {}
  for ix, (_, et) in enumerate(ps):
    m = len(et)
    hits = [(i + m, ws[q := b.bisect_right(es, i) - 1] + m, (ix, i, i + m, ns[q])) for i in range(len(sk) - m + 1) if sk[i : i + m] == et]
    for e, w, d in hits:
      if w > ws[b.bisect_right(es, e) - 1]:
        p = b.bisect_left(es, e)
        if p < len(es) and es[p] == e:
          es[p], ws[p], ns[p] = e, w, d
        else:
          es.insert(p, e); ws.insert(p, w); ns.insert(p, d)
        while p + 1 < len(es) and ws[p + 1] <= w:
          del es[p + 1], ws[p + 1], ns[p + 1]
  c = ns[-1]
  while c:
    ex[c[0]], c = (c[1], c[2]), c[3]
  gr, qr, sq = [], [], set()
  for ix, (x, et) in enumerate(ps):
    cl = x.get("class", "entity")
    attrs = x.get("attributes")
    sp, mk = (ex[ix], "match_exact") if ix in ex else (_lcs(sk, et, threshold, min_density, max_ops), "match_fuzzy")
    if sp:
      gr.append({"class": cl, "text": x["text"], "char_interval": (st[sp[0]][1], st[sp[1] - 1][2]), "status": mk, "attributes": dict(attrs) if isinstance(attrs, Mapping) else {}})
    elif (qk := (cl, " ".join(et))) not in sq:
      sq.add(qk)
      qr.append({"class": cl, "text": x["text"], "char_interval": None, "status": None})
  return {"grounded": gr, "quarantined": qr}


def validate_fewshot_alignment(exs):
  if isinstance(exs, (str, bytes)) or not isinstance(exs, Iterable):
    return {"ok": False, "issues": ["bad_examples"]}
  bad = []
  for i, x in enumerate(exs):
    if not isinstance(x, Mapping) or not isinstance(x.get("text"), str) or not isinstance(x.get("extractions"), (list, tuple)):
      bad.append(i)
      continue
    r = align_spans_dp_lcs(x["text"], x["extractions"])
    if len(r["grounded"]) != len(x["extractions"]) or any(g["status"] != "match_exact" for g in r["grounded"]):
      bad.append(i)
  return {"ok": not bad, "issues": bad}


def build_prefix_cached_prompt(r, exs, sc, ch, lb=""):
  if not (isinstance(r, str) and isinstance(sc, str) and isinstance(ch, str)) or (lb is not None and not isinstance(lb, str)):
    raise ValueError("prompt parts must be strings")
  return {"static_prefix": f"{r.strip()}\n{json.dumps(exs, ensure_ascii=False, sort_keys=True)}\n{sc.strip()}", "dynamic_suffix": f"{lb or ''}\n{ch}"}


def vote_multipass_spans(ps):
  if isinstance(ps, (str, bytes)) or not isinstance(ps, (list, tuple)) or not ps:
    raise ValueError("passes>=1")
  rk, cs = {"match_exact": 3, "match_fuzzy": 2, "match_lesser": 1}, []
  for p in ps:
    if isinstance(p, (str, bytes)) or not isinstance(p, Iterable):
      raise ValueError("each pass must be iterable")
    for g in p:
      if not isinstance(g, Mapping) or not _span_ok(g.get("char_interval")):
        continue
      x0, x1 = g["char_interval"]
      h = None
      for c in cs:
        y0, y1 = c[0]["char_interval"]
        v = max(x1, y1) - min(x0, y0)
        if c[0].get("class") == g.get("class") and v and max(0, min(x1, y1) - max(x0, y0)) / v >= 0.5:
          h = c
          break
      h.append(g) if h else cs.append([g])
  return sorted(
    [{**max(c, key=lambda x: (rk.get(x.get("status"), 0), x["char_interval"][1] - x["char_interval"][0])), "consensus": round(len(c) / len(ps), 3)} for c in cs],
    key=lambda x: x["char_interval"],
  )
