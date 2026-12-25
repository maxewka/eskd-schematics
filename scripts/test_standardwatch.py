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


class Monitor(TestCase):
    def test_strict_identity(self):
        for changed in [DATA.replace(DOC,'ГОСТ Р 2.702-2011'), DATA.replace('Действует','Не Принят'),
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

    def test_not_approved_on_second_run(self):
        base={DOC:sample()}
        state={}
        w.inspect_cards(base,{},base,state,TODAY,[DOC],lambda *a:sample(amendments=['ИУС 1']))
        self.assertIn('amendments',w.inspect_cards(base,{},base,state,TODAY)[0]['changes'])
        self.assertTrue(w.due(base,base,{},date(2027,1,1),1))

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
