"""Impression d'une seule note, sans migration ni accès à la fiche client."""
import unittest
from contextlib import contextmanager
from decimal import Decimal
from urllib.parse import unquote
from xml.etree import ElementTree

from flask import Flask

from clean_caisse.epson_epos_network_phase6 import register_epson_epos_network_phase6
from clean_caisse.order_expense_note_phase6 import register_order_expense_note_phase6


class ExpenseNoteTests(unittest.TestCase):
    paths = ("/epson/print-expense-note/", "/api/epson/expense-note-xml/",
             "/impression/note-de-frais/")

    def setUp(self):
        app = Flask(__name__)
        app.testing = True
        self.row = dict(id="test", created_at=1780000000000, total=33,
                        total_ht=30, tax_rate=10, tax_amount=3, total_ttc=33,
                        payment_status="PAYÉE", paid_amount=Decimal("33.00"))
        self.queries = []

        @contextmanager
        def db():
            yield self

        def forbidden(*args):
            raise AssertionError("Une note ne doit ni migrer les tables ni charger le ticket complet")

        register_order_expense_note_phase6(app, db, forbidden)
        register_epson_epos_network_phase6(app, db, forbidden, forbidden)
        self.client = app.test_client()

    def execute(self, sql, args=None):
        self.queries.append((" ".join(sql.lower().split()), args))
        return self

    def fetchone(self):
        return self.row

    def fetchall(self):
        return [{"setting_key": "name", "setting_value": "Test & fils"}]

    def test_one_note_per_request(self):
        for path in self.paths:
            for n in (1, 2, 3):
                with self.subTest(path=path, n=n):
                    self.queries.clear()
                    response = self.client.get(path + "test?persons=" + str(n),
                                               headers={"User-Agent": "Android"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(len(self.queries), 2)
                    (order_sql, params), (identity_sql, _) = self.queries
                    self.assertEqual(params, ("test",))
                    self.assertTrue(order_sql.startswith("select "))
                    self.assertTrue(order_sql.endswith(" from caisse_orders where id=%s"))
                    self.assertIn("payment_status", order_sql)
                    self.assertIn("paid_amount", order_sql)
                    self.assertEqual(identity_sql, "select setting_key,setting_value from caisse_restaurant_settings")
                    body = response.get_data(as_text=True)
                    if path == self.paths[0]:
                        self.assertEqual(body.count("intent://"), 1)
                        body = unquote(body.split("&data=", 1)[1].split("&timeout=", 1)[0])
                    if path != self.paths[2]:
                        self.assertEqual(len(ElementTree.fromstring(body).findall("{*}cut")), 1)
                    self.assertEqual(body.count("Nombre de repas : " + str(n)), 1)
                    for value in ("30,00 EUR", "3,00 EUR", "33,00 EUR"):
                        self.assertIn(value, body)

    def test_payment_and_missing_order(self):
        self.row.update(payment_status="IMPAYEE", paid_amount=0)
        for path in self.paths:
            self.assertEqual(self.client.get(path + "test?persons=3").status_code, 409)
        self.row = None
        for path in self.paths:
            self.assertEqual(self.client.get(path + "absent").status_code, 404)
