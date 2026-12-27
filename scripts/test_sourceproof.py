"""Selected project inputs, independent of the installed CAD and fonts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import issuecad
from sourceproof import _check, compare


class SourceProof(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.base = self.work/"Плата B"
        self.root = self.write("project.kicad_sch",
            '(kicad_sch (uuid root) (sheet (uuid a) (property "Sheetfile" "Блок/Канал.kicad_sch"))'
            '(sheet (uuid b) (property "Sheetfile" "Блок/Канал.kicad_sch")))')
        self.child = self.write("Блок/Канал.kicad_sch","(kicad_sch (uuid child))")
        self.refresh()

    def refresh(self):
        self.sheets = [dict(file=f.relative_to(self.base).as_posix(), sha256=issuecad.digest(f), path=s)
                       for f,s in ((self.root,"/root"),(self.child,"/root/a"),(self.child,"/root/b"))]

    def write(self, name, data="example"):
        path = self.base/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return path

    def snapshot(self, **extra):
        self.locations = {}
        self.files = issuecad.sources(self.root, self.sheets, extra=extra, locations=self.locations)

    def verify(self, **overrides):
        return _check(self.root, self.files, self.locations, overrides)

    def record(self, report):
        report["files"] = {name:issuecad.digest(self.base/name)
                           for name in ("Audit/audit.json","CAD.json") if (self.base/name).is_file()}
        return report

    def test_repeated_child_and_missing_file(self):
        self.snapshot()
        self.assertEqual(self.verify()["matched"], 2)
        self.child.write_text("changed", encoding="utf-8")
        self.assertEqual(self.verify()["changed"], ["sch/Блок/Канал.kicad_sch"])
        self.assertFalse(self.verify()["ok"])
        self.child.unlink()
        self.assertEqual(self.verify()["missing"], ["sch/Блок/Канал.kicad_sch"])

    def test_configuration_frame_and_library(self):
        frame = self.write("Рамки/лист.kicad_wks")
        self.write("project.kicad_pro", json.dumps({"schematic":{
            "page_layout_descr_file":"\u0024{KIPRJMOD}/Рамки/лист.kicad_wks"}}))
        self.write("sym-lib-table",'(sym_lib_table (lib (name "T")(uri "\u0024{KIPRJMOD}/Test.kicad_sym")))')
        lib = self.write("Test.kicad_sym")
        self.snapshot()
        self.assertTrue(self.verify()["ok"])
        frame.unlink()
        lib.write_bytes(b"other")
        self.assertEqual(self.verify()["missing"], ["frame/лист.kicad_wks"])
        self.assertEqual(self.verify()["changed"], ["lib/Test.kicad_sym"])

    def test_relative_inputs_external_and_moved_project(self):
        bom = self.write("Комплектация/Состав.csv")
        title = self.write(self.work/"Другая папка"/"stamp.json")
        self.write("stamp.json")  # A local copy cannot substitute for an unbound external input.
        self.snapshot(bom=bom, title=title)
        self.assertNotIn("Другая папка",str(self.locations))
        self.assertEqual(self.verify()["need_input"],["title/stamp.json"])
        self.assertTrue(self.verify(title=title)["ok"])
        self.root = self.base.rename(self.work/"В другом месте")/self.root.name
        self.assertTrue(self.verify(title=title)["ok"])
        with self.assertRaises(ValueError):
            self.verify(title=self.root)
        with self.assertRaises(ValueError):
            self.verify(board=self.root)

    def test_library_extension_and_required_roles(self):
        self.write("sym-lib-table",'(sym_lib_table (lib (name "T")(uri "symbols/T.KICAD_SYM")))')
        self.write("symbols/T.KICAD_SYM")
        self.snapshot()
        self.assertIn("lib/symbols/T.KICAD_SYM",self.files)
        self.assertTrue(self.verify()["ok"])
        self.write("Audit/audit.json",json.dumps({"sheets": self.sheets}))
        rows = {**self.files, "font/test.ttf":"a"*64, "title/title.json":"b"*64,
                "template/eskd-e3.kicad_wks":"c"*64}
        for key in ("font/test.ttf","title/title.json","template/eskd-e3.kicad_wks"):
            altered = dict(schema=2, fixed_frame=True, sources={k:v for k,v in rows.items() if k != key})
            with self.assertRaisesRegex(ValueError,key.split("/")[0]):
                compare(self.base, self.record(altered), self.root)

    def test_existing_intermediate_and_legacy_library(self):
        self.write("sym-lib-table",'(sym_lib_table (lib (name "T") (type "Legacy")'
                   '(uri "папка/../symbols/T.lib")))')
        self.root.write_text(self.root.read_text(encoding="utf-8").replace(
            "Блок/Канал","папка/../Блок/Канал"),encoding="utf-8")
        (self.base/"папка").mkdir()
        library=self.write("symbols/T.lib")
        self.refresh()
        self.snapshot()
        self.assertIn("lib/symbols/T.lib", self.files)
        self.assertTrue(self.verify()["ok"])
        library.unlink()
        self.assertEqual(self.verify()["missing"],["lib/symbols/T.lib"])
        self.assertFalse(self.verify()["ok"])
        self.write("symbols/T.lib")
        (self.base/"папка").rmdir()
        self.assertFalse(self.verify()["ok"])
        self.assertFalse(self.verify()["hierarchy"])

    def test_new_automatic_inputs_but_not_unrelated_files(self):
        self.snapshot()
        self.write("Прочее.txt")
        self.write("separate.kicad_pro")
        self.assertTrue(self.verify()["ok"])
        self.write("project.kicad_pro", "{}")
        self.write("grounds.csv")
        self.write("eskd-contacts.csv")
        self.write("sym-lib-table")
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertCountEqual(result["added"], ["pro/project.kicad_pro", "grounds/grounds.csv",
                              "contacts/eskd-contacts.csv", "lib/sym-lib-table"])

    def test_board_controls_follow_selected_board(self):
        board = self.write("Файлы/board.kicad_pcb")
        pro = self.write("Файлы/board.kicad_pro")
        self.snapshot(board=board, board_kicad_pro=pro)
        self.write("board.kicad_dru")
        self.assertTrue(self.verify()["ok"])
        self.write("Файлы/board.kicad_dru")
        pro.unlink()
        result = self.verify()
        self.assertEqual(result["missing"], ["board_kicad_pro/board.kicad_pro"])
        self.assertEqual(result["added"], ["board_kicad_dru/board.kicad_dru"])

    def test_auto_profile_cannot_change_target_between_matching_trees(self):
        for role, name in issuecad.AUTO_PROFILES.items():
            with self.subTest(role=role):
                original = self.write("A/"+name,"in")
                other = self.write("B/"+name,"out")
                alias = self.base/name
                try:
                    alias.symlink_to(original)
                except (OSError, NotImplementedError):
                    self.skipTest("Нет поддержки символических ссылок")
                with self.assertRaisesRegex(ValueError,role):
                    issuecad.profile_input(self.root, role, None)
                # The earlier snapshot kept only the target's relative path.
                self.snapshot(**{role:alias})
                alias.unlink()
                alias.symlink_to(other)
                with self.assertRaisesRegex(ValueError,"Ссылка"):
                    self.verify()
                alias.unlink()
                self.write(name,"out")
                with self.assertRaisesRegex(ValueError,"привязку"):
                    _check(self.root,self.files,self.locations,{},profile_overrides=[])
                self.assertTrue(_check(self.root,self.files,self.locations,{},
                                       profile_overrides=[role])["ok"])
                self.assertEqual(issuecad.profile_input(self.root, role, original), original)
                self.assertEqual(issuecad.profile_input(self.root, role, None), alias)
                self.snapshot(**{role:alias})
                self.assertTrue(_check(self.root,self.files,self.locations,{},profile_overrides=[])["ok"])
                alias.unlink()
                self.assertEqual(self.verify()["missing"], [role+"/"+name])
                self.assertIsNone(issuecad.profile_input(self.root, role, None))

    def test_wrong_profile_override_record(self):
        self.snapshot(contacts=self.write("Профиль.csv"))
        for bad in ("contacts", ["contacts"]*2, ["grounds"], ["board"], [{}]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"профилей"):
                _check(self.root,self.files,self.locations,{},profile_overrides=bad)

    def test_explicit_input_cannot_hide_a_local_change(self):
        order = self.write("Заказ/items.csv")
        self.snapshot(bom=order)
        other = self.write("Копия/items.csv")
        self.assertTrue(self.verify(bom=order)["ok"])
        order.write_bytes(b"later")
        self.assertFalse(self.verify(bom=order)["ok"])
        with self.assertRaisesRegex(ValueError, "локального пути"):
            self.verify(bom=other)

    def test_incomplete_board_and_bom_origin(self):
        self.snapshot()
        for key in ("board", "bom"):
            self.write("Audit/audit.json",json.dumps({"sheets": self.sheets,
                key:{"file":"sample", "sha256":"a"*64}}))
            with self.assertRaisesRegex(ValueError,key):
                compare(self.base, self.record({"sources":self.files}), self.root)

    def test_edit_after_digest_before_sheetfile_read(self):
        self.snapshot()
        self.write("Audit/audit.json",json.dumps({"sheets": self.sheets}))
        self.write("CAD.json","{}")
        report=self.record({"sources":self.files})
        def editor(path):
            before=issuecad.digest(path)
            if path==self.child:
                # The hierarchy stays identical, but the bytes no longer match.
                new=self.write("staged",path.read_text(encoding="utf-8")+"\n")
                new.replace(path)
                self.write("grounds.csv","header")
            return before
        with patch("sourceproof.digest",side_effect=editor):
            result=compare(self.base,report,self.root)
        self.assertFalse(result["ok"])
        self.assertFalse(result["current"]["hierarchy"])
        self.assertEqual(result["current"]["matched"],1)
        self.assertEqual(result["current"]["added"],["grounds/grounds.csv"])
        self.assertEqual(result["current"]["changed"],["sch/Блок/Канал.kicad_sch"])

    def test_selected_baseline_is_separate(self):
        self.snapshot()
        report = {"sources":self.files}
        old = self.write(self.work/"Эталон"/"project.kicad_sch","(kicad_sch (uuid old))")
        audit = self.write("Audit/audit.json",json.dumps({"sheets": self.sheets}))
        self.write("CAD.json",json.dumps({"comparison":{
            "base_files":{"sch/"+old.name:issuecad.digest(old)}, "base_root":old.name}}))
        self.assertTrue(audit.is_file())
        self.record(report)
        self.assertFalse(compare(self.base, report, self.root)["ok"])
        self.assertTrue(compare(self.base, report, self.root, baseline=old)["ok"])
        old.write_bytes(b"older")
        result = compare(self.base, report, self.root, baseline=old)
        self.assertFalse(result["ok"])
        self.assertTrue(result["current"]["ok"])
        self.assertEqual(result["baseline"]["changed"],["sch/project.kicad_sch"])
        with self.assertRaises(ValueError):
            compare(self.base, report, self.root, baseline=self.root)
        self.write("CAD.json",json.dumps({"comparison":{
            "base_files":{"sch/"+old.name:issuecad.digest(old)}}}))
        with self.assertRaisesRegex(ValueError, "CAD.json"):
            compare(self.base, report, self.root, baseline=old)
        self.record(report)
        with self.assertRaisesRegex(ValueError, "корневой лист эталона"):
            compare(self.base, report, self.root, baseline=old)
        for arguments in (["typo=data"],["bom=1","bom=2"],["frame"],["font=x"]):
            with self.assertRaises(ValueError):
                compare(self.base,report,self.root,inputs=arguments)

    def test_malformed_manifest_and_nonlocal_paths(self):
        self.snapshot(bom=self.write("items.csv"))
        for path in ("../items.csv", "/items.csv", "test/../items.csv", "C:/items.csv",
                     "C:items.csv", r"..\items.csv","./items.csv","a//items.csv","other.csv",
                     "aux/items.csv", "d./items.csv", 1, []):
            with self.subTest(path=path),self.assertRaises(ValueError):
                _check(self.root,self.files,{"bom/items.csv":path},{})
        for name in ("sch/../outside", "lib//etc", "weird/file", "template/title.json", "bom/more.csv"):
            with self.subTest(name=name),self.assertRaises(ValueError):
                _check(self.root,{**self.files,name:"a"*64},self.locations,{})

    def test_equal_bytes_do_not_mask_wrong_instantiation(self):
        self.snapshot()
        self.assertTrue(_check(self.root,self.files,{}, {},sheets=self.sheets)["ok"])
        self.sheets[2]["path"]="/root/c"
        result=_check(self.root,self.files,{}, {},sheets=self.sheets)
        self.assertFalse(result["ok"])
        self.assertFalse(result["hierarchy"])
        self.assertEqual(result["matched"],result["expected"])

    def test_absolute_and_backtracking_sheetfile_after_move(self):
        import shutil
        original=self.root.read_text(encoding="utf-8")
        for i,old in enumerate((self.child.as_posix(),"../Плата B/Блок/Канал.kicad_sch")):
            self.root.write_text(original.replace("Блок/Канал.kicad_sch",old),encoding="utf-8")
            self.refresh()
            self.snapshot()
            dst=self.work/f"Копия{i}"
            shutil.copytree(self.base,dst)
            result=_check(dst/self.root.name,self.files,{}, {})
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["bindings"]),2)
            self.assertEqual(result["matched"],result["expected"])

    def test_new_configured_dependencies_and_old_absolute_paths(self):
        import shutil
        pro=self.write("project.kicad_pro",json.dumps({"schematic":{
            "page_layout_descr_file":"sheet.kicad_wks"}}))
        table=self.write("sym-lib-table",'(sym_lib_table (lib (name "T")(uri "T.kicad_sym")))')
        self.snapshot()
        self.assertFalse(self.verify()["ok"])
        lib=self.write("T.kicad_sym")
        frame=self.write("sheet.kicad_wks")
        self.assertCountEqual(self.verify()["added"],["lib/T.kicad_sym","frame/sheet.kicad_wks"])
        pro.write_text(json.dumps({"schematic":{"page_layout_descr_file":frame.as_posix()}}),
                       encoding="utf-8")
        table.write_text(f'(sym_lib_table (lib (name "T")(uri "{lib.as_posix()}")))',encoding="utf-8")
        self.snapshot()
        self.assertTrue(self.verify()["ok"])
        dst=self.work/"Копия"
        shutil.copytree(self.base,dst)
        result=_check(dst/self.root.name,self.files,self.locations,{})
        self.assertFalse(result["ok"])
        self.assertTrue(result["bindings"])
        self.assertNotIn(str(self.base),str(result))

    def test_link_does_not_count_as_a_matching_subsheet(self):
        self.snapshot()
        path = self.child.parent
        target = path.rename(self.work/"Вне")
        try:
            path.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Нет поддержки символических ссылок")
        with self.assertRaises(ValueError):
            self.verify()

    def test_explicit_font_alias_unrelated_to_draft_paths(self):
        face = self.write(self.work/"original.ttf")
        alias = self.work/"Font.ttf"
        try:
            alias.symlink_to(face)
        except (OSError, NotImplementedError):
            self.skipTest("Нет поддержки символических ссылок")
        self.snapshot(font=face)
        self.assertTrue(_check(self.root, self.files, self.locations, {}, alias)["ok"])
        face.write_bytes(b"other face")
        self.assertEqual(_check(self.root, self.files, self.locations, {}, alias)["changed"],
                         ["font/original.ttf"])


if __name__ == "__main__":
    unittest.main()
