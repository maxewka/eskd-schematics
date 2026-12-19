"""Проверки на искусственной плате без доступа к заказам."""
import json
from pathlib import Path
import tempfile
import unittest

import placementaudit as pa


class Placement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.board = self.root/"board.kicad_pcb"
        self.cpl = self.root/"cpl.csv"
        self.bom = self.root/"bom.csv"
        self.geometry = '(fp_rect (start -1 -2) (end 11 2) (layer "F.Fab"))'
        self.pcb = f"""(kicad_pcb (title_block (rev "R"))
        (footprint "Lib:Box" (layer "F.Cu") (at 136 73 90)
          (property "Reference" "C1") (property "MPN" "ABC") (property "LCSC" "C123")
          {self.geometry}
          (fp_text user "skip" (layer "F.Fab"))
          (fp_rect (start -80 20) (end 10 5) (layer "F.CrtYd"))
          (pad "1" thru_hole circle (at 0 0) (drill 1) (layers "*.Cu")))
        (footprint "Lib:Box" (layer "F.Cu") (at 7 9 -90)
          (property "Reference" "C2") (property "MPN" "ABC") (property "LCSC" "C123")
          (fp_circle (center 0 0) (end 1 1) (layer "F.Fab"))))"""
        self.coords = "Designator,Mid X,Mid Y,Layer,Rotation\nC1,136,-68,Top,90\nC2,7,-9,Top,270\n"
        self.parts = 'Comment,Designator,Footprint,LCSC Part #\nABC,"C1,C2",Box,C123\n'

    def run_check(self):
        for file,data in ((self.board,self.pcb),(self.cpl,self.coords),(self.bom,self.parts)):
            file.write_text(data,encoding="utf-8-sig")
        return pa.audit(self.board,self.cpl,self.bom,"R")

    def codes(self):
        return {i["code"] for i in self.run_check()["issues"]}

    def test_center_and_angle_modulo(self):
        r = self.run_check()
        self.assertEqual(r["summary"]["conflicts"],0)
        self.assertEqual(r["summary"]["basis"],{"fab":1,"origin":1})
        c = r["positions"]["C1"]
        self.assertEqual(c["origin"],[136,73])
        self.assertEqual(c["center"],[136,68])
        self.assertEqual(c["target"],[136,-68])
        self.assertEqual(c["difference"],[0,0])

    def test_wrong_origin(self):
        self.coords = self.coords.replace("-68","-73")
        self.assertIn("xy",self.codes())

    def test_wrong_axis_side_and_rotation(self):
        self.coords = self.coords.replace("-68,Top,90","68,Bottom,180")
        self.assertTrue({"xy","side","rotation"} <= self.codes())

    def test_poly_and_line(self):
        self.pcb = self.pcb.replace(self.geometry,
            '(fp_poly (pts (xy -1 -2) (xy 11 -2) (xy 11 2)) (layer "F.Fab"))'
            '(fp_line (start 0 0) (end 1 1) (layer "F.Fab"))')
        self.assertEqual(self.run_check()["summary"]["conflicts"],0)

    def test_snap(self):
        self.pcb = self.pcb.replace("end 11 2","end 1.02 2")
        self.coords = self.coords.replace("-68","-73")
        self.assertEqual(self.run_check()["summary"]["conflicts"],0)
        self.pcb = self.pcb.replace("1.02 2","1.021 2")
        self.assertIn("xy",self.codes())

    def test_no_guessing_without_fab_or_bottom(self):
        self.pcb = self.pcb.replace(self.geometry,'(fp_arc (layer "F.Fab"))').replace('F.Cu") (at 7','B.Cu") (at 7')
        self.coords = self.coords.replace("-9,Top","-9,Bottom")
        self.assertTrue({"bottom","fab"} <= self.codes())
        self.assertEqual(self.run_check()["summary"]["basis"],{"unverified":2})

    def test_bad_order(self):
        self.parts = self.parts.replace('ABC,"C1,C2",Box,C123','DEF,"C1,C3",Foo,C321')
        self.assertTrue({"outside","bom_set","pair","mpn","lcsc","footprint"} <= self.codes())

    def test_dnp(self):
        self.pcb = self.pcb.replace(self.geometry,self.geometry+" (attr dnp)")
        self.assertTrue({"cpl_set","bom_set"} <= self.codes())

    def test_duplicate_bad_number_empty(self):
        for raw in (self.coords+"C2,1,1,Top,0\n",self.coords.replace("-68","nan"),""):
            self.coords = raw
            with self.assertRaises(ValueError):
                self.run_check()

    def test_save(self):
        out = self.root/"out"
        d = self.run_check()
        pa.save(d,out)
        self.assertEqual(json.loads((out/"placement.json").read_text(encoding="utf-8")),d)
        self.assertIn("136 / -68",(out/"placement.md").read_text(encoding="utf-8"))
        self.assertIn("C1,fab",(out/"placement.csv").read_text(encoding="utf-8-sig"))
        with self.assertRaises(FileExistsError):
            pa.save(d,out)


if __name__=="__main__":
    unittest.main()
