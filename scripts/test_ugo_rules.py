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

    def test_unnumbered_and_numbered_annex_in_same_edition(self):
        phrase = 'ГОСТ 2.736-68, '
        for loc in ('прил. 2, поз. 1а', 'приложение 2, позиция 1а', 'прил.2', 'прил.2, поз.1'):
            self.assertEqual(self.hits(phrase + loc), {'U-PiezoGrid'})
        for loc in ('прил. 2, поз. 1б', 'прил. 1, поз. 1а', 'приложение, поз. 1а'):
            self.assertFalse(self.hits(phrase + loc))
        self.assertEqual(self.hits(phrase + 'табл. 1, поз. 1а'), {'U-Piezo'})
        row, = lookup.search('', '2.736-68', locator=('annex','2, поз. 1а'))
        self.assertEqual(row['rule_pages'], {'U-PiezoGrid':[13]})
        row, = lookup.search('', '2.768-90', locator=('annex','поз. 1'))
        self.assertEqual(row['rule_pages'], {'U-CellGrid':[8,9]})
        self.assertFalse(lookup.reviewed_pages(('clause','прил.2, поз.1а')))
        self.assertEqual(self.hits('2.768-90, приложение'), {'U-CellGrid','U-CoupleGrid'})

    def test_digital_and_analog_marks(self):
        self.assertEqual(self.hits('ГОСТ 2.759-82, табл.4, поз.1.1'), {'U-OpAmp'})
        self.assertEqual(self.hits('ГОСТ 2.759-82, п.1.1'), {'U-AnalogLink'})
        self.assertIn('коррекции нуля', self.cards['U-Offset']['rule'])
        self.assertIn('без внутренних', self.cards['U-Free']['rule'])
        self.assertEqual(self.hits('ГОСТ 2.743-91, табл.4, поз.28'), {'U-ThreeState'})
        self.assertEqual(self.hits('ГОСТ 2.743-91, табл.3, поз.4'), {'U-OutputInv'})
        self.assertEqual(self.hits('ГОСТ 2.743-91, табл.6, поз.4'), {'U-Nor3'})

    def test_semiconductor_examples(self):
        self.assertEqual(self.hits('ГОСТ 2.730-73, табл.5, поз.8а'), {'U-CommonCathode'})
        self.assertEqual(self.hits('ГОСТ 2.730-73, табл.5, поз.8'),
                         {'U-CommonAnode', 'U-CommonCathode'})
        self.assertEqual(self.cards['U-CommonAnode']['pages'], '5')
        self.assertEqual(self.cards['U-CommonCathode']['pages'], '6')
        self.assertEqual(self.cards['U-CommonCathode']['kind'], '>')

    def test_device_families_use_specific_roles_and_locations(self):
        for doc,place,key in (
                ('722-68','табл.1, поз.5б','MachineStar'),('725-68','табл.3, поз.22в','PhonePlug3'),
                ('726-68','поз.1б','Pantograph'),('731-81','табл.2, поз.2б','TubeTriode'),
                ('733-68','табл.2, поз.9','IonSolid'),('734-68','табл.1, поз.14','WaveBend'),
                ('737-68','табл.1, поз.4','LinkAmplifier'),('741-68','табл.1, поз.8','Loudspeaker'),
                ('744-68','поз.1','SparkStandard'),('745-68','п.2','HeatRotation'),
                ('746-68','табл.1, поз.4','LaserGen'),('752-71','табл.2, поз.1г','TeleAlternate'),
                ('757-81','поз.2','SwitchStageCount'),('758-81','табл.1, поз.10','SignalPeriod'),
                ('761-84','табл.2, поз.6','FibreBranch'),('762-85','табл.1, поз.12','FdmTest'),
                ('763-85','табл.1, поз.8','PcmSample'),('764-86','табл.1, поз.5','IndicatorSeven'),
                ('765-87','табл.2, поз.1','StorageArray'),('766-88','табл.1, поз.1','TdmPrimary'),
                ('767-89','табл.3, поз.1','RelayMax')):
            with self.subTest(doc=doc):
                self.assertIn('U-'+key,self.hits('ГОСТ 2.'+doc+', '+place))
        self.assertIn('нельзя',self.cards['U-TeleDevice']['rule'])
        self.assertIn('не допускается',self.cards['U-HeatRotation']['rule'])
        self.assertEqual(self.cards['U-IndicatorCommon']['kind'],'>')
        self.assertEqual(self.cards['U-RelayMaxV']['kind'],'>')
        self.assertFalse(self.hits('ГОСТ 2.757-81, табл.1, поз.2'))


if __name__ == '__main__':
    unittest.main()
