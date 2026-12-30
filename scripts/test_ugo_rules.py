"""Regression cases for exact UGO locations, including nested and lettered rows."""
import unittest

import lookup
import norms
import symbols


class SymbolLocations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.cards = norms.database()

    def hits(self, phrase):
        return {r['id'] for r in norms.find(self.cards, phrase)}

    def test_lettered_rows_and_scope(self):
        for suffix in ('поз. 2а', 'позиция 2 а)', 'п. 2А', 'пункт 2а'):
            self.assertEqual(self.hits('ГОСТ 2.728-74, таблица 4, '+suffix), {'U-CElectro'})
        self.assertEqual(self.hits('табл. 4, п. 2б ГОСТ 2.728–74'), {'U-CBipolar'})
        self.assertEqual(self.hits('2.728, табл.4, поз.2'), {'U-CElectro', 'U-CBipolar', 'U-CPlus'})
        self.assertEqual(self.hits('2.728-74, п.2'), {'E-R'})
        self.assertEqual(self.hits('2.728-74, табл. 1, поз. 2а'), {'U-RTap1'})
        for phrase in ('2.728-74, табл.4, поз.21', '2.728-74, табл.4, поз.2г',
                       '2.728-74, поз. 2а', '2.728-74, табл.4а, поз.2а',
                       'ГОСТ Р 2.728-74, табл.4, поз. 2а', '2.728-68, табл.4, поз.2а'):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.hits(phrase), set())

    def test_no_table_number(self):
        self.assertEqual(self.hits('ГОСТ 2.729-68, поз.1б'), {'U-Recorder'})
        self.assertFalse(self.hits('ГОСТ 2.729-68, табл.1, поз.1б'))
        self.assertFalse(self.hits('ГОСТ 2.729-68, п. 4'))
        self.assertEqual(self.hits('ГОСТ 2.729-68, поз.4'), {'U-Scope'})
        row, = lookup.search('', '2.729-68', locator=('position','1а'))
        self.assertEqual(row['rule_pages'], {'U-Meter':[3]})
        self.assertFalse(lookup.reviewed_pages(('clause','поз.1а')))

    def test_pdf_locator_preserves_rows(self):
        row, = lookup.search('', '2.728-74', locator=('table', '4, поз. 2б'))
        self.assertEqual(row['rule_pages'], {'U-CBipolar': [9]})
        self.assertEqual(row['index_pages'], [])
        one, = lookup.search('', '2.728-74', locator=('table', '4'))
        self.assertTrue({'U-CBipolar','U-CElectro'} <= set(one['rule_pages']))
        self.assertFalse(lookup.search('', '2.728-74', locator=('table', '4, поз. 22')))
        self.assertFalse(lookup.search('', '2.728-68', locator=('table', '4, поз. 2б')))

    def test_simple_transformer_has_no_stepped_regulation(self):
        self.assertNotIn('поз. 16', symbols.CHECKS['xfmr'])
        self.assertEqual(self.hits('ГОСТ 2.723-68, табл. 2, поз. 16'), {'U-XStep'})
        self.assertIn('ступенчатого', self.cards['U-XStep']['rule'])


if __name__ == '__main__':
    unittest.main()
