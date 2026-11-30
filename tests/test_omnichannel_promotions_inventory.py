import unittest
from datetime import datetime
from clean_caisse.omnichannel_promotions_inventory import reconcile_inventory

NOW = datetime.fromisoformat("2026-12-03T12:00:00+01:00")
START = "2026-12-01T11:30:00+01:00"
END = "2026-12-15T22:30:00+01:00"


def desired(provider="DELIVEROO", **changes):
    return {"provider":provider,"target_id":"test-store","item_ids":["fries"],
            "starts_at":START,"ends_at":END} | changes


def offer(product="fries", **changes):
    return {"external_id":"existing-"+product,"item_ids":[product],
            "state":"active","starts_at":START,"ends_at":END} | changes


def inventory(provider="DELIVEROO", **changes):
    return {"provider":provider,"target_id":"test-store","verified":True,
            "complete":True,"observed_at":NOW.isoformat(),
            "offers":[offer(p) for p in ("fries","salad","hotdog")]} | changes


class InventoryTests(unittest.TestCase):
    def test_six_existing_offers_preserved(self):
        for provider in ("DELIVEROO","UBER_EATS"):
            for product in ("fries","salad","hotdog"):
                with self.subTest(provider=provider,product=product):
                    result = reconcile_inventory(desired(provider,item_ids=[product]),inventory(provider),NOW)
                    self.assertEqual(result["decision"],"existing_overlap")
                    self.assertEqual(result["external_ids"],["existing-"+product])
                    self.assertFalse(result["publication_allowed"])

    def test_other_product_no_overlap_but_not_authorized(self):
        result = reconcile_inventory(desired(item_ids=["burger"]),inventory(),NOW)
        self.assertEqual(result["decision"],"no_known_overlap")
        self.assertFalse(result["publication_allowed"])

    def test_incomplete_or_unverified_inventory(self):
        for changes in ({"complete":False},{"verified":False},{"offers":None}):
            self.assertEqual(reconcile_inventory(desired(),inventory(**changes),NOW)["decision"],"blocked_inventory")

    def test_wrong_store(self):
        self.assertEqual(reconcile_inventory(desired(),inventory(target_id="other"),NOW)["decision"],"blocked_inventory")

    def test_wrong_provider(self):
        self.assertEqual(reconcile_inventory(desired(),inventory("UBER_EATS"),NOW)["decision"],"blocked_inventory")

    def test_stale_or_future_inventory(self):
        for observed in ("2026-12-03T11:54:59+01:00","2026-12-03T12:00:01+01:00"):
            self.assertEqual(reconcile_inventory(desired(),inventory(observed_at=observed),NOW)["decision"],"blocked_inventory")

    def test_expired_or_revoked_ignored(self):
        for state in ("ended","revoked"):
            self.assertEqual(reconcile_inventory(desired(),inventory(offers=[offer(state=state)]),NOW)["decision"],"no_known_overlap")

    def test_scheduled_overlap(self):
        self.assertEqual(reconcile_inventory(desired(),inventory(offers=[offer(state="scheduled")]),NOW)["decision"],"existing_overlap")

    def test_non_overlapping_period(self):
        result = reconcile_inventory(desired(starts_at=END,ends_at="2026-12-20T22:30:00+01:00"),inventory(),NOW)
        self.assertEqual(result["decision"],"no_known_overlap")

    def test_general_offer_blocks_specific_product(self):
        self.assertEqual(reconcile_inventory(desired(),inventory(offers=[offer(item_ids=[])]),NOW)["decision"],"existing_overlap")

    def test_unknown_state_or_duplicate_identity(self):
        for offers in ([offer(state="unknown")],[offer(),offer()],[offer(item_ids=None)]):
            self.assertEqual(reconcile_inventory(desired(),inventory(offers=offers),NOW)["decision"],"blocked_inventory")

    def test_unknown_product_scope_blocks(self):
        self.assertEqual(reconcile_inventory(desired(item_ids=[]),inventory(),NOW)["decision"],"blocked_mechanic")
