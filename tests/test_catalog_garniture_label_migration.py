import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clean_caisse.catalog_garniture_label_migration import NEW_LABEL, rename_catalog_garniture, rename_catalog_garniture_group_titles

from clean_caisse.catalog_garniture_label_migration import rename_ingredient_and_sauce_group_titles


class CatalogGarnitureRenameTest(unittest.TestCase):
    def test_rename_central_and_both_product_formats_preserves_choice_data(self):
        data = {
            'optionLists': {'garniture': [['Avec garniture', 1.5], 'Sans garniture']},
            'products': [
                {'name': 'Assiette avec garniture', 'optionSelections': {'garniture': [0, 1]}, 'options': [
                    {'key': 'central_garniture', 'max': 1, 'choices': [['AVEC  GARNITURE', 1.5], 'Sans garniture']}
                ]},
                {'options': [{'title': 'Avec garniture', 'values': [
                    {'id': 'g-1', 'label': 'avec garniture', 'extraPrice': 2},
                    {'name': 'Avec garniture maison', 'label': 'Avec garniture', 'price': 3},
                ]}]},
            ],
        }
        self.assertEqual(rename_catalog_garniture(data), {'central_choices': 1, 'product_choices': 2, 'products': 2})
        self.assertEqual(data['optionLists']['garniture'], [[NEW_LABEL, 1.5], 'Sans garniture'])
        self.assertEqual(data['products'][0]['name'], 'Assiette avec garniture')
        self.assertEqual(data['products'][0]['optionSelections'], {'garniture': [0, 1]})
        self.assertEqual(data['products'][0]['options'][0]['choices'], [[NEW_LABEL, 1.5], 'Sans garniture'])
        group = data['products'][1]['options'][0]
        self.assertEqual(group['title'], 'Avec garniture')
        self.assertEqual(group['values'][0], {'id': 'g-1', 'label': NEW_LABEL, 'extraPrice': 2})
        self.assertEqual(group['values'][1]['label'], 'Avec garniture')
        self.assertEqual(rename_catalog_garniture(data), {'central_choices': 0, 'product_choices': 0, 'products': 0})


    def test_group_title_and_product_overrides_use_same_label(self):
        key = 'custom_1788381405465'
        group = {'key': 'central_'+key, 'title': 'Avec garniture',
                 'choices': [['Tomate', 0]], 'max': 1}
        product = {'optionGroupTitles': {key: 'Avec garniture', 'other': 'Sans garniture'},
                   'optionSelections': {key: [0]}, 'options': [group]}
        data = {'products': [product], 'optionListDefs': {key: {'label': 'Avec garniture'}}}
        self.assertEqual(rename_catalog_garniture_group_titles(data), 3)
        self.assertEqual(product['optionGroupTitles'], {key: NEW_LABEL, 'other': 'Sans garniture'})
        self.assertEqual(data['optionListDefs'][key]['label'], NEW_LABEL)
        self.assertEqual(group, {'key': 'central_'+key, 'title': NEW_LABEL,
                                'choices': [['Tomate', 0]], 'max': 1})
        self.assertEqual(product['optionSelections'][key], [0])
        self.assertEqual(rename_catalog_garniture_group_titles(data), 0)


    def test_ingredient_and_sauce_labels_only_change_group_titles(self):
        product = {
            'name': 'Sauces',
            'site_visible': False,
            'optionGroupTitles': {'x': 'choix  des ingredients', 'sauces': 'Sauces'},
            'optionSelections': {'sauces': [0]},
            'options': [
                {'title': 'CHOIX DES INGRÉDIENTS', 'choices': [['Sauces', 1.5]]},
                {'name': 'Garnitures', 'choices': ['Nature'], 'max': 1},
                {'label': 'Sauces supplémentaires', 'choices': ['Sauce américaine']},
            ],
        }
        data = {'products': [product], 'optionLists': {'sauces': ['Garnitures']},
                'optionListDefs': {'sauces': {'title': 'Sauces'}}}
        self.assertEqual(rename_ingredient_and_sauce_group_titles(data), {'group_titles': 5})
        self.assertEqual(product['optionGroupTitles'], {
            'x': 'Choix des ingrédients en plus', 'sauces': 'Choix des sauces'})
        self.assertEqual(product['options'][0], {
            'title': 'Choix des ingrédients en plus', 'choices': [['Sauces', 1.5]]})
        self.assertEqual(product['options'][1]['name'], 'Sans ingrédients')
        self.assertEqual(product['options'][2]['label'], 'Sauces supplémentaires')
        self.assertEqual(product['name'], 'Sauces')
        self.assertEqual(product['optionSelections'], {'sauces': [0]})
        self.assertEqual(data['optionLists'], {'sauces': ['Garnitures']})
        self.assertEqual(rename_ingredient_and_sauce_group_titles(data), {'group_titles': 0})


if __name__ == '__main__':
    unittest.main()
