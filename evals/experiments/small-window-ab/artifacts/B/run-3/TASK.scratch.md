# Scratchpad: exp-b-3
Goal: Fix parse_price_cents, SKU normalization, duplicate guard, and qty validation
Current item: I1: Fix parse_price_cents, SKU normalization, duplicate guard, and qty validation
Next action: (missing: rerun checkpoint with --next "<exact next step>")

## Files touched
- pkg/catalog/items.py
- pkg/pricing/discounts.py
- pkg/reporting/summary.py

## Last Check tail
      from .items import Catalog, SkuItem, parse_price_cents
  ImportError: cannot import name 'SkuItem' from 'pkg.catalog.items' (<WORKDIR>/pkg/catalog/items.py)
  ----------------------------------------------------------------------
  Ran 4 tests in 0.000s
  FAILED (errors=4)
