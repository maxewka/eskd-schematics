"""Portal can confirm zero search results without confirming a document's status."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import normbook
import norms
import normscope
import standardwatch as watch


OLD = 'ГОСТ 2.319-81'
OTHER = 'ГОСТ 2.706-71'
RECOMMENDATION = 'Р 50-77-88'
DAY = date(2026, 12, 26)


def empty_page(number, path="gost"):
    # Synthetic response with the identifying fields of the desktop portal.
    return f'''<form method="GET" action="/{path}" id="searchForm">
    <input type="text" name="search" value="{number}"></form>
    Результаты поиска по всей базе Найдено: 0 <aside>Период поступления</aside>
    « {number} » — найдено 0 по всей базе Стр. 1 из 1 • Всего: 0 Документы не найдены'''


class ZeroEvidence(unittest.TestCase):
    def test_require_the_query_and_all_counts(self):
        for designation in (OLD, watch.family(OLD), OTHER, watch.family(OTHER), RECOMMENDATION):
            number = designation.split()[-1]
            page = empty_page(number, "rst" if designation.startswith("Р ") else "gost")
            with self.subTest(q=designation), patch.object(watch, "search", return_value=page):
                with self.assertRaises(watch.NoResults):
                    watch._search_results(designation)
            for broken in (
                page.replace("Найдено: 0", "Найдено: 2"), page.replace("Всего: 0", "Всего: 3"),
                page.replace("из 1", "из 2"), page.replace("найдено 0", "найдено 7"),
                page.replace('value="', 'value="0'), page.replace("« ", "« 0"),
                page.replace("searchForm", "unrelated"), page.replace("Документы не найдены", ""),
                page.replace('action="/', 'action="/elsewhere/'),
                page + page, page + '<a href="/gost/details/123">Обозначение</a>',
                '<script>'+page+'</script>', 'Документы не найдены',
            ):
                with self.subTest(bad=broken), patch.object(watch, "search", return_value=broken):
                    with self.assertRaises(ValueError) as err:
                        watch._search_results(designation)
                    self.assertNotIsInstance(err.exception,watch.NoResults)

    def test_zero_then_error_then_recovery(self):
        state = {}
        def request(name, url):
            raise watch.NoResults()
        def inspect(when, getter):
            return watch.inspect_cards([OLD],{}, {},state,when,[OLD],getter)[0]
        row=inspect(DAY, request)
        self.assertFalse(row["error"])
        self.assertFalse(row["card"])
        self.assertEqual(row["empty"],str(DAY))
        self.assertFalse(watch.due([OLD],{},state,DAY+timedelta(days=6),1))
        self.assertEqual(watch.due([OLD],{},state,DAY+timedelta(days=7),1),[OLD])
        def outage(name,url):
            raise TimeoutError("timeout")
        next_day=DAY+timedelta(days=1)
        row=inspect(next_day,outage)
        self.assertEqual(row["empty"],str(DAY))
        self.assertIn("TimeoutError",row["error"])
        self.assertEqual(watch.due([OLD],{},state,next_day+timedelta(days=1),1),[OLD])
        card=dict(watch._read(watch.REF/'official.json')[RECOMMENDATION], checked=str(next_day))
        row=inspect(next_day,lambda *args:card)
        self.assertFalse(row["error"])
        self.assertNotIn("empty",row)
        self.assertNotIn(OLD,state["empty_results"])

    def test_zero_does_not_discard_candidates(self):
        query=watch.family(OTHER)
        candidate="ГОСТ Р 2.706-2030"
        url=watch.HOST+"/gost/details/"+"0"*36
        answers=iter([{candidate:url}, watch.NoResults(), TimeoutError(), {OTHER:url}])
        def search(q):
            answer=next(answers)
            if isinstance(answer,Exception):
                raise answer
            return answer
        state={}
        def run(day):
            with patch.object(watch,"_search_results",side_effect=search):
                watch._discover([query],state,day)
            watch._check_state(state,{})
            rows=watch.inspect_cards([OTHER],{},{},state,day)
            watch._attach_discoveries(rows,state,day)
            return rows[0]
        first=run(DAY)
        second=run(DAY)
        self.assertFalse(second["search"]["error"])
        self.assertEqual(second["search"]["empty"],str(DAY))
        self.assertEqual(first["candidates"],second["candidates"])
        self.assertFalse(watch._search_plan([OTHER],[],state,DAY,'auto',2))
        outage=run(DAY+timedelta(days=1))
        self.assertTrue(outage["search"]["error"])
        self.assertEqual(first["candidates"],outage["candidates"])
        final=run(DAY+timedelta(days=2))
        self.assertFalse(final["candidates"])
        self.assertNotIn("empty",final["search"])

    def test_counter_and_cross_reference_in_export(self):
        docs,rules=norms.database()
        with TemporaryDirectory() as tmp:
            store=Path(tmp)
            with patch.object(watch,"search",side_effect=lambda n:empty_page(n.split()[-1])):
                snap=watch.run(store,"local",[OLD,OTHER])
            count=snap["counts"]
            self.assertEqual((count["empty_cards"],count["empty_searches"]),(2,2))
            self.assertFalse(count["errors"] or count["search_errors"] or count["succeeded"])
            with patch.object(watch,"fetch",side_effect=AssertionError("network")):
                new=watch.run(store,"local")
            self.assertEqual(snap["standards"],new["standards"])
            scope=normscope.filter_report(snap,{OLD:["Графики"],OTHER:["Проверка"]})
            old,other=scope["standards"]
            self.assertFalse(old["card"] or other["card"] or other.get("indirect"))
            self.assertEqual(old["indirect"][RECOMMENDATION]["supersedes"],OLD)
            self.assertEqual(scope["summary"]["search_missing"],0)
            self.assertEqual(scope["summary"]["search_empty"],2)
            text=normscope.markdown(scope)
            self.assertIn('Косвенное свидетельство',text)
            self.assertNotIn("Сбой",text)
            scope=normscope.filter_report(snap,{n:["Реестр"] for n in docs})
            book=normbook.render(scope,docs,rules)
            try:
                gaps = list(book["Пробелы"].iter_rows(min_row=5, values_only=True))
                self.assertCountEqual([row[0] for row in gaps if row[1]=="Точная карточка"],
                                      set(docs)-set(norms.snapshot()))
                self.assertCountEqual([row[0] for row in gaps if row[1]=="Поиск без года"],
                                      [watch.family(OLD), watch.family(OTHER)])
                row=next(c for c in book["Пробелы"].iter_rows(min_row=5) if c[0].value==OLD)
                self.assertEqual(row[5].hyperlink.target,old["indirect"][RECOMMENDATION]["url"])
                self.assertIn("0 результатов",row[4].value)
            finally:
                book.close()

    def test_wrong_jurisdiction_is_not_a_zero_or_a_successor(self):
        foreign="СТ РК 2.706-2019"
        query=watch.family(OTHER)
        state={}
        with patch.object(watch,"_search_results",return_value={foreign:"external"}):
            watch._discover([query],state,DAY)
        self.assertTrue(state["families"][query]["error"])
        self.assertFalse(state.get("empty_results"))

    def test_single_retry_transient_get_only(self):
        for failure in (watch.URLError(OSError("Tunnel connection failed: 502 Bad Gateway")),
                        watch.HTTPError("url",503,"down",{},None),
                        watch.URLError(TimeoutError()),watch.IncompleteRead(b"partial")):
            with self.subTest(failure=failure), patch.object(watch, "build_opener") as factory:
                server=factory.return_value
                server.open.side_effect=[failure,server]
                server.__enter__.return_value.read.return_value=b"ready"
                self.assertEqual(watch.fetch('/gost/?search=2.319'),"ready")
                self.assertEqual(server.open.call_count,2)
        for failure in (watch.HTTPError("url",429,"wait",{},None),
                        watch.HTTPError("url",503,"down",{"Retry-After":"120"},None),
                        watch.HTTPError("url",403,"denied",{},None), watch.URLError("TLS error")):
            with self.subTest(failure=failure), patch.object(watch, "build_opener") as factory:
                factory.return_value.open.side_effect=failure
                with self.assertRaises(watch.URLError):
                    watch.fetch('/gost/?search=2.319')
                self.assertEqual(factory.return_value.open.call_count,1)
        with patch.object(watch,"build_opener") as factory:
            factory.return_value.open.side_effect=TimeoutError()
            with self.assertRaises(TimeoutError):
                watch.fetch('/gost/?search=2.319')
            self.assertEqual(factory.return_value.open.call_count,2)

    def test_bad_cache(self):
        for bad in ([OTHER],{OTHER:'x'},{'private':'2026-01-01'},{OTHER:False}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                watch._check_state(dict(empty_results=bad),{})


if __name__=="__main__":
    unittest.main()
