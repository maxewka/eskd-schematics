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


def listing(number, labels, path='gost'):
    header = f'''<form action="/{path}" id="searchForm"><input name="search" value="{number}"></form>
    Результаты поиска по всей базе Найдено: {len(labels)}
    « {number} » — найдено {len(labels)} по всей базе Стр. 1 из 1 • Всего: {len(labels)} '''
    return header + ''.join(f'<a href="/{path}/details/{i:036x}">{label}</a>'
                            for i,label in enumerate(labels))


class Monitor(TestCase):
    def test_missing_card_does_not_inherit_the_status_of_its_successor(self):
        old='ГОСТ 2.319-81'
        item=dict(name=old,card={},indirect={'Р 50-77-88':{'status':'Действует'}})
        for phrase in ('действует', 'не действует', 'введён в действие 01.01.1989'):
            issue,=w.claims(f'{old} {phrase}.',item)
            self.assertIn('Нет собственной карточки',issue)
        for phrase in ('отменён?', 'в РФ не подтверждён', 'упомянут в другой карточке'):
            self.assertFalse(list(w.claims(f'{old} {phrase}',item)))
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'SKILL.md').write_text(f'{old} действует.',encoding='utf8')
            with patch.object(w,'ROOT',root),patch.object(w,'REF',root/'references'):
                hit,=w.impact([item])
            self.assertIsNone(hit['source'])
            self.assertIsNone(hit['checked'])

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

    def test_multiple_claims_in_the_same_clause_or_row(self):
        item = dict(name=DOC, card=sample())
        for phrase in ('статус — «отменён», дата введения — 01.01.2011',
                       '| Статус | Заменён | Дата введения | 1 января 2011 года |',
                       'статус: не действует; вводится с 2011-01-01'):
            with self.subTest(phrase=phrase):
                hit, date_hit = w.claims(f'{DOC} {phrase}', item)
                self.assertIn('статусом',hit)
                self.assertIn('01.01.2012',date_hit)
        invalid, = w.claims(f'{DOC} вводится с 29 февраля 2011 года.',item)
        self.assertIn('календарная',invalid)
        for phrase in ('статус — «Действует» | дата введения | 1 января 2012 года',
                       'действует, дата принятия 1 января 2010 года',
                       'отменён в части ссылок', 'не действует для этой сборки',
                       'статус на дату контроля — «отменён»', 'отменён ли документ',
                       'статус — отменён?', 'заменён по договору',
                       'действует. Дата введения 1 января 2011 года относится к соседнему документу'):
            with self.subTest(phrase=phrase):
                self.assertFalse(list(w.claims(f'{DOC} {phrase}',item)))
        self.assertFalse(list(w.claims(f'{DOC} действует | ГОСТ 2.701-2008 | статус | отменён', item)))

    def test_review_plan_separates_retries_from_content_and_points_to_source(self):
        old = 'ГОСТ 2.301-68'
        current = dict(name=DOC, card=sample(), rules=['demo'], candidates={'ГОСТ 2.702-2035':{}},
                       changes={'amendments':[[], ['поправка']]}, error='offline')
        retry = dict(name=old, card=sample(), changes={'url':['old','new']},
                     search=dict(url_match=False,error='offline'))
        action = dict(name='ГОСТ 2.701-2008', transition_due=True, changes={'status':['Принят','Действует']})
        first = dict(name='ГОСТ 2.123-2030', changes={'status':[None,'Принят']})
        actions = [retry, first, action, current]
        rules = {'demo':dict(id='demo',clause='3.7',pages='4')}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'references').mkdir()
            (root/'SKILL.md').write_text('<!-- handbook:begin -->\n'+DOC+' отменён.\n<!-- handbook:end -->',
                                        encoding='utf8')
            (root/'references'/'case.md').write_text(DOC+' отменён.',encoding='utf8')
            with patch.object(w,'ROOT',root),patch.object(w,'REF',root/'references'):
                hits = w.impact(actions)
        self.assertEqual([x['generated'] for x in hits],[True,False])
        plan = w.review_plan(actions,rules,hits)
        change, due, new = plan['review']
        self.assertEqual(change['sources'],['references/case.md:1'])
        self.assertEqual(change['rules'],[rules['demo']])
        self.assertEqual(change['reasons'],['claim','amendments','candidate'])
        self.assertEqual(change['conflicts'],['SKILL.md:2','references/case.md:1'])
        self.assertEqual(due['reasons'],['transition','applicability'])
        self.assertEqual(new['reasons'],['first_card'])
        self.assertEqual(plan['recheck'], [
            dict(name=old,reasons=['card_address','search_error','search_address']),
            dict(name=DOC,reasons=['card_error'])])
        self.assertIn('demo (3.7)', ' '.join(w.describe_plan(plan)))
        self.assertEqual(w.review_plan([dict(name=old,changes={},search={})],{},[]),dict(review=[],recheck=[]))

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
                        DATA.replace('Полное обозначение '+DOC,'Полное обозначение ГОСТ 2.702-75'),
                        DATA.replace('Дата принятия в МГС',''), '<html>Авторизация</html>',
                        DATA.replace('Документы не найдены','ИУС 4-2022')]:
            with self.assertRaises(ValueError):
                w.parse(DOC,changed)

    def test_ambiguous_search(self):
        page='<a href="/gost/details/'+'a'*36+'"><span>'+DOC+'</span></a>'
        with patch.object(w,'search',return_value=page+page.replace('a'*36,'b'*36)):
            with self.assertRaises(ValueError):
                w.download(DOC,'')

    def test_incomplete_positive_search_is_neither_success_nor_zero(self):
        query=w.family(DOC)
        candidate='ГОСТ Р 2.702-2027'
        first=listing('2.702',[DOC,candidate])
        page=listing('2.702',[DOC])
        for bad in (page.replace('Всего: 1','Всего: 10'),page.replace('Найдено: 1','Найдено: 3'),
                    page.replace('value="2.702"','value="2.701"'),page.replace('action="/gost"','action="/rst"'),
                    page.replace('href="/gost/','href="/rst/'),page.replace('id="searchForm"',''),
                    first.replace(candidate,candidate+' (новая редакция)'),
                    first.replace(candidate,'ГОСТ Р 2.702-202'),first.replace(candidate,''),
                    page+' Документы не найдены',page.split('«')[0]+page):
            with self.subTest(page=bad),patch.object(w,'search',side_effect=[first,bad]):
                state={}
                w._discover([query],state,TODAY)
                w._discover([query],state,date(2026,12,26))
                observation=state['families'][query]
                self.assertIn(candidate,observation['results'])
                self.assertEqual(observation['checked'],str(TODAY))
                self.assertIn('error',observation)
                self.assertNotIn('empty_results',state)
        rec='Р 50-77-88'
        with patch.object(w,'search',return_value=listing('50-77',[rec],'rst')):
            self.assertIn(rec,w._search_results(w.family(rec)))

    def test_records(self):
        card=DATA.replace('Документы не найдены',CHANGE)
        self.assertEqual(w.parse(DOC,card)['amendments'],['Поправка · ИУС 3-91'])
        with self.assertRaises(ValueError):
            w.parse(DOC,card.replace(CHANGE,CHANGE+' ИУС 3-22 ИУС 4-22'))
        self.assertIn('ИУС не указан',w.parse(DOC,card.replace('ИУС 3-91',''))['amendments'][0])

    def test_amendment_identity_survives_cache_validation(self):
        record=DATA.replace('Документы не найдены',CHANGE)
        with self.assertRaises(ValueError):
            w.parse(DOC,record.replace('/gost/changesdetails/','/rst/changesdetails/'))
        card=dict(w.parse(DOC,record),checked=str(TODAY),url=URL)
        url,label=next(iter(card['sources'].items()))
        w._check_state({'observations':{DOC:card}},{})
        for uri,text in [(url.replace('/gost/','/rst/'),label),
                         (url,label.replace('Поправка','Поправка к ГОСТ 2.702-75')),
                         (url,label.replace('ИУС','неизвестно'))]:
            bad=dict(card,sources={uri:text},amendments=[text])
            with self.subTest(text=text),self.assertRaises(ValueError):
                w._check_state({'observations':{DOC:bad}},{})

    def test_incomplete_response_does_not_replace_search(self):
        with patch.object(w,'build_opener') as opener:
            response=opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value=b'<html>partial'
            response.length=12
            with self.assertRaises(w.IncompleteRead):
                w.fetch('/gost/?search=2.702')
            self.assertEqual(opener.return_value.open.call_count,2)
            response.length=None
            with self.assertRaisesRegex(ValueError,'Оборванная'):
                w.fetch('/gost/?search=2.702')
        query=w.family(DOC)
        candidate='ГОСТ Р 2.702-2030'
        page=listing('2.702',[DOC,candidate])
        extra=page[page.index('<a '):]
        with patch.object(w,'search',return_value=page+extra):
            self.assertEqual(set(w._search_results(query)),{DOC,candidate})
        for bad in (page+extra.split('</a>')[0]+'</a>',page+'<a href="/gost/details/short">x</a>'):
            with patch.object(w,'search',return_value=bad), self.assertRaises(ValueError):
                w._search_results(query)

    def test_card_and_search_must_match_by_address_and_edition(self):
        query=w.family(DOC)
        baseline={DOC:sample()}
        for url in (URL,URL.replace('a'*36,'b'*36)):
            history=dict(checked=str(TODAY),attempted=str(TODAY),header_checked=True,results={DOC:url})
            state={'families':{query:history}}
            rows=w.inspect_cards(baseline,{},baseline,state,TODAY)
            w._attach_discoveries(rows,state,TODAY)
            row,=rows
            self.assertTrue(row['card_fresh'] and row['search']['fresh'] and row['search']['listed'])
            self.assertEqual(row['search']['url'],url)
            self.assertEqual(row['search']['url_match'],url==URL)
            self.assertEqual(row['matched'],url==URL)
            self.assertEqual('Адрес в выдаче' in ' '.join(row['alerts']),url!=URL)
            self.assertEqual(row['card']['url'],URL)
        # A local duplicate with the same fields and a changed locator must still be reviewed.
        changed=dict(baseline[DOC],url=URL.replace('a'*36,'d'*36))
        self.assertIn('url',w.compare(baseline[DOC],changed))

    def test_future_snapshot_cannot_hide_a_current_observation_or_the_reverse(self):
        future='2026-12-26'
        baseline={DOC:dict(sample(),checked=future)}
        state={}
        row,=w.inspect_cards(baseline,{},baseline,state,TODAY,[DOC],lambda *a:sample(status='Заменен'))
        self.assertEqual(row['card']['status'],'Заменен')
        self.assertIn('status',row['changes'])
        self.assertEqual(row['future'],{'snapshot':future})
        self.assertFalse(row['card_fresh'])
        baseline={DOC:sample()}
        state={'observations':{DOC:dict(sample(status='Отменен'),checked=future)}}
        row,=w.inspect_cards(baseline,{},baseline,state,TODAY)
        self.assertEqual(row['card']['status'],'Действует')
        self.assertEqual(row['future'],{'observation':future})
        self.assertEqual(w.due(baseline,baseline,state,TODAY,2),[DOC])
        query=w.family(DOC)
        state['families']={query:dict(checked=str(TODAY),attempted=future,header_checked=True,results={DOC:URL})}
        w._attach_discoveries([row],state,TODAY)
        self.assertTrue(row['search']['future'])
        self.assertFalse(row['search']['fresh'] or row['matched'])
        self.assertEqual(w._search_plan([DOC],[],state,TODAY,'auto',2),[query])

    def test_typographic_hyphen_does_not_hide_a_transition(self):
        successor='ГОСТ Р 2.702-2027'
        first='ГОСТ Р 2.702‑2027'
        start=date(2026,12,26)
        docs={DOC:sample(rf=first),successor:sample(status='Принят',effective=str(start))}
        self.assertTrue(w._crossed(docs[DOC],docs,{},start))
        query=w.family(DOC)
        with patch.object(w,'search',return_value=listing('2.702',[DOC,first])):
            self.assertIn(successor,w._search_results(query))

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
        self.assertEqual(w.family("ГОСТ CISPR 11-2017"), "ГОСТ CISPR 11")
        self.assertEqual(w.family("ГОСТ Р СИСПР 11-2005"), "ГОСТ CISPR 11")
        self.assertNotEqual(w.family("ГОСТ IEC 11-2017"), w.family("ГОСТ CISPR 11-2017"))
        self.assertEqual(w.family("ГОСТ ISO 13849-1-2014"), "ГОСТ ISO 13849-1")
        self.assertEqual(w.family("ГОСТ Р ИСО 13849-1-2003"), "ГОСТ ISO 13849-1")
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

    def test_family_hit_does_not_confirm_a_missing_edition(self):
        state={}
        query=w.family(DOC)
        base={DOC:sample()}
        for labels,listed in ((['ГОСТ 2.702-75'],False),([DOC],True)):
            with patch.object(w,'search',return_value=listing('2.702',labels)):
                w._discover([query],state,TODAY)
            rows=w.inspect_cards(base,{},base,state,TODAY)
            w._attach_discoveries(rows,state,TODAY)
            row,=rows
            self.assertIs(row['search']['listed'],listed)
            self.assertEqual('нет этой редакции' in ' '.join(row['alerts']),not listed)
            self.assertFalse(row['search'].get('empty') or row['search'].get('error'))
            self.assertEqual(row['card']['status'],'Действует')

    def test_cache_requires_evidence_for_positive_search(self):
        valid=dict(checked=str(TODAY),attempted=str(TODAY),results={DOC:URL})
        for change in (dict(results={},error='timeout'),dict(checked='20261225'),dict(header_checked=1),
                       dict(results={DOC:URL,'ГОСТ 2.702-75':URL}),
                       dict(results={DOC:URL.replace('/gost/','/rst/')})):
            with self.subTest(change=change),self.assertRaises(ValueError):
                w._check_state({'families':{w.family(DOC):dict(valid,**change)}},{})
        w._check_state({'families':{w.family(DOC):valid}},{})
        with self.assertRaisesRegex(ValueError,'разным обозначениям'):
            w._check_state({'observations':{'ГОСТ 2.701-2008':sample()}},{DOC:sample()})

    def test_old_positive_results_are_retained_but_queued_for_recheck(self):
        query=w.family(DOC)
        candidate='ГОСТ Р 2.702-2027'
        stored=dict(checked=str(TODAY),attempted=str(TODAY),results={candidate:URL})
        state={'families':{query:stored}}
        def replay():
            rows=w.inspect_cards([DOC],{},{DOC:sample()},state,TODAY)
            w._attach_discoveries(rows,state,TODAY)
            return rows[0]
        self.assertEqual(w._search_plan([DOC],[],state,TODAY,'auto',1),[query])
        self.assertFalse(replay()['search']['header_checked'])
        self.assertIn(candidate,replay()['candidates'])
        with patch.object(w,'search',side_effect=TimeoutError()):
            w._discover([query],state,TODAY)
        self.assertFalse(w._search_plan([DOC],[],state,TODAY,'auto',1))
        self.assertIn(candidate,replay()['candidates'])
        with patch.object(w,'search',return_value=listing('2.702',[DOC])):
            w._discover([query],state,TODAY)
        self.assertTrue(replay()['search']['header_checked'])
        self.assertFalse(replay()['candidates'])
        self.assertFalse(w._search_plan([DOC],[],state,TODAY,'auto',1))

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
            counts=result['counts']
            self.assertEqual(counts['search_total'],len(set(map(w.family,w.database()[0]))))
            self.assertEqual(counts['search_missing'],counts['search_total'])
            self.assertEqual((counts['search_fresh'],counts['matched']),(0,0))
            for row in result['standards']:
                card=row['card']
                if card:
                    self.assertTrue(card['url'].startswith((w.HOST+'/gost/details/',w.HOST+'/rst/details/')))
                    self.assertEqual(sorted(card['sources'].values()),card['amendments'])
            self.assertFalse(result['conflicts'])


if __name__=='__main__':
    main()
