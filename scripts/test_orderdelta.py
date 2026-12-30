"""Revisions of the order, with an identical schematic and unchanged nets."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

import issuedelta
import projectaudit
from test_issuedelta import records, delta


def ordered(csv, *, fitted=False, comment_mpn=False):
    report, cad, audit = records()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'order.csv'
        path.write_text(csv, encoding='utf-8')
        digest = sha256(path.read_bytes()).hexdigest()
        rows, columns = projectaudit.bom_rows(path, comment_mpn)
    report['sources']['bom/order.csv'] = digest
    audit.update(bom_rows=rows, bom=dict(file='order.csv', sha256=digest, columns=columns,
                                        fitted=fitted, comment_mpn=comment_mpn))
    return report, cad, audit


class OrderChanges(unittest.TestCase):
    def test_only_order_changed(self):
        old = ordered('Reference;Value;Мощность;MPN\nR1;1k;1 W;ABC\n')
        new = ordered('Reference;Value;Power;MPN\n\nR1;1k;250 мВт;ABC\n')
        change = delta(old,new)
        self.assertEqual(change['status'], 'changed')
        self.assertTrue(change['topology']['equal'])
        self.assertFalse(any(change['parts'].values()))
        self.assertEqual(change['changed_inputs'], ['bom'])
        item, = change['order']['fields']['Power']['examples']
        self.assertEqual((item['ref'],item['before_line'],item['after_line']), ('R1',2,3))
        self.assertEqual(item['relation'], 'different')
        self.assertIn("R1 · строка 2 → 3 · '1 W' → '250 мВт'", '\n'.join(issuedelta.describe(change)))
        equivalent = ordered('Reference;Value;Power;MPN\nR1;1k;1000 мВт;ABC\n')
        change = delta(old,equivalent)
        self.assertEqual(change['order']['fields']['Power']['examples'][0]['relation'], 'same')
        self.assertIn('равные величины', '\n'.join(issuedelta.describe(change)))

    def test_move_or_split_a_group_preserves_assignment_and_quantity(self):
        old = ordered('Reference;Qty;Value;DNP\nXS1,XS2;2;XS1 — Вход. XS2 — Выход.;0\n')
        new = ordered('Reference;Qty;Value;Монтаж\nXS2;1;Выход;Да\nXS1;1;Вход;Да\n')
        change = delta(old,new)
        self.assertEqual(change['status'], 'same')
        self.assertEqual(change['order']['status'], 'same')
        self.assertFalse(change['order']['same_file'])
        self.assertIn('Файлы BOM различны', ' '.join(change['warnings']))
        changed = ordered('Reference;Qty;Value;Монтаж\nXS2;1;Выход;Да\nXS1;0;Вход;Нет\n')
        order = delta(old,changed)['order']
        self.assertEqual(order['status'],'changed')
        self.assertEqual(set(order['fields']), {'dnp','quantity'})
        self.assertEqual(order['fields']['quantity']['examples'][0]['after'], 0)

    def test_no_invented_deletion_and_no_inferred_quantity(self):
        report = ordered('Reference;Value;MPN\nR1;1k;A\n')
        for before, after, code in ((records(), report, 'added'), (report, records(), 'removed')):
            change = delta(before,after)['order']
            self.assertEqual(change['status'], code)
            self.assertFalse(change['missing'] or change['added'])
        partial = ordered('Reference;Value\nR1;1k\n')
        change = delta(report,partial)
        self.assertEqual(change['status'], 'unchecked')
        self.assertEqual(change['order']['unchecked_columns'], ['mpn'])
        invalid = ordered('Reference;Qty\nXS1,XS2;1\n')
        self.assertIn('количество', ' '.join(delta(invalid,invalid)['order']['gaps']))
        unknown = ordered('Reference;Value\nXS1,XS2;XS1 — Л. XS1 — П. XS2 — Л.\n')
        self.assertEqual(delta(unknown,unknown)['status'],'unchecked')

    def test_filters_or_corrupt_record_limit_evidence(self):
        src = 'Reference;MPN\nXS1,XS2;ABC\n'
        before = ordered(src)
        self.assertEqual(delta(before,ordered(src,fitted=True))['order']['status'],'unchecked')
        for field, value in (('line',0),('group_size',1),('mpn','different'),('mpn',42)):
            damaged = deepcopy(before)
            damaged[2]['bom_rows']['XS1'] = dict(damaged[2]['bom_rows']['XS1'], **{field:value})
            with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                delta(before,damaged)
        damaged = deepcopy(before)
        damaged[2]['bom']['sha256'] = '0'*64
        with self.assertRaisesRegex(ValueError,'BOM'):
            delta(before,damaged)

    def test_membership_even_when_values_match(self):
        before = ordered('Reference;MPN\nXS1;A\nR1;B\n')
        after = ordered('Reference;MPN\nXS2;A\nR1;C\n')
        result = delta(before,after)['order']
        self.assertEqual(result['added'], ['XS2'])
        self.assertEqual(result['missing'], ['XS1'])
        self.assertEqual(result['fields']['mpn']['examples'][0]['ref'], 'R1')
