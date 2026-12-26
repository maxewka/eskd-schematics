"""Offline clause cards. This checks traceability, never a standard's legal status."""
import argparse
import csv
import json
import re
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
        if (key in cards or r['kind'] not in KINDS or not all(r.values()) or doc not in index
                or r['sha256'] != docs[doc]['SHA-256 PDF'] or r['sha256'] != index[doc]['sha256']
                or not all(1 <= int(p) <= index[doc]['pages'] for p in r['pages'].split())):
            raise ValueError('Проверь источник или поля '+key)
        cards[key] = r
    return docs, cards


def norm(text):
    text = re.sub(r'[‐‑–—−]', '-', text.casefold().replace('ё', 'е'))
    return ' '.join(text.split())


# A number in an explanation, a neighbouring clause or even a file hash
# must never outrank the clause actually supported by a card.
STANDARD = re.compile(r'(?<![\w.])(гост (?:р )?)?(\d+\.\d{3})(-\d{2,4})?(?![\w.-])')
CLAUSE = re.compile(r'(?:(?:п(?:ункт)?|разд(?:ел)?)\.?\s*)?(\d+(?:\.\d+)*)')
TABLE = re.compile(r'табл(?:ица)?\.?\s*(\d+[а-я]?)')


def by_reference(cards, query):
    """Return None for a topic search and an empty list for a missing reference."""
    source = STANDARD.search(query)
    if source and (source.start() == 0 or source.end() == len(query)):
        query = (query[:source.start()] + query[source.end():]).strip(' ,:')
    else:
        source = None
    if number := CLAUSE.fullmatch(query):
        clause = number[1]
    elif table := TABLE.fullmatch(query):
        clause = 'табл.' + table[1]
    elif source and not query:
        clause = None
    else:
        return None

    hits = []
    for row in cards.values():
        if clause and norm(row['clause']) != clause:
            continue
        if source:
            edition = STANDARD.fullmatch(norm(row['standard']))
            if not edition or any(a and a != b for a, b in zip(source.groups(), edition.groups())):
                continue
        hits.append(row)
    return hits


def find(cards, query):
    q = norm(query).rstrip(' .')
    if not q:
        return []
    exact = by_reference(cards, q)
    if exact is not None:
        return exact
    q = {'земля':'земл','земли':'земл','зазоры':'просвет','штамп':'основная надпись',
         'разъемы':'разъем','исполнение':'исполнен','позиции':'позици'}.get(q,q)
    def score(r):
        if norm(r['id']) == q:
            return 10
        if q in norm(r['subject']):
            return 7
        if q in norm(r['scope']).split():
            return 5
        fields = norm(' '.join(value for key, value in r.items() if key not in {'pages', 'sha256'}))
        if all(x in fields for x in q.split()):
            return 1
        return 0
    return sorted((r for r in cards.values() if score(r)), key=score, reverse=True)


def audit(docs):
    unknown = []
    for path in [ROOT/'SKILL.md', *sorted(REF.glob('*.md'))]:
        for n,line in enumerate(path.read_text(encoding='utf8').splitlines(),1):
            for name in re.findall(r'ГОСТ (?:Р )?(?:(?:МЭК|IEC) )?\d+(?:[.-]\d+)*[-–—]\d{2,4}\b',line):
                if name.replace('–','-').replace('—','-') not in docs:
                    unknown.append(f'{path.name}:{n} {name}')
    return unknown


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('query',nargs='*')
    cli.add_argument('--audit',action='store_true')
    cli.add_argument('--json',action='store_true')
    cli.add_argument('--limit',type=int,default=5)
    args = cli.parse_args()
    docs,cards = database()
    if args.audit:
        issues = audit(docs)
        print(f'Реестр {len(docs)}, карточек {len(cards)}, редакций с карточками '
              f'{len({r["standard"] for r in cards.values()})}, неизвестных ссылок {len(issues)}')
        for s in issues:
            print(s)
        raise SystemExit(int(bool(issues)))
    if args.limit < 1 or not ' '.join(args.query).strip():
        cli.error('Нужны тема и положительный лимит')
    hits = find(cards,' '.join(args.query))[:args.limit]
    official=snapshot()
    if args.json:
        print(json.dumps([dict(r, source=docs[r['standard']]['Копия PDF'],
                              rf_snapshot=official.get(r['standard']), status='Применимость к изделию требует проверки', modality=KINDS[r['kind']])
                          for r in hits],ensure_ascii=False,indent=2))
    else:
        print('Сверь применимость и изменения. Для поиска вне карточек используй lookup.py.')
        for r in hits:
            print(r['id'],r['standard'],r['clause'],'PDF '+r['pages'],KINDS[r['kind']],sep=' · ')
            print(snapshot_label(official.get(r['standard'])))
            print(r['rule'],r['check'])
    raise SystemExit(0 if hits else 1)
