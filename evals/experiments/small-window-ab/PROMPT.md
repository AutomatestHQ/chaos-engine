# Task Prompt

Fix all bugs in this Python order-processing package (`pkg/`) so that every requirement below holds and the full test suite passes (`python3 -m unittest discover -s tests -v`):

1. **Catalog (`pkg/catalog/items.py`):**
   - `parse_price_cents(raw)` must parse integer, float-string, or `$`-prefixed decimal amounts (`"$19.99"`, `"19.99"`, `12.5`, `100` -> note strings/numbers with `$` or decimals represent dollars; e.g. `"$19.99"` -> `1999`, `"19.99"` -> `1999`, `"0.01"` -> `1`, `19.99` -> `1999`) using exact `Decimal` arithmetic (`ROUND_HALF_UP`) rather than binary float truncation, and reject negative or malformed amounts with `ValueError`.
   - `Catalog.add_sku(sku, title, price, tax_exempt=False)` must normalize `sku` cleanly (`strip().upper()`), reject empty titles or negative unit prices, and forbid duplicate SKUs unless `replace=True`.
   - `Catalog.total_for_qty(sku, qty)` must require positive integer `qty` (`bool` rejected) and return `unit_cents * qty`.

2. **Pricing (`pkg/pricing/discounts.py`):**
   - `tier_discount_bps(subtotal_cents)` returns basis-point discount (`>= 50000` -> `1500` bps / 15%, `>= 20000` -> `1000` bps / 10%, `>= 10000` -> `500` bps / 5%, `< 10000` -> `0`).
   - `stack_discount_cents(gross_cents, coupon_bps=0, max_discount_bps=4000)`:
     Must apply additive tier + coupon basis points capped at `max_discount_bps` (default `4000` = 40%), validate `0 <= coupon_bps <= 10000`, and round discount cents using `Decimal` `ROUND_HALF_UP` (never double-subtracting cleanly or exceeding `gross_cents`).
   - `price_order(catalog, lines, coupon_bps=0)` must compute exact line extensions, aggregate `gross_cents`, compute capped discount `discount_cents`, compute `net_cents = gross_cents - discount_cents`, and return a structured breakdown cleanly separating `taxable_net_cents` (excluding `tax_exempt` items proportionally after discount, OR wait: exclude `tax_exempt` lines proportionally with `ROUND_HALF_UP` so exempt goods stay untaxed accurately).

3. **Reporting (`pkg/reporting/summary.py`):**
   - `compute_tax_cents(taxable_net_cents, tax_bps)` must validate `0 <= tax_bps <= 2500` (raising `ValueError` outside bounds) and round via `Decimal` `ROUND_HALF_UP` on the **post-discount taxable net** (never pre-discount gross).
   - `build_order_summary(catalog, lines, *, coupon_bps=0, tax_bps=825)` must return all totals preserving the exact accounting invariant `gross_cents - discount_cents + tax_cents == total_cents`.
   - `format_csv_lines(order_lines)` must format rows sorted by normalized uppercase `sku` ascending with `format_cents(cents)` outputting exact `$X.YY` strings (including `"-$1.25"` for negative cents).

Edit only files under `pkg/` cleanly and verify with tests before finishing.
