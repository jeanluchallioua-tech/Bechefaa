from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clean_caisse import deliveroo_menu_nightly_phase6 as nightly
from clean_caisse.deliveroo_production_catalog_phase6 import build_published_plu_map, check_production_order_plus


class Connection:
    permits = True
    active = None
    prior = None

    def execute(self, query, params=()):
        query = ' '.join(query.split())
        if 'pg_try_advisory_lock' in query:
            return types.SimpleNamespace(fetchone=lambda: {'acquired': self.permits})
        if "state IN ('started','submitted','uncertain')" in query:
            return types.SimpleNamespace(fetchone=lambda: self.active)
        if 'SELECT state FROM' in query:
            return types.SimpleNamespace(fetchone=lambda: self.prior)
        if 'INSERT INTO deliveroo_production_menu_attempts' in query:
            self.prior = {'state': 'started' if "'started'" in query else 'unchanged'}
        if "SET state='submitted'" in query:
            self.prior['state'] = 'submitted'
            self.active = {'digest': params[1], 'job_id': params[0], 'state': 'submitted',
                           'site_id': 'site', 'menu_id': 'menu'}
        if 'SET state=%s' in query:
            self.prior['state'] = params[0]
            self.active = None
        if "SET state='uncertain'" in query:
            self.prior['state'] = 'uncertain'
            self.active = {'digest': params[-1], 'state': 'uncertain', 'job_id': None,
                           'site_id': 'site', 'menu_id': 'menu'}

    def transaction(self):
        return nullcontext()

    def commit(self):
        pass


class NightlyTest(unittest.TestCase):
    def setUp(self):
        self.conn = Connection()
        self.sent = []
        self.saved = []
        self.fail = False
        self.job_status = 'pending'
        self.dest = {'brand_id': 'brand', 'site_id': 'site', 'menu_id': 'menu'}
        self.stub = types.ModuleType('clean_caisse.deliveroo_production_menu_phase6')
        self.stub.API_HOST = 'https://test.invalid'
        self.stub.ensure_table = lambda conn: None
        self.stub.fetch_live_menu = lambda client, dest: {'menu': 'published'}
        self.client = types.SimpleNamespace(publish=self.publish, token=lambda: 'none',
                                           send=lambda *a, **k: {'status': self.job_status})

    def publish(self, document, progress):
        self.sent.append(document)
        if self.fail:
            raise TimeoutError
        progress('publish_job')
        return 'job'

    def sync(self, hour, minute=0, same=False, month=12):
        now = datetime(2026, month, 20, hour, minute, tzinfo=ZoneInfo('UTC'))
        with patch.dict(sys.modules, {self.stub.__name__: self.stub}), \
                patch.object(nightly, '_same_menu', return_value=same), \
                patch.object(nightly, 'remember_published_plu_map', side_effect=lambda c, m: self.saved.append(m)):
            return nightly.sync_deliveroo_menu(lambda: nullcontext(self.conn), self.client, self.dest,
                                              lambda: {'document': 'new'}, now)

    def test_once_paris_time_and_job_followup(self):
        self.assertEqual(self.sync(1), 'outside_window')  # 02:00 Paris in December.
        self.assertEqual(self.sync(0), 'submitted')
        self.assertEqual(self.sync(0, 10), 'pending')
        self.job_status = 'success'
        self.assertEqual(self.sync(0, 20), 'publication_confirmed')
        self.assertEqual(self.sync(0, 30), 'success')
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sync(22, month=7), 'outside_window')
        self.conn.prior = None
        self.assertEqual(self.sync(23, same=True, month=7), 'unchanged')  # 01:00 Paris next day.

    def test_unchanged_and_ambiguous_never_resend(self):
        self.assertEqual(self.sync(0, same=True), 'unchanged')
        self.conn.prior = None
        self.fail = True
        self.assertEqual(self.sync(0), 'publication_uncertain')
        self.assertEqual(self.sync(0, 10), 'previous_publication_unresolved')
        self.assertEqual(len(self.sent), 1)

    def test_reference_for_a_published_option_comes_from_its_product(self):
        menu = {'menu': {'items': [
            {'id': 'burger', 'plu': '27', 'name': {'fr': 'Cheese Burger'}, 'modifier_ids': ['sauces']},
            {'id': 'choice', 'plu': 'opt:27:3:5', 'name': {'fr': 'Sauce américaine'}},
        ], 'modifiers': [{'id': 'sauces', 'item_ids': ['choice']}]}}
        expected = {'parent': '27', 'name': 'sauce américaine'}
        self.assertEqual(build_published_plu_map(menu)['opt:27:3:5'], expected)

    def test_order_uses_confirmed_catalogue_with_exact_sauce(self):
        published = {'27': {'parent': None, 'name': 'cheese burger'},
                     'opt:27:3:5': {'parent': '27', 'name': 'sauce américaine'}}
        live = {'27': {'parent': None, 'name': 'cheese burger'},
                'opt:27:3:5': {'parent': '27', 'name': 'sroug'}}
        def execute(query):
            if 'regclass' in query:
                return types.SimpleNamespace(fetchone=lambda: {'present': True})
            return types.SimpleNamespace(fetchall=lambda: [{'mapping': live}, {'mapping': published}])
        db = lambda: nullcontext(types.SimpleNamespace(execute=execute))
        item = {'pos_item_id': '27', 'name': 'Cheese Burger', 'modifiers': [
            {'pos_item_id': 'opt:27:3:5', 'name': 'Sauce américaine'}]}
        self.assertEqual(check_production_order_plus({'items': [item]}, db), (None, []))
        item['modifiers'][0]['name'] = 'Sauce inconnue'
        self.assertEqual(check_production_order_plus({'items': [item]}, db)[0], 'pos_item_id_mismatched')


if __name__ == '__main__':
    unittest.main()
