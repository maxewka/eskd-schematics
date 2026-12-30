"""Simulated matrices are kept in memory or temporary folders. No filled example worksheets."""
import csv
import re
import continuity_view
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cable
from cable_checks import CLOSED,OPEN,forms,RECORD
from cable_model import object_input
import continuity
from shopdata import write_csv


def matrix(groups):
    tags={p:i for i,g in enumerate(groups) for p in g}
    return {(a,b):CLOSED if tags[a]==tags[b] else OPEN for a,b in combinations(sorted(tags),2)}


def simulate(plan,actual):
    expected=matrix(plan)
    assert expected.keys()==actual.keys()
    return continuity.compare(expected,actual,{k:i for i,k in enumerate(actual,2)},CLOSED)[0]


def kind(plan,seen):
    report=simulate(plan,matrix(seen))
    assert report["state"]=="COMPARED"
    return [v["kind"] for v in report["groups"]]


class Changes(unittest.TestCase):
    def setUp(self):
        self.pairs=[["XP1:"+str(i),"XS2:"+str(i)] for i in range(1,5)]

    def test_reverse_rows_and_polarity_keep_same_net(self):
        self.assertEqual(kind(self.pairs,[p[::-1] for p in self.pairs[::-1]]),[])

    def test_two_separate_defects(self):
        a,b,c,d=self.pairs
        self.assertEqual(kind(self.pairs,[[a[0]],[a[1]],b+c,d]),["SPLIT","MERGE"])

    def test_exchange_two_connections(self):
        a,b,c,d=self.pairs
        actual=[[a[0],b[1]],[b[0],a[1]],c,d]
        report=simulate(self.pairs,matrix(actual))
        group,=report["groups"]
        self.assertEqual(group["kind"],"SWAP")
        self.assertEqual(len(group["changes"]),4)
        self.assertFalse(group["shield"])
        self.assertEqual(group["expected"],[a,b])
        self.assertEqual(group["observed"],actual[:2])

    def test_cycle_is_not_two_swaps(self):
        a,b,c,d=self.pairs
        self.assertEqual(kind(self.pairs,[[a[0],b[1]],[b[0],c[1]],[c[0],a[1]],d]),["CYCLE"])
        self.assertEqual(kind(self.pairs,[[a[0],b[1]],[b[0],a[1]],[c[0],d[1]],[d[0],c[1]]]),["SWAP","SWAP"])

    def test_same_end_loop_is_not_an_exchange(self):
        a,b,c,d=self.pairs
        self.assertEqual(kind(self.pairs,[[a[0],b[0]],[a[1],b[1]],c,d]),["MIXED"])

    def test_do_not_diagnose_a_swap_across_two_branches(self):
        a=["XP1:1","XS2:1"]
        b=["XP1:2","XS3:1"]
        self.assertEqual(kind([a,b],[[a[0],b[1]],[b[0],a[1]]]),["MIXED"])

    def test_shield_signature_and_isolated_shell(self):
        a=self.pairs[0]
        screen=["Экран","XP1 корпус"]
        shell=["XS2 корпус"]
        report=simulate([a,screen,shell],matrix([a+screen,shell]))
        group,=report["groups"]
        self.assertEqual(group["kind"],"MERGE")
        self.assertTrue(group["shield"])
        self.assertEqual(len(group["changes"]),4)
        self.assertIn("экрана"," ".join(continuity.review(report)))
        self.assertEqual(kind([a,screen,shell],[a,shell+["Экран"],["XP1 корпус"]]),["MIXED"])

    def test_incomplete_cannot_decide_even_complete_subcircuit(self):
        a,b,c,d=self.pairs
        expected,seen=matrix(self.pairs),matrix([a+b,c,d])
        seen.pop(tuple(d))
        report,conflicts=continuity.compare(expected,seen,{p:n for n,p in enumerate(seen,2)},CLOSED)
        self.assertFalse(conflicts)
        self.assertEqual(report["state"],"INCOMPLETE")
        self.assertFalse(report["groups"])

    def test_shortest_conflicting_path_keeps_line_references(self):
        plan=matrix([list("ABCDE")])
        observed={p:CLOSED for p in ["AB","BC","CD","AE","DE"]}
        observed["AD"]=OPEN
        observed={tuple(k):v for k,v in observed.items()}
        lines={k:i for i,k in enumerate(observed,12)}
        report,bad=continuity.compare(plan,observed,lines,CLOSED)
        self.assertFalse(report["groups"])
        self.assertEqual(report["state"],"CONFLICT")
        self.assertEqual(bad,[("A","D")])
        self.assertEqual(report["witnesses"],[dict(pair=["A","D"],negative=17,path=list("AED"),positive=[15,16])])

    def test_all_1024_binary_results_on_five_points(self):
        # Independent oracle. For a complete undirected relation, two positive
        # edges on a triangle require the third. There are B(5)=52 partitions.
        plan=[list("AB"),list("CD"),list("E")]
        keys=list(matrix(plan))
        count=0
        for mask in range(1<<len(keys)):
            actual={pair:CLOSED if mask&(1<<i) else OPEN for i,pair in enumerate(keys)}
            bad=any(sum(actual[p]==CLOSED for p in combinations(t,2))==2 for t in combinations("ABCDE",3))
            report=simulate(plan,actual)
            self.assertEqual(report["state"]=="CONFLICT",bad,mask)
            if bad:
                self.assertFalse(report["groups"])
                self.assertTrue(report["witnesses"])
                for witness in report["witnesses"]:
                    self.assertEqual(actual[tuple(witness["pair"])],OPEN)
                    self.assertEqual(witness["path"][::len(witness["path"])-1],witness["pair"])
                    for i,(u,v) in enumerate(zip(witness["path"],witness["path"][1:])):
                        self.assertEqual(keys[witness["positive"][i]-2],tuple(sorted((u,v))))
                        self.assertEqual(actual[tuple(sorted((u,v)))],CLOSED)
            else:
                count+=1
                exp=matrix(plan)
                found=[(c["a"],c["b"]) for group in report["groups"] for c in group["changes"]]
                self.assertCountEqual(found,[pair for pair in exp if exp[pair]!=actual[pair]])
        self.assertEqual(count,52)

    def test_local_view_is_safe_uses_only_recorded_cells(self):
        src=Path(__file__).resolve().parents[1]/"examples/interconnect/cable"
        with TemporaryDirectory() as work:
            folder=Path(work)
            _,stamp,d,control,_,_=object_input(src)
            forms(folder,d,control,stamp)
            with (folder/"continuity.csv").open(newline="",encoding="utf-8-sig") as src_csv:
                rows=list(csv.reader(src_csv))[1:]
            rows[0][6:]=[rows[0][5],'<script>abc</script>',"Условная проверка","Тест"]
            path=folder/"some.csv"
            write_csv(path,RECORD,rows)
            r=cable.build(src,folder/"report",records=path,check_only=True)
            page=(folder/"report/continuity.html").read_text(encoding="utf-8")
            self.assertNotIn("<script",page)
            self.assertIn("&lt;script&gt;abc&lt;/script&gt;",page)
            self.assertNotIn("https:",page)
            self.assertEqual(len(re.findall('class="none" title=',page)),70)
            self.assertEqual(len(re.findall('class="diag"',page)),9)
            links=re.findall('href="([^"]+)"',page)
            ids=re.findall(' id="([^"]+)"',page)
            self.assertEqual(len(ids),len(set(ids)))
            self.assertEqual(set(links),{"#"+f for f in ids})
            self.assertEqual(len(links),72)
            self.assertFalse(r["ok"])
            self.assertIn("continuity.html",r["sha256"])
            self.assertEqual(page,continuity_view.render(d,r["set_sha256"],control,r["records"]))

    def test_evidence_from_reversed_real_form(self):
        src=Path(__file__).resolve().parents[1]/"examples/interconnect/cable"
        with TemporaryDirectory() as work:
            folder=Path(work)
            _,stamp,d,control,_,_=object_input(src)
            forms(folder,d,control,stamp)
            with (folder/"continuity.csv").open(newline="",encoding="utf-8-sig") as src_csv:
                rows=list(csv.reader(src_csv))[1:][::-1]
            # In this assembly the drawing crosses 1 and 2. A straight-through
            # connection is the simulated mistake. Never alter the expectation.
            for i,r in enumerate(rows):
                r[3:5]=r[3:5][::-1]
                a,b=r[3:5]
                expected=r[5]
                if a in ("XS5:1","XS5:2") and b in ("XP4:1","XP4:2"):
                    expected=CLOSED if a[-1]==b[-1] else OPEN
                r[6:]=[expected,"Имитация","Учебный пример","Тест "+str(i)]
            path=folder/"observed.csv"
            write_csv(path,RECORD,rows)
            before=path.read_bytes()
            r=cable.build(src,folder/"report",records=path)
            self.assertFalse(r["ok"])
            self.assertFalse((folder/"report/SB.pdf").exists())
            self.assertEqual(path.read_bytes(),before)
            self.assertIn("Две пары переставлены",(folder/"report/REVIEW.md").read_text(encoding="utf-8"))
            group,=r["records"]["analysis"]["groups"]
            for change in group["changes"]:
                original=rows[change["line"]-2]
                self.assertEqual([change["b"],change["a"]],original[3:5])
                self.assertEqual([change["expected"],change["actual"]],original[5:7])


if __name__=="__main__":
    unittest.main()
