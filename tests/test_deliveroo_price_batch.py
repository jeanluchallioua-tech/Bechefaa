import unittest
from decimal import Decimal
from clean_caisse.deliveroo_price_sync_phase6 import price_batch


class PriceBatchTests(unittest.TestCase):
    def test_patch_only_mapped_price_and_confirm_on_subsequent_read(self):
        menu = {"items": [
            {"id":"item_p_salade", "plu":"p-salade", "price_info":{"price":850}},
            {"id":"granola", "plu":"granola_123", "price_info":{"price":100}},
        ]}
        rows = [{"product_id":"p-salade", "desired_price":Decimal("7.50")}]
        candidate, states = price_batch(menu, rows, Decimal("20"))
        self.assertEqual(states, {"p-salade":"pending"})
        self.assertEqual(candidate["items"][0]["price_info"]["price"], 900)
        self.assertEqual(menu["items"][0]["price_info"]["price"], 850)
        self.assertEqual(menu["items"][1], candidate["items"][1])
        self.assertEqual(price_batch(candidate, rows, Decimal("20"))[1], {"p-salade":"confirmed"})

    def test_absent_plu_mismatch_and_override_never_change_menu(self):
        rows = [{"product_id":"p-salade", "desired_price":Decimal("7.50")}]
        for items, state in [
            ([], "missing_remote"),
            ([{"id":"item_p_salade","plu":"wrong"}], "missing_remote"),
            ([{"id":"item_p_salade","plu":"p-salade","price_info":{"price":850,"overrides":[{}]}}], "price_conflict"),
        ]:
            menu = {"items":items}
            self.assertEqual(price_batch(menu,rows,Decimal("20")), (menu,{"p-salade":state}))
