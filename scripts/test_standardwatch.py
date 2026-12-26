"""Offline portal parser, cache and instruction drift tests."""
from datetime import date
from unittest import TestCase, main
from unittest.mock import patch
import tempfile
from pathlib import Path
import standardwatch as w

DOC='ГОСТ 2.702-2011'
TODAY=date(2026,12,25)
URL=w.HOST+'/gost/details/'+'a'*36
CHANGE='<tr><td><a href="/gost/changesdetails/'+'b'*36+'">Поправка</a></td><td>ИУС 3-91</td><td>1</td></tr>'
DATA='''<!-- Бейдж статуса --><div><span>Действует</span></div>
Библиография Просмотр документа Основные сведения Обозначение ГОСТ 2.702-2011 Полное обозначение ГОСТ 2.702-2011
Дата введения в действие 01.01.2012 Дата введения в действие(примечание) - Поисковые образы
Обозначение заменяемого(ых) - Обозначение заменяющего - Обозначение заменяемого в части -
Обозначение заменяющего в части - Отменен в части - На территории РФ пользоваться -
Сведения о разработчике Дата принятия в МГС - Документы не найдены Просмотр документа'''


def sample(**changes):
    return dict(w.parse(DOC,DATA),checked=TODAY.isoformat(),url=URL,**changes)


def listing(number, labels):
    header = f'« {number} » — найдено {len(labels)} по всей базе Стр. 1 из 1 '
    return header + ''.join(f'<a href="/gost/details/{i:036x}">{label}</a>'
                            for i,label in enumerate(labels))


