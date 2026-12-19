import ast
import copy
from pathlib import Path
import unittest


def comparator():
    path = Path(__file__).resolve().parents[1] / 'clean_caisse' / 'deliveroo_production_menu_phase6.py'
    tree = ast.parse(path.read_text())
    tree.body = [node for node in tree.body
                 if getattr(node, 'name', '') in ('MenuComparisonError', 'menu_option_changes')]
    env = {}
    exec(compile(tree, str(path), 'exec'), env)
    return env['menu_option_changes'], env['MenuComparisonError']


def fixture(option='Sauce américaine'):
    return {'menu': {
        'items': [{'id': 'item_27', 'type': 'ITEM', 'name': {'fr': 'Sandwich'},
                   'modifier_ids': ['sauces'], 'image': {'url': 'old'}, 'price_info': {'price': 1000}},
                  {'id': 'extra', 'type': 'CHOICE', 'name': {'fr': option},
                   'plu': 'opt:27:3:5', 'price_info': {'price': 100}}],
        'modifiers': [{'id': 'sauces', 'name': {'fr': 'Sauces'},
                       'item_ids': ['extra'], 'min_selection': 0, 'max_selection': 1}],
    }}


class DeliverooOptionComparison(unittest.TestCase):
    def test_same_plu_different_choice(self):
        compare, _ = comparator()
        changes, conflicts = compare(fixture('sroug'), fixture())
        self.assertEqual(len(changes), 1)
        self.assertEqual(conflicts, [{
            'product_id': 'item_27', 'product': 'Sandwich', 'plu': 'opt:27:3:5',
            'published': [['Sauces', 'Sauce américaine']], 'planned': [['Sauces', 'sroug']],
        }])

    def test_photo_and_base_price_changes_are_ignored_but_option_limits_are_not(self):
        compare, _ = comparator()
        live = fixture()
        planned = copy.deepcopy(live)
        planned['menu']['items'][0]['image']['url'] = 'new'
        planned['menu']['items'][0]['price_info']['price'] = 1200
        self.assertEqual(compare(planned, live), ([], []))
        planned['menu']['modifiers'][0]['min_selection'] = 1
        self.assertEqual(len(compare(planned, live)[0]), 1)
        self.assertEqual(compare(planned, live)[1], [])

    def test_incomplete_published_menu_refuses_comparison(self):
        compare, failure = comparator()
        published = fixture()
        published['menu']['modifiers'].clear()
        with self.assertRaises(failure):
            compare(fixture(), published)


if __name__ == '__main__':
    unittest.main()
