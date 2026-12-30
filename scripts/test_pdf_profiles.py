"""Small visible, covered and missing objects, without any production files."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

import pymupdf as fitz
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from pdfcheck import check_frame, tokens
from te4grid import read
from pe3pdf import Lettering, Sheet
from textdocs_layout import _layout, word

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'examples/te4-grid.json'
FONT = Path.home()/'.config/eskd-schematics/GOST.ttf'


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdf = Path(tmp.name)/'sample.pdf'
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=210*mm,height=297*mm)

    def cli(self, *args):
        return subprocess.run([sys.executable,'-B',str(ROOT/'scripts/pdfcheck.py'),
                               str(self.pdf),*args],capture_output=True,text=True)

    def test_literal(self):
        self.assertFalse(tokens('B2 B020 В02 b02 B02-A B02.1 AB02 A/B02', ['B02']))
        self.assertEqual(tokens('Код M636132C, (B02) A-4.1/A.', ['M636132C','B02','A-4.1/A']),
                         {'M636132C','B02','A-4.1/A'})

    def test_layer(self):
        p = self.page
        for y, text in [(50,'QF1'),(80,'B02'),(110,'type M636132C, text'),(140,'H01'),(170,'H02')]:
            p.insert_text((100,y),text,fontsize=12,render_mode=3 if y==140 else 0)
        p.draw_rect((90,150,180,185),color=None,fill=(1,1,1))
        self.doc.save(self.pdf)
        r=self.cli('--visible-only','--expect','QF1','--expect-token','B02','M636132C','H01','H02')
        self.assertEqual(r.returncode,1)
        self.assertEqual([x.split()[-1] for x in r.stdout.splitlines() if x.startswith('Не подтверждена')],['H01','H02'])
        bad=self.cli('--expect','B02')
        self.assertEqual(bad.returncode,2)
        self.assertIn('--expect-token',bad.stderr)

    def test_custom(self):
        p=self.page
        def segment(x,y,a,b):
            p.draw_line((x*mm,y*mm),(a*mm,b*mm),width=.35*mm)
        for x in [20,205]:
            segment(x,5,x,292)
        for y in [5,24,32,40,252,292]:
            segment(20,y,205,y)
        segment(85,252,85,292)
        segment(85,267,205,267)
        segment(155,267,155,292)
        for x in [34,56,87,132,176]:
            segment(x,5,x,24)
        segment(132,14,176,14)
        for x in [143,154,165]:
            segment(x,14,x,24)
        for x in [34,56,87,132,143,154,176]:
            segment(x,32,x,40)
        for x,y,t in [(23,29,'Cable'),(22,37,'B02'),(36,37,'X1')]:
            p.insert_text((x*mm,y*mm),t,fontsize=9)
        grid, = read(PROFILE,1)
        self.assertTrue(any('--te4-grid' in n for n in check_frame(p,'TE4')))
        errors=check_frame(p,'TE4',grid=grid)
        self.assertEqual(len(errors),2,errors)
        self.assertIn('графа 3',errors[0])
        self.assertIn('x=165',errors[1])
        segment(165,32,165,40)
        p.insert_text((59*mm,37*mm),'X2',fontsize=9)
        self.assertEqual(check_frame(p,'TE4',grid=grid),[])
        p.insert_text((145*mm,37*mm),'7',fontsize=9)
        self.assertIn('пустая',check_frame(p,'TE4',grid=grid)[0])

    def test_invalid_profiles(self):
        with self.assertRaises(ValueError):
            read(PROFILE,2)
        path=self.pdf.with_suffix('.json')
        for change in (dict(x=[35,34]),dict(to=5),dict(to=float('nan')),dict(required=[0]),
                       dict(required=[1],empty=[1]),dict(bottom=[[20,207]]),dict(x=[],bottom=[])):
            data=json.loads(PROFILE.read_text())
            data[0][0].update(change)
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                read(path,1)

    @unittest.skipUnless(FONT.exists(),'Нужен GOST.ttf')
    def test_justified_pdf_and_word(self):
        font=Lettering(FONT)
        part='Проверить напряжение 12 В и ток на клеммах разъёма XS1. '*4
        blocks=[('heading','Заголовок'),('text',part+'\n'+part),('text','Краткий пункт.')]
        rows,=_layout(blocks,font)
        self.assertEqual(sum(not row.extra_space for row in rows),4)
        c=Canvas(str(self.pdf),pagesize=(210*mm,297*mm),initialFontName=font.key)
        c.scale(mm,mm)
        sheet=Sheet(c,font)
        for row in rows:
            sheet.label(row.x,row.y,175,row.text,(row.height,),left=True,word_space=row.extra_space)
        c.save()
        with fitz.open(self.pdf) as saved:
            spans=saved[0].get_texttrace()
            self.assertEqual(len(spans),len(rows))
            for row,span in zip(rows,spans):
                if row.extra_space:
                    self.assertAlmostEqual(span['bbox'][2]/mm,199,delta=1)
                self.assertFalse(row.text.endswith('12'))
            self.assertEqual(saved[0].get_text().split(),' '.join(t for _,t in blocks).split())
        dest=self.pdf.with_suffix('.docx')
        word(dest,blocks,'GOST',True,1)
        doc=Document(dest)
        self.assertNotEqual(doc.paragraphs[0].alignment,WD_ALIGN_PARAGRAPH.JUSTIFY)
        self.assertEqual(doc.paragraphs[1].alignment,WD_ALIGN_PARAGRAPH.JUSTIFY)
        self.assertIn('12\u00a0В',doc.paragraphs[1].text)
