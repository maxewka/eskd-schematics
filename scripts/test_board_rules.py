"""Check the engineering distinctions behind the bare-board handoff."""
import unittest

import norms


class BoardReferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.cards = norms.database()

    def hits(self, phrase):
        return {r['id']: r for r in norms.find(self.cards, phrase)}

    def test_missing_copper_is_conditional(self):
        matches = self.hits('2.417-91, п. 30')
        self.assertEqual({k: r['kind'] for k, r in matches.items()},
                         {'B-NoCopper': '+', 'B-Carrier': '!'})
        self.assertIn('комплект', matches['B-NoCopper']['rule'])
        self.assertIn('спецификац', matches['B-Carrier']['rule'])
        self.assertEqual(self.hits('2.417-91, п.7')['B-Dimensions']['pages'], '2 3')
        self.assertEqual(self.hits('2.417-91, п.18')['B-PartialView']['pages'], '3 4')
        self.assertIn('утолщённой штрихпунктирной', self.cards['B-Keepout']['rule'])

    def test_data_are_documents_not_files(self):
        matches = self.hits('ГОСТ 2.123-93, п. 4.5')
        self.assertEqual(set(matches), {'B-VN', 'B-VNLimit'})
        self.assertIn('трёх документах', matches['B-VNLimit']['rule'])
        self.assertEqual(matches['B-VNLimit']['kind'], '+')
        self.assertEqual(self.hits('ГОСТ 2.123-93, п. 4.6')['B-VNLocation']['kind'], '!')
        self.assertEqual(set(self.hits('2.123, п. 4.10')), {'B-CadSheets', 'B-CrossRef'})
        self.assertEqual(self.hits('2.123, табл. 1')['B-CadAssembly']['pages'], '5 6')

    def test_table_1_roles(self):
        table = self.hits('ГОСТ 2.123-93, таблица 1')
        for i, subject in enumerate(['фотошаблона', 'сверления', 'контура', 'контроля'], 1):
            row = table[f'B-CadT{i}']
            self.assertTrue(row['subject'].startswith(f'Т{i}М'))
            self.assertIn(subject, row['subject'])
            self.assertEqual(row['pages'], '6')
