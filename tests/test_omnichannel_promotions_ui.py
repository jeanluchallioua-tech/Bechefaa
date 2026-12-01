import unittest
from flask import Flask
from clean_caisse.admin_dashboard_isolated_phase6 import register_admin_dashboard_isolated_phase6
from clean_caisse.omnichannel_promotions_ui import register_omnichannel_promotions_ui


class PromotionUiTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        register_admin_dashboard_isolated_phase6(self.app)
        register_omnichannel_promotions_ui(self.app)
        self.client = self.app.test_client()

    def test_dashboard_hides_disabled_module(self):
        html = self.client.get("/administration").get_data(as_text=True)
        self.assertNotIn('href="/administration/promotions"', html)
        self.assertIn('href="/administration/coupons-site"', html)

    def test_dashboard_shows_enabled_module(self):
        self.app.config["BECHEFAA_OMNICHANNEL_PROMOTIONS_ENABLED"] = True
        html = self.client.get("/administration").get_data(as_text=True)
        self.assertIn('href="/administration/promotions"', html)
        self.assertIn('href="/administration/coupons-site"', html)
        self.assertIn('href="/administration/publicite-site"', html)

    def test_page_contains_direct_channels_and_draft_only_controls(self):
        response = self.client.get("/administration/promotions")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for channel in ("RESTO", "SITE"):
            self.assertIn('value="' + channel + '"', html)
        for channel in ("DELIVEROO", "UBER_EATS"):
            self.assertNotIn('value="' + channel + '"', html)
        self.assertIn("Enregistrer le brouillon", html)
        self.assertIn('id="workspace" hidden', html)
        self.assertIn('type="datetime-local"', html)
        self.assertIn("/api/admin/products", html)
        self.assertNotIn("/activate", html)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_navigation_preserved(self):
        html = self.client.get("/administration/promotions").get_data(as_text=True)
        self.assertIn("admin-global-nav-phase6", html)
        self.assertIn('href="/pos"', html)
