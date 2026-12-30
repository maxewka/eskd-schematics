"""Fault-injection tests on local manufacturing data from the synthetic KiCad fixture."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import camcheck as cam
import pcbpackage as pkg


DEMO = Path(__file__).resolve().parents[1]/'examples'/'pcb'
BOARD, REQUEST = DEMO/'board.kicad_pcb', DEMO/'register.json'


class Registration(unittest.TestCase):
    def setUp(self):
        self.plan = pkg.declaration(REQUEST)

    def verify(self, plan):
        return pkg.register(plan, 'ПРИМЕР.001','1','A')

    def test_five_docs_ten_files(self):
        index, note = self.verify(self.plan)
        self.assertIn('ведомость',note)
        self.assertEqual(len(index),10)
        self.assertEqual(len(set(index.values())),5)
        self.assertEqual(self.verify(None)[0],{})
        self.plan['vn'] = None
        with self.assertRaisesRegex(ValueError,'Более трёх'):
            self.verify(self.plan)

    def test_three_docs_ten_files(self):
        docs = self.plan['documents']
        docs[2]['roles'] += docs[3]['roles'] + docs[4]['roles']
        self.plan['documents'] = docs[:3]
        self.plan['vn'] = None
        self.plan['documentation'] = [d['code'] for d in docs[:3]]
        index, note = self.verify(self.plan)
        self.assertEqual(len(index),10)
        self.assertIn('без ВН',note)
        self.plan['documentation'].pop()
        with self.assertRaisesRegex(ValueError,'п. 4.6'):
            self.verify(self.plan)

    def test_incomplete_or_conflicting_declarations(self):
        for key in ('drawing','version','revision','extra'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.verify(dict(self.plan, **{key:'B'}))
        for change in [
            lambda p: p['documents'][0]['roles'].pop(),
            lambda p: p['documents'][0]['roles'].append('B.Cu'),
            lambda p: p['documents'][0]['roles'].append('F.Paste'),
            lambda p: p['documents'][0].update(code=p['documents'][1]['code']),
            lambda p: p['documents'][0].update(version=''),
            lambda p: p['vn']['entries'].pop(),
            lambda p: p['vn']['entries'].append('Копия'),
            lambda p: p['vn'].update(code=p['documents'][0]['code']),
            lambda p: p['documentation'].append('Лишняя'),
            lambda p: p['documents'][1].update(code='=1+1'),
        ]:
            plan=deepcopy(self.plan)
            change(plan)
            with self.assertRaises(ValueError):
                self.verify(plan)

    def test_csv_and_contour(self):
        raw = pkg.rendered_csv(['Столбец'],[['=1+2'],['+E'],['-f'],['@f'],['\t=1'],['обычная']])
        rows = list(csv.reader(raw.decode('utf-8-sig').splitlines()))
        self.assertTrue(all(v[0].startswith("'") for v in rows[1:-1]))
        self.assertEqual(rows[-1],['обычная'])
        bounds=(0,0,10,20)
        lines=['D10','X0Y0D02','X10000000Y0D01','X10000000Y-20000000D01',
               'X0Y-20000000D01','X0Y0D01','M02']
        cam.contour(lines,bounds)
        for case in (lines[2:],lines[0:4]+lines[5:],lines+lines,['G02']+lines,lines+['X1Y2D01']):
            with self.assertRaises(ValueError):
                cam.contour(case,bounds)


@unittest.skipUnless(shutil.which('kicad-cli') and shutil.which('inkscape'),'KiCad CLI и Inkscape')
class NativeTwoLayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name).resolve()
        src=cls.root/'Учебный проект'
        src.mkdir()
        cls.board=src/'Пример 2.kicad_pcb'
        shutil.copyfile(BOARD,cls.board)
        cls.out=cls.root/'контроль'
        cls.actual=pkg.build(cls.board,cls.out,code='ПРИМЕР.001',version='1',register_file=REQUEST)
        cls.ref=cls.actual['cam']

    def scratch(self):
        tmp=tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_fresh_comparison_and_independent_decisions(self):
        result=pkg.check(self.board,self.out,REQUEST)
        self.assertEqual(result,self.actual)
        self.assertEqual(self.ref['drill_delta_mm'],0)
        self.assertEqual(self.ref['holes'],{'NPTH':4,'VIA':2,'PTH':4})
        self.assertEqual(self.ref['geometry_mm'],dict(width=60,height=40,thickness=1.6))
        self.assertGreater(self.ref['drc']['unconnected_items'],0)
        self.assertFalse(result['release_approved'])
        self.assertEqual(list(self.board.parent.iterdir()),[self.board])
        with patch.object(pkg,'check',return_value=result):
            self.assertEqual(pkg.main(['check',str(self.board),str(self.out),'--fail-on-drc']),1)
        with self.assertRaisesRegex(ValueError,'новый'):
            pkg.build(self.board,self.out,code='ПРИМЕР.001',version='1')

    def test_conflict_blocks_atomic_publication(self):
        path=self.scratch()/'invalid'
        with self.assertRaisesRegex(ValueError,'ревизия платы'):
            pkg.build(self.board,path,code='ПРИМЕР.002',version='1',register_file=REQUEST)
        self.assertFalse(path.exists())

    def test_altered_external_data(self):
        tmp=self.scratch()
        for role,original,substitute in [
                ('F.Cu','Copper,L1,Top','Copper,L2,Bot'),
                ('F.Mask','Negative','Positive'),
                ('B.Cu','MOMM','MOIN'),
                ('B.Cu','M02*','M02*\nD11*'),
                ('B.Cu','FSLAX46Y46','FSLAX45Y45'),
                ('PTH','X107.46','X107.49'),
                ('NPTH','NonPlated','Plated'),
                ('Edge.Cuts','160000000','161000000'),
                ('Job','"Revision": "A"','"Revision": "B"'),
                ('Job','"LayerNumber": 2','"LayerNumber": 4'),
                ('Job','Copper,L2,Bot','Copper,L1,Top'),
                ('Job','"BoardThickness": 1.6','"BoardThickness": 1.2')]:
            with self.subTest(role=role,original=original):
                folder=tmp/str(len(list(tmp.iterdir())))
                shutil.copytree(self.out/'CAM',folder)
                path=folder/self.ref['files'][role]['name']
                text=path.read_text(encoding='utf-8')
                self.assertIn(original,text)
                path.write_text(text.replace(original,substitute,1),encoding='utf-8')
                with self.assertRaises(ValueError):
                    cam.inspect_cam(self.board,folder)

    def test_content_check_even_if_manifest_was_updated(self):
        folder=self.scratch()/'cam'
        shutil.copytree(self.out/'CAM',folder)
        path=folder/self.ref['files']['F.Cu']['name']
        text=path.read_text(encoding='utf-8')
        changed,n=re.subn(r'X(\d+)Y(-?\d+)D03',lambda m:f'X{int(m[1])+10000}Y{m[2]}D03',text,count=1)
        self.assertEqual(n,1)
        path.write_text(changed,encoding='utf-8')
        observed=cam.inspect_cam(self.board,folder)
        with self.assertRaisesRegex(ValueError,'F.Cu'):
            cam.verify(self.ref,observed)
        with self.assertRaisesRegex(ValueError,'контрольного экспорта'):
            pkg.compare(self.board,folder)
        path.unlink()
        with self.assertRaisesRegex(ValueError,'Пропущенные'):
            cam.inspect_cam(self.board,folder)
        path.symlink_to(self.out/'CAM'/path.name)
        with self.assertRaisesRegex(ValueError,'файл'):
            cam.inspect_cam(self.board,folder)

    def test_csv_geometry_verified_apart_from_digests(self):
        folder=self.scratch()/'drawing'
        shutil.copytree(self.out/'PCB',folder)
        table=folder/'holes.csv'
        content=table.read_bytes()
        self.assertIn(b'J1:1',content)
        table.write_bytes(content.replace(b'J1:1',b'J1:2',1))
        checks=folder/'checks.json'
        proof=json.loads(checks.read_bytes())
        proof['sha256']['holes.csv']=pkg.pcb.digest(table)
        checks.write_text(pkg.canonical(proof),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'отверстия'):
            pkg.checked_drawing(self.board,folder,'ПРИМЕР.001','1',self.ref)

    def test_legitimate_empty_npth_export(self):
        src=self.scratch()/'holes.kicad_pcb'
        content=BOARD.read_text(encoding='utf-8')
        first=content.index('  (footprint')
        last=content.index('  (footprint',content.index('(property "Reference" "H4"'))
        src.write_text(content[:first]+content[last:],encoding='utf-8')
        camdir=src.parent/'CAM'
        ref=cam.export(src,camdir)
        self.assertNotIn('NPTH',ref['holes'])
        self.assertEqual(sum(ref['holes'].values()),6)
        prog=camdir/'holes-NPTH.drl'
        with self.assertRaisesRegex(ValueError,'без отверстий'):
            pkg.pcb.parse_drill(prog,False)
        self.assertEqual(pkg.pcb.parse_drill(prog,False,allow_empty=True),[])
