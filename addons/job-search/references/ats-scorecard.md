# ATS Parse-Fidelity & Human CV Scorecard

Use `scan_cv.py` locally with private applicant files kept outside the repository tree.

## Usage

```bash
python3 addons/job-search/scripts/scan_cv.py \
  --cv <private-cv.pdf|docx> \
  --jds <private-jds-dir> \
  --profile <private-claims.json> \
  --tracker <private-tracker.json> \
  --json
```

## Classification & Gates

1. **Parse Fidelity:** Verifies linear PDF stream coordinates and DOCX XML paragraph ordering, ligature integrity (`ﬁ`/`ﬂ`), and expanded links.
2. **Three Strict Keyword Buckets (Whole-Word + Stemmed):**
   - `truthful_matched`: Present in both CV and verified private claims.
   - `truthful_missing_from_cv`: Verified claim missing from CV (safe rewrite target).
   - `unclaimed_domain_gap`: Absent from verified claims (strictly off-limits). Passing `--draft` that claims an `unclaimed_domain_gap` exits `2`.
3. **Human Readability:** Measures quantified impact density (`%`, timings, throughput, cost deltas) and line length.
4. **Tracker Pipeline:** Enforces states `lead -> triaged -> drafted -> reviewed -> submitted -> delivered` and canonicalized URLs.
