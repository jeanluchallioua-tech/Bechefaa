import unittest
from clean_caisse.omnichannel_promotions_multi import quote_campaigns
from test_omnichannel_promotions_pricing import rule, line, NOW


def campaign(pid, product, **changes):
    return rule(id=pid, product_ids=[product], **changes)


class MultiPromotionTests(unittest.TestCase):
    def test_three_independent_bogo_campaigns(self):
        promotions = [campaign("fries","fries"),campaign("salad","salad"),campaign("hotdog","hotdog")]
        lines = [line(2,500,product="fries"),line(2,900,product="salad"),line(2,800,product="hotdog")]
        result = quote_campaigns(promotions,lines,"SITE",NOW)
        self.assertEqual(result["subtotal_cents"],4400)
        self.assertEqual(result["discount_cents"],2200)
        self.assertEqual(result["total_cents"],2200)
        self.assertEqual(len(result["applied_promotions"]),3)

    def test_overlap_prefers_larger_individual_discount(self):
        promotions = [campaign("half","burger",kind="SECOND_HALF"),campaign("free","burger")]
        result = quote_campaigns(promotions,[line(2)],"RESTO",NOW)
        self.assertEqual(result["applied_promotions"],[{"promotion_id":"free","discount_cents":1200}])

    def test_tie_break_is_stable(self):
        promotions = [campaign("b","burger"),campaign("a","burger")]
        for ordered in (promotions,list(reversed(promotions))):
            self.assertEqual(quote_campaigns(ordered,[line(2)],"SITE",NOW)["applied_promotions"][0]["promotion_id"],"a")

    def test_general_discount_does_not_stack(self):
        promotions = [campaign("free","burger"),rule(id="general",kind="PERCENT",value=60,product_ids=[])]
        result = quote_campaigns(promotions,[line(2)],"SITE",NOW)
        self.assertEqual(result["discount_cents"],1440)
        self.assertEqual(len(result["applied_promotions"]),1)

    def test_draft_and_unpublished_campaigns_ignored(self):
        promotions = [campaign("draft","burger",state="draft"),campaign("hidden","burger",channel_states={"SITE":"not_published"})]
        self.assertEqual(quote_campaigns(promotions,[line(2)],"SITE",NOW)["discount_cents"],0)

    def test_no_campaign_preserves_total(self):
        self.assertEqual(quote_campaigns([],[line(2,extra=100)],"SITE",NOW)["total_cents"],2600)

    def test_invalid_empty_campaign_basket(self):
        with self.assertRaises(ValueError):
            quote_campaigns([],[line(0)],"SITE",NOW)

    def test_duplicate_campaign_id_rejected(self):
        with self.assertRaises(ValueError):
            quote_campaigns([campaign("a","burger"),campaign("a","fries")],[line(2)],"SITE",NOW)

    def test_marketplace_never_recalculates(self):
        for channel in ("DELIVEROO","UBER_EATS"):
            with self.assertRaises(ValueError):
                quote_campaigns([campaign("a","burger")],[line(2)],channel,NOW)

    def test_paid_extras_remain_payable(self):
        result = quote_campaigns([campaign("a","burger")],[line(2,extra=200)],"RESTO",NOW)
        self.assertEqual(result["total_cents"],1600)
