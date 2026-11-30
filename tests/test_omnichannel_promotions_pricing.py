import unittest
from datetime import datetime
from clean_caisse.omnichannel_promotions_pricing import quote_promotion

NOW = datetime.fromisoformat("2026-12-03T12:00:00+01:00")


def rule(**changes):
    return {"name": "Offre", "kind": "BOGO", "channels": ["RESTO", "SITE"],
            "starts_at": "2026-12-01T11:30:00+01:00",
            "ends_at": "2026-12-15T22:30:00+01:00", "product_ids": ["burger"],
            "state": "active", "channel_states": {"RESTO": "published", "SITE": "published"}} | changes


def line(qty=1, base=1200, extra=0, product="burger"):
    return {"product_id": product, "quantity": qty, "base_cents": base, "extra_cents": extra}


class PromotionPricingTests(unittest.TestCase):
    def quote(self, lines, channel="SITE", now=NOW, **changes):
        return quote_promotion(rule(**changes), lines, channel, now)

    def test_repeatable_pairs(self):
        for quantity, free, half in [(1, 0, 0), (2, 1200, 600), (3, 1200, 600), (4, 2400, 1200)]:
            with self.subTest(quantity=quantity):
                self.assertEqual(self.quote([line(quantity)])["discount_cents"], free)
                self.assertEqual(self.quote([line(quantity)], kind="SECOND_HALF")["discount_cents"], half)

    def test_paid_extras_are_not_discounted(self):
        result = self.quote([line(2, extra=250)])
        self.assertEqual(result["subtotal_cents"], 2900)
        self.assertEqual(result["total_cents"], 1700)

    def test_pairs_must_have_same_product_id(self):
        result = self.quote([line(), line(product="shawarma")], product_ids=["burger", "shawarma"])
        self.assertEqual(result["discount_cents"], 0)

    def test_pair_across_basket_lines(self):
        self.assertEqual(self.quote([line(), line()])["discount_cents"], 1200)

    def test_cheapest_unit_is_discounted(self):
        self.assertEqual(self.quote([line(base=1000), line(base=1200)])["discount_cents"], 1000)

    def test_half_cent_rounding(self):
        self.assertEqual(self.quote([line(2, base=999)], kind="SECOND_HALF")["discount_cents"], 500)

    def test_percent_on_eligible_base_only(self):
        self.assertEqual(self.quote([line(2, extra=200), line(product="other")], kind="PERCENT", value=10)["discount_cents"], 240)

    def test_amount_capped_at_eligible_base(self):
        self.assertEqual(self.quote([line(extra=200)], kind="AMOUNT", value=30)["discount_cents"], 1200)

    def test_gift_minimum_excludes_gift_unit(self):
        changes = {"kind": "GIFT_MINIMUM", "minimum_order": 25}
        self.assertEqual(self.quote([line(), line(base=2400, product="other")], **changes)["discount_cents"], 0)
        self.assertEqual(self.quote([line(), line(base=2500, product="other")], **changes)["discount_cents"], 1200)

    def test_draft_does_not_discount(self):
        self.assertEqual(self.quote([line(2)], state="draft")["discount_cents"], 0)

    def test_unpublished_channel_does_not_discount(self):
        self.assertEqual(self.quote([line(2)], channel_states={"SITE": "not_published"})["discount_cents"], 0)

    def test_expired_promotion_does_not_discount(self):
        self.assertEqual(self.quote([line(2)], now=datetime.fromisoformat("2026-12-15T22:30:00+01:00"))["discount_cents"], 0)

    def test_marketplace_discount_not_recalculated(self):
        for channel in ("UBER_EATS", "DELIVEROO"):
            with self.assertRaises(ValueError):
                self.quote([line(2)], channel=channel)

    def test_invalid_basket_rejected(self):
        for invalid in (line(0), line(True), line(base=-1), line(base=12.5), line(extra=-1)):
            with self.assertRaises(ValueError):
                self.quote([invalid])


if __name__ == "__main__":
    unittest.main()
