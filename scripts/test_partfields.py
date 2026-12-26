"""Unit spelling is separable from symbol identity, conditions and MPN."""

from decimal import localcontext
import csv
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import partfields
from pe3review import brief, review, value_clue


def observations(value, name, note='', *, ref='R1', mpn='', **fields):
    part = dict(value=value, MPN=mpn, **fields)
    return partfields.evidence(ref, part, SimpleNamespace(name=name, note=note))


def statuses(*args, **kw):
    return [r['result'] for r in observations(*args, **kw)]


class Fields(unittest.TestCase):
    def test_clues_never_treat_an_absent_or_longer_number_as_a_suffix(self):
        entry = dict(value="IC72", mpn="IC720", note="", issues=[])
        self.assertEqual(value_clue(entry), "compare_text")
        entry["mpn"] = "IC72-PQ"
        self.assertEqual(value_clue(entry), "mpn_prefix")
        entry["value"] = entry["note"] = "SLEEP"
        self.assertEqual(value_clue(entry), "note_exact")
        for code, issues in (("", []), ("IC72-PQ", [dict(code="mpn")])):
            entry.update(mpn=code, issues=issues)
            self.assertEqual(value_clue(entry), "check_mpn")

    def test_clues_never_cancel_review(self):
        with tempfile.TemporaryDirectory() as folder:
            xml, table = [Path(folder)/f for f in ("x.xml", "pe.csv")]
            xml.write_text("""<export><components><comp ref="DA1"><value>DEMO20</value>
              <fields><field name="MPN">DEMO20Z</field></fields>
              <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
              </components><nets><net name="A" code="1"><node ref="DA1" pin="1"/></net>
              <net name="B" code="2"><node ref="DA1" pin="2"/></net></nets></export>""", encoding="utf-8")
            for article, hint in (("DEMO20Z", "mpn_prefix"), ("DEMO20Y", "check_mpn")):
                with table.open('w', encoding='utf-8-sig', newline='') as fp:
                    csv.writer(fp).writerows([["Поз. обозначение", "Наименование", "Кол.", "Примечание"],
                                              ["DA1", "Микросхема "+article, 1, ""]])
                summary = brief(review(xml, table=table))
                self.assertEqual(summary["value_clues"], {hint: ["DA1"]})
                self.assertEqual(summary["review_by_code"]["value"], ["DA1"])

    def test_equivalent_single_values(self):
        for key, source, target in [
            ('Voltage', '250 mV', '0,25 В'),
            ('Voltage', '0.5 kV', '500 В'),
            ('Voltage', '10 µV', '0,01 мВ'),
            ('Voltage', '1 μV', '1 мкВ'),
            ('Power', '125mW', '0,125 Вт'),
            ('Power', '0.25W at 40 °C', '250 мВт при +40 °С'),
            ('Power', '0.25 W @ -20°C', '0,250 Вт при −20 °C'),
            ('Tolerance', '0.50%', '±0,5 %'),
            ('Dielectric', 'Polypropylene', 'полипропилен'),
            ('Dielectric', 'Polyester', 'полиэстер'),
            ('Dielectric', 'X5R', 'X5R'),
        ]:
            with self.subTest(key=key, source=source):
                self.assertEqual(statuses('1k', '1 кОм', target, **{key: source}), ['same'])

    def test_no_rounding_under_a_short_context(self):
        with localcontext() as ctx:
            ctx.prec = 3
            self.assertEqual(statuses('1k', '1 кОм, 0,20000000000001 Вт', Power='200 mW'), ['different'])

    def test_no_silent_prefix_or_material_substitution(self):
        for key, source, bad in [
            ('Voltage', '100 mV', '100 В'),
            ('Power', '2 mW', '2 МВт'),
            ('Power', '1 W', '1 В'),
            ('Tolerance', '1%', '0,1%'),
            ('Dielectric', 'C0G', 'NP0'),
            ('Dielectric', 'X7R', 'X5R'),
            ('Dielectric', 'C0G', 'С0G'),
            ('Dielectric', 'NP0', 'NPO'),
        ]:
            with self.subTest(name=bad):
                self.assertNotEqual(statuses('1k', '1 кОм, ' + bad, **{key: source}), ['same'])

    def test_rating_condition_is_part_of_the_value(self):
        for text in [
            '2 Вт',
            '2 Вт при 25 °С',
            '2 Вт при 100 °C',
            '2 Вт (40 °C)',
            '2 Вт, 40 °C',
            '2 Вт, 2 Вт при 40 °C',
        ]:
            with self.subTest(text=text):
                self.assertNotIn('same', statuses('1k', text, Power='2 W at 40 °C'))
        self.assertNotIn('same', statuses('1k', '2 Вт при 40 °С', Power='2 W'))
        self.assertNotIn('same', statuses('1k', '2 Вт', Power='2 W at ambient'))
        self.assertEqual(statuses('1k', '1 %', Tolerance='±1%'), ['condition'])

    def test_id_is_not_a_publication_of_the_parameters(self):
        for code in ('SAMPLE-25V-X5R', '25V', 'ORDER 25 В X5R'):
            findings = observations('10n', code, Voltage='25 V', Dielectric='X5R', mpn=code, ref='C1')
            self.assertEqual([f['result'] for f in findings], ['missing', 'missing'])

    def test_no_substring_match_for_fractions_ranges_and_modifiers(self):
        values = [
            '2 Вт имп.',
            '1/2 Вт',
            '1 / 2 Вт',
            '0,2 Вт',
            '1–2 Вт',
            '1...2 Вт',
            '2 Вт / 3 Вт',
            '2 Вт max',
            '2 Вт при иной температуре',
            '≥2 Вт',
            'не более 2 Вт',
            'меньше 2 Вт',
            '12 Вт',
            '±2 Вт',
            '2 Вт/К',
            '2 Вт на пару',
            '2 Вт × 2',
            '1 002 Вт',
        ]
        for target in values:
            with self.subTest(target=target):
                self.assertNotIn('same', statuses('1k', 'Резистор, ' + target, Power='2 W'))
        for target in [
            '25 VAC',
            '25 В AC',
            '25 В~',
            '25 В (AC)',
            '25 В постоянного тока',
            '25 В=',
            '25 Vdc',
            '+25 В',
            '±25 В',
            '-25 В',
            '25 В, 16 В',
            'до 25 В',
        ]:
            with self.subTest(target=target):
                self.assertNotIn('same', statuses('1k', 'Элемент, ' + target, Voltage='25V'))

    def test_value_qualifications_must_parse_completely(self):
        for extra in (
            'pulse',
            'at 25°',
            'AC',
            ' DC',
            '/ 1/2 W',
            'or 10V',
            '±20/−10%',
            'to 40V',
            'X5R X7R',
            ';',
            '~',
            '/',
        ):
            with self.subTest(extra=extra):
                self.assertFalse(partfields._value_specs('C1', '22n / 25 V ' + extra))
        self.assertEqual(statuses('22 nF / 0.1 kV X7R', '22 нФ, 100 В, X7R', ref='C1'), ['same', 'same'])
        self.assertEqual(statuses('10k 5%', '10 кОм ±1 %'), ['different'])
        self.assertEqual(statuses('1k / 0.1W', '1 кОм'), ['missing'])

    def test_component_and_value_conflict_surfaces(self):
        entries = observations('10 nF / 100 V', '10 нФ, 50 В', Voltage='50 V', ref='C1')
        self.assertEqual([e['origin'] for e in entries], ['Voltage', 'Value'])
        self.assertEqual([e['result'] for e in entries], ['same', 'different'])
        self.assertEqual(entries[1]['other_source'], '50 V')

    def test_printed_qualifiers_with_unchanged_nominal_and_code(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            xml, table = path / 'test.xml', path / 'parts.csv'
            x = """<export><components><comp ref="C1"><value>47nF / 25V X5R</value>
            <fields><field name="MPN">DEMO-25V-X5R</field></fields>
            <units><unit name="A"><pins><pin num="1"/><pin num="2"/></pins></unit></units>
            </comp></components><nets><net name="A" code="1"><node ref="C1" pin="1"/></net>
            <net name="B" code="2"><node ref="C1" pin="2"/></net></nets></export>"""
            xml.write_text(x, encoding='utf-8')

            def run(text):
                with table.open('w', encoding='utf-8', newline='') as fp:
                    csv.writer(fp).writerows(
                        [['Поз. обозначение', 'Наименование', 'Кол.', 'Примечание'], ['C1', text, 1, '']]
                    )
                return brief(review(xml, table=table))

            good = run('47 нФ, 25 В, X5R, DEMO-25V-X5R')
            self.assertEqual(good['parameter_checks'], {'same': 2})
            self.assertEqual(good['qualified_values'], 1)
            self.assertFalse(good['review'] or good['conflicts'] or good['review_by_code'])
            bad = run('47 нФ, 2,5 В, X7R, DEMO-25V-X5R')
            self.assertEqual(bad['parameter_checks'], {'different': 2})
            self.assertEqual(bad['qualified_values'], 0)
            self.assertEqual(bad['review_by_code']['qualifier'], ['C1'])
            self.assertEqual(
                [f['field'] for f in bad['fields_to_review']], ['Value / Voltage', 'Value / Dielectric']
            )
            changed = run('470 нФ, 25 В, X5R, DEMO-25V-X5R')
            self.assertEqual(changed['conflicts'][0]['code'], 'rating')
            self.assertEqual(changed['qualified_values'], 0)
            no_code = run('47 нФ, 25 В, X5R, DEMO-25V-X5R-REVISED')
            self.assertEqual(no_code['review'][0]['code'], 'mpn')
            xml.write_text(
                x.replace('<fields>', '<fields><field name="Voltage">16 V</field>'), encoding='utf-8'
            )
            stale = run('47 нФ, 25 В, X5R, DEMO-25V-X5R')
            self.assertEqual(stale['review'][0]['code'], 'source_parameter')
            self.assertEqual(stale['qualified_values'], 0)


if __name__ == '__main__':
    unittest.main()
