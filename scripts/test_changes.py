"""Small synthetic releases, no CAD application or local fonts required."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

import changes
import release


def fixture(folder, pins, *, label="XT1", value="10 кОм", version="1", note="", **fields):
    src = folder / "source"
    src.mkdir(parents=True)
    for name in release.REQUIRED:
        (folder/name).touch()
    cfg = dict(code="ДЕМО Э3", version=version, stamp=dict(developer="ПРИВАТНО"))
    cfg.update(fields)
    (src/"project.json").write_text(json.dumps(cfg), encoding="utf-8")
    names = {r: label if r == "J1" else r for r, _, _ in pins}
    svg = ET.Element("svg")
    with (src/"PE3.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Поз. обозначение","Наименование","Кол.","Примечание"])
        for ref, shown in names.items():
            val = value if ref == "R1" else "деталь"
            writer.writerow([shown, val, 1, note if ref == "R1" else ""])
            coords = {str(n): [10*i, 10] for i, (part, n, _) in enumerate(pins, 1) if part == ref}
            ET.SubElement(svg, "g", {"data-eskd":"part", "data-ref":ref, "data-position":shown,
                                     "data-pins":json.dumps(coords), "data-value":val})
    ET.ElementTree(svg).write(src/"E3.svg", encoding="utf-8")
    for path in (folder/"connections.csv", src/"pins.csv"):
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            if path.name == "pins.csv":
                writer.writerow(["Reference","Pin","Net"])
                writer.writerows(pins)
            else:
                writer.writerow(["Reference","ESKD","Pin","Net"])
                for ref, n, net in pins:
                    writer.writerow([ref, names[ref], n, net])
    manifest_for(folder)


def manifest_for(folder):
    manifest = dict(format=release.FORMAT, files=release.files(folder))
    (folder/release.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")


class ChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new, self.out = (Path(tmp.name)/s for s in ("a","b","out"))
        self.pins = [("J1",1,"A"), ("R1",1,"A"), ("J1",2,"B"), ("R1",2,"B")]
        fixture(self.old, self.pins)

    def test_remap_rename_and_privacy(self):
        fixture(self.new, [(r,n,"X" if net == "A" else net) for r,n,net in reversed(self.pins)],
                label="XT2", version="2")
        changes.build(self.old,self.new,self.out)
        for f in self.out.iterdir():
            self.assertNotIn("ПРИВАТНО",f.read_text(encoding="utf-8"))
        d = release.read(self.out/"changes.json")
        self.assertEqual(d["after"]["version"], "2")
        self.assertEqual(d["after"]["pe3_version"], "2")
        self.assertEqual(d["after"]["pe3_code"], "ДЕМО ПЭ3")
        self.assertEqual(d["positions"], [dict(ref="J1", before="XT1", after="XT2")])
        self.assertFalse(d["parts"])
        self.assertFalse(d["topology_changed"])
        self.assertEqual(d["renamed_nets"], [dict(before="A", after="X", pins=[["J1","1"],["R1","1"]])])

    def test_only_list_identity_changed(self):
        fixture(self.new, self.pins, pe3_code="ДЕМО-02 ПЭ3", pe3_version="3",
                name="ПРИВАТНО", organization="ПРИВАТНО")
        changes.build(self.old, self.new, self.out)
        report = release.read(self.out/"changes.json")
        self.assertEqual(report["before"], dict(code="ДЕМО Э3", version="1",
                                                pe3_code="ДЕМО ПЭ3", pe3_version="1"))
        self.assertEqual(report["after"], dict(code="ДЕМО Э3", version="1",
                                               pe3_code="ДЕМО-02 ПЭ3", pe3_version="3"))
        for key in ("positions", "parts", "topology_changed", "renamed_nets"):
            self.assertFalse(report[key])
        md = (self.out/"changes.md").read_text(encoding="utf-8")
        self.assertIn("ДЕМО ПЭ3  Версия 1", md)
        self.assertIn("ДЕМО-02 ПЭ3  Версия 3", md)
        self.assertEqual(md.count("ДЕМО Э3  Версия 1"), 2)
        for f in self.out.iterdir():
            self.assertNotIn("ПРИВАТНО", f.read_text(encoding="utf-8"))

    def test_list_defaults_and_legacy_report(self):
        fixture(self.new, self.pins, code="ДЕМО-01Э3", version="2", pe3_version="3")
        report = changes.compare(self.old, self.new)
        self.assertEqual(report["after"]["pe3_code"], "ДЕМО-01ПЭ3")
        self.assertIn("ДЕМО-01ПЭ3  Версия 3", changes.markdown(report))
        for key in ("before", "after"):
            del report[key]["pe3_code"], report[key]["pe3_version"]
        md = changes.markdown(report)
        self.assertIn("ДЕМО ПЭ3  Версия 1", md)
        self.assertIn("ДЕМО-01ПЭ3  Версия 2", md)
        self.assertNotIn("pe3_code", report["after"])

    def test_independent_list_without_version(self):
        fixture(self.new, self.pins, version="", pe3_code="ДЕМО-03ПЭ3")
        report = changes.compare(self.old, self.new)
        self.assertEqual(report["after"]["pe3_version"], "")
        self.assertIn("ДЕМО-03ПЭ3  Версия —", changes.markdown(report))

    def test_ambiguous_list_identity(self):
        fixture(self.new, self.pins)
        path = self.new/"source/project.json"
        for fields, key in [('"pe3_code":"ДЕМО Э3"', "pe3_code"),
                            ('"pe3_version":2', "pe3_version"),
                            ('"pe3_version":"2","pe3_version":"3"', "Повтор поля pe3_version")]:
            with self.subTest(fields=fields):
                path.write_text('{"code":"ДЕМО Э3","version":"1",' + fields + "}", encoding="utf-8")
                manifest_for(self.new)
                with self.assertRaisesRegex(ValueError, key):
                    changes.build(self.old, self.new, self.out)
                self.assertFalse(self.out.exists())

    def test_split_merge_and_value(self):
        fixture(self.new, self.pins[:1]+[("R1",1,"B")]+self.pins[2:],value="20 кОм",note="Учебный")
        doc = changes.compare(self.old,self.new)
        self.assertTrue(doc["topology_changed"])
        self.assertFalse(doc["renamed_nets"])
        for key in ("added_groups","removed_groups"):
            self.assertEqual(len(doc[key]),2)
        self.assertEqual(doc["parts"][0]["after"]["rating"],"20 кОм")
        self.assertIn("Учебный", changes.markdown(doc))

    def test_pin_changes(self):
        fixture(self.new,self.pins[:-1]+[("C1",1,"B")])
        doc = changes.compare(self.old,self.new)
        self.assertEqual(doc["removed_pins"],[("R1","2")])
        self.assertEqual(doc["added_pins"],[("C1","1")])
        self.assertEqual(doc["parts"][0]["after"]["qty"],1)

    def test_manifest_and_crosscheck(self):
        fixture(self.new,self.pins)
        pins = self.new/"source/pins.csv"
        pins.write_text(pins.read_text(encoding="utf-8").replace(",A",",Z"),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            changes.build(self.old,self.new,self.out)
        self.assertFalse(self.out.exists())
        manifest_for(self.new)
        with self.assertRaisesRegex(ValueError,"pins.csv"):
            changes.build(self.old,self.new,self.out)

    def _edit_csv(self, relative, edit):
        path = self.new / relative
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        edit(rows)
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows(rows)
        manifest_for(self.new)

    def test_duplicate_headers_and_extra_cells(self):
        for i, path in enumerate(("source/pins.csv", "connections.csv", "source/PE3.csv")):
            for j, extra in enumerate((True, False)):
                with self.subTest(path=path, extra=extra):
                    self.new = self.old.parent / f"bad{i}-{j}"
                    fixture(self.new, self.pins)
                    def corrupt(rows):
                        if extra:
                            rows[1].append("Лишняя графа")
                        else:
                            for row in rows:
                                row.append(row[-1])
                    self._edit_csv(path, corrupt)
                    with self.assertRaisesRegex(ValueError, "граф"):
                        changes.build(self.old, self.new, self.out)
                    self.assertFalse(self.out.exists())

    def test_extra_columns_in_original_inventory(self):
        fixture(self.new, self.pins)
        def add_comments(rows):
            for i, row in enumerate(rows):
                row.append("Comment" if not i else 'Пример, "А"')
        self._edit_csv("source/pins.csv", add_comments)
        self.assertFalse(changes.compare(self.old, self.new)["topology_changed"])

    def test_source_pins_match_svg_numbers(self):
        fixture(self.new, self.pins)
        path = self.new / "source/E3.svg"
        svg = ET.parse(path)
        first = svg.find("g")
        for value in (None, '{"1":[1,2],"3":[2,1]}',
                      '{"1":[1,2],"1":[2,1],"2":[2,2]}', '["1","2"]'):
            with self.subTest(value=value):
                if value is None:
                    del first.attrib["data-pins"]
                else:
                    first.set("data-pins", value)
                svg.write(path, encoding="utf-8")
                manifest_for(self.new)
                with self.assertRaisesRegex(ValueError, "data-pins"):
                    changes.compare(self.old, self.new)

    def test_listing_rejects_bad_quantities(self):
        fixture(self.new, self.pins)
        for qty in ("2", "0", "1.0", "01", "-1", "", "2+2"):
            with self.subTest(qty=qty):
                def alter_quantity(rows):
                    rows[1][2] = qty
                self._edit_csv("source/PE3.csv", alter_quantity)
                with self.assertRaisesRegex(ValueError, "количеством 1"):
                    changes.compare(self.old, self.new)

    def test_blank_note_and_zone(self):
        fixture(self.new, self.pins)
        def add_zone(rows):
            for i, row in enumerate(rows):
                row.insert(0, "Зона" if not i else "1А")
            rows[1][0] = ""
        self._edit_csv("source/PE3.csv", add_zone)
        with self.assertRaisesRegex(ValueError, "зону"):
            changes.compare(self.old, self.new)
        def adjustable(rows):
            rows[1][0] = "1А"
            rows[1][1] += "*"
        self._edit_csv("source/PE3.csv", adjustable)
        with self.assertRaisesRegex(ValueError, "примечание"):
            changes.compare(self.old, self.new)

    def test_newlines_and_nonbreaking_spaces_stay_visible(self):
        for i, text in enumerate(("Один\nдва", "Один\u00a0два", "Один  два", "Один\n# Скрыто")):
            with self.subTest(note=text):
                a, b = [self.old.parent / f"line{i}{n}" for n in ("A", "B")]
                fixture(a, self.pins, note="Один два")
                fixture(b, self.pins, note=text)
                report = changes.compare(a, b)
                self.assertEqual(report["parts"][0]["after"]["note"], text)
                md = changes.markdown(report)
                self.assertNotIn("Один два → Один два", md)
                self.assertNotIn("\n# Скрыто", md)
                self.assertIn(text if text.isprintable() else repr(text), md)

    def test_protect_inputs(self):
        fixture(self.new,self.pins)
        for dest in (self.old,self.new/"notes",self.old/"source"/"sub"/"report"):
            with self.assertRaises(ValueError):
                changes.build(self.old,self.new,dest)
        release.verify_release(self.old)
        release.verify_release(self.new)


if __name__ == "__main__":
    unittest.main()
