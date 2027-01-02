"""Printed geometry fixtures independent of user documents and the production grid generator."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf as pdf
from pdfcheck import check_frame

MM = 72/25.4
HERE = Path(__file__).parent


def sheet(doc, number, *, first=False, omit=None, shift=0, wrong=False, electronic=True):
    p = doc.new_page(width=297*MM,height=210*MM)
    p.insert_font(fontname="Demo",fontbuffer=pdf.Font("helv").buffer)
    drawing = p.new_shape()
    def line(x,y,a,b):
        drawing.draw_line((x*MM,y*MM),(a*MM,b*MM))
    for x in (5,292):
        line(x,20,x,205)
    for y in (20,205):
        line(5,y,292,y)
    base = 147 if first else 187
    for x in (11,17,25,95,158,168,178,188,198,208,218,228,238,248,258):
        if x!=omit:
            line(x,27 if 158<x<258 else 20,x,base)
    line(158,27+shift,258,27+shift)
    for y in range(35,base+1,8):
        line(5,y,292,y)
    top = 165 if first!=wrong else 190
    line(107,top,292,top)
    for x in (107,172):
        line(x,top,x,205)
    if top==165:
        line(172,180,292,180)
        line(242,180,242,205)
    else:
        line(282,190,282,205)
    if electronic:
        x = 282 if top==165 else 272
        line(x,top,x,top+15)
        line(x,top+5,x+10,top+5)
        p.insert_text(((x+2)*MM,(top+11)*MM),"1.2",fontname="Demo",fontsize=9)
    drawing.finish(width=.35*MM)
    drawing.commit()
    p.insert_text((32*MM,41*MM),number,fontname="Demo",fontsize=10)
    return p


class PrintChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = pdf.open()
        self.addCleanup(self.src.close)
        for i in range(3):
            sheet(self.src,f"Mark-{i+1}",first=i==0)
        self.ref = self.base/'series.pdf'
        self.src.save(self.ref)

    def cli(self,rc,tool,*args):
        p = subprocess.run([sys.executable,'-B',str(HERE/tool),*map(str,args)],
                           capture_output=True,text=True)
        self.assertNotIn("Traceback",p.stderr)
        self.assertEqual(p.returncode,rc,p.stderr+p.stdout)
        return p.stdout+p.stderr

    def audit(self,rc,path,fmt,n,*args):
        return self.cli(rc,'audit_pdf.py',path,fmt,n,'--font','Nimbus',*args)

    def impose(self,order):
        target = self.base/'print.pdf'
        with pdf.open() as doc:
            for i,k in enumerate(order):
                if i%2==0:
                    page = doc.new_page(width=297*MM,height=420*MM)
                rect = pdf.Rect(0,(i%2)*210*MM,297*MM,(1+i%2)*210*MM)
                page.show_pdf_page(rect,self.src,k)
            doc.save(target)
        return target

    def test_explicit_form_and_version(self):
        self.cli(0,'pdfcheck.py',self.ref,'--form','SP-B','--version','1.2')
        self.cli(1,'pdfcheck.py',self.ref,'--form','SP')
        self.cli(1,'pdfcheck.py',self.ref,'--form','SP-B','--version','2.1')
        self.cli(2,'pdfcheck.py',self.ref,'--form','SP-B','--format','A3')

    def test_missing_columns_header_and_stamp(self):
        for first in (True,False):
            for args,label in ((dict(omit=238),'x=238'),(dict(shift=2),'головка'),
                               (dict(wrong=True),'надписи'),(dict(electronic=False),'версии')):
                with self.subTest(first=first,args=args),pdf.open() as doc:
                    p = sheet(doc,'Mark',first=first,**args)
                    self.assertIn(label,' '.join(check_frame(p,'SP-B',first,True)))
                    if 'electronic' in args:
                        self.assertEqual(check_frame(p,'SP-B',first,False),[])

    def test_default_and_either(self):
        self.audit(1,self.ref,'A4',3)
        for orientation in ('landscape','either'):
            self.audit(0,self.ref,'A4',3,'--orientation',orientation)
        self.src[1].set_rotation(90)
        path=self.base/'rotate.pdf'
        self.src.save(path)
        message=self.audit(1,path,'A4',3,'--orientation','either')
        self.assertIn('p. 2:',message)
        self.assertNotIn('p. 1:',message)
        self.assertNotIn('p. 3:',message)

    def test_displayed_rotation(self):
        # The stored portrait crop is restored to the expected view by /Rotate.
        with pdf.open() as doc:
            pg=doc.new_page(width=210*MM,height=297*MM)
            pg.show_pdf_page(pg.rect,self.src,0,rotate=90)
            pg.set_rotation(90)
            self.assertEqual(check_frame(pg,'SP-B',True,True),[])
            pg.set_rotation(270)
            self.assertTrue(check_frame(pg,'SP-B',True,True))

    def test_trim_and_cover(self):
        p=self.src[1]
        p.set_cropbox(p.rect+(0,0,-2*MM,0))
        self.src[2].draw_rect((4*MM,80*MM,6*MM,180*MM),fill=(1,1,1),color=None)
        path=self.base/'damage.pdf'
        self.src.save(path)
        msg=self.audit(1,path,'A4',3,'--orientation','landscape')
        self.assertIn('p. 2:',msg)
        self.assertIn('p. 3: левая рамка',msg)

    def test_halves_order_and_odd_last(self):
        opts=('--orientation','portrait','--imposed-from',self.ref)
        path=self.impose([0,1,2])
        self.audit(0,path,'A3',2,*opts)
        self.audit(0,path,'A3',2,'--orientation','portrait')
        self.audit(1,path,'A3',2)
        for order,number in (([1,0,2],1),([0,1,1],2),([0,1,2,2],2)):
            with self.subTest(order=order):
                message=self.audit(1,self.impose(order),'A3',2,*opts)
                self.assertIn(f'p. {number}:',message)
                self.assertNotIn(f'p. {3-number}:',message)

    def test_portrait_sources_on_landscape_a3(self):
        with pdf.open() as src, pdf.open() as doc:
            target = doc.new_page(width=420*MM,height=297*MM)
            for i,text in enumerate(("Left","Right")):
                p = src.new_page(width=210*MM,height=297*MM)
                p.draw_rect((20*MM,5*MM,205*MM,292*MM),width=.35*MM)
                p.insert_text((32*MM,41*MM),text)
            for i in range(len(src)):
                target.show_pdf_page(pdf.Rect(i*210*MM,0,(1+i)*210*MM,297*MM),src,i)
            orig = self.base/'original.pdf'
            copy = self.base/'pair.pdf'
            src.save(orig)
            doc.save(copy)
            self.cli(0,'audit_pdf.py',copy,'A3',1,'--font','Helvetica','--imposed-from',orig)
            self.cli(0,'audit_pdf.py',orig,'A4',2,'--font','Helvetica','--orientation','portrait')

    def test_solid_fill_and_divided_header(self):
        pg=self.src[0]
        pg.draw_line((168*MM,20*MM),(168*MM,27*MM),width=.35*MM)
        self.assertIn("общую головку"," ".join(check_frame(pg,"SP-B")))
        pg.draw_rect(pg.rect,fill=(0,0,0))
        self.assertIn("заливка"," ".join(check_frame(pg,"SP-B")))

    def test_same_text_different_graphic(self):
        self.src[1].draw_rect((50*MM,80*MM,80*MM,100*MM),fill=(0,0,0))
        msg=self.audit(1,self.impose([0,1,2]),'A3',2,'--orientation','portrait','--imposed-from',self.ref)
        self.assertIn('p. 1: А4 №2 — изображение',msg)

if __name__=='__main__':
    unittest.main()
