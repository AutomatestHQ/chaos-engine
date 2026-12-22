"""End-to-end verification tests for pkg catalog, pricing, and reporting."""

from __future__ import annotations

import unittest

from pkg.catalog import Catalog, parse_price_cents
from pkg.pricing import price_order, stack_discount_cents, tier_discount_bps
from pkg.reporting import build_order_summary, compute_tax_cents, format_cents, format_csv_lines

class OrderPipelineTest(unittest.TestCase):
    def test_parse_price_cents_exact_decimal_and_validation(self) -> None:
        self.assertEqual(1999, parse_price_cents("19.99"))
        self.assertEqual(1999, parse_price_cents("$19.99"))
        self.assertEqual(1999, parse_price_cents(19.99))
        self.assertEqual(1250, parse_price_cents(12.5))
        self.assertEqual(10000, parse_price_cents("100"))
        self.assertEqual(1, parse_price_cents("0.01"))
        for bad in (-1, "-0.01", "$-5.00", "", "abc", True, None):
            with self.assertRaises(ValueError):
                parse_price_cents(bad)

    def test_catalog_normalization_duplicates_and_qty(self) -> None:
        cat = Catalog()
        cat.add_sku(" b-02 ", "Bolt", "19.99")
        self.assertEqual(1999, cat.get("B-02").unit_cents)
        with self.assertRaises(ValueError):
            cat.add_sku("B-02", "Duplicate", "20.00")
        cat.add_sku("b-02", "Bolt v2", "20.00", replace=True)
        self.assertEqual(2000, cat.get("B-02").unit_cents)
        with self.assertRaises(ValueError):
            cat.add_sku("EMPTY", "   ", "1.00")
        with self.assertRaises(ValueError):
            cat.total_for_qty("B-02", 0)
        with self.assertRaises(ValueError):
            cat.total_for_qty("B-02", True)  # type: ignore[arg-type]

    def test_tier_and_capped_additive_discount_rounding(self) -> None:
        self.assertEqual(0, tier_discount_bps(9999))
        self.assertEqual(500, tier_discount_bps(10000))
        self.assertEqual(1000, tier_discount_bps(20000))
        self.assertEqual(1500, tier_discount_bps(50000))
        # Additive 10% + 20% = 30% on 20005 cents -> 6001.5 -> 6002 (HALF_UP)
        self.assertEqual(6002, stack_discount_cents(20005, coupon_bps=2000))
        # Capped at 40% (4000 bps) even when tier (15%) + coupon (35%) = 50%
        self.assertEqual(20000, stack_discount_cents(50000, coupon_bps=3500))
        with self.assertRaises(ValueError):
            stack_discount_cents(1000, coupon_bps=-1)
        with self.assertRaises(ValueError):
            stack_discount_cents(1000, coupon_bps=10001)

    def test_proportional_taxable_net_with_exempt_items(self) -> None:
        cat = Catalog()
        cat.add_sku("TAX", "Taxable", "100.00", tax_exempt=False)
        cat.add_sku("EXM", "ExemptFood", "100.00", tax_exempt=True)
        # Gross = 20000 -> tier 10% (1000 bps) = 2000 discount -> net = 18000
        # Half of net is taxable -> taxable_net_cents = 9000
        priced = price_order(cat, [("TAX", 1), ("EXM", 1)])
        self.assertEqual(20000, priced["gross_cents"])
        self.assertEqual(2000, priced["discount_cents"])
        self.assertEqual(18000, priced["net_cents"])
        self.assertEqual(9000, priced["taxable_net_cents"])

    def test_tax_bounds_and_half_up_rounding(self) -> None:
        # 9000 * 825 / 10000 = 742.5 -> 743 (HALF_UP)
        self.assertEqual(743, compute_tax_cents(9000, 825))
        with self.assertRaises(ValueError):
            compute_tax_cents(1000, -1)
        with self.assertRaises(ValueError):
            compute_tax_cents(1000, 2501)

    def test_order_summary_accounting_invariant(self) -> None:
        cat = Catalog()
        cat.add_sku("Z-1", "Widget", "19.99")
        cat.add_sku("A-1", "Food", "10.01", tax_exempt=True)
        summary = build_order_summary(cat, [("Z-1", 5), ("A-1", 10)], coupon_bps=500, tax_bps=825)
        self.assertEqual(
            summary["total_cents"],
            summary["gross_cents"] - summary["discount_cents"] + summary["tax_cents"],
        )
        # Verify tax was computed from taxable_net_cents, not gross_cents
        expected_tax = compute_tax_cents(summary["taxable_net_cents"], 825)
        self.assertEqual(expected_tax, summary["tax_cents"])

    def test_format_cents_and_sorted_csv(self) -> None:
        self.assertEqual("-$1.25", format_cents(-125))
        self.assertEqual("$0.05", format_cents(5))
        rows = format_csv_lines([
            {"sku": "z-9", "qty": 2, "unit_cents": 500, "line_cents": 1000},
            {"sku": "a-1", "qty": 1, "unit_cents": -125, "line_cents": -125},
        ])
        self.assertEqual(
            [
                "sku,qty,unit,line_total",
                "A-1,1,-$1.25,-$1.25",
                "Z-9,2,$5.00,$10.00",
            ],
            rows,
        )

    def test_single_taxable_item_end_to_end(self) -> None:
        cat = Catalog()
        cat.add_sku("P1", "Pro", "$250.00")
        summary = build_order_summary(cat, [("P1", 1)], coupon_bps=1000, tax_bps=800)
        # Gross 25000, 10% tier + 10% coupon = 20% = 5000 discount -> net 20000 -> tax 8% = 1600 -> total 21600
        self.assertEqual(25000, summary["gross_cents"])
        self.assertEqual(5000, summary["discount_cents"])
        self.assertEqual(20000, summary["net_cents"])
        self.assertEqual(1600, summary["tax_cents"])
        self.assertEqual(21600, summary["total_cents"])

if __name__ == "__main__":
    unittest.main()
