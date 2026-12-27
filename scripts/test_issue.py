"""End-to-end on two instances of one child without a remote project, portal or font download."""
from hashlib import sha256
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import demo_issue
from ensure_gost import ensure
import issue
import verifyissue

ROOT=Path(__file__).resolve().parents[1]


def save_report(directory,report):
    path=directory/"checks.json"
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (directory/"checks.sha256").write_text(sha256(path.read_bytes()).hexdigest()+"  checks.json\n",encoding="ascii")


@unittest.skipUnless(shutil.which("kicad-cli") and shutil.which("inkscape"),"KiCad + Inkscape")
class IssuedDraft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.font=ensure(True)
        except (ValueError,RuntimeError,OSError) as exc:
            raise unittest.SkipTest(str(exc))
        cls.scratch=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.work=Path(cls.scratch.name)
        cls.source=demo_issue.generate(cls.work/"source")
        cls.folder=cls.work/"good"
        cls.original={p:p.read_bytes() for p in cls.source.parent.iterdir()}
        cls.args=cls.arguments(cls.source,cls.folder)
        cls.warnings=issue.build(cls.args)

    @classmethod
    def arguments(cls,source,destination,*extra):
        return issue.parser().parse_args([str(source),str(destination),"--compact","--title",
            str(source.with_name("title.json")),"--font",str(cls.font),"--store",str(cls.work/"unused"),*map(str,extra)])

    def test_paper_and_cad(self):
        for path,initial in self.original.items():
            self.assertEqual(path.read_bytes(),initial,path)
        report=verifyissue.manifest(self.folder)
        self.assertEqual(self.warnings,report["findings"])
        self.assertTrue(report["fixed_frame"])
        self.assertEqual([x["positions"].get("R1") is not None for x in report["drawings"]],[False,True,False])
        self.assertIn("R2",report["drawings"][2]["positions"])
        self.assertEqual([x["sheet"] for x in report["drawings"]],["1","2","3"])
        for page in report["drawings"]+report["lists"]:
            self.assertTrue(page["heights"])
            self.assertEqual(page["version"],"1")
            self.assertTrue(all(h["in_series"] for h in page["heights"]))
        cad=verifyissue._read(self.folder/"CAD.json")
        self.assertEqual(cad["erc"]["summary"]["total"],0)
        self.assertEqual(cad["netlist"]["pins"],16)
        self.assertEqual(cad["grounds"]["independent_pairs"],1)
        self.assertEqual(len(cad["circuits"]),8)
        pins=[p for page in report["drawings"] for e in page["evidence"] for p in e["pins"]]
        self.assertEqual(len(pins),8)
        self.assertTrue(all(p["circuit"]==[p["expected"]["circuit"]] for p in pins))
        self.assertFalse(any(e["level"]=="conflict" for e in report["events"]))
        self.assertFalse(any(e["code"] in ("glyph","height","identity","code","code26","visual","frame",
                                      "number","stamp_role","sheet_link","turn26","circuit_missing","pin_ink")
                             for e in report["events"]),report["findings"])
        verifyissue.deep_check(self.folder,report,self.font)
        self.assertFalse((self.work/"unused").exists())

    def test_source_can_age_after_a_consistent_draft(self):
        project = self.work/"Перенос"
        shutil.copytree(self.source.parent, project)
        root = project/self.source.name
        out = self.work/"stale-sources.zip"
        command = [str(self.folder), "--source", str(root), "--font", str(self.font)]
        with redirect_stdout(StringIO()) as success:
            self.assertEqual(verifyissue.main(command), 0)
        self.assertTrue(json.loads(success.getvalue().splitlines()[0])["source_check"]["ok"])
        change = project/"filter.kicad_sch"
        change.write_bytes(change.read_bytes()+b"\n")
        # All files in the closed bundle are still internally consistent.
        verifyissue.manifest(self.folder)
        with redirect_stdout(StringIO()) as failure, redirect_stderr(StringIO()):
            self.assertEqual(verifyissue.main(command+["--archive", str(out)]), 1)
        state = json.loads(failure.getvalue())["source_check"]
        self.assertEqual(state["current"]["changed"], ["sch/filter.kicad_sch"])
        self.assertFalse(out.exists())
        with redirect_stdout(StringIO()) as failure_json:
            self.assertEqual(verifyissue.main(command+["--json","--archive",str(out)]), 1)
        summary = json.loads(failure_json.getvalue())
        self.assertEqual(summary["source_check"], state)
        self.assertTrue(summary["manifest"])
        self.assertFalse(summary["archived"])
        self.assertFalse(out.exists())

    def test_save_while_packaging_prevents_both_deliveries(self):
        project=self.work/"При передаче"
        shutil.copytree(self.source.parent, project)
        archive,html=self.work/"draft-stale.zip",self.work/"draft-stale.html"
        write=verifyissue.archive
        def save(folder, path):
            write(folder,path)
            child=project/"filter.kicad_sch"
            child.write_bytes(child.read_bytes()+b"\n")
        command=[str(self.folder),"--source",str(project/self.source.name),"--font",str(self.font),
                 "--archive",str(archive),"--html",str(html),"--json"]
        with patch.object(verifyissue,"archive",side_effect=save), redirect_stdout(StringIO()) as data:
            self.assertEqual(verifyissue.main(command),1)
        result=json.loads(data.getvalue())
        self.assertEqual(result["source_check"]["current"]["changed"],["sch/filter.kicad_sch"])
        self.assertFalse(result["source_check"]["ok"])
        self.assertFalse(result["archived"] or result["html"])
        self.assertFalse(archive.exists() or html.exists())

    def test_json_never_implies_unrequested_coverage(self):
        args=[str(self.folder),"--json"]
        with redirect_stdout(StringIO()) as data:
            self.assertEqual(verifyissue.main(args+["--against",str(self.folder)]),0)
        state=json.loads(data.getvalue())
        self.assertEqual(state["changes"]["updated"],{})
        self.assertTrue(state["manifest"])
        self.assertFalse(state["deep"])
        self.assertIsNone(state["source_check"])
        self.assertEqual(state["findings"],len(self.warnings))
        with redirect_stdout(StringIO()) as data:
            self.assertEqual(verifyissue.main(args+["--strict"]),1)
        self.assertEqual(json.loads(data.getvalue())["exit_code"],1)
        with redirect_stdout(StringIO()) as data:
            self.assertEqual(verifyissue.main([str(self.work/"absent"),"--json"]),2)
        state=json.loads(data.getvalue())
        self.assertFalse(state["manifest"])
        self.assertTrue(state["error"])

    def test_wrong_table_printed_value_and_board(self):
        src=demo_issue.generate(self.work/"wrong_source")
        sch=src.with_name("filter.kicad_sch")
        text=sch.read_text(encoding="utf8")
        text=text.replace('(text "1"(at 7.5 0 0','(text "2"(at 7.5 0 0')
        text=text.replace('(text "2"(at 7.5 -8 0','(text "1"(at 7.5 -8 0')
        text=text.replace('(text "Вх."(at -5 0 0','(text "Общ."(at -5 0 0')
        text=text.replace('(text "Общ."(at -5 -8 0','(text "Вх."(at -5 -8 0')
        old='(property "Value" "1 кОм" (at 91.44 105.41 0) (effects (font (size 2.5 2.5)(thickness 0.25)) ))'
        self.assertIn(old,text)
        text=text.replace(old,old[:-2]+'(hide yes)))').rstrip()[:-1]
        for label,point in [("10 кОм","91.44 105.41"),("R99","110 185")]:
            text+=f'\n(text "{label}" (exclude_from_sim no) (at {point} 0)(effects (font (size 2.5 2.5))) (uuid "{demo_issue.uid(label)}"))'
        sch.write_text(text+"\n)\n",encoding="utf8")
        pcb=src.with_suffix(".kicad_pcb")
        shutil.copyfile(ROOT/"examples/pcb/board.kicad_pcb",pcb)
        source_list=(self.folder/"PE3.csv").read_text(encoding="utf-8-sig")
        table=self.work/"wrong.csv"
        table.write_text(source_list.replace("R1,1 кОм","R1,33 МОм"),encoding="utf8")
        out=self.work/"wrong"
        issue.build(self.arguments(src,out,"--board",pcb,"--list",table))
        report=verifyissue.manifest(out)
        keys=[e["code"] for e in report["events"]]
        self.assertTrue({"extra_label","rating","rating_hidden","rating_ink","board_merged","board_split",
                         "board_nc","board_ground"}.issubset(keys),keys)
        self.assertEqual(keys.count("pin_ink"),4)
        self.assertEqual(keys.count("circuit_ink"),4)
        data=verifyissue._read(out/"CAD.json")["board"]
        self.assertTrue(data["drc"]["parity_requested"])
        self.assertIn("--schematic-parity",data["drc"]["flags"])
        self.assertGreater(data["drc"]["summary"]["total"],0)
        self.assertGreater(data["membership"]["shared"],1)
        verifyissue.deep_check(out,report,self.font)

    def test_common_drawing_and_individual_list(self):
        project = self.work/"Группа"
        shutil.copytree(self.source.parent, project)
        title=project/"title.json"
        data=json.loads(title.read_text(encoding="utf-8"))
        data.update(code="УЧ.01-01Э3",pe3_code="УЧ.01-02ПЭ3",version="1",pe3_version="3")
        title.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        out=self.work/"Вариант"
        issue.build(self.arguments(project/self.source.name,out))
        report=verifyissue.manifest(out)
        verifyissue.deep_check(out,report,self.font)
        self.assertNotIn("pe3_code",report["identity"])
        self.assertNotIn("pe3_version",report["identity"])
        for key,code,ver in (("drawings",data["code"],"1"), ("lists",data["pe3_code"],"3")):
            for page in report[key]:
                self.assertEqual(page["version"],ver)
                self.assertEqual(page["code"].replace(" ",""),code)
        warnings={e["code"] for e in report["events"] if e["where"]=="ПЭ3"}
        self.assertTrue({"code","version"} <= warnings)

    def test_snapshot_and_abort(self):
        with self.assertRaises(FileExistsError):
            issue.build(self.args)
        out=self.work/"bad"
        args=self.arguments(self.source,out,"--version",1)
        with self.assertRaisesRegex(ValueError,"--title"):
            issue.build(args)
        self.assertFalse(out.exists())
        with patch("issue.kicadprint.export",side_effect=ValueError("injected")):
            with self.assertRaisesRegex(ValueError,"injected"):
                issue.build(self.arguments(self.source,out))
        self.assertFalse(out.exists())
        self.assertEqual(sorted(p.name for p in self.work.glob("tmp*")),[])

    def test_archive_whitelist_no_project(self):
        archive=self.work/"publication.zip"
        verifyissue.archive(self.folder,archive)
        with ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("Draft/ESKD.kicad_wks",z.namelist())
            self.assertFalse(any(k.endswith((".kicad_sch",".xml",".kicad_pcb")) for k in z.namelist()))
        with self.assertRaises(FileExistsError):
            verifyissue.archive(self.folder,archive)
        with self.assertRaises(ValueError):
            verifyissue.archive(self.folder,self.folder/"wrong.zip")

    def test_portable_report(self):
        page=self.work/"offline.html"
        verifyissue.portable(self.folder,page)
        data=page.read_text(encoding="utf-8")
        self.assertIn('data-spot="R2"',data)
        self.assertEqual(data.count('src="data:image/png;base64,'),4)
        self.assertNotIn('src="E3.review/',data)
        self.assertIn('data-file="PE3.xlsx"',data)
        self.assertNotIn(str(self.source.parent),data)
        with self.assertRaises(FileExistsError):
            verifyissue.portable(self.folder,page)

    def test_edit_extra_and_unchained_note(self):
        changed=Path(shutil.copytree(self.folder,self.work/"changed"))
        extra=changed/"extra.txt"
        extra.write_text("test")
        with self.assertRaises(ValueError):
            verifyissue.archive(changed,self.work/"unsafe.zip")
        self.assertFalse((self.work/"unsafe.zip").exists())
        extra.unlink()
        report=verifyissue.manifest(changed)
        report["findings"]=[]
        save_report(changed,report)
        with self.assertRaisesRegex(ValueError,"событий"):
            verifyissue.manifest(changed)
        save_report(changed,verifyissue.manifest(self.folder))
        with (changed/"PE3.csv").open("ab") as f:
            f.write(b" ")
        with self.assertRaisesRegex(ValueError,"PE3.csv"):
            verifyissue.manifest(changed)

    def test_deep_catches_incorrect_address(self):
        altered=verifyissue.manifest(self.folder)
        altered["trace"][0]["list_row"]+=1
        with self.assertRaisesRegex(ValueError,"ПЭ3"):
            verifyissue.deep_check(self.folder,altered,self.font)

    def test_invalid_export_does_not_replace_archive(self):
        path=self.work/"old.zip"
        path.write_bytes(b"old")
        with self.assertRaises(FileExistsError):
            verifyissue.archive(self.folder,path)
        self.assertEqual(path.read_bytes(),b"old")
