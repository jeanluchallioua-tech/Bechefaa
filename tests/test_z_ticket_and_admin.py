"""Tickets Z sur archives fictives et coexistence des cartes de l'administration."""
from contextlib import contextmanager
from html import unescape
import re
import unittest
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

from flask import Flask

from clean_caisse.admin_dashboard_isolated_phase6 import register_admin_dashboard_isolated_phase6
from clean_caisse.cash_z_phase35 import register_cash_z_phase35
from clean_caisse.google_ads_admin import register_google_ads_admin
from clean_caisse.google_reviews_phase6 import register_google_reviews_phase6
from clean_caisse.z_cancelled_guard_phase44 import register_z_cancelled_guard_phase44


class TicketZTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.testing = True
        self.row = dict(id=19, business_date="2026-10-15", closed_at=1792097400000,
                        first_order_num=65, last_order_num=66, order_count=2, total_ht="105.91",
                        tax_rate="10.000", tax_amount="10.59", total_ttc="116.50",
                        payments_json={"Carte & <test>": 116.50})
        self.cash = None
        self.reads = []

        @contextmanager
        def db():
            yield self

        register_cash_z_phase35(app, db, lambda conn: None)
        register_z_cancelled_guard_phase44(app, db)
        register_admin_dashboard_isolated_phase6(app)
        self.client = app.test_client()
        self.path = "/caisse/z/ticket/2026-10-15"

    def execute(self, sql, args=None):
        sql = " ".join(sql.lower().split())
        self.reads.append((sql, args))
        self.assertTrue(sql.startswith("select "))
        self.assertNotIn("caisse_orders", sql)
        if "from caisse_z_closures" in sql:
            self.result = self.row if args == ("2026-10-15",) else None
        elif "to_regclass" in sql:
            self.result = {"details": "caisse_z_cash_details" if self.cash else None}
        elif "from caisse_z_cash_details" in sql:
            self.assertEqual(args, (19,))
            self.result = self.cash
        else:
            self.fail(sql)
        return self

    def fetchone(self):
        return self.result

    def test_closed_only(self):
        self.assertEqual(self.client.get("/caisse/z/ticket/2026-02-31").status_code, 404)
        self.assertFalse(self.reads)
        self.assertEqual(self.client.get("/caisse/z/ticket/2026-12-29").status_code, 404)
        self.assertEqual(self.client.post(self.path).status_code, 405)

    def test_reprint_is_read_only_and_matches_preview(self):
        for suffix in ("", "?epson=success", "?epson=error"):
            response = self.client.get(self.path + suffix, headers={"User-Agent": "Android"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.cache_control.no_store)
            html = response.get_data(as_text=True)
            self.assertNotIn("window.location.href", html)
            self.assertNotIn("Espèces comptées", html)
            self.assertIn("Carte &amp; &lt;test&gt;", html)
            url = unescape(re.search(r'class="epson" href="([^"]+)"', html)[1])
            self.assertTrue(url.startswith("intent://"))
            params = parse_qs(urlsplit(url).query)
            self.assertTrue(params["success"][0].endswith(self.path + "?epson=success"))
            root = ElementTree.fromstring(params["data"][0])
            self.assertEqual(len(root.findall("{*}cut")), 1)
            lines = [node.text for node in root.findall("{*}text") if node.text]
            preview = unescape(html.split("<pre>")[1].split("</pre>")[0])
            self.assertEqual(preview.splitlines(), lines)
            self.assertTrue(all(len(line) <= 42 for line in lines))
            for value in ("15/10/2026", "105,91 EUR", "10,59 EUR", "116,50 EUR", "TVA 10 %"):
                self.assertIn(value, preview)

    def test_cash_count_and_long_payment_name(self):
        self.cash = dict(opening_amount=20, cash_sales=5, theoretical_amount=25,
                         counted_amount=24, difference_amount=-1)
        self.row["payments_json"] = {"A" * 51: 111.50, "Espèces": 5}
        body = self.client.get(self.path).get_data(as_text=True)
        preview = body.split("<pre>")[1].split("</pre>")[0]
        self.assertIn("-1,00 EUR", preview)
        self.assertIn("111,50 EUR", preview)
        self.assertTrue(all(len(line) <= 42 for line in preview.splitlines()))


class DashboardTests(unittest.TestCase):
    def test_publicite_and_integrations(self):
        app = Flask(__name__)
        app.secret_key = "test"
        register_admin_dashboard_isolated_phase6(app)
        register_google_reviews_phase6(app)
        register_google_ads_admin(app, None)
        client = app.test_client()
        with client.session_transaction() as state:
            state["caisse_auth"] = True
        html = client.get("/administration").get_data(as_text=True)
        self.assertIn('href="#publicite"', html)
        self.assertNotIn(".card:nth-child", html)
        panel = html.split('id="rubrique-publicite">')[1].split("</section>")[0]
        self.assertEqual(panel.count('class="card"'), 4)
        for slug in ("avis-google", "publicite-site", "promotions-site", "coupons-site"):
            link = 'href="/administration/' + slug + '"'
            self.assertEqual(html.count(link), 1)
            self.assertIn(link, panel)
        self.assertEqual(html.count('href="/administration/google-ads"'), 1)
        self.assertNotIn("/administration/google-ads", panel)
        self.assertIn('href="/caisse/z/archive"', html)
