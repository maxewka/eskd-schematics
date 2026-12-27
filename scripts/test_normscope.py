"""Applicable editions are a dated review queue. Never promote a linked edition."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import normscope as n


DAY = "2026-12-25"


def observation(name, **changes):
    """Synthetic, recent card and matching positive family search."""
    row=dict(name=name,card=dict(status="Действует",checked=DAY,effective="2000-01-01",
                                url="https://protect.gost.ru/gost/details/"+"a"*36,rf="-",replacement="-"),
             changes={},alerts=[],rules=[],search=dict(query=n.standardwatch.family(name),checked=DAY,listed=True))
    row.update(changes)
    return row


def scope_for(first,*linked):
    return n.filter_report(dict(standards=[first,*linked],date=DAY,conflicts=[]),{first["name"]:["Проверка"]})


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

    def test_board_and_assembly_are_distinct(self):
        board=n.selection(["ПП"])
        assembly=n.selection(["ПЕЧАТНЫЙ УЗЕЛ"])
        for key in ("ГОСТ 2.123-93","ГОСТ 2.417-91"):
            self.assertIn(key,board)
            self.assertNotIn(key,assembly)
        for key in ("ГОСТ 2.413-72","ГОСТ 29137-91"):
            self.assertNotIn(key,board)
            self.assertIn(key,assembly)
        for key in ("ГОСТ 2.055-2014","ГОСТ Р 2.053-2023"):
            self.assertIn(key,n.selection(["ЭЛЕКТРОННЫЙ","СП"]))
            self.assertNotIn(key,n.selection(["ЭЛЕКТРОННЫЙ","ПЭ3"]))
            self.assertNotIn(key,n.selection(["СП"]))
        parts=n.selection(["Э3"],refs=["PV1","EL2","XW3","BM4","XA5"])
        for code in ("2.729-68","2.732-68","2.755-87","2.741-68","2.726-68"):
            self.assertIn("ГОСТ "+code,parts)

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

    def test_card_cannot_replace_the_text_or_the_family_search(self):
        exact="ГОСТ 2.702-2011"
        self.assertEqual(scope_for(observation(exact))["summary"]["attention"],0)
        for check,reason in [({},"Нет наблюдения"),({"checked":"2026-12-18"},"Обнови поиск"),
                             ({"checked":"2026-12-26"},"Обнови поиск"),
                             ({"checked":DAY,"error":"timeout"},"Сбой поиска"),
                             ({"checked":DAY,"header_checked":False},"счётчиков"),
                             ({"checked":DAY,"empty":DAY},"0 результатов"),
                             ({"checked":DAY,"listed":False},"нет этой редакции")]:
            with self.subTest(check=check):
                scope=scope_for(observation(exact,search=check))
                self.assertEqual(scope["summary"]["attention"],1)
                self.assertIn(reason," ".join(scope["standards"][0]["attention"]))
        bibliographic=scope_for(observation("ГОСТ Р 2.109-2023"))
        row,=bibliographic["standards"]
        self.assertFalse(row["text_indexed"])
        self.assertEqual(bibliographic["summary"]["text_missing"],1)
        self.assertIn("копии текста"," ".join(row["attention"]))
        self.assertIn("Библиография",n.markdown(bibliographic))

    def test_linked_evidence_and_effective_dates_are_independent(self):
        other="ГОСТ Р 2.301-2026"
        primary=observation("ГОСТ 2.301-68",later=other)
        primary["card"]["rf"]=other
        secondary=observation(other)
        secondary["card"].update(status="Принят",effective="2027-10-01")
        clean=scope_for(primary,secondary)
        self.assertEqual(clean["summary"]["attention"],0)
        self.assertEqual(clean["standards"][0]["linked"][other]["via"],["rf","later"])
        for change,reason in [({"empty":DAY},"0 результатов"),
                              ({"search":{"checked":DAY,"error":"timeout"}},"Сбой поиска"),
                              ({"search":{"checked":"2026-12-10"}},"Обнови поиск"),
                              ({"card":dict(secondary["card"],status="Отменен")},"статус"),
                              ({"card":dict(secondary["card"],status="Действует")},"статус"),
                              ({"card":dict(secondary["card"],effective=DAY)},"статус"),
                              ({"card":dict(secondary["card"],effective="")},"дату введения"),
                              ({"candidates":{"учебная запись":{}}},"вне реестра")]:
            with self.subTest(change=change):
                scope=scope_for(primary,dict(secondary,**change))
                row,=scope["standards"]
                self.assertTrue(any(reason in text and other in text for text in row["attention"]))
                self.assertEqual(row["card"]["status"],"Действует")
                self.assertEqual(scope["summary"]["selected"],1)

    def test_known_transition_is_visible_from_either_end(self):
        with TemporaryDirectory() as work, patch.object(n.standardwatch,"fetch",side_effect=AssertionError):
            report=n.standardwatch.run(Path(work),"local")
        for older,newer,origin in (("ГОСТ 2.301-68","ГОСТ Р 2.301-2026","from_rf"),
                                   ("ГОСТ Р 2.105-2019","ГОСТ Р 2.105-2026","from_replacement"),
                                   ("ГОСТ 2.605-68","ГОСТ Р 2.605-2026","earlier")):
            with self.subTest(older=older),patch.object(n.standardwatch,"run",return_value=report):
                result=n.run({newer:["По заданию"]},Path("memory"),True)
            self.assertEqual(result["requested_editions"],[newer,older])
            row,=result["standards"]
            self.assertEqual(row["name"],newer)
            self.assertEqual(result["summary"]["selected"],1)
            self.assertEqual(result["summary"]["matched"],0)
            self.assertIn(origin,row["linked"][older]["via"])
            self.assertIn(older,n.markdown(result))
            if origin=="earlier":
                self.assertIn("Прямая связь по карточкам не подтверждена",n.markdown(result))
            if origin=="from_rf":
                self.assertIn("указание для территории РФ",n.markdown(result))
                self.assertIn("ИУС 12-2026",n.markdown(result))

    def test_new_direct_reference_is_refreshed_but_its_other_links_are_not(self):
        first,second,third="ГОСТ 2.702-2011","ГОСТ 2.709-89","ГОСТ 2.710-81"
        def snapshot(target):
            a,b,c=map(observation,(first,second,third))
            a["card"]["partial"]=target
            b["card"]["partial"]=third
            return dict(standards=[a,b,c],date=DAY,conflicts=[])
        after=snapshot(second+" в части п. 2")
        with patch.object(n.standardwatch,"run",side_effect=[snapshot("-"),after,after]) as run:
            result=n.run({first:["Проверка"]},Path("memory"),True)
        self.assertEqual(result["requested_editions"],[first,second])
        run.assert_called_with(Path("memory"),"local",names=[second])
        self.assertEqual(list(result["standards"][0]["linked"]),[second])

    def test_removed_rf_pointer_and_amendment_remain_visible_to_the_new_edition(self):
        older,newer="ГОСТ 2.301-68","ГОСТ Р 2.301-2026"
        old,new=map(observation,(older,newer))
        url="https://protect.gost.ru/gost/changesdetails/"+"b"*36
        old["card"].update(status="Утратил силу в РФ",sources={})
        old["changes"]={"rf":[newer,"-"],"status":["Действует","Утратил силу в РФ"],
                        "sources":[{url:"Изменение №0 · ИУС 12-2026"},{}]}
        result=scope_for(new,old)
        row,=result["standards"]
        self.assertEqual(row["linked"][older]["via"],["previous"])
        self.assertEqual(row["linked"][older]["rf"],"-")
        for marker in ("Изменилась ссылка","Действует → Утратил силу в РФ","ИУС 12-2026",url):
            self.assertIn(marker,n.markdown(result))
        self.assertEqual(row["card"]["status"],"Действует")

    def test_linked_search_with_wrong_address_is_not_enough(self):
        older,newer="ГОСТ 2.301-68","ГОСТ Р 2.301-2026"
        main=observation(older,later=newer)
        main["card"]["rf"]=newer
        other=observation(newer)
        other["card"].update(status="Принят",effective="2027-10-01")
        alternate="https://protect.gost.ru/gost/details/"+"f"*36
        other["search"].update(url=alternate,url_match=False)
        result=scope_for(main,other)
        self.assertEqual(result["summary"]["attention"],1)
        self.assertEqual(result["summary"]["search_url_mismatch"],0)
        self.assertIn(alternate,n.markdown(result))
        self.assertTrue(any("Адрес" in msg and newer in msg for msg in result["standards"][0]["attention"]))
        direct=scope_for(other)
        self.assertEqual(direct["summary"]["search_url_mismatch"],1)
        self.assertIn(alternate,n.markdown(direct))

    def test_missing_intermediate_edition_gets_one_explicit_reverse_link_only(self):
        middle="ГОСТ 2.755-74"
        successor="ГОСТ 2.755-87"
        primary=observation("ГОСТ 2.747-68")
        primary["card"]["partial"]=middle+" в части пп. 3, 13"
        source=observation(successor)
        source["card"].update(supersedes=middle,checked="2026-12-01",
                              url="https://protect.gost.ru/gost/details/"+"b"*36)
        wrong_prefix=observation("ГОСТ 2.755-88")
        wrong_prefix["card"]["supersedes"]="ГОСТ Р 2.755-74"
        next_link=observation("ГОСТ 2.755-89")
        next_link["card"]["supersedes"]=successor
        unrelated=observation("ГОСТ 2.755-90")
        records=[primary,wrong_prefix,next_link,unrelated]
        without=scope_for(primary,*records[1:])["standards"][0]
        self.assertNotIn("indirect",without["linked"][middle])
        report=dict(standards=[*records,source],date=DAY,conflicts=[])
        with patch.object(n.standardwatch,"run",return_value=report):
            scope=n.run({primary["name"]:["Пример"]},Path("memory"),True)
        self.assertEqual(scope["requested_editions"],[primary["name"]])
        self.assertEqual(scope["summary"]["attention"],1)
        row,=scope["standards"]
        self.assertEqual(row["card"]["partial"],primary["card"]["partial"])
        self.assertEqual(list(row["linked"]),[middle])
        detail=row["linked"][middle]
        self.assertEqual(detail["via"],["partial"])
        self.assertTrue(all(detail[k] is None for k in ("status","checked","effective","url")))
        self.assertEqual(list(detail["indirect"]),[successor])
        self.assertEqual(detail["indirect"][successor]["supersedes"],middle)
        for fragment in ("Нет подтверждённой связанной карточки "+middle,
                         "Перепроверь источник косвенной ссылки "+successor,
                         "границы замены",source["card"]["url"],"наблюдение 2026-12-01"):
            self.assertIn(fragment,n.markdown(scope))
        complete=scope_for(primary,source,observation(middle))["standards"][0]
        self.assertNotIn("indirect",complete["linked"][middle])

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
