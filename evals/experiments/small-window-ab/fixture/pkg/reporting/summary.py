"""Tax calculation, reconciliation summary, and CSV rendering."""

from __future__ import annotations

from typing import Mapping, Sequence

from pkg.catalog import Catalog
from pkg.pricing import price_order

def format_cents(cents: int) -> str:
    # Buggy baseline: misformats negative numbers as "$-1.25" instead of "-$1.25".
    dollars, rem = divmod(cents, 100)
    return f"${dollars}.{rem:02d}"

def compute_tax_cents(taxable_net_cents: int, tax_bps: int) -> int:
    # Buggy baseline: ignores tax_bps range [0, 2500] and truncates via integer division.
    return (taxable_net_cents * tax_bps) // 10000

def build_order_summary(
    catalog: Catalog,
    lines: Sequence[tuple[str, int]],
    *,
    coupon_bps: int = 0,
    tax_bps: int = 825,
) -> dict[str, object]:
    priced = price_order(catalog, lines, coupon_bps=coupon_bps)
    gross = int(priced["gross_cents"])
    discount = int(priced["discount_cents"])
    net = int(priced["net_cents"])
    # Buggy baseline: taxes pre-discount gross instead of post-discount taxable_net_cents!
    tax_cents = compute_tax_cents(gross, tax_bps)
    total_cents = net + tax_cents
    return {
        "lines": list(priced["lines"]),
        "gross_cents": gross,
        "discount_cents": discount,
        "net_cents": net,
        "taxable_net_cents": int(priced["taxable_net_cents"]),
        "tax_cents": tax_cents,
        "total_cents": total_cents,
    }

def format_csv_lines(order_lines: Sequence[Mapping[str, object]]) -> list[str]:
    # Buggy baseline: does not sort by uppercase sku ascending.
    out = ["sku,qty,unit,line_total"]
    for row in order_lines:
        out.append(
            f"{str(row['sku']).upper()},{row['qty']},"
            f"{format_cents(int(row['unit_cents']))},{format_cents(int(row['line_cents']))}"
        )
    return out
