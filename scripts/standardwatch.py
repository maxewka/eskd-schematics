"""Read-only public Rosstandart metadata. No project input or external dependencies."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import build_opener, HTTPRedirectHandler
import argparse
import html
from http.client import HTTPException
import json
import os
import re
import tempfile

from norms import ROOT, REF, database

HOST = 'https://protect.gost.ru'
CARD = r'/(?:gost|rst)/details/[a-fA-F0-9-]{36}'


class LocalRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(HOST+'/'):
            raise ValueError('Неожиданный адрес портала')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(path):
    if not (re.fullmatch(CARD,path) or path.startswith(('/gost/?search=','/rst/?search='))):
        raise ValueError('Недопустимый путь')
    with build_opener(LocalRedirect()).open(HOST+path, timeout=15) as response:
        raw = response.read(4000001)
    if len(raw)>4000000:
        raise ValueError('Ответ слишком большой')
    return raw.decode('utf-8')


def plain(data):
    data = re.sub(r'(?is)<!--.*?-->|<(script|style)\b.*?</\1>', ' ', data)
    return ' '.join(html.unescape(re.sub('<[^>]*>',' ',data)).split())


def key(s):
    return re.sub(r'\s+','',s.upper().replace('–','-').replace('—','-'))


def links(data):
    return {(plain(label),path) for path,label in
            re.findall(r'<a\b[^>]*href="('+CARD+r')"[^>]*>(.*?)</a>',data,re.S)}


def search(name):
    return fetch(('/rst/?search=' if name.startswith('Р ') else '/gost/?search=')+quote(name.split()[-1],safe=''))


def iso(value):
    return datetime.strptime(value,'%d.%m.%Y').date().isoformat()


def parse(name, data):
    text = plain(data)
    if 'Библиография' not in text or 'Просмотр документа' not in text:
        raise ValueError('Нет разделов карточки')
    _, body = text.split(' Библиография',1)
    badge = re.search(r'<!--\s*Бейдж статуса\s*-->(.*?)</div>',data,re.S)
    if not badge or 'Дата принятия в МГС' not in body:
        raise ValueError('Не найдены разделы официальной карточки')
    status = re.fullmatch(r'(Действует только в РФ|Действует|Принят|Заменен|Отменен|Срок действия истек|Утратил силу в РФ)',plain(badge[1]))
    if not status:
        raise ValueError('Неизвестный статус')
    def part(left,right):
        if left not in body or right not in body.split(left,1)[1]:
            raise ValueError('Не найдено поле '+left)
        return body.split(left,1)[1].split(right,1)[0].strip()
    rec=name.startswith('Р ')
    if rec:
        if key(part('Основные сведения Обозначение ',' Заглавие на русском языке')) != key(name):
            raise ValueError('Чужая карточка')
        effective=part('Дата введения в действие ', 'Дата ограничения срока действия')
        note=part('Дата ограничения срока действия','Поисковые образы')
    else:
        if key(part('Основные сведения Обозначение ',' Полное обозначение')) != key(name):
            raise ValueError('Чужая карточка')
        effective = part('Дата введения в действие ', 'Дата введения в действие(примечание)')
        note = part('Дата введения в действие(примечание)','Поисковые образы')
    replacement = part('Обозначение заменяющего ', 'Обозначение заменяемого в части')
    rf = part('На территории РФ пользоваться','Сведения о разработчике')
    changes = body.split('Дата принятия в МГС')[-1].split('Просмотр документа')[0]
    records={}
    for tr in re.findall(r'<tr\b.*?</tr>',data,re.S):
        if 'changesdetails' not in tr:
            continue
        urls=re.findall(r'href="(/(?:gost|rst)/changesdetails/[a-fA-F0-9-]{36})"',tr)
        cells=[plain(x) for x in re.findall(r'<td\b.*?</td>',tr,re.S)]
        if len(urls)!=1 or len(cells)!=3 or not cells[0] or urls[0] in records:
            raise ValueError('Неоднозначная запись об изменении')
        records[urls[0]] = cells[0]+' · '+(cells[1] or 'ИУС не указан')
    if (not records) != ('Документы не найдены' in changes):
        raise ValueError('Сверь таблицу изменений вручную')
    if changes.count('ИУС') not in (0, sum('ИУС не указан' not in x for x in records.values()),
                                     2*sum('ИУС не указан' not in x for x in records.values())):
        raise ValueError('Не все ИУС распознаны')
    amendments = sorted(records.values())
    return dict(status=status[1],effective=iso(effective) if effective!='-' else '',
                note=note,replacement=replacement,rf=rf,amendments=amendments,
                sources={HOST+path:label for path,label in records.items()},
                partial=part('Обозначение заменяющего в части','На территории РФ пользоваться' if rec else 'Отменен в части'),
                withdrawn='-' if rec else part('Отменен в части','На территории РФ пользоваться'),
                supersedes=part('Обозначение заменяемого(ых)','Обозначение заменяющего '))


def download(name,url):
    if not url:
        found = {path for candidate,path in links(search(name)) if key(candidate)==key(name)}
        if len(found)!=1:
            raise ValueError('Нет единственной точной карточки')
        url=HOST+found.pop()
    if not url.startswith(HOST+'/'):
        raise ValueError('Источник вне портала')
    card = parse(name,fetch(url[len(HOST):]))
    return dict(url=url,checked=date.today().isoformat(),**card)


def write_json(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=path.parent,delete=False) as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,sort_keys=True)
        f.write('\n')
    os.replace(f.name,path)


def compare(old, new):
    return {k:[old.get(k),new.get(k)] for k in sorted(old.keys() | new.keys())
            if k not in ('checked','url') and old.get(k)!=new.get(k)}


def inspect_cards(docs, cards, baseline, state, today, refresh=(), getter=download):
    """Preserve the last observation on failure. Never promote it to the reviewed baseline."""
    cache = state.setdefault('observations',{})
    errors = state.setdefault('errors',{})
    attempts = state.setdefault('attempts',{})
    def lookup(name):
        prev = cache.get(name) or baseline.get(name,{})
        try:
            return getter(name, prev.get('url','')),None
        except (ValueError,OSError,HTTPException) as err:
            return None,type(err).__name__+' '+str(err)[:160]
    with ThreadPoolExecutor(4) as pool:
        for name,(value,error) in zip(refresh,pool.map(lookup,refresh)):
            attempts[name]=today.isoformat()
            if error is not None:
                errors[name]=error
            else:
                errors.pop(name,None)
                cache[name]=value
    rows = []
    for name in docs:
        base=baseline.get(name,{})
        row=cache.get(name,{})
        if row.get('checked','') < base.get('checked',''):
            row=base
        changes=compare(base,row) if row else {}
        alerts=[]
        if name in errors:
            alerts.append('Сбой проверки')
        if not row:
            alerts.append('Нет подтверждения')
        else:
            age=(today-date.fromisoformat(row['checked'])).days
            if age<0 or age>=7:
                alerts.append('Проверь дату или обнови')
            if changes:
                alerts.append('Изменение' if base else 'Новая карточка')
            if row['effective'] > today.isoformat() and row['status']!='Принят':
                alerts.append('Будущая дата введения, проверь условия')
            if row['status']=='Принят':
                alerts.append('Сверь переход и досрочное применение')
            elif row['status'] not in ('Действует','Действует только в РФ'):
                alerts.append('Проверь замену или прекращение')
            if row['effective'] and row['effective']<=today.isoformat() and row['status']=='Принят':
                alerts.append('Дата введения наступила, перепроверь статус')
            if row['partial']!='-' or row['withdrawn']!='-':
                alerts.append('Частичное изменение применимости')
            if row['rf']!='-' or row['replacement']!='-':
                alerts.append('Сверь применение в РФ и замену')
        rows.append(dict(name=name,card=row,alerts=alerts,changes=changes,error=errors.get(name),
                         rules=[k for k,v in cards.items() if v['standard']==name]))
    return rows


def due(docs, baseline, state, today, limit):
    """Prioritise never attempted and stale entries. Retry errors no more than daily."""
    queue=[]
    for name in docs:
        verified=max(baseline.get(name,{}).get('checked',''),
                     state.get('observations',{}).get(name,{}).get('checked',''))
        attempted=state.get('attempts',{}).get(name,'')
        last=max(verified,attempted)
        interval=1 if name in state.get('errors',{}) else 7
        if not last or not 0 <= (today-date.fromisoformat(last)).days < interval:
            queue.append((last,name))
    return [n for _,n in sorted(queue)[:limit]]


def claims(text, item):
    """Only explicit claims. A historical reference alone is not a contradiction."""
    card=item['card']
    if not card:
        return
    m=re.search(re.escape(item['name'])+r'(?:\]\([^)]*\))?\s*(?:[|—:-]\s*)?'
                r'(действует|отмен[её]н|замен[её]н|утратил силу в РФ|принят|введ[её]н в действие|'
                r'вступает в силу|вводится в действие)\b',text,re.I)
    if not m:
        return
    label=m[1].casefold().replace('ё','е')
    status=card['status'].casefold().replace('ё','е')
    if label in ('введен в действие','вступает в силу','вводится в действие'):
        d=re.match(r'\s*(?:с\s+)?(\d{2}\.\d{2}\.\d{4})',text[m.end(1):])
        if d and card['effective']:
            expected=date.fromisoformat(card['effective']).strftime('%d.%m.%Y')
            if d[1]!=expected:
                yield 'Проверь дату введения, в карточке '+expected
    elif label!=status and not (label=='действует' and status=='действует только в рф'):
        yield 'Сверь утверждение со статусом «'+card['status']+'»'
    elif label=='действует' and ('без исключений' in text.lower() or 'в полном объёме' in text.lower()):
        if card['partial']!='-' or card['withdrawn']!='-':
            yield 'В карточке есть частичное ограничение'


def impact(rows):
    # Index explicit edition references once, including places without clause cards.
    issues=[]
    index = {key(r['name']):r for r in rows}
    pattern = re.compile(r'(?:ГОСТ (?:Р )?(?:(?:МЭК|IEC) )?|Р )\d+(?:[.-]\d+)*[-–—]\d{2,4}\b')
    for file in [ROOT/'SKILL.md',*sorted(REF.glob('*.md'))]:
        for i,line in enumerate(file.read_text(encoding='utf8').splitlines(),1):
            for name in set(pattern.findall(line)):
                item = index.get(key(name))
                if item is not None:
                    item.setdefault('mentions',[]).append(f'{file.name}:{i}')
                    for msg in claims(line,item):
                        issues.append(dict(file=file.name,line=i,message=name+' · '+msg,
                                           source=item['card']['url'],checked=item['card']['checked']))
    return issues


def run(store,mode,names=(),limit=4):
    import conflicts
    import handbook
    from norms import audit
    docs,cards=database()
    baseline=json.loads((REF/'official.json').read_text(encoding='utf8'))
    if baseline.keys()-docs.keys():
        raise ValueError('Неизвестные обозначения в official.json')
    statefile=store/'state.json'
    state=json.loads(statefile.read_text(encoding='utf8')) if statefile.exists() else {}
    today=date.today()
    if mode=='all':
        refresh=list(docs)
    elif mode=='auto':
        refresh=due(docs,baseline,state,today,limit)
    else:
        refresh=list(dict.fromkeys(names))
    if set(refresh)-docs.keys():
        raise ValueError('Укажи полное обозначение из catalog.csv')
    rows=inspect_cards(docs,cards,baseline,state,today,refresh)
    if refresh:
        write_json(statefile,state)
    issues=impact(rows)+conflicts.scan()
    for message in audit(docs):
        issues.append(dict(file='catalog.csv',line=0,message=message))
    text=(ROOT/'SKILL.md').read_text(encoding='utf8')
    if handbook.sync(text)!=text:
        issues.append(dict(file='SKILL.md',line=0,message='Встроенный справочник разошёлся с источниками'))
    counts=dict(total=len(rows), attempted=len(refresh),
                succeeded=sum(not r['error'] and r['name'] in refresh for r in rows),known=sum(bool(r['card']) for r in rows),
                errors=sum(bool(r['error']) for r in rows),changes=sum(bool(r['changes']) for r in rows),
                conflicts=len(issues),review=sum(bool(r['alerts']) for r in rows))
    report=dict(date=str(today),counts=counts,conflicts=issues,standards=rows)
    write_json(store/'report.json',report)
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    modes=cli.add_mutually_exclusive_group()
    modes.add_argument('--auto',action='store_true',help='Следующая группа для плановой сверки')
    modes.add_argument('--all',action='store_true',help='Повторить запросы для всего каталога')
    modes.add_argument('--standard',action='append',help='Проверить сейчас по полному обозначению')
    cli.add_argument('--limit',type=int,default=4)
    cli.add_argument('--store',type=Path,default=Path.home()/'.cache'/'eskd-schematics'/'rf')
    cli.add_argument('--strict',action='store_true',help='Код 1 при любом вопросе для проверки')
    args=cli.parse_args()
    if args.limit<1:
        cli.error('Нужен положительный лимит')
    mode='auto' if args.auto else 'all' if args.all else 'local'
    try:
        report=run(args.store,mode,args.standard or (),args.limit)
    except (OSError,ValueError,KeyError,TypeError) as err:
        cli.error(str(err))
    print(report['counts'],args.store/'report.json')
    for problem in report['conflicts'][:10]:
        print(problem['file'],problem['line'],problem['message'])
    for row in report['standards']:
        if row['changes'] or row['error'] or row['name'] in (args.standard or ()):
            print(row['name'],row['card'].get('status','?'),', '.join(row['alerts']),
                  ', '.join(row['changes']),row.get('error') or '')
    result=report['counts']
    return int(bool(result['changes'] or result['conflicts'] or
                    (args.strict and result['review']) or
                    any(r['error'] and (args.all or args.auto or r['name'] in (args.standard or ()))
                        for r in report['standards'])))


if __name__=='__main__':
    raise SystemExit(main())
