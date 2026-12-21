import unittest
from decimal import Decimal
from clean_caisse.site_bogo_engine import calculate_discount

class TestSiteBogo(unittest.TestCase):
    def setUp(self):
        self.products = {"a":{"price":"5.00"}, "b":{"price":"7.50"}, "off":{"price":"9","active":False}}
        self.eligible = {"a","b","off"}
    def discount(self, items, mode="EMPORTER", channel="SITE"):
        return calculate_discount(items,self.products,self.eligible,mode,channel)
    def test_pairs(self):
        for qty, discount in [(1,"0"),(2,"5"),(3,"5"),(4,"10"),(5,"10")]:
            self.assertEqual(self.discount([{"id":"a","qty":qty}]),Decimal(discount))
    def test_same_id_across_lines(self):
        self.assertEqual(self.discount([{"id":"a","qty":1},{"id":"a","qty":1,"unit_price":9}]),Decimal("5"))
    def test_no_mix(self):
        self.assertEqual(self.discount([{"id":"a","qty":1},{"id":"b","qty":1}]),Decimal("0"))
    def test_multiple_pairs(self):
        self.assertEqual(self.discount([{"id":"a","qty":2},{"id":"b","qty":2}]),Decimal("12.50"))
    def test_scope(self):
        for mode, channel in [("LIVRAISON","SITE"),("SALLE","SITE"),("EMPORTER","CAISSE"),("EMPORTER","DELIVEROO"),("EMPORTER","UBER")]:
            self.assertEqual(self.discount([{"id":"a","qty":2}],mode,channel),Decimal("0"))
    def test_inactive_and_unselected(self):
        self.assertEqual(self.discount([{"id":"off","qty":2},{"id":"other","qty":2}]),Decimal("0"))
    def test_invalid_quantity(self):
        for q in [0,-1,100,True,2.1]:
            with self.assertRaises(ValueError): self.discount([{"id":"a","qty":q}])

if __name__ == "__main__": unittest.main()
