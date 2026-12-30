"""Independent check of contact, hole and wire boundaries, E4 pin records and field marks."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import wire_ends as w

ROOT = Path(__file__).resolve().parents[1]/"examples"/"interconnect"
STOCK = ROOT/"loom"


def site(a=.35,spacing=5,**kwargs):
    task=w.load(ROOT/"contact.json")
    c=task["contacts"][0]
    c["holes"].pop()
    c["nearest_gap_mm"]=spacing
    model=c["holes"][0]["wires"][0]
    model.update(area_mm2=a,figure=15 if a<=.35 else 21)
    model.update(kwargs)
    return task


def failures(rep, key="outside"):
    return {c["rule"] for c in rep["checks"] if c["status"]==key}


def check(*args,**kw):
    return failures(w.audit(site(*args,**kw)))


class EndTests(unittest.TestCase):
    def setUp(self):
        self.crimp=w.load(ROOT/"crimp.json")

    def test_examples_are_partial_and_independent(self):
        before=deepcopy(self.crimp)
        result=w.audit(self.crimp,STOCK)
        self.assertEqual(self.crimp,before)
        self.assertEqual(result["totals"],{"within":65})
        self.assertEqual(result["sources"]["Volume-CrimpStrip"]["kind"],"~")
        self.assertEqual(result["sources"]["Volume-CrimpStrip"]["print_pages"],"1 6")
        self.assertIn("п. 4.6.7"," ".join(w.lines(result)))
        flat=w.audit(w.load(ROOT/"contact.json"))
        self.assertEqual(flat["totals"],{"within":18})
        area,=[c for c in flat["checks"] if c["rule"]=="Volume-Area"]
        self.assertEqual(area["actual"],.85)

    def test_board_mounting_and_unknown_context_are_rejected(self):
        for kind in ("pcb","external",None,False,[],1):
            with self.assertRaises(ValueError):
                w.audit(dict(site(),profile=kind))
        with self.assertRaises(ValueError):
            w.audit(site(),STOCK)
        with self.assertRaises(ValueError):
            w.audit(self.crimp)
        with self.assertRaises(ValueError):
            w.audit(self.crimp,ROOT/"cable")

    def test_area_turn_and_thermal_mark_limits(self):
        self.assertEqual(check(.35,turn_deg=359.999999),{"End-Turn"})
        self.assertFalse(check(.350001,turn_deg=270))
        self.assertEqual(check(.5,figure=20),{"End-Turn"})
        self.assertEqual(check(.5,turn_deg=269.9),{"End-Turn"})
        self.assertEqual(check(.75,discoloration_mm=1.01),{"End-Damage"})
        self.assertFalse(check(.750001,discoloration_mm=2))
        self.assertIn("End-Damage",check(.8,discoloration_mm=2.01))
        self.assertEqual(check(.2,from_below=False),{"End-Bottom"})
        self.assertFalse(check(.200001,from_below=False))

    def test_spacing_is_between_contacts_not_pin_pitch(self):
        self.assertEqual(check(spacing=.999999),{"End-Close"})
        self.assertFalse(check(spacing=1))
        self.assertFalse(check(spacing=5,gap_mm=2))
        self.assertEqual(check(spacing=4.999999,gap_mm=1.500001),{"End-Gap"})
        self.assertFalse(check(spacing=3,gap_mm=1.5))
        self.assertFalse(check(spacing=5,insulation="PE",gap_mm=3))
        self.assertEqual(check(spacing=2,insulation="PE",gap_mm=.499999),{"End-Gap"})
        self.assertFalse(check(spacing=2,insulation="PE",gap_mm=.5))
        self.assertFalse(check(spacing=2,insulation="other",gap_mm=.2))
        self.assertEqual(check(gap_mm=.19,untinned_mm=1.01),{"End-Gap","End-Tin"})

    def test_two_geometry_exceptions_need_review(self):
        for a,figure in ((.35,16),(.5,24)):
            with self.assertRaises(ValueError):
                check(a,figure=figure,gap_mm=.8)
            result=w.audit(site(a,figure=figure,gap_mm=None))
            self.assertEqual(failures(result,"review"),{"End-Gap"})
            self.assertFalse(failures(result))
        with self.assertRaises(ValueError):
            check(figure=17,gap_mm=None)

    def test_count_is_per_hole_and_per_whole_contact(self):
        job=site(.2)
        c=job["contacts"][0]
        hole=c["holes"][0]
        model=hole["wires"][0]
        hole["wires"]=[dict(model,wire=str(n)) for n in range(1,5)]
        self.assertFalse(failures(w.audit(job)))
        hole["wires"].append(dict(model,wire="5"))
        self.assertEqual(failures(w.audit(job)),{"Volume-Count","End-Hole"})
        c["holes"].append(dict(id="Б",wires=[hole["wires"].pop()]))
        self.assertEqual(failures(w.audit(job)),{"Volume-Count"})
        c["min_metal_area_mm2"]=.99
        self.assertEqual(failures(w.audit(job)),{"Volume-Count","Volume-Area"})
        hole["wires"].pop()
        self.assertFalse(failures(w.audit(job)))
        c["min_metal_area_mm2"]=.799999
        self.assertEqual(failures(w.audit(job)),{"Volume-Area"})

    def test_no_inflation_of_counts(self):
        for name in ("contacts","holes","wires"):
            task=site()
            c=task["contacts"][0]
            bucket={"contacts":task,"holes":c,"wires":c["holes"][0]}[name][name]
            bucket.append(deepcopy(bucket[0]))
            with self.assertRaisesRegex(ValueError,"Повтор"):
                w.audit(task)
        with self.assertRaises(ValueError):
            check(tube_on_wire="нет")
        with self.assertRaises(ValueError):
            check(gap_mm=.20000001)

    def test_strip_4_to_5_is_a_recommendation_not_a_pass(self):
        row=self.crimp["ends"][0]
        for x,kind in ((2.74,"outside"),(2.75,"review"),(2.85,"within"),(3.15,"within"),
                       (3.16,"review"),(3.25,"review"),(3.26,"outside"),(4.5,"outside")):
            row["strip_mm"]=x
            checks=w.audit(self.crimp,STOCK)["checks"]
            c,=[c for c in checks if c["rule"]=="Volume-CrimpStrip" and c["at"]==row["address"]]
            self.assertEqual(c["status"],kind)
            self.assertEqual((c["minimum"],c["maximum"]),(2.8,3.2))
        for bad in (0,-.1,None,"0.05",True):
            row["strip_error_mm"]=bad
            with self.assertRaises(ValueError):
                w.audit(self.crimp,STOCK)

    def test_measurement_uncertainty(self):
        row=self.crimp["ends"][0]
        row.update(protrusion_mm=1.45)
        self.assertFalse(failures(w.audit(self.crimp,STOCK),"review"))
        row.update(protrusion_mm=1.46)
        self.assertEqual(failures(w.audit(self.crimp,STOCK),"review"),{"Volume-CrimpEnd"})
        row.update(protrusion_mm=1.56)
        self.assertEqual(failures(w.audit(self.crimp,STOCK)),{"Volume-CrimpEnd"})

    def test_no_preprinted_readings(self):
        model=w.blank(STOCK)
        self.assertEqual(len(model["ends"]),8)
        for row in model["ends"]:
            self.assertEqual([k for k in row if row[k] is not None],["address"])
        with self.assertRaises(ValueError):
            w.audit(model,STOCK)
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"blank.json"
            w.main([str(target),"--blank","--loom",str(STOCK)])
            self.assertEqual(w.load(target),model)
            with self.assertRaises(FileExistsError):
                w.write_json(target,{})

    def test_label_misread_swap_and_missing_endpoint(self):
        rows=self.crimp["ends"]
        rows.reverse()
        self.assertFalse(failures(w.audit(self.crimp,STOCK)))
        rows[0]["mark"],rows[1]["mark"]=rows[1]["mark"],rows[0]["mark"]
        rep=w.audit(self.crimp,STOCK)
        self.assertEqual(rep["totals"]["outside"],2)
        self.assertEqual(failures(rep),{"Tag-Doc"})
        rows.pop()
        rep=w.audit(self.crimp,STOCK)
        self.assertEqual(failures(rep,"review"),{"Tag-Both"})
        self.assertIn("Tag-Both",failures(rep))
        rows.append(rows[0])
        with self.assertRaises(ValueError):
            w.audit(self.crimp,STOCK)

    def test_wrong_edition_and_wrong_matrix(self):
        for field in ("input_id","revision","designation"):
            with self.assertRaisesRegex(ValueError,"сумму"):
                w.audit(dict(self.crimp,**{field:"x"}),STOCK)
        self.crimp["ends"][0].update(tool="Другая",intact=False,tag_length_mm=25.001,readable=False)
        self.assertEqual(failures(w.audit(self.crimp,STOCK)),
                         {"Volume-Method","Volume-CrimpOK","Tag-Media","Tag-Read"})

    def test_printed_mark_is_distinct_from_wire_number(self):
        for mark,printed in (("012","012"),("6","6."),("009","009."),("661","661."),("96","96.")):
            self.assertEqual(w.point(mark),printed)
        for mark in ("۶","６","А6","6.",1,None):
            with self.assertRaises(ValueError):
                w.point(mark)


if __name__=="__main__":
    unittest.main()
