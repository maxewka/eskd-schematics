"""Offline regression and synthetic negative cases for the handbook and draft issue."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz
import docset
import handbook
import layoutreview
import norms
import structure
from ensure_gost import ensure
import pe3pdf

ROOT = norms.ROOT
DEMO = ROOT/'examples'


class HandbookTests(unittest.TestCase):
    def test_docset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'x').write_bytes(b'demo')
            plan, actual = root/'plan.csv', root/'actual.csv'
            h = 'Изделие,Исполнение,Вид,Обозначение,Версия'
            plan.write_text(h+'\nP,00,Э3,D,1\nP,01,Э3,D,1\n',encoding='utf8')
            def deliver(rows):
                actual.write_text(h+',Файл\n'+rows,encoding='utf8')
                return docset.check(plan,actual)['issues']
            self.assertFalse(deliver('P,00,Э3,D,1,x\nP,01,Э3,D,1,x'))
            self.assertEqual(len(deliver('P,00,Э3,D,2,x')),2)
            with self.assertRaises(ValueError):
                deliver('P,00,Э3,D,1,../x')

    def test_in_sync(self):
        skill = (ROOT/'SKILL.md').read_text(encoding='utf8')
        self.assertEqual(skill,handbook.sync(skill))
        for url in re.findall(r'\]\(([^)]+)\)',skill):
            if not url.startswith(('https:', 'http:')):
                self.assertTrue((ROOT/url.split('#')[0]).exists(),url)
        self.assertFalse(norms.audit(norms.database()[0]))

    def test_disagreeing_digest(self):
        records = norms.rows('rules.csv')
        records[0]['sha256']='0'*64
        with patch.object(norms,'rows',side_effect=[norms.rows('catalog.csv'),records]):
            with self.assertRaises(ValueError):
                norms.database()

    def test_modalities(self):
        _,cards = norms.database()
        self.assertEqual({r['kind'] for r in norms.find(cards,'5.5.1') if '2.701' in r['standard']},{'!','~'})
        self.assertEqual(norms.find(cards,'земля')[0]['id'],'E-Ground')
        self.assertEqual(cards['P-Blank']['kind'],'+')
        self.assertEqual(cards['S-Gap']['pages'],'7 8')
        self.assertEqual(cards['D-Use']['kind'],'>')

    def test_column_rules_preserve_exceptions_and_copy_limits(self):
        _, cards = norms.database()
        group, missing = norms.clause_list(cards, 'ГОСТ Р 2.105-2019, пп. 7.1–7.5')
        self.assertFalse(missing)
        self.assertEqual([r['id'] for r in group],
                         ['TD-Section','TD-Heading','TD-Notes','TD-Row','TD-Align','TD-Type'])
        self.assertEqual({r['kind'] for r in group if r['clause']=='7.5'},{'!', '+'})
        self.assertEqual(norms.find(cards,'ГОСТ Р 2.105-2026 п. 7.5'),[])
        cmd = [sys.executable,'-B',str(ROOT/'scripts/norms.py'),'ГОСТ Р 2.105-2019, п. 7.5']
        entries = json.loads(subprocess.check_output([*cmd,'--json']))
        for entry in entries:
            self.assertIn('Раннее издание',entry['copy_note'])
            self.assertTrue(entry['rf_snapshot']['amendments'])
        report = subprocess.check_output(cmd, text=True)
        for expected in ('машинописном способе','Записей об изменениях','Раннее издание','Текстовый документ с графами'):
            self.assertIn(expected,report)

    def test_parallel_and_crossings(self):
        h = ((0,0),(10,0))
        v = ((6,-1),(6,2))
        faults, crosses = layoutreview.distances([h,v,((1,2),(4,2))],[.35,.35,.35],set())
        self.assertEqual(crosses,[(6,0)])
        self.assertEqual(faults[0]['rule'],'S-Gap')
        self.assertEqual(layoutreview.distances([h,v],[.5,.5],{(6,0)}),([],[]))
        self.assertEqual(layoutreview.distances([h],[.1],set())[0][0]['rule'],'S-Width')
        self.assertEqual(layoutreview.distances([h,((10,2),(20,2))],[.35,.35],set()),([],[]))

    def test_layout(self):
        svg = DEMO/'rlc/E3.svg'
        self.assertFalse(layoutreview.rank([svg,svg])[0]['candidates'])
        with self.assertRaises(ValueError):
            layoutreview.rank([svg, DEMO/'rc.svg'])

    @unittest.skipUnless(any(p.is_file() for p in pe3pdf.FONTS),'OSIFont')
    def test_blocks(self):
        for name in ['amp','mcu','isolation','pwm']:
            structure.diagram(json.loads((DEMO/(name+'.json')).read_text(encoding='utf8')))

    @unittest.skipUnless(shutil.which('inkscape') and shutil.which('kicad-cli'),'KiCad + Inkscape')
    def test_issue(self):
        try:
            font = ensure(True)
        except (ValueError,OSError,RuntimeError) as err:
            self.skipTest(str(err))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'set'
            sch = DEMO/'kicad-rc/rc.kicad_sch'
            original = sch.read_bytes()
            def call(tool,*args):
                return subprocess.run([sys.executable,'-B',ROOT/'scripts'/tool,*args],
                                      capture_output=True,timeout=120)
            result = call('issue.py',sch,out,'--font',font,'--version','1','--electronic','--strict')
            self.assertEqual(result.returncode,1,result.stderr)
            self.assertEqual(original,sch.read_bytes())
            self.assertTrue((out/'PE3.review/001.png').exists())
            self.assertEqual(len(json.loads((out/'checks.json').read_text(encoding='utf8'))['positions']),4)
            self.assertEqual(call('issue.py',sch,out).returncode,2)
            bad = out/'wrong.csv'
            bad.write_text((out/'PE3.csv').read_text(encoding='utf-8-sig').replace('C1,','C7,'),encoding='utf8')
            self.assertEqual(call('issue.py',sch,out/'bad','--list',bad,'--font',font).returncode,2)
            self.assertFalse((out/'bad').exists())
            with fitz.open(out/'E3.pdf') as doc:
                doc.fullcopy_page(0)
                pdf = out/'double.pdf'
                doc.save(pdf)
            result = call('pdfcheck.py',pdf,'--form','E3','--form1-pages','2')
            self.assertEqual(result.returncode,0,result.stdout)
            self.assertEqual(call('pdfcheck.py',pdf,'--form','PE3','--form1-pages','2').returncode,2)


if __name__ == '__main__':
    unittest.main()
