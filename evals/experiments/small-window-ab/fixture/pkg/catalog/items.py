"""Catalog storage and exact price parsing."""

from __future__ import annotations

from dataclasses import dataclass

@dataclass(frozen=True)
class SkuItem:
    sku: str
    title: str
    unit_cents: int
    tax_exempt: bool = False

def parse_price_cents(raw: object) -> int:
    """Parse dollar amount into integer cents."""
    # Buggy baseline: uses float multiplication which truncates e.g. 19.99 -> 1998,
    # strips '$' naively, and allows negative inputs.
    if isinstance(raw, bool) or raw is None:
        raise ValueError("price is required")
    text = str(raw).strip().lstrip("$")
    val = float(text)
    return int(val * 100)

class Catalog:
    def __init__(self) -> None:
        self._items: dict[str, SkuItem] = {}

    def add_sku(
        self,
        sku: str,
        title: str,
        price: object,
        *,
        tax_exempt: bool = False,
        replace: bool = False,
    ) -> SkuItem:
        # Buggy baseline: skips uppercase normalization, empty-title check, and duplicate guard.
        key = str(sku).strip()
        cents = parse_price_cents(price)
        item = SkuItem(sku=key, title=title, unit_cents=cents, tax_exempt=tax_exempt)
        self._items[key] = item
        return item

    def get(self, sku: str) -> SkuItem:
        key = str(sku).strip().upper()
        if key not in self._items:
            raise KeyError(f"unknown SKU: {sku!r}")
        return self._items[key]

    def total_for_qty(self, sku: str, qty: int) -> int:
        # Buggy baseline: accepts bool/non-positive qty.
        item = self.get(sku)
        return item.unit_cents * int(qty)