class Monitor(TestCase):
    def test_each_local_claim_is_checked(self):
        limited = dict(name=DOC, card=sample(partial='п. 5'))
        text = f'{DOC} действует. ГОСТ 2.701-2008 действует без исключений.'
        self.assertFalse(list(w.claims(text,limited)))
        repeated = f'{DOC} действует. **ГОСТ\u00a02.702‑2011** отменён.'
        self.assertEqual(len(list(w.claims(repeated,limited))),1)
        self.assertFalse(list(w.claims(f'{DOC} отменён?', limited)))
        self.assertTrue(list(w.claims(f'[{DOC}](https://example.org) не действует',limited)))

    def test_dates_are_checked_independently_of_status(self):
        item = dict(name=DOC, card=sample(status='Принят',effective='2030-10-01'))
        for phrase in ('действует с 1.10.2030','вступает в силу 2030-10-01',
                       'дата введения в действие — 01.10.2030'):
            self.assertFalse(list(w.claims(f'{DOC} {phrase}',item)))
        for phrase in ('введён в действие с 30.02.2030', 'дата введения 01.10.2020',
                       'действует с 2029-10-01'):
            self.assertEqual(len(list(w.claims(f'{DOC} {phrase}',item))),1)
        item['card']['effective']=''
        self.assertTrue(list(w.claims(f'{DOC} дата введения 1.10.2030',item)))

    def test_early_use_is_a_right_not_a_project_decision(self):
        item = dict(name=DOC, card=sample(status='Принят',note='с правом досрочного применения'))
        for phrase in ('принят без права досрочного применения','досрочное применение запрещено',
                       'досрочное применение не допускается', 'нельзя применять досрочно'):
            self.assertTrue(list(w.claims(f'{DOC} — {phrase}.', item)))
        for phrase in ('принят с правом досрочного применения',
                       'досрочное применение запрещено договором',
                       'досрочное применение не допускается для этой сборки'):
            self.assertFalse(list(w.claims(f'{DOC} {phrase}', item)))
        item['card']['note']='-'
        self.assertFalse(list(w.claims(f'{DOC} досрочное применение запрещено',item)))

    def test_mentions_and_locator_for_guide_conflict(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'references').mkdir()
            (root/'SKILL.md').write_text('См. '+DOC,encoding='utf8')
            (root/'TOOLS.md').write_text(f'# Применение\n{DOC} действует. {DOC} отменён.',encoding='utf8')
            (root/'README.md').write_text(f'{DOC} введён в действие 01.01.2012',encoding='utf8')
            row = dict(name=DOC,card=sample())
            with patch.object(w,'ROOT',root),patch.object(w,'REF',root/'references'):
                hit, = w.impact([row])
            self.assertEqual((hit['file'],hit['line'],hit['source']),('TOOLS.md',2,URL))
            self.assertEqual(row['mentions'],['SKILL.md:1','README.md:1','TOOLS.md:2'])

    def test_strict_identity(self):
        for changed in [DATA+DATA, DATA.replace(DOC,'ГОСТ Р 2.702-2011'), DATA.replace('Действует','Не Принят'),
                        DATA.replace('Дата принятия в МГС',''), '<html>Авторизация</html>',
                        DATA.replace('Документы не найдены','ИУС 4-2022')]:
            with self.assertRaises(ValueError):
                w.parse(DOC,changed)

    def test_ambiguous_search(self):
        page='<a href="/gost/details/'+'a'*36+'"><span>'+DOC+'</span></a>'
        with patch.object(w,'search',return_value=page+page.replace('a'*36,'b'*36)):
            with self.assertRaises(ValueError):
                w.download(DOC,'')

    def test_records(self):
        card=DATA.replace('Документы не найдены',CHANGE)
        self.assertEqual(w.parse(DOC,card)['amendments'],['Поправка · ИУС 3-91'])
        with self.assertRaises(ValueError):
            w.parse(DOC,card.replace(CHANGE,CHANGE+' ИУС 3-22 ИУС 4-22'))
        self.assertIn('ИУС не указан',w.parse(DOC,card.replace('ИУС 3-91',''))['amendments'][0])

    def test_cache_survives_timeout(self):
        base={DOC:sample()}
        state={}
        def request(*args):
            return sample(status='Заменен',replacement='Другое обозначение')
        w.inspect_cards(base,{},base,state,TODAY,[DOC],request)
        def fail(*args):
            raise TimeoutError()
        row=w.inspect_cards(base,{},base,state,TODAY,[DOC],fail)[0]
        self.assertTrue(row['error'])
        self.assertEqual(row['changes']['status'],['Действует','Заменен'])
        self.assertFalse(w.due(base,base,state,TODAY,4))
        self.assertEqual(w.due(base,base,state,date(2026,12,26),4),[DOC])

    def test_effective_and_partial(self):
        base={DOC:sample(status='Принят',partial='п. 1')}
        row=w.inspect_cards(base,{},base,{},TODAY)[0]
        self.assertTrue(any('Частичное' in x for x in row['alerts']))
        self.assertTrue(any('наступила' in x for x in row['alerts']))
        self.assertTrue(list(w.claims(DOC+' действует',row)))
        self.assertTrue(list(w.claims(DOC+' вводится в действие 01.02.2027',row)))
        self.assertFalse(list(w.claims(DOC+' см. п. 5',row)))

    def test_reject_bad_observation_before_cache_write(self):
        base = {DOC:sample()}
        state = {'observations':{DOC:sample(status='Заменен')}}
        with patch.object(w,'download',return_value=None):
            row = w.inspect_cards(base,{},base,state,TODAY,[DOC])[0]
        self.assertTrue(row['error'])
        self.assertEqual(row['card']['status'],'Заменен')
        self.assertEqual(state['observations'][DOC],row['card'])

    def test_not_approved_on_second_run(self):
        base={DOC:sample()}
        state={}
        w.inspect_cards(base,{},base,state,TODAY,[DOC],lambda *a:sample(amendments=['ИУС 1']))
        self.assertIn('amendments',w.inspect_cards(base,{},base,state,TODAY)[0]['changes'])
        self.assertTrue(w.due(base,base,{},date(2027,1,1),1))

    def test_mobile_copy_requires_same_label_issue_and_link(self):
        link = '/gost/changesdetails/'+'b'*36
        copy = f'<a href="{link}">Поправка</a><p>ИУС 3-91</p> • 1 стр.'
        record = DATA.replace('Документы не найдены', CHANGE+copy)
        self.assertEqual(w.parse(DOC, record)['sources'], {w.HOST+link:'Поправка · ИУС 3-91'})
        for extra in (copy.replace('3-91','2-91'), copy.replace('Поправка','Изменение №1'),
                      copy.replace('b'*36,'c'*36), ' ИУС 4-2022', '<tr><td>Неизвестно</td></tr>',
                      CHANGE, copy+copy):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                w.parse(DOC, DATA.replace('Документы не найдены', CHANGE+extra))

    def test_repeated_labels_and_missing_issue(self):
        second = CHANGE.replace('b'*36,'c'*36)
        record = DATA.replace('Документы не найдены', CHANGE+second)
        self.assertEqual(len(w.parse(DOC, record)['amendments']), 2)
        for malformed in (CHANGE.replace('ИУС 3-91','пока нет данных'),
                          CHANGE.replace('Поправка','Поправка к ГОСТ 2.701-2008'),
                          CHANGE.replace('ИУС 3-91', 'ИУС 4-2024 ИУС 5-2024')):
            with self.subTest(row=malformed), self.assertRaises(ValueError):
                w.parse(DOC, DATA.replace('Документы не найдены', malformed))
        blank = w.parse(DOC, DATA.replace('Документы не найдены', CHANGE.replace('ИУС 3-91','')))
        base = {DOC:dict(blank, checked=str(TODAY), url=URL)}
        self.assertIn('ИУС', ' '.join(w.inspect_cards(base,{},base,{},TODAY)[0]['alerts']))

    def test_partial_direction_and_withdrawal(self):
        predecessor = DATA.replace('Обозначение заменяемого в части -',
                                   'Обозначение заменяемого в части ГОСТ 2.702-75')
        self.assertEqual(w.parse(DOC, predecessor)['partial'], '-')
        record = predecessor.replace('Обозначение заменяющего в части -',
                                     'Обозначение заменяющего в части ГОСТ 2.710-81 в части п. 2')
        record = record.replace('Отменен в части -', 'Отменен в части п. 4')
        card = w.parse(DOC,record)
        self.assertEqual(card['withdrawn'],'п. 4')
        self.assertEqual(card['partial'],'ГОСТ 2.710-81 в части п. 2')
        base = {DOC:dict(card, checked=str(TODAY), url=URL)}
        row = w.inspect_cards(base, {}, base, {}, TODAY)[0]
        self.assertTrue(list(w.claims(DOC+' действует без исключений',row)))

    def test_recommendation_has_different_fields(self):
        name = 'Р 50-77-88'
        record = DATA.replace('Полное обозначение', 'Заглавие на русском языке').replace(DOC,name)
        record = record.replace('Дата введения в действие(примечание)','Дата ограничения срока действия')
        record = record.replace('Отменен в части - ','')
        self.assertEqual(w.parse(name,record)['partial'],'-')
        self.assertEqual(w.family(name),'Р 50-77')

    def test_effective_day_prioritises_related_documents(self):
        next_doc = 'ГОСТ Р 2.702-2027'
        start = date(2026,12,26)
        base = {DOC:sample(rf=next_doc), next_doc:sample(status='Принят',effective=str(start))}
        self.assertFalse(w.due(base,base,{},TODAY,4))
        queue = w.due([*base,'ГОСТ 2.319-81'],base,{},start,2)
        self.assertEqual(queue,[next_doc,DOC])
        rows = w.inspect_cards(base,{},base,{},start)
        self.assertTrue(all('наступила' in ' '.join(row['alerts']) for row in rows))
        self.assertTrue(all(row['transition_due'] for row in rows))
        state = {'observations':{k:dict(v,checked=str(start)) for k,v in base.items()}}
        self.assertFalse(w.due(base,base,state,start,4))
        self.assertEqual(len(w.due(base,base,state,TODAY,4)),2)

    def test_failed_checks_have_backoff_even_without_snapshot(self):
        state = {}
        def failure(*args):
            raise w.HTTPException()
        row = w.inspect_cards([DOC],{}, {},state,TODAY,[DOC],failure)[0]
        self.assertFalse(row['card'])
        self.assertIn('HTTPException',row['error'])
        self.assertFalse(w.due([DOC],{},state,TODAY,1))
        self.assertEqual(w.due([DOC],{},state,date(2026,12,26),1),[DOC])

    def test_official_link_absent_from_catalog(self):
        base = {DOC:sample(replacement='ГОСТ Р 2.702-2027')}
        rows = w.inspect_cards(base,{},base,{},TODAY)
        w._attach_discoveries(rows,{},TODAY)
        self.assertEqual(rows[0]['candidates']['ГОСТ Р 2.702-2027']['source'],'replacement')

    def test_search_distinguishes_parts_and_old_editions(self):
        self.assertEqual(w.family('ГОСТ Р МЭК 60617-DB-12M-2015'),'ГОСТ IEC 60617-DB-12M')
        self.assertNotEqual(w.family('ГОСТ IEC 60027-1-2015'),w.family('ГОСТ IEC 60027-2-2015'))
        query = w.family(DOC)
        labels = [DOC,'ГОСТ 2.702-75','ГОСТ Р 2.702-2027','ГОСТ 12.702-2029']
        page = listing('2.702',labels)
        for bad in (page.replace('1 из 1','1 из 2'),page.replace('найдено 4','найдено 5'),
                    page.replace('« 2.702 »','« 2.701 »'), listing('2.702',[DOC,DOC])):
            with patch.object(w,'search',return_value=bad), self.assertRaises(ValueError):
                w._search_results(query)
        state = {}
        with patch.object(w,'search',return_value=page):
            w._discover([query],state,TODAY)
        self.assertFalse(w._search_plan([DOC],[],state,TODAY,'auto',1))
        with patch.object(w,'search',side_effect=TimeoutError()):
            w._discover([query],state,TODAY)
        rows = w.inspect_cards([DOC],{},{DOC:sample()},state,TODAY)
        w._attach_discoveries(rows,state,TODAY)
        self.assertEqual(list(rows[0]['candidates']),['ГОСТ Р 2.702-2027'])
        self.assertIn('TimeoutError',rows[0]['search']['error'])
        self.assertEqual(w._search_plan([DOC],[],state,date(2026,12,26),'auto',1),[query])

    def test_atomic_write_and_busy_store(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder)
            path = store/'state.json'
            w.write_json(path,{'safe':True})
            with patch.object(w.os,'replace',side_effect=OSError()), self.assertRaises(OSError):
                w.write_json(path,{})
            self.assertEqual(w._read(path),{'safe':True})
            self.assertEqual(list(store.iterdir()),[path])
            with w.locked_store(store), self.assertRaises(OSError):
                w.run(store,'local')
            with w.locked_store(store):
                self.assertEqual(w._read(path),{'safe':True})

    def test_invalid_store_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'state.json'
            for bad in ('{"errors":{},"errors":{}}', '{"attempts":[]}', '{"observations":{"x":{}}}'):
                path.write_text(bad,encoding='utf8')
                with self.assertRaises(ValueError), patch.object(w,'fetch',side_effect=AssertionError):
                    w.run(path.parent,'auto')
                self.assertEqual(path.read_text(encoding='utf8'),bad)

    def test_explicit_run_and_local_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            def fixture(path):
                return listing('2.702',[DOC,'ГОСТ Р 2.702-2099']) if 'search=' in path else DATA
            with patch.object(w,'fetch',side_effect=fixture) as fetch:
                result = w.run(Path(folder),'local',[DOC,DOC])
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(result['counts']['attempted'],1)
            self.assertEqual(result['counts']['succeeded'],1)
            with patch.object(w,'fetch',side_effect=AssertionError):
                replay = w.run(Path(folder),'local')
            self.assertEqual(replay['standards'],result['standards'])
            self.assertIn('ГОСТ Р 2.702-2099',next(r for r in replay['standards'] if r['name']==DOC)['candidates'])

    def test_newer_catalog_card_without_explicit_replacement(self):
        successor = 'ГОСТ Р 2.605-2026'
        older = 'ГОСТ 2.605-68'
        base = {older:sample(),successor:sample(status='Принят',effective='2026-12-26')}
        rows = w.inspect_cards(base,{},base,{},TODAY)
        self.assertEqual(rows[0]['later'],successor)
        self.assertIn('без прямой ссылки',' '.join(rows[0]['alerts']))
        self.assertEqual(rows[0]['card']['replacement'],'-')
        self.assertIn(older,w.due(base,base,{},date(2026,12,26),2))
        state = {'observations':{k:dict(v,checked='2026-12-26') for k,v in base.items()}}
        self.assertEqual(w.due(base,base,state,date(2026,12,27),2),[successor])

    def test_auto_limit_and_second_attempt(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(w,'fetch',side_effect=TimeoutError()) as request:
            store = Path(folder)
            first = w.run(store,'auto',limit=1)
            self.assertEqual(first['counts']['attempted'],1)
            self.assertEqual(first['counts']['searches'],1)
            self.assertEqual(first['counts']['succeeded'],0)
            self.assertEqual(request.call_count,2)
            query = request.call_args_list[-1]
            request.reset_mock()
            again = w.run(store,'auto',limit=1)
            self.assertEqual(again['counts']['attempted'],1)
            self.assertNotIn(query,request.call_args_list)
            self.assertEqual(again['counts']['errors'],2)
            self.assertEqual(again['counts']['search_errors'],2)
            self.assertEqual(again['counts']['known'],len(w._read(w.REF/'official.json')))

    def test_local_store_source_must_stay_on_portal(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(w,'fetch',side_effect=AssertionError):
            store = Path(folder)
            bad = dict(sample(),url='https://invalid.example/gost/details/'+'a'*36)
            w.write_json(store/'state.json',{'observations':{DOC:bad}})
            with self.assertRaises(ValueError):
                w.run(store,'all')
            with self.assertRaises(ValueError):
                w.run(store,'auto',limit=0)

    def test_packaged_snapshot(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(w,'fetch',side_effect=AssertionError):
            result=w.run(Path(folder),'local')
            self.assertEqual(len(result['standards']),len(w.database()[0]))
            for row in result['standards']:
                card=row['card']
                if card:
                    self.assertTrue(card['url'].startswith((w.HOST+'/gost/details/',w.HOST+'/rst/details/')))
                    self.assertEqual(sorted(card['sources'].values()),card['amendments'])
            self.assertFalse(result['conflicts'])


if __name__=='__main__':
    main()
