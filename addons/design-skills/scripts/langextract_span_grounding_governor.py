# SPDX-License-Identifier: MIT
import bisect as b, json, math, re, unicodedata as u
from collections.abc import Iterable, Mapping

_A = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ـ": ""})
_T = re.compile(r"(?:\w|[\u064b-\u065f\u0670\u200b-\u200f\u202a-\u202e\ufeff])+|[^\w\s]", re.U)
_BAD_ITER = (str, bytes, bytearray, memoryview, Mapping)


def _prob(v):
  if not isinstance(v, (int, float)) or isinstance(v, bool):
    return False
  try:
    return math.isfinite(v) and 0.0 < v <= 1.0
  except OverflowError:
    return False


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
  n = "".join(c for c in u.normalize("NFKC", s).translate(_A).lower() if u.category(c) not in ("Mn", "Cc", "Cf"))
  return n[:-1] if len(n) > 3 and n.isascii() and n.endswith("s") and not n.endswith("ss") else n


def _tk(s):
  out = []
  for m in _T.finditer(s):
    k = fold_key(m.group(0))
    if k:
      out.append((k, m.start(), m.end()))
  return out


def _lcs(sk, ek, th, md, cap, lo=0, hi=None, blocked=None):
  hi = len(sk) if hi is None else hi
  n, m = hi - lo, len(ek)
  if n <= 0 or m <= 0 or m > 256 or n * m * m > cap:
    return None, 0
  R = range(m + 1)
  d, bt = [[0 if not k else -1 for k in R] for _ in R], {}
  for rel_i, w in enumerate(sk[lo:hi]):
    i = lo + rel_i
    if blocked and blocked[i]:
      d = [[rel_i + 1 if not k else -1 for k in R] for _ in R]
      continue
    x = [[rel_i + 1 if not k else -1 for k in R] for _ in R]
    for j in range(1, m + 1):
      for k in range(1, j + 1):
        x[j][k] = max(d[j][k], x[j - 1][k], d[j - 1][k - 1] if w == ek[j - 1] else -1)
    d = x
    for k in range(1, m + 1):
      if (s := d[m][k]) >= 0 and (k not in bt or rel_i + 1 - s < bt[k][1] - bt[k][0]):
        bt[k] = (lo + s, i + 1)
  min_k = math.ceil(m * th - 1e-12)
  best = next(
    (p for k in range(m, max(1, min_k) - 1, -1) if (p := bt.get(k)) and p[1] > p[0] and k / (p[1] - p[0]) >= md - 1e-12),
    None,
  )
  return best, n * m * m


def align_spans_dp_lcs(src, items, threshold=0.75, min_density=1 / 3, max_ops=25_000_000):
  if not isinstance(src, str) or isinstance(items, _BAD_ITER) or not isinstance(items, Iterable):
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
  blocked = [False] * len(sk)
  for a0, a1 in ex.values():
    for i in range(a0, a1):
      blocked[i] = True
  gr, qr, sq = [], [], set()
  ops_left = max_ops
  prev_end = 0
  for ix, (x, et) in enumerate(ps):
    cl = x.get("class", "entity")
    if not isinstance(cl, str):
      cl = json.dumps(cl, sort_keys=True, default=str)
    attrs = x.get("attributes")
    if ix in ex:
      sp, mk = ex[ix], "match_exact"
      prev_end = max(prev_end, sp[1])
    else:
      nxt_anchor = min((a0 for j, (a0, _) in ex.items() if j > ix), default=len(sk))
      sp, spent = _lcs(sk, et, threshold, min_density, ops_left, lo=prev_end, hi=nxt_anchor, blocked=blocked)
      ops_left = max(0, ops_left - spent)
      mk = "match_fuzzy"
      if sp:
        for i in range(sp[0], sp[1]):
          blocked[i] = True
        prev_end = max(prev_end, sp[1])
    if sp:
      gr.append({"class": cl, "text": x["text"], "char_interval": (st[sp[0]][1], st[sp[1] - 1][2]), "status": mk, "attributes": dict(attrs) if isinstance(attrs, Mapping) else {}})
    elif (qk := (cl, " ".join(et))) not in sq:
      sq.add(qk)
      qr.append({"class": cl, "text": x["text"], "char_interval": None, "status": None})
  return {"grounded": gr, "quarantined": qr}


def validate_fewshot_alignment(exs):
  if isinstance(exs, _BAD_ITER) or not isinstance(exs, Iterable):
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
  return {"static_prefix": f"{r.strip()}\n{json.dumps(exs, ensure_ascii=False, sort_keys=True, allow_nan=False)}\n{sc.strip()}", "dynamic_suffix": f"{lb or ''}\n{ch}"}


def vote_multipass_spans(ps):
  if isinstance(ps, _BAD_ITER) or not isinstance(ps, (list, tuple)) or not ps:
    raise ValueError("passes>=1")
  rk, cs = {"match_exact": 3, "match_fuzzy": 2, "match_lesser": 1}, []
  for pi, p in enumerate(ps):
    if isinstance(p, _BAD_ITER) or not isinstance(p, Iterable):
      raise ValueError("each pass must be iterable")
    for g in p:
      if not isinstance(g, Mapping) or not _span_ok(g.get("char_interval")):
        continue
      x0, x1 = g["char_interval"]
      gc = g.get("class")
      h = None
      for c in cs:
        y0, y1 = c[0][1]["char_interval"]
        cc = c[0][1].get("class")
        v = max(x1, y1) - min(x0, y0)
        if type(cc) is type(gc) and cc == gc and v and max(0, min(x1, y1) - max(x0, y0)) / v >= 0.5:
          h = c
          break
      h.append((pi, g)) if h else cs.append([(pi, g)])
  return sorted(
    [{**max((g for _, g in c), key=lambda x: (rk.get(x.get("status"), 0), x["char_interval"][1] - x["char_interval"][0])), "consensus": round(len({pi for pi, _ in c}) / len(ps), 3)} for c in cs],
    key=lambda x: x["char_interval"],
  )
