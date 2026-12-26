"""Applicable editions are a dated review queue. Never promote a linked edition."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import normscope as n


class ScopeTests(TestCase):
    def test_closed_catalog_and_reason(self):
        combined=n.selection(n.PROFILES,refs=[p+"1" for p in n.ELEMENTS])
        self.assertIn("Р 50-77-88",combined)
        self.assertIn("ГОСТ Р 2.316-2023",combined)
        self.assertIn("ГОСТ 2.703-2011",n.selection([],extra=["ГОСТ 2.703-2011"]))
        with self.assertRaises(ValueError):
            n.selection(["Э0"])
        with self.assertRaises(ValueError):
            n.selection([],extra=["ГОСТ 2.701-1234"])
        with self.assertRaises(ValueError):
            n.selection([])

    def test_families(self):
        names=n.selection(["э3"," ПЭ3 "],refs=["RP1","RP2","TA1","KM1","QF1","SF1"])
        for code in ("2.728-74","2.723-68","2.755-87","2.756-76"):
            self.assertIn("ГОСТ "+code,names)
        self.assertEqual(names["ГОСТ 2.728-74"],["Проверить функцию RP"])
        self.assertEqual(names["ГОСТ 2.701-2008"],["Э3","ПЭ3"])
        self.assertNotIn("ГОСТ 2.728-74",n.selection(["ПС"],refs=["RP1"]))

    def test_no_write_to_monitor_and_no_network(self):
        with TemporaryDirectory() as work:
            root=Path(work)
            (root/"report.json").write_bytes(b"previous")
            (root/"state.json").write_text("{}",encoding="utf-8")
            with patch("urllib.request.urlopen",side_effect=AssertionError("network")):
                scope=n.run(n.selection(["ПС"]),root,False,date(2027,10,1))
            self.assertEqual((root/"report.json").read_bytes(),b"previous")
            self.assertEqual((root/"state.json").read_bytes(),b"{}")
            self.assertEqual(len(list(root.iterdir())),2)
            result={r["name"]:r for r in scope["standards"]}
            current="ГОСТ Р 2.601-2019"
            future="ГОСТ Р 2.601-2026"
            self.assertNotIn(future,result)
            self.assertIn(future,result[current]["linked"])
            self.assertTrue(result[current]["attention"])
            self.assertEqual(result[current]["linked"][future]["effective"],"2027-10-01")
            self.assertIn(future,n.markdown(scope))
            self.assertEqual(scope["as_of"],"2027-10-01")

    def test_unknown_reference_has_no_implicit_trust(self):
        sel=n.selection([],extra=["ГОСТ 2.706-71"])
        report=dict(date="2026-01-01",conflicts=[],standards=[
            dict(name=next(iter(sel)),card={},changes=[],alerts=[],error="offline",rules=[])])
        scope=n.filter_report(report,sel)
        self.assertEqual(scope["summary"]["attention"],1)
        self.assertIn("Нет подтверждения",n.markdown(scope))

    def test_sections_and_linked_updates(self):
        names=n.selection(["Э3"],refs=["RP1.2","DD2B","DA3.1","VD1.1","RK2*"])
        for code in ("2.728-74","2.743-91","2.759-82","2.730-73"):
            self.assertIn("ГОСТ "+code,names)
        key="ГОСТ 2.301-68"
        next_name="ГОСТ Р 2.301-2026"
        card=dict(status="Действует",checked="2026-12-25",effective="1971-01-01",
                  replacement="-",rf=next_name,amendments=["Коррекция · ИУС не указан"])
        primary=dict(name=key,card=card,changes=[],error=None,alerts=[],transition_due=True,
                     search=dict(checked="2026-11-01"))
        secondary=dict(name=next_name,card=dict(checked="2026-12-22",effective="2027-10-01",
                       url="https://protect.gost.ru/"),error="offline")
        records=dict(standards=[primary,secondary],date="2026-12-25",conflicts=[])
        with patch.object(n.standardwatch,"run",return_value=records) as run:
            report=n.run({key:["Форматы"]},Path("memory"),True)
            run.assert_called_with(Path("memory"),"local",names=[key,next_name])
            attention=" ".join(report["standards"][0]["attention"])
            for fragment in ("ИУС", "Наступил срок", "Обнови поиск",next_name):
                self.assertIn(fragment,attention)

    def test_refresh_only_known_designations(self):
        selection=n.selection(["Э3"],refs=["SECRET1","VT314"])
        archive={"standards":[dict(name=name,card={}) for name in selection]}
        with patch.object(n.standardwatch,"run",return_value=archive) as run, \
             patch.object(n,"filter_report",return_value={}):
            self.assertTrue(n.run(selection,Path("memory"),True)["refresh_requested"])
            self.assertEqual(run.call_count,2)
            run.assert_called_with(Path("memory"),"local",names=list(selection))
            self.assertNotIn("SECRET",str(run.call_args))
            self.assertNotIn("VT314",str(run.call_args))
        with self.assertRaises(ValueError):
            n.run({"Private assembly": ["Э3"]},refresh=True)
