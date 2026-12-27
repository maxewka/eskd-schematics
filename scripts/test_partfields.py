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
    def test_brief_preserves_why_identical_fragments_need_review(self):
        # A visible value in a range is not the same evidence as an isolated rating.
        findings = []
        for ref, text in [('C1', '35 В'), ('C2', '16–35 В'), ('C3', '35 В')]:
            value, = observations('10n', text, Voltage='50 V', ref=ref)
            findings.append(dict(code='component_field', **value))
        groups = brief(dict(review=findings))['fields_to_review']
        self.assertEqual([(i['result'], i['refs']) for i in groups],
                         [('different', ['C1', 'C3']), ('ambiguous', ['C2'])])
        self.assertTrue(all(i['detected'] == ['35 В'] for i in groups))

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

    def test_signed_deviation_does_not_hide_an_adjacent_voltage(self):
        for sign in ('+', '−', '-'):
            for gap in ('', ' '):
                deviation = sign + gap + '5 %'
                for tail in ('35 В ' + deviation, deviation + ' 35 В'):
                    with self.subTest(tail=tail):
                        voltage, tolerance = observations(
                            '2u2', 'QX-103 2,2 мкФ ' + tail, ref='C3', mpn='QX-103',
                            Voltage='50V', Tolerance='5%',
                        )
                        self.assertEqual((voltage['result'], voltage['detected']), ('different', ['35 В']))
                        self.assertEqual((tolerance['result'], tolerance['detected']), ('ambiguous', [deviation]))
                absolute = sign + gap + '0,25 пФ'
                voltage, tolerance = observations('4p7', '4,7 пФ 50 В ' + absolute, ref='C1',
                                                  Voltage='50V', Tolerance='±0.25pF')
                self.assertEqual(voltage['result'], 'same')
                self.assertEqual((tolerance['result'], tolerance['detected']), ('ambiguous', [absolute]))

    def test_signed_deviations_never_certify_ranges_or_asymmetric_limits(self):
        for voltage in ('−50 В', '- 50 В', '+50 В', '35-50 В', '35 − 50 В',
                        '35 В - 50 В', '50 В, −50 В', '50 В − 50 В'):
            with self.subTest(voltage=voltage):
                self.assertNotIn('same', statuses('2u2', '2,2 мкФ ' + voltage + ' +5 %',
                                                  ref='C3', Voltage='50 V'))
        for limits in ('+5/−10 %', '+10 %/-5 %', '+5 % −5 %', '− 5 % + 10 %',
                       '1-5 %', '1 % - 5 %', '5 % − 5 %', '±5 % + 5 %'):
            with self.subTest(limits=limits):
                self.assertNotIn('same', statuses('2u2', '2,2 мкФ 35 В ' + limits,
                                                  ref='C3', Tolerance='5%'))
        self.assertFalse(partfields._value_specs('C3', '2u2 35 V +5 %'))
        self.assertEqual(statuses('2u2', '2,2 мкФ 35 В +/-5 %', ref='C3',
                                  Voltage='35V', Tolerance='5%'), ['same', 'same'])

    def test_symmetric_tolerance_has_a_dimension(self):
        for ref, value, source, printed in (
            ('C1', '4.7pF', '+/- 0.25 pF', '4,7 пФ ±0,00025 нФ'),
            ('R1', '5mΩ', '±0.001 ohm', '5 мОм±1 мОм'),
            ('L1', '2u2', '±100nH', '2,2 мкГн ±0,1 мкГн'),
            ('R1', '10k', '+/- 1%', '10 кОм ±1 %'),
        ):
            with self.subTest(source=source):
                result = observations(value + ' ' + source, printed, ref=ref, Tolerance=source)
                self.assertEqual([r['result'] for r in result], ['same', 'same'])
                self.assertEqual(result[0]['field'], 'Tolerance')
        for printed in ('±0,25 %', '±0,25 пФ/°C', '±0,25 пФ и ±0,1 пФ', '±0,25 нФ',
                        '±0,25 пГн', '0,25 пФ', '+0,25 пФ', '−0,25 пФ', '±0,25 пФ при 25 °С'):
            with self.subTest(printed=printed):
                self.assertNotEqual(statuses('4p7', '4,7 пФ, ' + printed, ref='C1',
                                             Tolerance='±0.25 pF'), ['same'])
        self.assertEqual(statuses('4p7', '4,7 пФ ±0,25 нГн', ref='C1',
                                  Tolerance='±0.25 nH'), ['unsupported'])
        self.assertEqual(statuses('1k', '1 кОм ±1 Ом', Tolerance='1%'), ['condition'])
        self.assertFalse(partfields._value_specs('R1', '1/8 W'))

    def test_absolute_tolerance_conflict_preserves_both_sources(self):
        source, value = observations('4.7pF±0.5pF', '4,7 пФ ±0,25 пФ',
                                     ref='C1', Tolerance='±0.25pF')
        self.assertEqual(source['result'], 'same')
        self.assertEqual(value['result'], 'different')
        self.assertEqual(value['other_source'], '±0.25pF')

    def test_comma_between_fields_is_distinct_from_the_decimal_comma(self):
        self.assertEqual(statuses('100n/25V X7R', '0,1 мкФ,25 В,X7R', ref='C1'), ['same', 'same'])
        self.assertEqual(statuses('100n/25V', '0,1 мкФ,2,5 В', ref='C1'), ['different'])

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
        self.assertEqual(statuses('1k', '±1 % при 40 °С, 1 %', Tolerance='1%'), ['condition'])
        self.assertEqual(statuses('4p7', '4,7 пФ ±0,25 пФ при 25 °С', ref='C1',
                                  Tolerance='±0.25pF at 25 °C'), ['same'])

    def test_id_is_not_a_publication_of_the_parameters(self):
        for code in ('SAMPLE-25V-X5R', '25V', 'ORDER 25 В X5R'):
            findings = observations('10n', code, Voltage='25 V', Dielectric='X5R', mpn=code, ref='C1')
            self.assertEqual([f['result'] for f in findings], ['missing', 'missing'])
        self.assertFalse(observations('10n/25V', '10 нФ, 25 В', mpn='10n/25V', ref='C1'))

    def test_group_sum_uses_only_the_nominal(self):
        with tempfile.TemporaryDirectory() as folder:
            xml, table = [Path(folder) / f for f in ('bank.xml', 'pe.csv')]
            xml.write_text("""<export><components>
            <comp ref="C1"><value>4p7/50V</value>
              <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
            <comp ref="C2"><value>4.7pF ±0.25pF</value>
              <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
            </components><nets>
            <net name="A" code="1"><node ref="C1" pin="1"/><node ref="C2" pin="1"/></net>
            <net name="B" code="2"><node ref="C1" pin="2"/><node ref="C2" pin="2"/></net>
            </nets></export>""", encoding='utf-8')

            def read(name):
                with table.open('w', encoding='utf-8', newline='') as fp:
                    csv.writer(fp).writerows([
                        ['Поз. обозначение', 'Наименование', 'Кол.', 'Примечание'],
                        ['C1', '4,7 пФ, 50 В', 1, 'Сумма 9,4 пФ'],
                        ['C2', name, 1, 'Сумма 9,4 пФ'],
                    ])
                return review(xml, table=table)

            good = read('4,7 пФ ±0,25 пФ')
            self.assertFalse(good['conflicts'] or good['review'])
            self.assertEqual(good['qualified_values'], ['C1', 'C2'])
            group, = good['candidates_to_review']
            self.assertEqual(group['total_notes'][0]['result'], 'same')
            self.assertEqual(group['equivalent_si'], '9.4E-12')
            bad = read('4,7 пФ ±0,5 пФ')
            self.assertEqual(bad['review'][0]['result'], 'different')
            self.assertEqual(bad['qualified_values'], ['C1'])
            wrong = read('47 пФ ±4,7 пФ')
            self.assertEqual(wrong['conflicts'][0]['code'], 'rating')
            xml.write_text(xml.read_text(encoding='utf-8').replace(
                '<value>4p7/50V</value>', '<value>4p7/50V</value><property name="MPN" value="4p7/50V"/>'
            ), encoding='utf-8')
            group, = read('4,7 пФ ±0,25 пФ')['candidates_to_review']
            self.assertIsNone(group['equivalent_si'])
            self.assertEqual(group['total_notes'][0]['result'], 'unknown')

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
