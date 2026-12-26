"""Read-only public Rosstandart metadata. No project input or external dependencies."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
import argparse
import html
from http.client import HTTPException, IncompleteRead, RemoteDisconnected
import json
import os
import re
import tempfile

from norms import ROOT, REF, database

HOST = 'https://protect.gost.ru'
CARD = r'/(?:gost|rst)/details/[a-fA-F0-9-]{36}'
STATUS = {'Действует только в РФ', 'Действует', 'Принят', 'Заменен', 'Отменен',
          'Срок действия истек', 'Утратил силу в РФ'}


class LocalRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(HOST+'/'):
            raise ValueError('Неожиданный адрес портала')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(path):
    if not (re.fullmatch(CARD, path) or re.fullmatch(r'/(?:gost|rst)/[?]search=[0-9A-Z.%-]+', path)):
        raise ValueError('Недопустимый путь')
    for attempt in range(2):
        try:
            with build_opener(LocalRedirect()).open(HOST+path, timeout=15) as response:
                raw = response.read(4000001)
                if len(raw)>4000000:
                    raise ValueError('Ответ слишком большой')
                return raw.decode('utf-8')
        except HTTPError as exc:
            # GET only. Do not retry a refusal, an explicit cooldown, or a parser failure.
            exc.close()
            if attempt or exc.code not in (502,503,504) or (exc.headers and exc.headers.get("Retry-After")):
                raise
        except (URLError, TimeoutError, ConnectionResetError, IncompleteRead, RemoteDisconnected) as exc:
            why = getattr(exc, 'reason', exc)
            if attempt or not (isinstance(why, (TimeoutError, ConnectionResetError, IncompleteRead, RemoteDisconnected))
                               or re.fullmatch(r'Tunnel connection failed: (502|503|504) [^\r\n]+', str(why))):
                raise


def _visible(data):
    return re.sub(r'(?is)<!--.*?-->|<(script|style)\b.*?</\1>', ' ', data)


def plain(data):
    return ' '.join(html.unescape(re.sub('<[^>]*>',' ',_visible(data))).split())


def key(s):
    return re.sub(r'\s+','',s.upper().replace('–','-').replace('—','-'))


def links(data):
    return {(plain(label),path) for path,label in
            re.findall(r'<a\b[^>]*href="('+CARD+r')"[^>]*>(.*?)</a>',_visible(data),re.S)}


def search(name):
    return fetch(('/rst/?search=' if name.startswith('Р ') else '/gost/?search=')+quote(name.split()[-1],safe=''))


def iso(value):
    return datetime.strptime(value,'%d.%m.%Y').date().isoformat()


def _amendments(name, data, changes):
    """Use table rows as the source, then reconcile the mobile copies by URL."""
    panel = data.split('data-tab-panel="changes"', 1)[-1].split('data-tab-panel="viewer"', 1)[0]
    panel = _visible(panel)
    rows = re.findall(r'<tr\b[^>]*>.*?</tr>', panel, re.S)
    path_re = r'href=["\'](/(?:gost|rst)/changesdetails/[a-fA-F0-9-]{36})["\']'
    records = {}
    issues = []
    for row in rows:
        if '<td' not in row:
            continue
        urls = re.findall(path_re, row)
        cells = [plain(x) for x in re.findall(r'<td\b.*?</td>', row, re.S)]
        if len(urls) != 1 or len(cells) != 3 or urls[0] in records:
            raise ValueError('Неоднозначная запись об изменении')
        label, issue, _ = cells
        match = re.fullmatch(r'(?:Поправка|Изменение №\s*\d+)(?: к (.+))?', label)
        if not match or (match[1] and key(match[1]) != key(name)):
            raise ValueError('Неверное обозначение изменения')
        if issue and not re.fullmatch(r'ИУС\s*\d{1,2}[-–/](?:\d{2}|\d{4})', issue):
            raise ValueError('Неизвестная запись ИУС')
        if issue:
            issues.append(issue)
        records[urls[0]] = label + ' · ' + (issue or 'ИУС не указан')

    if (not records) != ('Документы не найдены' in changes):
        raise ValueError('Сверь таблицу изменений вручную')
    # A missing desktop row must not be hidden by a second, mobile representation.
    mobile = re.sub(r'<tr\b[^>]*>.*?</tr>', '', panel, flags=re.S)
    copies = re.findall(r'<a\b[^>]*?' + path_re + r'[^>]*>(.*?)</a>(.*?)(?=<a\b|$)', mobile, re.S)
    if copies and (len(copies) != len(records) or {p for p, _, _ in copies} != records.keys()):
        raise ValueError('Разные списки изменений на странице')
    for path, label, rest in copies:
        issue = re.match(r'ИУС\s*\d{1,2}[-–/](?:\d{4}|\d{2})\b', plain(rest))
        if plain(label) + ' · ' + (issue[0] if issue else 'ИУС не указан') != records[path]:
            raise ValueError('Не совпадают подписи или номера ИУС')
    repeats = 2 if copies else 1
    if (changes.count('ИУС') != repeats * len(issues)
            or len(re.findall(r'Поправка|Изменение', changes)) != repeats * len(records)
            or panel.count('changesdetails/') != repeats * len(records)):
        raise ValueError('Не все изменения или ИУС распознаны')
    return {HOST + path: label for path, label in records.items()}


def parse(name, data):
    text = plain(data)
    if 'Библиография' not in text or 'Просмотр документа' not in text:
        raise ValueError('Нет разделов карточки')
    _, body = text.split('Библиография', 1)
    badges = re.findall(r'<!--\s*Бейдж статуса\s*-->(.*?)</div>',data,re.S)
    if (len(badges) != 1 or body.count('Дата принятия в МГС') != 1
            or body.count('Основные сведения Обозначение ') != 1):
        raise ValueError('Не найдены разделы официальной карточки')
    status = plain(badges[0])
    if status not in STATUS:
        raise ValueError('Неизвестный статус')
    def part(left,right):
        if left not in body or right not in body.split(left,1)[1]:
            raise ValueError('Не найдено поле '+left)
        value = body.split(left,1)[1].split(right,1)[0].strip()
        if not value:
            raise ValueError('Пустое поле '+left)
        return value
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
    changes = part('Дата принятия в МГС', 'Просмотр документа')
    sources = _amendments(name, data, changes)
    return dict(status=status,effective=iso(effective) if effective!='-' else '',
                note=note,replacement=replacement,rf=rf,amendments=sorted(sources.values()),
                sources=sources,
                partial=part('Обозначение заменяющего в части','На территории РФ пользоваться' if rec else 'Отменен в части'),
                withdrawn='-' if rec else part('Отменен в части','На территории РФ пользоваться'),
                supersedes=part('Обозначение заменяемого(ых)','Обозначение заменяющего '))


# Keep parts such as 60027-1 and 60617-DB-12M intact when removing the year.
EDITION = re.compile(r'\b(?:ГОСТ (?:Р )?(?:(?:МЭК|IEC) )?|Р )'
                     r'(\d[\d.A-ZА-Я-]*)[-–—](\d{4}|\d{2})\b(?![-–—]\w)')


def family(name):
    match = EDITION.fullmatch(name)
    if not match:
        raise ValueError('Не распознано обозначение '+name)
    prefix = 'Р' if name.startswith('Р ') else ('ГОСТ IEC' if ' МЭК ' in name or ' IEC ' in name else 'ГОСТ')
    return prefix+' '+match[1]


def _year(name):
    year = EDITION.fullmatch(name)[2]
    return int(year) + (1900 if len(year) == 2 else 0)


class NoResults(ValueError):
    """The portal explicitly reported zero matches for this exact query."""


def _confirmed_empty(data, query, text):
    # A card also uses "Документы не найдены" for an empty list of amendments.
    # Require the full search UI, the echoed term and all three zero counts.
    number = query.split()[-1]
    form = '/rst' if query.startswith('Р ') else '/gost'
    visible = _visible(data)
    forms = re.findall(r'<form\b[^>]*\bid="searchForm"[^>]*>.*?</form>', visible, re.S)
    if len(forms) != 1 or not re.search(r'<form\b[^>]*\baction="'+form+r'/?"', forms[0]):
        return False
    fields = re.findall(r'<input\b[^>]*\bname="search"[^>]*>', forms[0])
    if len(fields) != 1 or not re.search(r'\bvalue="'+re.escape(number)+r'"', fields[0]):
        return False
    if re.search(r'/(?:gost|rst)/details/', visible, re.I):
        return False
    summary = 'Результаты поиска по всей базе Найдено: '
    tail = '« '+number+' » — найдено 0 по всей базе Стр. 1 из 1 • Всего: 0 Документы не найдены'
    return (text.count(summary) == 1 and summary+'0 ' in text and text.count(tail) == 1
            and text.count('по всей базе Стр.') == 1 and text.index(summary) < text.index(tail))


def _search_results(query):
    """Fail closed on omitted, ambiguous or paginated results."""
    data = search(query)
    text = plain(data)
    counts = re.findall(r'«\s*([^»]+?)\s*»\s*— найдено (\d+) по всей базе Стр\. 1 из (\d+)', text)
    pairs = links(data)
    if (len(counts) != 1 or counts[0][0] != query.split()[-1] or counts[0][2] != '1'
            or int(counts[0][1]) != len(pairs)
            or len({key(label) for label,_ in pairs}) != len(pairs)
            or len({url for _,url in pairs}) != len(pairs)):
        raise ValueError('Неполная или неоднозначная выдача Росстандарта')
    if not pairs:
        if _confirmed_empty(data, query, text):
            raise NoResults('Портал вернул 0 результатов')
        raise ValueError('Не подтверждена пустая выдача Росстандарта')
    return {label:HOST+path for label, path in sorted(pairs)}


def _discover(families, state, today):
    """Record search evidence separately. A list entry is never a verified card."""
    history = state.setdefault('families', {})
    def lookup(query):
        try:
            results = _search_results(query)
            found = {name:url for name,url in results.items()
                     if EDITION.fullmatch(name) and family(name) == query}
            if not found:
                raise ValueError('Нет результатов по номеру без года')
            return dict(results=found, checked=today.isoformat())
        except NoResults:
            return dict(empty=True)
        except (ValueError,OSError,HTTPException) as err:
            return dict(error=type(err).__name__+' '+str(err)[:160])

    with ThreadPoolExecutor(3) as pool:
        for query, answer in zip(families, pool.map(lookup, families)):
            # Keep the last nonempty result and its original date, including unreviewed candidates.
            # Store a negative observation separately for older readers of state.json.
            if answer.get('empty'):
                state.setdefault('empty_results', {})[query] = today.isoformat()
                last = history.pop(query, {})
                if last.get('results'):
                    last.pop('error', None)
                    history[query] = dict(last, attempted=today.isoformat())
                continue
            if 'error' in answer:
                answer = {**history.get(query, {}), **answer}
            else:
                state.get('empty_results', {}).pop(query, None)
            history[query] = dict(answer, attempted=today.isoformat())


def _empty_stamp(state, query, last=None):
    """Disregard an old negative when another client has since found a result."""
    stamp = state.get('empty_results', {}).get(query)
    return stamp if stamp and (not last or stamp >= last) else None


def _attach_discoveries(rows, state, today):
    known = {key(r['name']) for r in rows}
    newest = {}
    for row in rows:
        name = row['name']
        group = family(name)
        newest[group] = max(newest.get(group, 0), _year(name))
    for row in rows:
        name, card = row['name'], row['card']
        group = family(name)
        record = state.get('families', {}).get(group, {})
        empty = _empty_stamp(state, group, record.get('checked'))
        row['search'] = dict(query=group, checked=record.get('checked'),
                             attempted=record.get('attempted') or empty, error=record.get('error'))
        if empty:
            row['search']['empty'] = empty
            row['alerts'].append('По номеру без года найдено 0 результатов · '+empty)
            if _expired(empty, today):
                row['alerts'].append('Повтори поиск по номеру без года')
        if record.get('error'):
            row['alerts'].append('Сбой поиска новых редакций')
        if record.get('checked') and _expired(record['checked'], today):
            row['alerts'].append('Обнови поиск новых редакций')
        candidates = {}
        for label, url in record.get('results', {}).items():
            if family(label) != group:
                raise ValueError('Чужая выдача в кэше '+group)
            if key(label) not in known and _year(label) >= newest[group]:
                candidates[label] = dict(url=url, source='search')
        for field in ('replacement','rf','partial'):
            for match in EDITION.finditer(card.get(field, '')):
                target = match[0]
                if key(target) not in known and _year(target) >= newest.get(family(target), 0):
                    candidates.setdefault(target, dict(url=None, source=field))
        row['candidates'] = candidates
        if candidates:
            row['alerts'].append('Сверь редакции вне каталога: '+', '.join(sorted(candidates)))


def download(name,url):
    if not url:
        found = [addr for candidate,addr in _search_results(name).items() if key(candidate)==key(name)]
        if len(found)!=1:
            raise ValueError('Нет единственной точной карточки')
        url=found[0]
    if not re.fullmatch(re.escape(HOST)+CARD,url):
        raise ValueError('Источник вне каталога портала')
    card = parse(name,fetch(url[len(HOST):]))
    return dict(url=url,checked=date.today().isoformat(),**card)


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile('w', encoding='utf8', dir=path.parent, delete=False)
    try:
        with f:
            json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


@contextmanager
def locked_store(store):
    """Keep the lock inode in place. The OS releases the lock even after a crash."""
    store.mkdir(parents=True, exist_ok=True)
    with (store / '.standardwatch.lock').open('a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            raise OSError('Каталог монитора занят или блокировка недоступна: '+str(store)) from err
        yield


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('Повтор ключа в JSON: '+key)
        result[key] = value
    return result


def _read(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError('Ожидается объект JSON в '+str(path))
    return data


def _validate(card, name):
    """Reject corrupt observations before using them to plan requests or emit a report."""
    fields = ('checked','status','rf','note','replacement','supersedes','withdrawn','partial','url')
    if not isinstance(card, dict) or not all(isinstance(card.get(k), str) and card[k].strip() for k in fields):
        raise ValueError('Неполная карточка '+name)
    if (card['status'] not in STATUS
            or not re.fullmatch(re.escape(HOST)+CARD, card['url'])
            or not isinstance(card.get('sources'), dict)
            or not all(re.fullmatch(re.escape(HOST)+CARD.replace('/details/','/changesdetails/'), url)
                       and isinstance(label, str) for url,label in card['sources'].items())
            or sorted(card['sources'].values()) != card.get('amendments')):
        raise ValueError('Проверь ссылки и изменения '+name)
    for k in ('checked','effective'):
        if k == 'effective' and card.get(k) == '':
            continue
        if not isinstance(card.get(k), str) or date.fromisoformat(card[k]).isoformat() != card[k]:
            raise ValueError('Неверная дата '+name)


def _check_state(state, baseline):
    for k in ('observations','errors','attempts','families','empty_results'):
        if not isinstance(state.get(k, {}), dict):
            raise ValueError('Некорректный раздел кэша '+k)
    for collection in (baseline, state.get('observations', {})):
        for name, card in collection.items():
            _validate(card, name)
    for query, stamp in state.get('empty_results', {}).items():
        if (not isinstance(stamp, str) or date.fromisoformat(stamp).isoformat() != stamp or
                not (EDITION.fullmatch(query) or EDITION.fullmatch(query+'-2000'))):
            raise ValueError('Некорректная запись пустого ответа портала')
    for attempted in state.get('attempts', {}).values():
        date.fromisoformat(attempted)
    for err in state.get('errors', {}).values():
        if not isinstance(err, str) or not err:
            raise ValueError('Некорректное описание ошибки кэша')
    for query, record in state.get('families', {}).items():
        if not isinstance(record, dict) or not isinstance(record.get('results', {}), dict):
            raise ValueError('Некорректная запись поиска редакций')
        if 'error' in record and (not isinstance(record['error'], str) or not record['error']):
            raise ValueError('Некорректное описание ошибки поиска '+query)
        if not record.get('results') and not record.get('error'):
            raise ValueError('Нет ни данных, ни сведений о сбое поиска '+query)
        if ('results' in record and not record.get('checked')) or not record.get('attempted'):
            raise ValueError('Нет даты поиска редакций '+query)
        for field in ('checked', 'attempted'):
            if field in record:
                date.fromisoformat(record[field])
        for name, url in record.get('results', {}).items():
            if family(name) != query or not re.fullmatch(re.escape(HOST)+CARD, url):
                raise ValueError('Проверь адрес найденной редакции')


def compare(old, new):
    return {k:[old.get(k),new.get(k)] for k in sorted(old.keys() | new.keys())
            if k not in ('checked','url') and old.get(k)!=new.get(k)}


def inspect_cards(docs, cards, baseline, state, today, refresh=(), getter=None):
    """Preserve the last observation on failure. Never promote it to the reviewed baseline."""
    docs = list(docs)
    refresh = list(dict.fromkeys(refresh))
    cache = state.setdefault('observations',{})
    errors = state.setdefault('errors',{})
    attempts = state.setdefault('attempts',{})
    def lookup(name):
        prev = _current(name, baseline, state)
        try:
            value = (getter or download)(name, prev.get('url',''))
            if getter is None:
                _validate(value, name)
            return value, None
        except NoResults:
            return None, None
        except (ValueError,OSError,HTTPException) as err:
            return None,type(err).__name__+' '+str(err)[:160]
    with ThreadPoolExecutor(4) as pool:
        for name,(value,error) in zip(refresh,pool.map(lookup,refresh)):
            attempts[name]=today.isoformat()
            if error is not None:
                errors[name]=error
            elif value is None:
                errors.pop(name, None)
                state.setdefault('empty_results', {})[name] = today.isoformat()
            else:
                state.get('empty_results', {}).pop(name, None)
                errors.pop(name,None)
                cache[name]=value
    rows = []
    later = _later_editions(docs, baseline, state)
    for name in docs:
        base=baseline.get(name,{})
        row = _current(name, baseline, state)
        changes=compare(base,row) if row else {}
        alerts=[]
        crossed = _crossed(row, baseline, state, today, later.get(name))
        empty = _empty_stamp(state, name, row.get('checked'))
        if empty:
            alerts.append('По точному обозначению найдено 0 результатов · '+empty)
        if name in errors:
            alerts.append('Сбой проверки')
        if not row:
            alerts.append('Нет подтверждения')
        else:
            if _expired(row['checked'], today):
                alerts.append('Проверь дату или обнови')
            if later.get(name) and row['rf'] == row['replacement'] == '-':
                alerts.append('Сверь применимость редакции с тем же номером без прямой ссылки: '+later[name])
            if crossed:
                alerts.append('После последней сверки наступила дата введения этой или связанной редакции')
            if not row['effective']:
                alerts.append('Дата введения не указана')
            if any(label.endswith('ИУС не указан') for label in row['amendments']):
                alerts.append('В карточке есть запись без номера ИУС')
            if changes:
                alerts.append('Изменение' if base else 'Новая карточка')
            if row['effective'] > today.isoformat() and row['status']!='Принят':
                alerts.append('Будущая дата введения, проверь условия')
            if row['note'] != '-' and row['status'] != 'Принят':
                alerts.append('Сверь примечание к сроку действия')
            if row['status']=='Принят':
                alerts.append('Сверь переход и досрочное применение')
            elif row['status'] not in ('Действует','Действует только в РФ'):
                alerts.append('Проверь замену или прекращение')
            if _overdue(row, today):
                alerts.append('Дата введения наступила, перепроверь статус')
            if row['partial']!='-' or row['withdrawn']!='-':
                alerts.append('Частичное изменение применимости')
            if row['rf']!='-' or row['replacement']!='-':
                alerts.append('Сверь применение в РФ и замену')
        rows.append(dict(name=name,card=row,attempted=state.get("attempts",{}).get(name),
                         alerts=alerts,changes=changes,error=errors.get(name),
                         later=later.get(name), transition_due=crossed or _overdue(row, today),
                         rules=[k for k,v in cards.items() if v['standard']==name]))
        if empty:
            rows[-1]['empty'] = empty
    # Evidence in a successor's "supersedes" field is useful but is not a card of its predecessor.
    missing = {key(r['name']): r for r in rows if not r['card']}
    for source in rows:
        for m in EDITION.finditer(source['card'].get('supersedes', '')):
            old = missing.get(key(m[0]))
            if old is not None:
                c = source['card']
                old.setdefault('indirect', {})[source['name']] = {
                    k:c.get(k) for k in ('url','checked','status','effective','supersedes')}
    return rows


def _overdue(card, today):
    return card.get('status') == 'Принят' and bool(card.get('effective')) and card['effective'] <= today.isoformat()


def _expired(stamp, today, interval=7):
    return not stamp or not 0 <= (today-date.fromisoformat(stamp)).days < interval


def _current(name, baseline, state):
    base = baseline.get(name, {})
    observed = state.get('observations', {}).get(name, {})
    return base if base.get('checked','') > observed.get('checked','') else observed


def _later_editions(docs, baseline, state):
    # The portal can publish a national edition before adding the cross-reference.
    current = {}
    groups = {}
    for name in docs:
        if not EDITION.fullmatch(name):
            continue
        row = _current(name, baseline, state)
        if row.get('status') in ('Действует', 'Действует только в РФ', 'Принят'):
            group = family(name)
            groups[name] = group
            if group not in current or _year(current[group]) < _year(name):
                current[group] = name
    return {name:current[g] for name,g in groups.items() if _year(current[g]) > _year(name)}


def _crossed(card, baseline, state, today, later=None):
    """The preset validity window ends early at a known date of entry into force."""
    if not card:
        return False
    dates = [card.get('effective','')]
    if later:
        dates.append(_current(later, baseline, state).get('effective',''))
    for field in ('replacement','rf','partial'):
        for target in EDITION.finditer(card[field]):
            other = _current(target[0], baseline, state)
            dates.append(other.get('effective',''))
    return any(card['checked'] < day <= today.isoformat() for day in dates)


def due(docs, baseline, state, today, limit):
    """Prioritise transitions before the ordinary age queue. Retry errors daily."""
    docs = list(docs)
    queue = []
    later = _later_editions(docs, baseline, state)
    for name in docs:
        card = _current(name, baseline, state)
        checked = card.get('checked','')
        attempted = state.get('attempts',{}).get(name,'')
        failed = name in state.get('errors',{})
        if failed and not _expired(attempted, today, 1):
            continue
        crossed = _crossed(card, baseline, state, today, later.get(name))
        empty = _empty_stamp(state, name, checked)
        last_observation = empty or checked
        if failed or crossed or _expired(last_observation, today, 1 if _overdue(card, today) else 7):
            last = attempted if failed else last_observation
            # With equal observation dates keep both editions together and check the new one first.
            priority = crossed and not failed and EDITION.fullmatch(name)
            group, year = (family(name), -_year(name)) if priority else (name, 0)
            queue.append((not priority, last if last <= today.isoformat() else '', group, year, name))
    return [item[-1] for item in sorted(queue)[:limit]]


def _search_plan(docs, refresh, state, today, mode, limit):
    selected = list(dict.fromkeys(family(name) for name in refresh))
    if mode != 'auto':
        return selected
    def due_search(query):
        info = state.get('families', {}).get(query, {})
        if info.get('error'):
            return _expired(info.get('attempted'), today, 1)
        return _expired(_empty_stamp(state, query, info.get('checked')) or info.get('checked'), today)
    scheduled = [query for query in selected if due_search(query)]
    # Use free slots for independent lookups, even when every card is up to date.
    waiting = sorted((state.get('families',{}).get(q,{}).get('attempted',''), q)
                     for q in set(map(family,docs)) - set(selected) if due_search(q))
    return scheduled + [q for _,q in waiting[:max(0,limit-len(refresh))]]


def _cited(text):
    """Split a line at edition boundaries, preserving repeated citations."""
    text = re.sub(r'\[([^][]+)\]\([^)]*\)', r'\1', text)
    text = ' '.join(text.translate(str.maketrans('‐‑–—−', '-----')).split())
    text = text.replace('**', '').replace('__', '').replace('`', '')
    matches = list(EDITION.finditer(text))
    for i, match in enumerate(matches):
        end = matches[i+1].start() if i+1 < len(matches) else len(text)
        phrase = text[match.end():end].strip().lstrip('|-:, ').lower().replace('ё','е')
        # A partial restriction or early-use condition in another sentence
        # must not be attributed to this standard. Do not split dates at dots.
        sentence = re.split(r'[!;]|\.(?![0-9])(?=\s|$)', phrase, 1)[0]
        yield match[0], '' if '?' in sentence else sentence


def _claim(phrase, card):
    status = card['status'].casefold().replace('ё','е')
    label = re.match(r'(действует только в рф|действует|отменен|заменен|утратил силу в рф|'
                     r'срок действия истек|принят|не действует)\b',phrase)
    if label:
        state = label[1]
        if state == 'действует' and re.match(r'действует с \d', phrase):
            pass  # May describe a future effective date, checked independently below.
        elif state == 'не действует':
            if status.startswith('действует'):
                yield 'Сверь утверждение со статусом «'+card['status']+'»'
        elif state != status and not (state == 'действует' and status == 'действует только в рф'):
            yield 'Сверь утверждение со статусом «'+card['status']+'»'
        elif state.startswith('действует') and re.search(r'без исключений|в полном объеме',phrase):
            if card['partial'] != '-' or card['withdrawn'] != '-':
                yield 'В карточке есть частичное ограничение'
    d = re.match(r'(?:введен в действие|вступает в силу|вводится в действие|дата введения'
                 r'(?: в действие)?|действует с)\s*[:|-]?\s*(?:с\s+)?'
                 r'(\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})\b',phrase)
    if d:
        try:
            actual = datetime.strptime(d[1],'%d.%m.%Y').date() if '.' in d[1] else date.fromisoformat(d[1])
        except ValueError:
            yield 'Неверная календарная дата введения '+d[1]
        else:
            if not card['effective']:
                yield 'Дата введения не подтверждена карточкой'
            elif actual.isoformat() != card['effective']:
                yield 'Проверь дату введения, в карточке '+date.fromisoformat(card['effective']).strftime('%d.%m.%Y')
    if 'с правом досрочного применения' in card.get('note','').lower() and re.fullmatch(
            r'(?:принят )?(?:без права досрочного применения|досрочное применение (?:запрещено|'
            r'не допускается|не разрешено)|нельзя применять досрочно)', phrase.strip(' |')):
        yield 'Сверь условие досрочного применения с карточкой и решением по изделию'


def claims(text, item):
    """Only explicit claims. A historical reference alone is not a contradiction."""
    if item['card']:
        for name, phrase in _cited(text):
            if key(name) == key(item['name']):
                yield from _claim(phrase, item['card'])


def impact(rows):
    # Index explicit edition references once, including places without clause cards.
    issues = []
    index = {key(r['name']): r for r in rows}
    guides = [p for p in (ROOT/'README.md', ROOT/'TOOLS.md') if p.is_file()]
    for file in [ROOT/'SKILL.md', *guides, *sorted(REF.glob('*.md'))]:
        for i,line in enumerate(file.read_text(encoding='utf8').splitlines(),1):
            if not ('ГОСТ' in line or 'Р ' in line or 'Р\u00a0' in line):
                continue
            seen = set()
            for name, phrase in _cited(line):
                item = index.get(key(name))
                if item is None:
                    continue
                if key(name) not in seen:
                    item.setdefault('mentions',[]).append(f'{file.name}:{i}')
                    seen.add(key(name))
                if not item['card']:
                    continue
                for msg in _claim(phrase, item['card']):
                    issues.append(dict(file=file.name,line=i,message=name+' · '+msg,
                                       source=item['card']['url'],checked=item['card']['checked']))
    return issues


def run(store,mode,names=(),limit=4):
    if limit < 1:
        raise ValueError('Нужен положительный лимит')
    store = Path(store)
    with locked_store(store):
        return _run(store, mode, names, limit)


def _run(store,mode,names,limit):
    import conflicts
    import handbook
    from norms import audit
    docs,cards=database()
    baseline = _read(REF/'official.json')
    if baseline.keys()-docs.keys():
        raise ValueError('Неизвестные обозначения в official.json')
    statefile=store/'state.json'
    state = _read(statefile) if statefile.exists() else {}
    _check_state(state, baseline)
    today=date.today()
    if mode=='all':
        refresh=list(docs)
    elif mode=='auto':
        refresh=due(docs,baseline,state,today,limit)
    else:
        refresh=list(dict.fromkeys(names))
    if set(refresh)-docs.keys():
        raise ValueError('Укажи полное обозначение из catalog.csv')
    searches = _search_plan(docs, refresh, state, today, mode, limit)
    rows=inspect_cards(docs,cards,baseline,state,today,refresh)
    if searches:
        _discover(searches, state, today)
    _attach_discoveries(rows, state, today)
    if refresh or searches:
        _check_state(state, baseline)
        write_json(statefile,state)
    issues=impact(rows)+conflicts.scan()
    for message in audit(docs):
        issues.append(dict(file='catalog.csv',line=0,message=message))
    text=(ROOT/'SKILL.md').read_text(encoding='utf8')
    if handbook.sync(text)!=text:
        issues.append(dict(file='SKILL.md',line=0,message='Встроенный справочник разошёлся с источниками'))
    counts=dict(total=len(rows), attempted=len(refresh), searches=len(searches),
                candidates=len({key(n) for row in rows for n in row['candidates']}),
                search_errors=len({r['search']['query'] for r in rows if r['search']['error']}),
                transition_due=sum(r['transition_due'] for r in rows),
                empty_cards=sum(bool(r.get('empty')) for r in rows),
                empty_searches=len({r['search']['query'] for r in rows if r['search'].get('empty')}),
                succeeded=sum(not r['error'] and not r.get('empty') and r['name'] in refresh for r in rows),
                known=sum(bool(r['card']) for r in rows),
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
        if (row['changes'] or row['error'] or row['candidates'] or row['search']['error']
                or row.get('empty') or row['search'].get('empty')
                or row['transition_due'] or (args.strict and row['alerts'])
                or row['name'] in (args.standard or ())):
            print(row['name'],row['card'].get('status','?'),', '.join(row['alerts']),
                  ', '.join(row['changes']),row.get('error') or '', row['search']['error'] or '')
    result=report['counts']
    return int(bool(result['changes'] or result['conflicts'] or result['candidates'] or
                    result['transition_due'] or (args.strict and result['review']) or
                    any((r['error'] or r['search']['error'] or r.get('empty') or r['search'].get('empty'))
                        and (args.all or args.auto or r['name'] in (args.standard or ()))
                        for r in report['standards'])))


if __name__=='__main__':
    raise SystemExit(main())
