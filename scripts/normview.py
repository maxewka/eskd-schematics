"""One portable HTML reference with exact edition links. No network or project inputs."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import sys

import atlasdata as data
import normatlas as atlas
import norms
import pcb_limits
import loom_limits
import smt_fit
import tht
import ugocheck

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets' / 'normview'
BASELINE = '9aec413242ae7533d6cafc256b7c9c0f79c05f30ef1a5d8ffcd03ddf3a714ec4'
SUBSETS = (
    ('eskd', 'ЕСКД по названию и номеру'), ('schemes', 'Схемы и обозначения · 2.7'),
    ('ugo', 'Электротехнические УГО'), ('electronics', 'ОКС 29 и 31 вместе'),
    ('29', 'Электротехника'), ('31', 'Электроника'), ('33', 'Связь, аудио и видео'),
    ('01.080.40', 'Знаки электротехники и электроники'),
    ('01.100.25', 'Чертежи электротехники и электроники'),
    ('13.260', 'Защита от электрического удара'), ('17.220', 'Электрические и магнитные измерения'),
    ('19.040', 'Климатические испытания'), ('29.060', 'Провода и кабели'),
    ('29.120', 'Электрическая арматура'), ('29.130', 'Коммутация и управление'),
    ('29.200', 'Преобразователи и источники питания'), ('29.220', 'Элементы и батареи'),
    ('31.180', 'Печатные схемы и платы'), ('31.190', 'Электронные узлы'),
    ('31.200', 'Микросхемы и микроэлектроника'), ('31.220', 'Электромеханические компоненты'),
    ('31.240', 'Механические конструкции электронной аппаратуры'), ('33.100', 'ЭМС'),
)


def baseline(path=data.BASE / 'before.csv'):
    """Permanent before-state of 5.2.0-dev, compared under the same date and filters."""
    raw = path.read_bytes()
    if hashlib.sha256(raw.replace(b'\r\n', b'\n')).hexdigest() != BASELINE:
        raise ValueError('Изменилась исходная выборка 5.2.0-dev')
    return {r['name']: int(r['cards']) for r in csv.DictReader(io.StringIO(raw.decode('utf-8')))}


def compare(a, old):
    for k, label in SUBSETS:
        rows = atlas.select(a, **({'scope': k} if k in atlas.SCOPES else {'oks': [k]}))
        before = [old[r.name] for r in rows if r.name in old]
        yield dict(key=k, title=label, before=len(before), prior=sum(bool(v) for v in before),
                   prior_cards=sum(before), **atlas.count(rows))


def symbols():
    checked = ugocheck.audit()
    links = ugocheck.read_links()
    records = {}
    for key, item in ugocheck.symbols.catalog().items():
        meta = item.metadata()
        raw = item.svg().encode('utf-8')
        records[key] = dict(links[key], title=meta['title'], criterion=meta['check'],
                            image=base64.b64encode(raw).decode('ascii'))
    return checked, records


def dataset():
    a = data.load()
    old = baseline()
    docs, cards = norms.search_database()
    official = norms.snapshot()
    verified, library = symbols()
    records, bases = [], {}
    for n, x in sorted(a.entries.items()):
        page = x.url.split('/')[-1].split('.')[0] if x.url else ''
        records.append([n, x.title, x.status, page, x.groups, x.series])
        if not (x.basis or x.detail or x.parallel):
            continue
        r = x.as_dict()
        for key in ['name', 'title', 'oks', 'series', 'source', 'status', 'checked']:
            r.pop(key)
        if n in docs:
            r['pdf'] = docs[n]['Копия PDF']
            r['sha256'] = docs[n]['SHA-256 PDF']
        bases[n] = {k: v for k, v in r.items() if v}
    rules = {}
    for key, row in cards.items():
        p = norms.payload(row, docs, official)
        rules[key] = {k: v for k, v in p.items()
                      if k not in ('rf_snapshot', 'status', 'kind', 'id', 'sha256') and v
                      and (k not in ('source', 'copy_note') or 'print_pages' in row)}
    return dict(audit=a.audit(), old=old, compare=list(compare(a, old)), topics=a.topics, routes=a.routes,
                groups={k: [v.title, v.url] for k, v in a.groups.items()}, entries=records, details=bases,
                library=library, verified=verified, cards=rules, pcb=pcb_limits.interactive_data(),
                loom=dict(standard=loom_limits.STANDARD, ranges=loom_limits.RANGES,
                          table=loom_limits.TABLE, scope=loom_limits.SCOPE),
                smt=dict(standard=smt_fit.STANDARD,scope=smt_fit.SCOPE,keys=smt_fit.SOURCES),
                tht=dict(standard=tht.STANDARD,scope=tht.SCOPE,keys=tht.SOURCES,
                         criteria=tht.CRITERIA,projection=tht.PROTRUSION,labels=tht.LABELS),
                statuses={k: sorted(v) for k, v in atlas.STATES.items() if k != 'all'})


def as_script(content):
    """JSON remains inert even if an edition title contains markup."""
    return (json.dumps(content, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            .replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
            .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))


def render(content):
    base = (ASSETS / 'index.html').read_text(encoding='utf-8')
    js = (ASSETS / 'view.js').read_text(encoding='utf-8')
    for tool in ('pcb','loom','smt','tht'):
        marker = f'/* {tool}-tools */'
        if js.count(marker) != 1:
            raise ValueError('Проверь место вставки расчёта '+tool)
        js = js.replace(marker, (ASSETS / (tool+'.js')).read_text(encoding='utf-8'))
    css = ('style.css', 'pcb.css', 'loom.css', 'smt.css', 'tht.css')
    parts = {'CSS': '\n'.join((ASSETS / name).read_text(encoding='utf-8') for name in css),
             'CODE': js, 'DATA': as_script(content)}
    if sorted(re.findall(r'@@([A-Z]+)@@', base)) != sorted(parts):
        raise ValueError('Проверь шаблон интерактивного справочника')
    return re.sub(r'@@([A-Z]+)@@', lambda m: parts[m[1]], base)


def write(target, content):
    target = Path(target)
    if target.suffix.lower() != '.html':
        raise ValueError('Укажи новый файл .html')
    target.parent.mkdir(exist_ok=True, parents=True)
    # Exclusive creation also rejects a dangling symlink or an existing file.
    result = render(content)
    with target.open('x', encoding='utf-8', newline='') as stream:
        stream.write(result)


def main(args=None):
    cli = argparse.ArgumentParser(description='Собрать локальный справочник ЕСКД и ГОСТ в одном HTML.')
    cli.add_argument('out', nargs='?', type=Path, help='Новый файл .html')
    cli.add_argument('--audit', action='store_true', help='Сверить выборки без записи файла')
    a = cli.parse_args(args)
    if not (a.audit or a.out):
        cli.error('Укажи путь HTML или --audit')
    try:
        bundle = dataset()
        if a.out:
            write(a.out, bundle)
        if a.audit:
            print(json.dumps({k: bundle[k] for k in ('audit', 'compare')}, ensure_ascii=False, indent=2))
        elif a.out:
            print(f"{a.out} · {len(bundle['entries'])} редакций · {len(bundle['cards'])} карточек")
        return 0
    except (OSError, KeyError, ValueError, TypeError, csv.Error) as e:
        print(f'Не удалось собрать справочник. {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
