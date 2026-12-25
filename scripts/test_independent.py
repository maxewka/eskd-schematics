"""Hand-authored faults, independent of the sheet generation code."""
from pathlib import Path
import tempfile
import unittest

import fitz
import connectivity
import compare_xml
import mergedcheck

FIXTURE = Path(__file__).resolve().parents[1]/"examples/attenuator"


class Audit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_split_and_merge(self):
        expected = connectivity.read_pins(FIXTURE/"pins.csv")
        actual = connectivity.trace(*connectivity.layout(FIXTURE/"E3.svg"))
        connectivity.verify(expected, actual)
        for group in (actual["R3","2"], "disconnected"):
            with self.assertRaises(ValueError):
                connectivity.verify(expected, {**actual, ("R1","2"): group})

    def test_hidden_network(self):
        svg = (FIXTURE/"E3.svg").read_text(encoding="utf-8")
        out = self.root/"e.svg"
        for rule in ('opacity="0"', 'style="visibility:hidden"', 'stroke="none"',
                     'style="stroke-width:0mm"', 'style="transform:translate(1px)"'):
            with self.subTest(rule=rule):
                out.write_text(svg.replace('data-eskd="wire"',rule+' data-eskd="wire"',1),encoding="utf-8")
                with self.assertRaises(ValueError):
                    connectivity.layout(out)

    def test_pin_table(self):
        out = self.root/"pins.csv"
        for record in ("Reference,Pin,Net,Net\nR1,1,B,A","Reference,Pin,Net\nR1,1,A,B",
                       "Reference,Pin,Net\nR1,1",'Reference,Pin,Net\nR1,1,"A'):
            out.write_text(record,encoding="utf-8")
            with self.assertRaises(ValueError):
                connectivity.read_pins(out)

    def test_xml_ambiguity(self):
        xml = ('<export><components><comp ref="X1"><value>port</value>'
               '<units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units>'
               '</comp></components><nets><net code="1" name="A"><node ref="X1" pin="1"/></net>'
               '<net code="2" name="B"><node ref="X1" pin="2"/></net></nets></export>')
        path = self.root/"example.xml"
        path.write_text(xml,encoding="utf-8")
        self.assertEqual(len(compare_xml.load(path)[1]),2)
        for bad in (xml.replace('name="B"', 'name="A"'),xml.replace('export','invalid'),
                    xml.replace('<value>', '<value>extra</value><value>'),
                    xml.replace('<units>', '<property name="dnp"/><property name="dnp"/><units>')):
            path.write_text(bad,encoding="utf-8")
            with self.assertRaises(ValueError):
                compare_xml.load(path)

    def test_independent_pdf(self):
        def draw(name, labels, fault=None):
            path = self.root/name
            with fitz.open() as pdf:
                for text in labels:
                    p = pdf.new_page(width=200,height=100)
                    p.insert_text((25,35),text)
                    if fault != "wire":
                        p.draw_line((20,60),(170,60),width=0.4)
                    if fault == "text":
                        p.insert_text((25,49),"hidden",render_mode=3)
                if fault == "link":
                    pdf[0].insert_link(dict(kind=fitz.LINK_GOTO, page=1, to=fitz.Point(0,0),
                                            **{"from":fitz.Rect(15,20,60,44)}))
                pdf.save(path)
            return path
        originals = [draw("a.pdf","A"),draw("b.pdf","B")]
        self.assertEqual(mergedcheck.check(draw("ab.pdf","AB"), originals),2)
        linked = draw("links.pdf","AB","link")
        self.assertEqual(mergedcheck.check(linked, originals, extra=[(1,2)]),2)
        for wrong in [linked,draw("short.pdf","A"),draw("swap.pdf","BA"),
                      draw("wire.pdf","AB","wire"),draw("text.pdf","AB","text")]:
            with self.assertRaises(ValueError):
                mergedcheck.check(wrong,originals)


if __name__ == "__main__":
    unittest.main()
