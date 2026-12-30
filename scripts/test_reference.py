"""Registry, schematics, cross-document references and rendering regressions."""
import csv
import json
import re
import tempfile
import unittest
from pathlib import Path
import pymupdf as fitz
import plot
import codes
import lookup
import norms
import structure
import bundle
from pdfcheck import read_version
from inventory import collect

BASE=Path(__file__).resolve().parents[1]
DEMO=BASE/"examples"
REF=BASE/"references"


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.p=Path(d.name)

    def test_registry(self):
        idx=json.loads((REF/"page-index.json").read_text(encoding="utf-8"))
        with (REF/"catalog.csv").open(encoding="utf-8-sig",newline="") as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(len(rows),len({r["Обозначение"] for r in rows}))
        self.assertEqual({r["Обозначение"] for r in rows if r["Копия PDF"]},set(idx))
        for r in rows:
            self.assertTrue(r["Наименование"] and r["Основание"])
            if not r["Копия PDF"]:
                self.assertFalse(r["SHA-256 PDF"])
                continue
            doc=idx[r["Обозначение"]]
            self.assertRegex(doc["sha256"],r"^[a-f0-9]{64}$")
            self.assertEqual(doc["sha256"],r["SHA-256 PDF"])
            self.assertRegex(r["Git blob"],r"^[a-f0-9]{40}$")
            for kind in ["clause","table","figure","cites","topics"]:
                for pages in doc.get(kind,{}).values():
                    self.assertTrue(pages)
                    self.assertEqual(pages,sorted(set(pages)))
                    self.assertTrue(1<=min(pages)<=max(pages)<=doc["pages"])

    def test_lookup(self):
        self.assertEqual(lookup.search("график")[0]["document"],"Р 50-77-88")
        self.assertEqual(lookup.search("ПЭ3")[0]["document"],"ГОСТ 2.701-2008")
        self.assertEqual(lookup.search("разъём")[0]["document"],"ГОСТ 2.755-87")
        self.assertEqual(lookup.search("","2.702",locator=("clause","5.3.28"))[0]["pages"],[14])
        self.assertIn(9,lookup.search("","2.730",locator=("table","8"))[0]["pages"])
        self.assertIn(11,lookup.search("","2.701",locator=("figure","4"))[0]["pages"])
        self.assertFalse(lookup.search("2.749-84",copies=True))
        self.assertFalse(lookup.search("график",pdf=DEMO/"timing.csv"))
        with self.assertRaises(ValueError):
            lookup.search("")

    def test_every_card_leads_to_its_pages_in_this_edition(self):
        for row in norms.database()[1].values():
            name, number = row['standard'], row['clause']
            loc = ('table',number[5:]) if number.startswith('табл.') else ('clause',number)
            if number.startswith('поз.'):
                loc = ('position',number[4:])
            if number.startswith('прил.'):
                loc = ('annex',number[5:].lstrip(', '))
            with self.subTest(card=row['id']):
                entry, = lookup.search('',name,locator=loc)
                pages = [int(p) for p in row['pages'].split()]
                self.assertEqual(entry['sha256'],row['sha256'])
                self.assertEqual(entry['rule_pages'][row['id']],pages)
                self.assertTrue(set(pages) <= set(entry['pages']))
                self.assertEqual(sorted(set(entry['pages'])),entry['pages'])

    def test_explicit_pages_and_ocr_have_separate_evidence(self):
        standard = 'ГОСТ Р 2.105-2019'
        entry, = lookup.search('',standard,locator=('clause','6.12.1'))
        self.assertEqual(entry['pages'],[23,24])
        self.assertEqual(entry['index_pages'],[23])
        self.assertEqual(entry['rule_pages'],{'TD-Explain':[23,24]})
        self.assertIn('Раннее издание',entry['note'])
        self.assertFalse(lookup.search('',standard,locator=('clause','6.12.7.4')))
        row, = lookup.search('',standard,locator=('clause','7.4'))
        self.assertEqual(row['index_pages'],[26])
        self.assertEqual(row['rule_pages'],{'TD-Row':[26]})
        self.assertFalse(lookup.search('','ГОСТ Р 2.105-2026',locator=('clause','7.4')))
        self.assertFalse(lookup.search('',standard,locator=('table','7.4')))
        self.assertEqual(lookup.reviewed_pages(('clause','табл.6б')), {})
        self.assertEqual(lookup.reviewed_pages(('figure','7.4')), {})

    def test_filter_shunts_and_integral_jumper(self):
        """Keep the worked PE3 capacitance sums consistent with pins and population."""
        demo = DEMO / "rlc"
        with (demo / "PE3.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = {r[0]: r for r in list(csv.reader(stream))[1:] if r[0]}
        with (demo / "pins.csv").open(encoding="utf-8-sig", newline="") as stream:
            pins = {(r, p): n for r, p, n in list(csv.reader(stream))[1:]}
        native = json.loads((demo / "native.json").read_text(encoding="utf-8"))
        self.assertIs(native["parts"]["JP1"]["in_bom"], False)
        self.assertEqual(rows["X1"][1], "")
        self.assertIn("JP1", rows["X1"][3])
        self.assertEqual((pins["JP1", "1"], pins["JP1", "2"]), ("/AUX", "/COM"))
        for names, net in ((["C15", "C16", "C17"], "/IN"), (["C7", "C14"], "/OUT"),
                           (["C6", "C13"], "/N6")):
            total = 0
            for ref in names:
                self.assertEqual(pins[ref, "1"], net)
                self.assertEqual(pins[ref, "2"], "/AUX" if ref == "C13" else "/COM")
                total += int(re.search(r"(\d+) нФ", rows[ref][1])[1])
            self.assertIn(f"{total} нФ", rows[names[-1]][3])
        self.assertIn("замкнутой X1", rows["C13"][3])

    def test_docs(self):
        for p in BASE.rglob("*.md"):
            for name in re.findall(r"\]\(([^ ):]+)\)",p.read_text(encoding="utf-8")):
                path, _, anchor = name.partition("#")
                target = (p.parent / path).resolve() if path else p
                self.assertTrue(target.is_relative_to(BASE.resolve()) and target.exists(), (p, name))
                if anchor:
                    headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                    anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                    self.assertIn(anchor, anchors, (p, name))

    def test_kind(self):
        known=codes.catalog()
        self.assertEqual(len([s for s in known if len(s)==1]),22)
        self.assertEqual(len([s for s in known if len(s)==2]),89)
        self.assertTrue(all(k[0] in known for k in known))
        self.assertIn("интегрирование"," ".join(codes.explain("C4I",known)[0]))
        for pos in ("R1","DA1.2","VT10","X1","XP1","C4I","RS1*"):
            self.assertTrue(codes.explain(pos,known)[1])
        for pos in ("PE1","JP1","С4","C01","R-1","DA0","QZZ1"):
            self.assertFalse(codes.explain(pos,known)[1])

    def test_native(self):
        project=DEMO/"kicad-rc"
        parts,sheets=collect(project/"rc.kicad_sch")
        self.assertEqual((len(parts),len(sheets)),(4,1))
        form="eskd-e3-electronic.kicad_wks"
        self.assertEqual((project/form).read_bytes(),(BASE/"assets"/form).read_bytes())

    def test_structure(self):
        data=json.loads((DEMO/"structure.json").read_text(encoding="utf-8"))
        sheet=structure.diagram(data)
        self.assertEqual(sheet.fmt,"A3")
        edge=data["links"][0]
        for bad in ["missing","sensor","in"]:
            edge["to"]=bad
            with self.assertRaises((KeyError,ValueError)):
                structure.diagram(data)
        edge["to"]="power"
        data["blocks"][1]["col"]=1
        with self.assertRaises(ValueError):
            structure.diagram(data)

    def test_ratings(self):
        r=DEMO/"rlc"
        real=(r/"PE3.csv").read_text(encoding="utf-8")
        alt=self.p/"list.csv"
        for text in ["168 Ом","68 кОм","68 ОмА"]:
            alt.write_text(real.replace(" 68 Ом "," "+text+" ",1),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"номинал"):
                bundle.audit(r/"E3.svg",alt,r/"pins.csv")
        svg=self.p/"sheet.svg"
        svg.write_text((r/"E3.svg").read_text(encoding="utf-8").replace(">47 нФ<",">4,7 нФ<",1),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"номинал"):
            bundle.audit(svg,r/"PE3.csv",r/"pins.csv")

    def test_two_fonts(self):
        paths=[Path("/usr/share/fonts/truetype/osifont/osifont.ttf"),
               Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
        if not all(p.is_file() for p in paths):
            self.skipTest("Требуются две системные гарнитуры")
        names=[]
        for path in paths:
            fig=plot.Figure(100,50,path,draft=True)
            fig.label(50,25,"Напряжение, В")
            with fitz.open(stream=fig.finish()[0],filetype="pdf") as doc:
                names.append(doc[0].get_fonts()[0][3])
        self.assertNotEqual(names[0],names[1])

    def test_version(self):
        import wiring
        pdf=self.p/"version.pdf"
        wiring.generate(DEMO/"wiring.csv",pdf,"Контроль","ПРИМЕР ТЭ4",version="123")
        with fitz.open(pdf) as doc:
            self.assertEqual(read_version(doc[0],"TE4"),"123")


if __name__=="__main__":
    unittest.main()
