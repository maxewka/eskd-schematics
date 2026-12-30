"""Offline clause cards. This checks traceability, never a standard's legal status."""
import argparse
from functools import lru_cache
import textrevisions
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / 'references'
KINDS = {'!':'правило редакции', '~':'рекомендация', '+':'допуск', '>':'отсылка'}


def snapshot():
    return json.loads((REF/'official.json').read_text(encoding='utf8'))


def snapshot_label(card):
    if not card:
        return 'РФ · карточка не подтверждена'
    labels=['РФ на '+card['checked'],card['status']]
    if card['status']=='Принят':
        labels.extend([card['effective'],card['note']])
    if card['partial']!='-' or card['withdrawn']!='-':
        labels.append('Сверь частичные ограничения')
    for k in ('rf','replacement'):
        if card[k]!='-':
            labels.append('Сверь '+card[k])
    if card.get('amendments'):
        labels.append(f"Записей об изменениях и поправках {len(card['amendments'])}. Сверь состав копии")
    labels.append(card['url'])
    return ' · '.join(labels)


def rows(name):
    with (REF/name).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def database():
    catalog = rows('catalog.csv')
    docs = {r['Обозначение']:r for r in catalog}
    index = json.loads((REF/'page-index.json').read_text(encoding='utf8'))
    if len(catalog) != len(docs) or set(index) != {k for k,v in docs.items() if v['Копия PDF']}:
        raise ValueError('Дубли или несовпадение каталога и индекса')
    cards = {}
    for r in rows('rules.csv'):
        key, doc = r['id'], r['standard']
        if (key in cards or r['kind'] not in KINDS or None in r or doc not in index
                or not all(v and v.strip() for v in r.values())
                or r['sha256'] != docs[doc]['SHA-256 PDF'] or r['sha256'] != index[doc]['sha256']
                or not all(1 <= int(p) <= index[doc]['pages'] for p in r['pages'].split())):
            raise ValueError('Проверь источник или поля '+key)
        cards[key] = r
    textrevisions.validate(cards)
    return docs, cards


def search_database():
    """Combine results for search only. Never assign a PDF hash to a print page."""
    import printed
    docs, cards = database()
    extra = printed.database()
    if set(cards) & set(extra) or any(row["standard"] not in docs for row in extra.values()):
        raise ValueError("Проверь редакцию или номер карточки по сканам")
    return docs, {**cards, **extra}


def payload(r, docs, official):
    doc = r["standard"]
    amended = textrevisions.for_clause(doc, r["clause"], r.get("sha256"))
    return dict(r, **({"revisions":amended} if amended else {}), source=r.get("source") or docs[doc]["Копия PDF"],
                copy_note=r.get("copy_note") or docs[doc]["Замечание"],
                rf_snapshot=official.get(doc), status="Применимость к изделию требует проверки",
                modality=KINDS[r["kind"]])


@lru_cache(maxsize=16384)
def norm(text):
    text = re.sub(r'[‐‑–—−]', '-', text.casefold().replace('ё', 'е'))
    return ' '.join(text.split())


# A number in an explanation, a neighbouring clause or even a file hash
# must never outrank the clause actually supported by a card.
_GOST = r'гост (?:р )?(?:(?:мэк|iec|исо|iso|cispr|сиспр) )?'
# A short number like 7.32 or 11 may also be a clause. Require the prefix
# or a year in that case. A part number in IEC 61000-4-3 is not a year.
_BODY = r'\d+(?:[.]\d+)*(?:-(?:\d+[a-z]?|db))*?'
_YEAR = r'-(?:\d{4}|\d{2})'
STANDARD = re.compile(
    r'(?<![\w.-])(?:'
    r'(?P<prefix>' + _GOST + r'|р |(?:мэк|iec|исо|iso|cispr|сиспр) )(?P<code>' + _BODY
    + r')(?P<year>' + _YEAR + r')?'
    + r'|(?P<number>' + _BODY + r')(?P<dated>' + _YEAR + r')'
    + r'|(?P<short>\d+\.\d{3}|\d{4,5})'
    + r')(?![\w.-])')


@lru_cache(maxsize=1024)
def _edition(designation):
    return STANDARD.fullmatch(norm(designation))


def matches_edition(source, designation):
    """Constrain edition, national prefix and series, including adoption of IEC."""
    edition = _edition(designation)
    if not edition:
        return False
    label = source['prefix']
    # Р 50-… is a recommendation with its own prefix. In a shorthand
    # like Р 2.109 the same letter instead stands for ГОСТ Р.
    code = source['code'] or source['number'] or source['short']
    if label and not label.startswith('гост ') and not (label == 'р ' and (code == '50' or code.startswith('50-'))):
        label = 'гост ' + label
    if label and label != edition['prefix']:
        return False
    year = source['year'] or source['dated']
    # A two-digit suffix may be a part of an undated IEC series, e.g.
    # 61000-4-11. Only accept that reading for the full part of this entry.
    if year and len(year) == 3 and code + year == edition['code']:
        return True
    return code == edition['code'] and (not year or year == edition['year'])


