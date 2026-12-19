import ast
from datetime import date, datetime, time as wall_time, timedelta, timezone
from pathlib import Path
import sys
import unittest
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clean_caisse.deliveroo_order_pricing_phase6 import cents, net_item_cents
from clean_caisse.deliveroo_production_catalog_phase6 import normalized_modifiers


def helpers():
    path = ROOT / 'clean_caisse' / 'deliveroo_production_phase6.py'
    tree = ast.parse(path.read_text())
    names = {'reconciliation_window', 'reconciliation_amounts', 'reconciliation_precheck',
             'validate_paid_order', 'production_line_amounts'}
    tree.body = [node for node in tree.body if getattr(node, 'name', '') in names]
    env = dict(globals())
    exec(compile(tree, str(path), 'exec'), env)
    return env


class ReconciliationTest(unittest.TestCase):
    def test_exact_paris_day(self):
        day, start, end = helpers()['reconciliation_window'](
            '2026-12-17', datetime(2026, 12, 19, tzinfo=timezone.utc))
        self.assertEqual(day, '2026-12-17')
        self.assertEqual(start.astimezone(timezone.utc).isoformat(), '2026-12-16T23:00:00+00:00')
        self.assertEqual(end.astimezone(timezone.utc).isoformat(), '2026-12-17T23:00:00+00:00')

    def test_catalogue_can_pass_while_unexplained_discount_fails(self):
        inspect = helpers()['reconciliation_precheck']
        money = lambda n: {'fractional': n, 'currency_code': 'EUR'}
        order = {'asap': True, 'cash_due': money(0), 'total_price': money(3120),
                 'partner_order_total': money(3120),
                 'items': [{'quantity': 4, 'total_price': money(6240)}],
                 'customer': {'name': 'Private'}}
        result = inspect(order)
        self.assertEqual(result['payment_validation_error'], 'Unexplained Deliveroo total difference')
        self.assertEqual(result['amounts']['lines'][0]['total_cents'], 6240)
        self.assertNotIn('Private', str(result))
        order['offer_discount'] = money(3120)
        self.assertEqual(inspect(order)['import_check'], 'prechecks_passed_no_ticket')


if __name__ == '__main__':
    unittest.main()
