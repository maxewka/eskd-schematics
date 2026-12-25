"""Offline clause cards. This checks traceability, never a standard's legal status."""
import argparse
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / 'references'
KINDS = {'!':'правило редакции', '~':'рекомендация', '+':'допуск', '>':'отсылка'}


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


def find(cards, query):
    def norm(s):
        return s.casefold().replace('ё','е').replace('—','-')
    q = norm(query)
    q = {'земля':'земл','земли':'земл','зазоры':'просвет','штамп':'основная надпись',
         'разъемы':'разъем','исполнение':'исполнен','позиции':'позици'}.get(q,q)
    def score(r):
        if norm(r['id']) == q:
            return 10
        if q in norm(r['subject']):
            return 7
        if q in norm(r['scope']).split():
            return 5
        if all(x in norm(' '.join(r.values())) for x in q.split()):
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
    if args.json:
        print(json.dumps([dict(r, source=docs[r['standard']]['Копия PDF'],
                              status='Актуальность не подтверждена', modality=KINDS[r['kind']])
                          for r in hits],ensure_ascii=False,indent=2))
    else:
        print('Сверь применимость и изменения. Для поиска вне карточек используй lookup.py.')
        for r in hits:
            print(r['id'],r['standard'],r['clause'],'PDF '+r['pages'],KINDS[r['kind']],sep=' · ')
            print(r['rule'],r['check'])
    raise SystemExit(0 if hits else 1)