def split_reference(query):
    """Only at an edge. A range like пп. 5.3.27–29 may precede the edition."""
    for candidate in STANDARD.finditer(query):
        if candidate.start() and candidate.end() != len(query):
            continue
        if candidate.start() and not candidate['prefix']:
            lead = query[:candidate.start()].rstrip()
            if (not lead or re.search(r'(?:^|[\s,.])(?:п\.?\s*п?|пункт(?:ы|ов)?|поз(?:иция)?|табл(?:ица)?|разд(?:ел)?)\.?$', lead)
                    or (candidate['number'] and not re.fullmatch(r'\d+\.\d{3}|\d{4,5}(?:-\d+)*', candidate['number']))):
                continue
        return candidate, (query[:candidate.start()] + query[candidate.end():]).strip(' ,:')
    return None, query


CLAUSE = re.compile(r'(?:(?:п(?:ункт)?|разд(?:ел)?)\.?\s*)?((?:[а-я]\.)?\d+(?:\.\d+)*)')
TABLE = re.compile(r'табл(?:ица)?\.?\s*((?:[а-я]\.)?\d+(?:\.\d+)*[а-я]?)')


# Table entries can be nested (1.2) or have lettered variants (2а).
# Keep unnumbered tables distinct from clauses and from numbered tables.
_ROW = r'([0-9]+(?:\.[0-9]+)*)(?:\s*([а-я])\)?)?'
POSITION = re.compile(r'поз(?:иция)?\.?\s*'+_ROW)
ITEM = re.compile(r'(?:п(?:ункт)?|поз(?:иция)?|строк[аи]|граф[аыу])\.?\s*'+_ROW)
ANNEX = re.compile(r'прил(?:ожение)?\.?\s*(\d+|[а-я](?![а-я]))?(?:\s*,?\s*поз(?:иция)?\.?\s*'+_ROW+r')?')


def table_scope(query):
    """Keep numbered rows separate from clauses of the same standard."""
    found = TABLE.match(query)
    if found and (not query[found.end():] or query[found.end()] in ' ,:'):
        return 'табл.' + found[1], query[found.end():].lstrip(' ,:')
    return '', query


def by_reference(cards, query):
    """Return None for a topic search and an empty list for a missing reference."""
    source, query = split_reference(query)
    table, tail = table_scope(query)
    child = False
    if annex := ANNEX.fullmatch(query):
        table = 'прил.' + (annex[1] or '')
        clause = table
        if annex[2]:
            clause += f", поз.{annex[2]}{annex[3] or ''}"
            child = not annex[3]
    elif table:
        if not tail:
            clause = table
        elif item := ITEM.fullmatch(tail):
            clause = f"{table}, п.{item[1]}{item[2] or ''}"
            child = not item[2]
        else:
            return []
    elif pos := POSITION.fullmatch(query):
        clause = f"поз.{pos[1]}{pos[2] or ''}"
        child = not pos[2]
    elif number := CLAUSE.fullmatch(query):
        clause = number[1]
    elif source and not query:
        clause = None
    else:
        return None

    hits = []
    for row in cards.values():
        reference = norm(row['clause'])
        if clause and reference != clause:
            in_table = table and clause == table and reference.startswith((table+', п.', table+', поз.'))
            variant = child and reference.startswith(clause) and re.fullmatch('[а-я]', reference[len(clause):])
            if not (in_table or variant):
                continue
        if source and not matches_edition(source, row['standard']):
            continue
        hits.append(row)
    return hits


def at_locator(cards, locator):
    """Match the same exact location for a printed edition and an indexed PDF."""
    if not locator:
        return []
    kind, term = locator
    number = norm(term)
    if kind == 'clause':
        if number.startswith(('табл.', 'прил.', 'поз.')):
            return []
        return [r for r in cards.values() if norm(r['clause']) == number]
    prefix = {'table':'табл.', 'position':'поз.', 'annex':'прил. '}.get(kind)
    return (by_reference(cards, prefix + number) or []) if prefix else []


def clause_list(cards, query):
    """Explicit lists within one edition. Missing clauses must stay visible."""
    q = norm(query).rstrip(' .')
    source, q = split_reference(q)
    table, q = table_scope(q)
    prefix = re.match(r'^(?:п\.?\s*п\.?|пункты|пунктов)\s*(?=(?:[а-я]\.)?[0-9])', q)
    if not prefix:
        return None
    requests = []
    for expr in re.split(r'\s*[,;]\s*|\s+и\s+', q[prefix.end():]):
        m = re.fullmatch(r'((?:[а-я]\.)?[0-9]+(?:\.[0-9]+)*)(?:\s*-\s*((?:[а-я]\.)?[0-9]+(?:\.[0-9]+)*))?', expr)
        if not m:
            raise ValueError(f'Проверь запись перечня пунктов около {expr!r}')
        left, right = m.groups()
        stem, _, first = left.rpartition('.')
        last = first
        if right:
            if '.' in right:
                parent, last = right.rsplit('.',1)
                if parent != stem:
                    raise ValueError('Границы диапазона должны относиться к одному подразделу')
            else:
                last = right
        if max(len(first),len(last))>6 or first.startswith('0') or last.startswith('0'):
            raise ValueError('Проверь номер пункта')
        low, high = int(first),int(last)
        if high < low or high-low+len(requests) >= 100:
            raise ValueError('Нужны возрастающие границы и не более ста пунктов в запросе')
        requests.extend((stem+'.' if stem else '') + str(n) for n in range(low,high+1))
    out, missing = [], []
    for number in dict.fromkeys(requests):
        key = ((source[0]+', ') if source else '') + ((table+', ') if table else '') + f'п. {number}'
        group = by_reference(cards,key)
        if group:
            out.extend(group)
        else:
            missing.append(key)
    return out, missing


