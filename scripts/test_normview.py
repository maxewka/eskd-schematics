"""Offline export correctness, including separation of primary evidence from discovery."""
import base64
import json
from pathlib import Path
import tempfile
import unittest

import normview as view


class ReferenceExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = view.dataset()
        cls.comparison = {r["key"]: r for r in cls.data["compare"]}

    def test_baseline_and_distinct_scopes(self):
        old = self.data["old"]
        self.assertEqual((len(old), sum(old.values()), sum(bool(c) for c in old.values())), (171, 502, 26))
        for key, counts in [("eskd", (168, 117, 26)), ("schemes", (66, 66, 7)),
                            ("ugo", (38, 38, 2)), ("electronics", (3163, 39, 5)),
                            ("31.180", (88, 15, 3))]:
            item = self.comparison[key]
            self.assertEqual(tuple(item[k] for k in ("total", "before", "prior")), counts)
            self.assertGreaterEqual(item["registered"], item["before"])
            self.assertGreaterEqual(item["reviewed"], item["prior"])
        self.assertEqual(self.comparison["eskd"]["registered"], 168)
        self.assertEqual(self.comparison["ugo"]["reviewed"], 38)
        self.assertGreaterEqual(self.comparison["ugo"]["rules"], 348)
        self.assertGreaterEqual(self.comparison["electronics"]["registered"], 133)

    def test_complete_references(self):
        m, cards, info = self.data["audit"], self.data["cards"], self.data["details"]
        self.assertEqual(len(cards), m["rules"] + m["print_rules"])
        self.assertEqual(len(self.data["entries"]), m["names"])
        for n, val in info.items():
            for kind in ("printed", "rules"):
                for key in val.get(kind, []):
                    card = cards[key]
                    self.assertEqual(card["standard"], n)
                    if kind == "rules":
                        self.assertTrue(val["sha256"] and val["pdf"] and card["pages"])
                        self.assertNotIn("print_pages", card)
                    else:
                        self.assertTrue(card["print_pages"] and card["page_sources"])
                        self.assertNotIn("pages", card)
            for k in val.get("symbols", []):
                self.assertEqual(self.data["library"][k]["standard"], n)
        self.assertNotIn("official", info["ГОСТ 2.611-2011"])
        self.assertEqual(info["ГОСТ 2.611-2011"]["detail"]["effective"], "2012-01-01")
        self.assertIn("ГОСТ 24607-88", info["ГОСТ 26830-86"]["official"]["partial"])
        self.assertTrue(any("revisions" in c for c in cards.values()))
        self.assertGreaterEqual(len(self.data["library"]), 104)
        for k, item in self.data["library"].items():
            self.assertTrue(set(item["cards"].split()) <= cards.keys(), k)
            raw = base64.b64decode(item["image"], validate=True)
            self.assertEqual(raw, (view.ROOT/"assets"/"symbols"/"svg"/(k+".svg")).read_bytes().replace(b"\r\n",b"\n"))

    def test_pcb_thresholds_and_print_references(self):
        data=self.data["pcb"]
        self.assertEqual(data["standard"],"ГОСТ Р 53429-2009")
        self.assertEqual(data["tables"][9]["humid"][2],15)
        self.assertEqual(data["position"]["outer"][3],30)
        html=view.render(self.data)
        self.assertIn("function pcVolts(",html)
        self.assertIn("function pcGeometry(",html)
        self.assertNotIn("/* pcb-tools */",html)
        import re
        ids=set(re.findall(r'"(PC-[a-zA-Z]+)"',(view.ASSETS/"pcb.js").read_text(encoding="utf-8")))
        self.assertGreaterEqual(len(ids),10)
        self.assertTrue(all(self.data["cards"][k]["standard"]==data["standard"] for k in ids))

    def test_harness_source_and_table4_missing_interval(self):
        import re
        data=self.data["loom"]
        self.assertEqual(data["standard"],"ГОСТ 23586-96")
        self.assertEqual(set(data["ranges"]),{1,2,3,4})
        self.assertEqual(data["ranges"][4][-2],(25,None,None,False))
        html=view.render(self.data)
        self.assertIn("function loomAdvice(",html)
        self.assertNotIn("/* loom-tools */",html)
        ids=set(re.findall(r'"(Loom-[a-zA-Z]+)"',(view.ASSETS/"loom.js").read_text(encoding="utf-8")))
        for i,k in data["table"].items():
            self.assertEqual(self.data["cards"][k]["clause"],"табл."+str(i))
            ids.add(k)
        self.assertGreaterEqual(len(ids),15)
        for key in ids:
            src=self.data["cards"][key]
            self.assertEqual(src["standard"],data["standard"])
            self.assertTrue(src["print_pages"] and src["page_sources"])

    def test_chip_gates_and_evidence(self):
        smt=self.data["smt"]
        self.assertEqual(smt["standard"],"ГОСТ Р МЭК 61191-2-2017")
        cards=[self.data["cards"][key] for key in smt["keys"]]
        self.assertTrue({"А.2","А.3.1","А.3.2","6.3","7.3.6","7.4.12"}<={c["clause"] for c in cards})
        for card in cards:
            self.assertEqual(card["standard"],smt["standard"])
            self.assertTrue(card["print_pages"] and card["page_sources"])
        html=view.render(self.data)
        self.assertIn("function smtAdvice(",html)
        self.assertIn("function smtPicture(",html)
        self.assertNotIn("/* smt-tools */",html)

    def test_pth_sources_and_two_axes_of_table(self):
        tht=self.data["tht"]
        self.assertEqual(tht["standard"],"ГОСТ Р МЭК 61191-3-2019")
        for letter,key,title,unit,values,code in tht["criteria"]:
            self.assertEqual(len(values),3)
            self.assertIn(code,tht["keys"])
            self.assertEqual(self.data["cards"][code]["clause"],"табл.1")
        self.assertEqual(tht["criteria"][0][4],(None,180,270))
        self.assertEqual(tht["criteria"][2][4],(270,270,330))
        self.assertEqual(tht["projection"],(2.5,2.5,1.5))
        for key in tht["keys"]:
            self.assertEqual(self.data["cards"][key]["standard"],tht["standard"])
        html=view.render(self.data)
        self.assertIn("function thtAdvice(",html)
        self.assertNotIn("/* tht-tools */",html)

    def test_json_is_inert_and_no_network_clients(self):
        probe = {'s': '</script><img src="x" onerror="alert(1)"> & \u2028 \u2029'}
        encoded = view.as_script(probe)
        self.assertNotIn("<", encoded)
        self.assertEqual(json.loads(encoded), probe)
        html = view.render(probe)
        self.assertNotIn("@@", html)
        self.assertIn("connect-src 'none'", html)
        self.assertIn("default-src 'none'", html)
        self.assertEqual(html.count("</script>"), 2)
        for name in ("fetch(", "XMLHttpRequest", "navigator.sendBeacon", "localStorage", "<iframe", "src=\"http"):
            self.assertNotIn(name, html)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"standards.html"
            view.write(out, self.data)
            data = out.read_text(encoding="utf-8")
            self.assertIn("ГОСТ 2.417-91", data)
            value = data.split('<script id="records" type="application/json">')[1].split('</script>')[0]
            self.assertEqual(json.loads(value)["audit"], self.data["audit"])
            with self.assertRaises(FileExistsError):
                view.write(out, {})
            with self.assertRaises(ValueError):
                view.write(out.with_suffix(".pdf"), {})
            self.assertEqual(data, out.read_text(encoding="utf-8"))
