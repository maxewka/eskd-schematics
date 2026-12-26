"""Small synthetic PCB and XML pin sets. No private drawings or remote services."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import connectivity
import grounds
import inventory
import issueboard
import issuecad
import mountcheck
import papertrace
from padnets import PadNetError


def footprint(ref, *nets):
    pads = "".join(f'(pad "{i}" smd rect (at {2*i} 0) (layers "F.Cu") {net})'
                   for i,net in enumerate(nets,1))
    return f'(footprint "Example:Test" (property "Reference" "{ref}") (at 0 0) (layer "F.Cu") {pads})'


class PhysicalContacts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.path = self.work/"unit.kicad_pcb"
        self.csv = self.work/"grounds.csv"

    def board(self, *rows):
        self.path.write_text("(kicad_pcb " + " ".join(rows) + ")", encoding="utf-8")
        return self.path

    def inspect(self, pins, parts=None, profile=None):
        with patch("issueboard._drc", side_effect=ValueError("test-only")):
            data = issueboard.inspect(self.path,None,{"parts":parts or {}},pins,profile,None)
        self.codes = {code:level for level,code,_,_ in issueboard.findings(data)}
        return data

    def test_numeric_labels_are_not_net_codes(self):
        self.board('(net 0 "") (net 1 "OUT") (net 2 "1") (net 3 "0")',
                   footprint("X1", '(net 1)', '(net "1")', '(net "0")', '(net 0)', '(net 3 "0")'))
        self.assertEqual(inventory.children(inventory.parse(self.path,"kicad_pcb"),"net")[1][1],"1")
        nc = set()
        pins = connectivity.read_pins(self.path,unassigned=nc)
        self.assertEqual(nc,{("X1","4")})
        self.assertEqual(pins,{("X1","1"):"OUT",("X1","2"):"1",("X1","3"):"0",("X1","5"):"0"})
        assembly = mountcheck.read_board(self.path)[1]["X1"]
        self.assertEqual([p["net"] for p in assembly["pads"]],["OUT","1","0","","0"])

    def test_equivalent_numbered_and_named_boards(self):
        older = self.board('(net 1 "SIG") (net 2 "COM")',footprint("X1",'(net 1 "SIG")','(net 2)'))
        pins = connectivity.read_pins(older)
        for header in ['','(net "SIG") (net "COM")']:
            newer = self.board(header,footprint("X1",'(net "SIG")','(net "COM")'))
            self.assertEqual(connectivity.read_pins(newer),pins)
            self.assertEqual([p["net"] for p in mountcheck.read_board(newer)[1]["X1"]["pads"]],["SIG","COM"])

    def test_ambiguous_codes_do_not_silently_change_connections(self):
        for heading,assignment in [
            ('(net 1 "A") (net 1 "B")','(net 1)'),
            ('(net 1 "A") (net 2 "A")','(net 1)'),
            ('(net 0 "PWR")','(net 0)'),
            ('(net 1 "A")','(net 1 "B")'),
            ('(net 1 "A")','(net 9)'),
            ('(net 1 "A")','(net 9 "A")'),
            ('(net 1 "A")','(net 1 "A" "B")'),
        ]:
            with self.subTest(header=heading,pad=assignment):
                self.board(heading,footprint("X1",assignment))
                for reader in (connectivity.read_pins,mountcheck.read_board):
                    with self.assertRaises(PadNetError):
                        reader(self.path)
                self.inspect({("X1","1"):"A"})
                self.assertEqual(self.codes["board_pins"],"conflict")

    def test_same_terminal_can_have_several_pads_but_not_two_nets(self):
        fp=footprint("U1",'(net "P")','(net "P")').replace('(pad "2"','(pad "1"')
        self.assertEqual(connectivity.read_pins(self.board(fp)),{("U1","1"):"P"})
        with self.assertRaises(PadNetError):
            connectivity.read_pins(self.board(fp.replace('(net "P")','(net "N")',1)))
        with self.assertRaises(PadNetError):
            connectivity.read_pins(self.board(fp,fp))

    def test_all_unassigned_still_reports_lost_signals(self):
        self.board(footprint("XS1","","(net 0)",""))
        with self.assertRaises(ValueError):
            connectivity.read_pins(self.path)
        pins={("XS1","1"):"VCC",("XS1","2"):"GND",("XS1","3"):"unconnected-(XS1-Pad3)"}
        data=self.inspect(pins)
        self.assertEqual(data["unassigned"],["XS1.1","XS1.2","XS1.3"])
        self.assertEqual(data["lost"],["XS1.1","XS1.2"])
        self.assertEqual(self.codes["board_lost"],"conflict")
        self.assertNotIn("board_no_common",self.codes)
        self.assertFalse(data["membership"]["merged"])

    def test_explicit_nc_candidates_are_not_a_short(self):
        self.board(footprint("XS1","",""))
        self.inspect({("XS1",i):f"unconnected-(XS1-Pad{i})" for i in ("1","2")})
        self.assertNotIn("conflict",self.codes.values())
        self.assertEqual(self.codes["board_nc"],"review")

    def test_generated_looking_label_does_not_hide_loss_of_multiterminal_net(self):
        self.board(footprint("X1","",""))
        data=self.inspect({("X1","1"):"unconnected-(A)",("X1","2"):"unconnected-(A)"})
        self.assertEqual(data["lost"],["X1.1","X1.2"])

    def test_wired_pad_missing_even_on_dnp(self):
        self.board(footprint("R1",'(net "V")'),footprint("XS1",'(net "V")','(net "G")'))
        pins={("R1","1"):"V",("R1","2"):"G",("XS1","1"):"V",("XS1","2"):"G"}
        data=self.inspect(pins,{"R1":dict(on_board="yes",pins=["1","2"],dnp="yes")})
        self.assertEqual(data["required_missing"],["R1.2"])
        self.assertEqual(self.codes["board_missing_wired"],"conflict")
        self.assertNotIn("board_missing",self.codes)

    def test_off_board_anchor_is_not_a_lost_pad(self):
        self.board(footprint("XS1",'(net "P")','(net "S")'))
        pins={("XS1","1"):"P",("XS1","2"):"S",("X2","1"):"P"}
        self.csv.write_text("Domain,Role,Reference,Pin\nA,PRIMARY,X2,1\nA,PRIMARY,XS1,1\nB,SECONDARY,XS1,2\n",
                            encoding="utf-8")
        data=self.inspect(pins,{"X2":dict(on_board="no")},self.csv)
        self.assertEqual(data["off_board_domains"],["X2.1"])
        self.assertNotIn("board_ground",self.codes)
        self.assertEqual(self.codes["board_ground_scope"],"review")
        self.assertFalse(data["membership"]["missing"])
        self.board(footprint("XS1",'(net "P")','(net "P")'))
        self.inspect(pins,{"X2":dict(on_board="no")},self.csv)
        self.assertEqual(self.codes["board_ground"],"conflict")

    def test_missing_first_anchor_cannot_mask_split_or_merger(self):
        self.csv.write_text("Domain,Role,Reference,Pin\nA,PRIMARY,X1,1\nA,PRIMARY,X1,2\n"
                            "A,PRIMARY,X1,3\nB,SECONDARY,X2,1\nB,SECONDARY,X2,2\n",encoding="utf-8")
        pins={("X1","2"):"PRIMARY",("X1","3"):"S",("X2","1"):"S",("X2","2"):"S"}
        result=issuecad._grounds(pins,self.csv)
        self.assertFalse(result["domains"])
        self.assertEqual(len(result["errors"]),3)
        for text in ("Нет контакта X1.1","Разрыв A","Объединены земли A"):
            self.assertTrue(any(text in msg for msg in result["errors"]))
        with self.assertRaisesRegex(ValueError,"Объединены земли"):
            grounds.check(grounds.read_profile(self.csv.read_bytes()),pins)
        self.board(footprint("X1","","(net \"PRIMARY\")","(net \"S\")"),
                   footprint("X2",'(net "S")','(net "S")'))
        data=self.inspect(pins,profile=self.csv)
        self.assertIn("Объединены земли",data["domain_error"])

    def test_missing_table_does_not_suppress_net_check(self):
        rows=[dict(reference="XS1",pin="1",circuit="Вх.",net="A")]
        xml={("XS1","1"):"B"}
        self.assertEqual([e[:2] for e in papertrace.uncovered(rows,xml,[])],
                         [("conflict","pin_net"),("review","circuit_missing")])
        self.assertEqual([e[1] for e in papertrace.uncovered(rows,{("XS1","1"):"A"},[])],["circuit_missing"])
        present=[{"evidence":[dict(reference="XS1",pins=[{"pin":"1"}])]}]
        self.assertFalse(list(papertrace.uncovered(rows,xml,present)))
        rows[0]["net"]=""
        self.assertEqual([e[1] for e in papertrace.uncovered(rows,xml,[])],["circuit_missing"])

    @unittest.skipUnless(shutil.which("kicad-cli") and shutil.which("inkscape"),"KiCad + Inkscape")
    def test_unrecognized_header_with_explicit_net_in_real_export(self):
        import demo_issue
        import issue
        import verifyissue
        from ensure_gost import ensure
        try:
            font=ensure(True)
        except (ValueError,RuntimeError,OSError) as exc:
            self.skipTest(str(exc))
        sch=demo_issue.generate(self.work/"src")
        sub=sch.with_name("filter.kicad_sch")
        sub.write_text(sub.read_text(encoding="utf-8").replace("Конт.","Ном."),encoding="utf-8")
        sch.with_name("eskd-contacts.csv").write_text("Reference,Pin,Circuit,Net\nXS1,1,Вх.,WRONG_NET\n",encoding="utf-8")
        out=self.work/"out"
        issue.build(issue.parser().parse_args([str(sch),str(out),"--title",str(sch.with_name("title.json")),
                    "--font",str(font),"--store",str(self.work/"unused")]))
        doc=verifyissue.manifest(out)
        self.assertEqual({e["code"]:e["level"] for e in doc["events"] if e["where"]=="XS1.1"},
                         {"pin_net":"conflict","circuit_missing":"review"})
        self.assertEqual(json.loads((out/"CAD.json").read_text(encoding="utf-8"))["erc"]["summary"]["errors"],0)
        verifyissue.deep_check(out,doc,font)
