import unittest
from uuid import uuid4
from clean_caisse.omnichannel_promotions_uber import preview_uber, publish_uber
from test_omnichannel_promotions import draft


class UberPromotionTests(unittest.TestCase):
    def preview(self, **changes):
        p = draft(id=str(uuid4()), channels=["UBER_EATS"]) | changes
        return preview_uber(p, store_id=str(uuid4()),
                            product_mapping={"burger":"external-burger","fries":"external-fries","salad":"external-salad","hotdog":"external-hotdog","duplicate":"external-fries"})

    def test_existing_offer_types(self):
        for product in ("fries","salad","hotdog"):
            with self.subTest(product=product):
                result = self.preview(product_ids=[product])
                self.assertEqual(result["kind"],"BOGO")
                self.assertEqual(result["item_ids"],["external-"+product])
                self.assertTrue(result["preview_only"])
                self.assertFalse(result["publication_allowed"])

    def test_marketplace_only(self):
        self.assertEqual(self.preview()["provider"],"UBER_EATS")

    def test_second_half(self):
        self.assertEqual(self.preview(kind="SECOND_HALF")["kind"],"SECOND_HALF")

    def test_percentage(self):
        self.assertEqual(self.preview(kind="PERCENT",value=20)["kind"],"PERCENT")

    def test_fixed_amount(self):
        self.assertEqual(self.preview(kind="AMOUNT",value=3)["kind"],"AMOUNT")

    def test_gift_minimum(self):
        self.assertEqual(self.preview(kind="GIFT_MINIMUM",minimum_order=25)["minimum_order_cents"],2500)

    def test_missing_channel(self):
        with self.assertRaises(ValueError):
            self.preview(channels=["DELIVEROO"])

    def test_unknown_item(self):
        with self.assertRaises(ValueError):
            self.preview(product_ids=["unknown"])

    def test_ambiguous_mapping(self):
        with self.assertRaises(ValueError):
            self.preview(product_ids=["fries","duplicate"])

    def test_invalid_campaign_id(self):
        with self.assertRaises(ValueError):
            self.preview(id="invalid")

    def test_permissions_unverified(self):
        self.assertIn("campaign_permissions_unverified",self.preview()["blockers"])

    def test_publish_blocked(self):
        with self.assertRaises(RuntimeError):
            publish_uber(self.preview())