def find(cards, query):
    q = norm(query).rstrip(' .')
    if not q:
        return []
    batch = clause_list(cards,q)
    if batch is not None:
        return batch[0]
    exact = by_reference(cards, q)
    if exact is not None:
        return exact
    q = {'земля':'земл','земли':'земл','зазоры':'просвет','штамп':'основная надпись',
         'разъемы':'разъем','исполнение':'исполнен','позиции':'позици',
         'жгуты':'жгут','кабели':'кабель','провода':'провод','монтажный чертеж':'мч',
         'электромонтажный чертеж':'мэ','схема подключения':'э5','схема соединений':'э4'}.get(q,q)
    def score(r):
        if norm(r['id']) == q:
            return 10
        if q in norm(r['subject']):
            return 7
        if q in norm(r['scope']).split():
            return 5
        fields = norm(' '.join(r[k] for k in ('id','standard','clause','scope','subject','rule','check')))
        if all(x in fields for x in q.split()):
            return 1
        return 0
    return sorted((r for r in cards.values() if score(r)), key=score, reverse=True)


def audit(docs):
    unknown = []
    for path in [ROOT/'SKILL.md', *sorted(REF.glob('*.md'))]:
        for n,line in enumerate(path.read_text(encoding='utf8').splitlines(),1):
            for name in re.findall(r'ГОСТ (?:Р )?(?:(?:МЭК|IEC|ИСО|ISO|CISPR|СИСПР) )?\d+(?:[.-]\d+)*[-–—]\d{2,4}\b',line):
                if name.replace('–','-').replace('—','-') not in docs:
                    unknown.append(f'{path.name}:{n} {name}')
    return unknown


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('query',nargs='*')
    cli.add_argument('--audit',action='store_true')
    cli.add_argument('--json',action='store_true')
    cli.add_argument('--limit',type=int,help='Для поиска по теме по умолчанию 5. Для пп. — вся выборка')
    args = cli.parse_args()
    try:
        docs,cards = search_database()
    except (ValueError, KeyError, OSError, csv.Error) as exc:
        cli.error(str(exc))
    if args.audit:
        issues = audit(docs)
        print(f'Реестр {len(docs)}, карточек {len(cards)}, редакций с карточками '
              f'{len({r["standard"] for r in cards.values()})}, неизвестных ссылок {len(issues)}')
        for s in issues:
            print(s)
        raise SystemExit(int(bool(issues)))
    query = ' '.join(args.query).strip()
    if (args.limit is not None and args.limit < 1) or not query:
        cli.error('Нужны тема и положительный лимит')
    try:
        batch = clause_list(cards,query)
        all_hits, missing = batch if batch is not None else (find(cards,query), [])
    except ValueError as exc:
        cli.error(str(exc))
    limit = args.limit if args.limit else (len(all_hits) if batch is not None else 5)
    hits = all_hits[:limit]
    if missing:
        print('Нет карточек для '+', '.join(missing)+'. Сверь первоисточник.',file=sys.stderr)
    if len(all_hits)>limit:
        print(f'Показано {limit} из {len(all_hits)}. Увеличь --limit для полной выдачи.',file=sys.stderr)
    official=snapshot()
    if args.json:
        print(json.dumps([payload(r, docs, official) for r in hits],ensure_ascii=False,indent=2))
    else:
        print('Сверь применимость и изменения. Для поиска вне карточек используй lookup.py.')
        previous = None
        for r in hits:
            location = ("С. "+r["print_pages"]+" по изданию" if "print_pages" in r else "PDF "+r["pages"])
            print(r["id"],r["standard"],r["clause"],location,KINDS[r["kind"]],sep=" · ")
            if r['standard'] != previous:
                previous = r['standard']
                print(snapshot_label(official.get(previous)))
                if note := r.get('copy_note') or docs[previous]['Замечание']:
                    print(note)
            for change in textrevisions.for_clause(r["standard"], r["clause"], r.get("sha256")):
                print("  "+textrevisions.caption(change)+" · "+change["url"])
            if r.get("page_sources"):
                print("  "+r["source"])
            for label, change in r.get("amendment_sources", {}).items():
                print("  Поправка "+label+" · "+change["source"])
            print(r['scope'],r['subject'],sep=' · ')
            print(r['rule'],r['check'])
    raise SystemExit(1 if not hits or missing or (batch is not None and len(hits)<len(all_hits)) else 0)
