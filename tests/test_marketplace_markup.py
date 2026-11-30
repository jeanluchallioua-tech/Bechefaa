import unittest
from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from flask import Flask
from clean_caisse.marketplace_markup_phase6 import register_marketplace_markup_phase6
from clean_caisse.deliveroo_menu_builder_phase6 import _markup_percentage, _marked_price


class MemoryConnection:
    def __init__(self):
        self.values = {}

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=None):
        if "CREATE TABLE" in sql:
            return None
        if "INSERT INTO" in sql:
            channel, value = params if params else ("DELIVEROO", Decimal("20.00"))
            if "DO NOTHING" in sql:
                self.values.setdefault(channel, value)
            else:
                self.values[channel] = value
            return None
        if "WHERE channel='DELIVEROO'" in sql:
            return SimpleNamespace(fetchone=lambda: {"percentage": self.values["DELIVEROO"]})
        if "SELECT channel" in sql:
            return SimpleNamespace(fetchall=lambda: [
                {"channel": key, "percentage": value}
                for key, value in self.values.items()
            ])
        raise AssertionError(sql)


class MarketplaceMarkupTests(unittest.TestCase):
    def setUp(self):
        self.conn = MemoryConnection()
        app = Flask(__name__)
        register_marketplace_markup_phase6(app, lambda: nullcontext(self.conn))
        self.client = app.test_client()
        self.path = "/api/marketplace/markups-phase6"

    def test_initial_defaults(self):
        self.assertEqual(self.client.get(self.path).get_json()["markups"],
                         {"DELIVEROO": 20.0, "UBER_EATS": 20.0})

    def test_partial_update_preserves_other_channel(self):
        self.conn.values = {"UBER_EATS": Decimal("27"), "DELIVEROO": Decimal("23")}
        result = self.client.post(self.path, json={"markups": {"DELIVEROO": 25}})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.get_json()["markups"], {"DELIVEROO": 25.0, "UBER_EATS": 27.0})

    def test_existing_settings_not_overwritten_on_read(self):
        self.conn.values = {"DELIVEROO": Decimal("15")}
        self.assertEqual(self.client.get(self.path).get_json()["markups"]["DELIVEROO"], 15)

    def test_invalid_values_do_not_write(self):
        for value in ("NaN", "Infinity", -1, 101, None, "invalid"):
            with self.subTest(value=value):
                self.assertEqual(self.client.post(self.path, json={"DELIVEROO": value}).status_code, 400)
                self.assertEqual(self.conn.values, {})

    def test_empty_or_invalid_payload(self):
        for payload in ({}, [], {"markups": {}}, {"OTHER": 20}):
            self.assertEqual(self.client.post(self.path, json=payload).status_code, 400)
        self.assertEqual(self.conn.values, {})

    def test_menu_builder_initial_markup_and_price(self):
        self.assertEqual(_markup_percentage(self.conn), Decimal("20.00"))
        self.assertEqual(_marked_price("7.50", Decimal("20")), Decimal("9.00"))

    def test_menu_builder_uses_saved_markup(self):
        self.conn.values["DELIVEROO"] = Decimal("25")
        self.assertEqual(_markup_percentage(self.conn), Decimal("25"))
        self.assertEqual(_marked_price("7.50", Decimal("25")), Decimal("9.38"))


if __name__ == "__main__":
    unittest.main()
