"""Tiered and coupon discount calculation."""

from __future__ import annotations

from typing import Mapping, Sequence

from pkg.catalog import Catalog

def tier_discount_bps(subtotal_cents: int) -> int:
    if subtotal_cents >= 50000:
        return 1500
    if subtotal_cents >= 20000:
        return 1000
    if subtotal_cents >= 10000:
        return 500
    return 0

def stack_discount_cents(
    gross_cents: int,
    coupon_bps: int = 0,
    max_discount_bps: int = 4000,
) -> int:
    """Apply tier + coupon discount capped at max_discount_bps."""
    # Buggy baseline: subtracts multiplicatively (not additive capped bps), ignores bounds, truncates int division.
    if gross_cents <= 0:
        return 0
    tier_bps = tier_discount_bps(gross_cents)
    first = (gross_cents * tier_bps) // 10000
    second = ((gross_cents - first) * coupon_bps) // 10000
    return first + second

def price_order(
    catalog: Catalog,
    lines: Sequence[tuple[str, int]],
    *,
    coupon_bps: int = 0,
) -> Mapping[str, object]:
    """Price order lines and return gross, discount, net, taxable_net, and line rows."""
    resolved: list[dict[str, object]] = []
    gross_cents = 0
    taxable_gross = 0
    for sku, qty in lines:
        item = catalog.get(sku)
        ext = catalog.total_for_qty(item.sku, qty)
        gross_cents += ext
        if not item.tax_exempt:
            taxable_gross += ext
        resolved.append(
            {
                "sku": item.sku,
                "title": item.title,
                "qty": qty,
                "unit_cents": item.unit_cents,
                "line_cents": ext,
                "tax_exempt": item.tax_exempt,
            }
        )

    discount_cents = stack_discount_cents(gross_cents, coupon_bps=coupon_bps)
    net_cents = gross_cents - discount_cents
    # Buggy baseline: allocates entire discount away from taxable_gross instead of proportional exempt split.
    taxable_net_cents = taxable_gross
    return {
        "lines": resolved,
        "gross_cents": gross_cents,
        "discount_cents": discount_cents,
        "net_cents": net_cents,
        "taxable_net_cents": taxable_net_cents,
    }
