import unittest
from uuid import uuid4
from clean_caisse.omnichannel_promotions_deliveroo import preview_deliveroo, bulk_upload
from test_omnichannel_promotions import draft


class DeliverooPromotionTests(unittest.TestCase):
    def preview(self, **changes):
        p = draft(id=str(uuid4()), **changes)
        return preview_deliveroo(p,site_id="test-site",product_mapping={"burger":"test-item"})

    def test_bogo_preview_only(self):
        result = self.preview()
        doc = result["document"]
        self.assertEqual(doc["promotion_type"],"PERCENTAGE_OFF_ON_SINGLE_ITEM_MULTIBUY")
        self.assertEqual(doc["condition"],{"items":["test-item"],"quantity":2})
        self.assertEqual(doc["reward"],{"percentage":50})
        self.assertTrue(result["preview_only"])
        self.assertFalse(result["publication_allowed"])
        self.assertIn("restaurant_api_eligibility_unverified",result["blockers"])

    def test_second_half(self):
        doc = self.preview(kind="SECOND_HALF")["document"]
        self.assertEqual(doc["promotion_type"],"PERCENTAGE_OFF_ON_SECOND_ITEM")
        self.assertEqual(doc["reward"],{"percentage":50})

    def test_percent(self):
        self.assertEqual(self.preview(kind="PERCENT",value=20)["document"]["reward"],{"percentage":20})

    def test_fractional_percent_rejected(self):
        with self.assertRaises(ValueError):
            self.preview(kind="PERCENT",value="12.5")

    def test_no_deliveroo_channel(self):
        with self.assertRaises(ValueError):
            self.preview(channels=["SITE"])

    def test_unmapped_product(self):
        with self.assertRaises(ValueError):
            self.preview(product_ids=["unknown"])

    def test_multiple_products_rejected(self):
        with self.assertRaises(ValueError):
            self.preview(product_ids=["burger","fries"])

    def test_unsupported_mechanic_rejected(self):
        with self.assertRaises(ValueError):
            self.preview(kind="AMOUNT",value=3)

    def test_minimum_rejected(self):
        with self.assertRaises(ValueError):
            self.preview(minimum_order=20)

    def test_bulk_replacement_always_blocked(self):
        with self.assertRaises(RuntimeError):
            bulk_upload({"promotions":[]})

    def test_marketplace_only_campaign_supported(self):
        doc = self.preview(channels=["DELIVEROO"])["document"]
        self.assertEqual(doc["sites"],["test-site"])
        self.assertTrue(doc["promotion_id"].startswith("BECHEFAA-"))
