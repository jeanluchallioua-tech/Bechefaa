import unittest
from clean_caisse.omnichannel_promotions_permissions import permission_diagnostic


class PermissionTests(unittest.TestCase):
    def check(self, provider="DELIVEROO", **changes):
        return permission_diagnostic(provider, **({"configured":True,"oauth_status":200} | changes))

    def test_not_configured(self):
        self.assertEqual(self.check(configured=False)["authentication"],"not_configured")

    def test_oauth_denied(self):
        for status in (400,401,403):
            self.assertEqual(self.check(oauth_status=status)["authentication"],"denied")

    def test_oauth_unavailable(self):
        self.assertEqual(self.check(oauth_status=503)["authentication"],"unavailable")

    def test_missing_scope(self):
        r=self.check(granted_scopes=["menu"],read_status=200,target_verified=True,inventory_complete=True)
        self.assertEqual(r["scope"],"missing")
        self.assertFalse(r["inventory_verified"])

    def test_deliveroo_scope_cannot_be_overridden(self):
        self.assertEqual(self.check(required_scope="menu",granted_scopes=["menu"])["scope"],"missing")

    def test_token_not_enough(self):
        r=self.check(granted_scopes=["promotions"])
        self.assertEqual(r["scope"],"confirmed")
        self.assertFalse(r["inventory_verified"])

    def test_read_denied(self):
        self.assertEqual(self.check(read_status=403)["campaign_read"],"denied")

    def test_unknown_endpoint(self):
        self.assertEqual(self.check(read_status=404)["campaign_read"],"endpoint_or_target_unverified")

    def test_target_unverified(self):
        self.assertFalse(self.check(read_status=200,inventory_complete=True)["inventory_verified"])

    def test_incomplete_inventory(self):
        self.assertFalse(self.check(read_status=200,target_verified=True)["inventory_verified"])

    def test_verified_read_does_not_authorize_publication(self):
        r=self.check(granted_scopes=["promotions"],read_status=200,target_verified=True,inventory_complete=True)
        self.assertTrue(r["inventory_verified"])
        self.assertFalse(r["publication_allowed"])

    def test_uber_store_scope_not_automatically_promotion_scope(self):
        r=self.check("UBER_EATS",granted_scopes=["eats.store"])
        self.assertEqual(r["scope"],"not_checked")
        self.assertFalse(r["publication_allowed"])
