"""Regression cases for a branched harness and a screened multicore assembly."""
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest

import cable_model as m
from shopdata import load, publish, fingerprints, write_json

INPUT=Path(__file__).resolve().parents[1]/"examples/interconnect"


class CableModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loom=m.object_input(INPUT/"loom")[2:]
        cls.cable=m.object_input(INPUT/"cable")[2:]

    def test_consumption(self):
        for model in (self.loom,self.cable):
            d,_,parts,_=model
            result=m.audit(*model)
            self.assertEqual([],result["issues"])
            self.assertEqual({i:p["quantity"] for i,p in parts.items()},result["consumption"])
            self.assertEqual(len(result["ends"]),2*len(d["wires"]))
            self.assertTrue(all(c["remaining_short_mm"]==c["remaining_long_mm"]==5
                                for c in result["cuts"]))
        harness=m.audit(*self.loom)
        self.assertEqual([4,2,2],[s["conductors"] for s in harness["sections"]])
        self.assertEqual([506,506,546,546],[c["nominal_mm"] for c in harness["cuts"]])
        cable=m.audit(*self.cable)
        self.assertEqual(1,len(cable["cuts"]))
        self.assertEqual(560,cable["cuts"][0]["nominal_mm"])
        self.assertEqual(3,cable["sections"][0]["conductors"])
        self.assertEqual(2,cable["consumption"][7])

    def mutations(self,base,checks):
        for path,value,code in checks:
            with self.subTest(path=path,value=value,expected=code):
                model=deepcopy(base)
                obj=model
                keys=[int(x[1:]) if x.startswith("#") else x for x in path.split("/")]
                for key in keys[:-1]:
                    obj=obj[key]
                obj[keys[-1]]=value
                if code is None:
                    with self.assertRaises(ValueError):
                        m.audit(*model)
                else:
                    self.assertIn(code,[e["code"] for e in m.audit(*model)["issues"]])

    def test_loom_defects(self):
        self.mutations(self.loom,[
            ("#0/ports/XP1/view",[["1","2","3"],["4","5","6"]],"MIRROR"),
            ("#0/ports/XP1/key","низ","KEY"),("#0/ports/XS3/strip",[3.2,0.2],"STRIP"),
            ("#0/ports/XP1/allowance",[1,17],"ALLOWANCE"),
            ("#0/ports/XP1/spare_pins",["5"],"SPARE_PIN"),
            ("#0/wires/#0/blank",[500,1],"CUT_SHORT"),("#0/wires/#1/blank",[512,1],"CUT_LONG"),
            ("#0/wires/#0/blank",[506,7],"CUT_SHORT"),("#0/wires/#1/b","XS2:1","PIN_TWICE"),
            ("#0/wires/#3/a","XP1:5","FREE"),("#0/wires/#3/a","XP1:9","PIN"),
            ("#0/wires/#0/a","XP1:5","OPEN"),("#0/wires/#0/a","XP1:2","CROSS"),
            ("#0/wires/#2/color","З","COLOR_SCHEDULE"),("#0/wires/#2/color","З","COLOR"),
            ("#0/wires/#3/mark","Т","MARK"),("#0/wires/#3/mark","1",None),
            ("#0/wires/#3/no",99,"ROW"),("#0/wires/#3/no",99,"SURPLUS"),
            ("#0/wires/#3/a","XP1:2","ROUTE"),("#0/wires/#0/b","XP1:2",None),
            ("#0/wires/#1/a","XP9:1",None),("#0/wrap/#0/length",150,"MATERIAL"),
            ("#0/ports/XS2/contact",3,"CONTACT"),("#0/ports/XS2/pos",7,None),
            ("#1/plugs/XP1/part","В-4","HOUSING"),("#1/plugs/XP1/pins/1","Ц3",None),
            ("#2/#5/part/diameter",2,"INSULATION"),("#2/#7/part/diameter",1.82,"ENTRY"),
            ("#2/#6/part/section",0.6,"SECTION"),("#2/#5/quantity",505,"MATERIAL"),
            ("#0/segments/#1/a","XP1",None),("#0/segments/#2/b","XS2",None),
            ("#0/segments/#1/length",[180,8],"CUT_SHORT"),("#0/segments/#1/length",[180,8],"CUT_LONG")])

    def test_cable_defects(self):
        self.mutations(self.cable,[
            ("#0/cable/blank",[550,2],"CUT_SHORT"),("#0/cable/blank",[570,2],"CUT_LONG"),
            ("#0/cable/shield/XP4/pos",6,None),("#0/cable/shield/XS5/pos",7,"SHIELD_FIT"),
            ("#0/cable/spares/4/XS5",6,"SPARE_FIT"),("#0/cable/spares/4",{"XS5":7},None),
            ("#1/shield/XP4","изолировать","SHIELD"),("#1/spare_cores",[],"SPARE_CORE"),
            ("#0/cable/jackets/XS5",[26,1],"JACKET"),("#0/cable/jackets/XP4",[26,1],"ENTRY_GRIP"),
            ("#0/cable/jackets/XP4",[2,1],"STRIP_JACKET"),("#0/cable/jackets/XS5",[540,1],"JACKET_LENGTH"),
            ("#0/wires/#0/core","4","SPARE_LIVE"),("#0/wires/#0/core","2","CORE_TWICE"),
            ("#0/wires/#0/core","5","CORES"),("#0/wires/#0/color","З","COLOR"),
            ("#2/#5/part/housing","РЭ-4","BOND"),("#2/#8/part/diameter",7,"ENTRY"),
            ("#2/#8/quantity",1680,"MATERIAL"),("#2/#7/quantity",1,"MATERIAL"),
            ("#0/ports/XS5/key","верх","KEY"),("#0/ports/XS5/view",[["2","1"],["4","3"]],"MIRROR"),
            ("#0/ports/XP4/pos",1.0,None),("#0/cable/blank",[560,False],None),
            ("#0/wires/#1/no",True,None)])

    def test_independent_common_mistake(self):
        d,ref,parts,rows=deepcopy(self.loom)
        for i,b in enumerate(["XS2:2","XS2:1"]):
            d["wires"][i]["b"]=b
            w=rows[i]
            rows[i]=m.wiring.Wire(w.kind,w.group,w.order,(*w.values[:2],b,*w.values[3:]))
        self.assertEqual(["CROSS","CROSS"],[e["code"] for e in m.audit(d,ref,parts,rows)["issues"]])

    def test_directed_reversal(self):
        d,ref,parts,rows=deepcopy(self.loom)
        w=d["wires"][1]
        w["a"],w["b"]=w["b"],w["a"]
        report=m.audit(d,ref,parts,rows)
        self.assertEqual([],report["issues"])
        self.assertEqual(["XS2","У1","XP1"],report["cuts"][1]["route"]["points"])

    def test_combined_limits_inclusive(self):
        d,ref,parts,rows=deepcopy(self.loom)
        d["wires"][0]["blank"]=[501,1]
        parts[5]["quantity"]=501
        result=m.audit(d,ref,parts,rows)
        self.assertEqual([],result["issues"])
        self.assertEqual(0,result["cuts"][0]["remaining_short_mm"])

    def test_multiple_junctions(self):
        ports=["XP1","XS2","XS3","XS4"]
        def segment(a,b):
            return dict(a=a,b=b,length=[100,0.2])
        edges=[segment("XP1","У1"),segment("XS2","У1"),segment("У1","У2"),
               segment("XS3","У2"),segment("XS4","У2")]
        t=m.RouteTree(edges,ports)
        self.assertEqual(0.6,t.path("XP1","XS4")["deviation_mm"])
        self.assertEqual(200,t.path("XS4","XS3")["nominal_mm"])
        with self.assertRaises(ValueError):
            m.RouteTree(edges+[segment("У2","У1")],ports)
        loop=[segment("У1","У2"),segment("У2","У3"),segment("У3","У1")]
        with self.assertRaisesRegex(ValueError,"деревом"):
            m.RouteTree(loop+[segment(x,"У"+str(i+1)) for i,x in enumerate(ports[:-1])],ports[:-1])

    def test_reject_bad_inputs(self):
        for filename,old,new in (
                ("assembly.json",'"revision": "2"','"revision": "1"'),
                ("control.json",'"revision": "2"','"revision": 1'),
                ("control.json",'"source_revision": "2"','"source_revision": "1"'),
                ("catalog.json",'"revision": "1"','"revision": "2"'),
                ("catalog.json",'"turn": "вертикаль"','"turn": "ось"'),
                ("catalog.json",'"strip": [','"strip": [false,'),
                ("catalog.json",'"type": "cable"','"type": "wire"'),
                ("catalog.json",'"shielded": true','"shielded": 1'),
                ("assembly.json",'"revision": "2"','"revision": "1", "revision": "1"'),
                ("assembly.json",'"mass_g": 71','"mass_g": NaN'),
                ("assembly.json",'"mass_g": 71','"mass_g": 1e500'),
                ("assembly.json",'"organization":','"typo":'),
                ("parts.csv","560,мм","560,шт."),("parts.csv","560,мм","-560,мм"),
                ("parts.csv","Вилка с кожухом","=BAD()"),("parts.csv","ПРИМЕР.012,2","ПРИМЕР.012,1"),
                ("wiring.csv","Кабель,1,1,1","Кабель,1,1,"),
                ("wiring.csv","Кабель,1,1,1","Кабель,2,1,1")):
            with self.subTest(file=filename,change=old),tempfile.TemporaryDirectory() as tmp:
                folder=Path(tmp)/"source"
                shutil.copytree(INPUT/"cable",folder)
                p=folder/filename
                text=p.read_text(encoding="utf-8")
                self.assertIn(old,text)
                p.write_text(text.replace(old,new,1),encoding="utf-8")
                with self.assertRaises(ValueError):
                    m.object_input(folder)

    def test_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dest=Path(tmp)/"input",Path(tmp)/"out"
            write_json(src,dict(mode=1))
            self.assertEqual(1,load(src)["mode"])
            inputs={"file":src}
            hashes=fingerprints(inputs)
            with self.assertRaisesRegex(ValueError,"изменились"):
                with publish(dest,inputs,hashes) as work:
                    write_json(work/"data",{})
                    src.write_text("changed")
            self.assertFalse(dest.exists())
            dest.mkdir()
            with self.assertRaisesRegex(ValueError,"новый каталог"):
                with publish(dest,inputs,hashes):
                    self.fail("Output directory was reused")


if __name__=="__main__":
    unittest.main()
