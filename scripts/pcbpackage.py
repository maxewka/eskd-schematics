"""Проверочная передача двухслойной платы из KiCad. Состав комплекта не означает приёмку."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile

import boardexport
from camcheck import ROLES, compare_directory, export, inspect_cam, need, verify
from drawing_print import print_arguments
import norms
import pcb_drawing as pcb


def clean(text):
    return (isinstance(text, str) and 0 < len(text) <= 180 and text == ' '.join(text.split())
            and text.isprintable() and text[0] not in '+-=@' and '|' not in text)


def fields(row, keys, label):
    need(isinstance(row, dict) and set(row) == set(keys.split()), 'Проверь поля · '+label)


def register(plan, code, version, revision):
    """Count declared documents before checking the VN exception. Files are not documents."""
    if plan is None:
        return {}, 'Не определено. Нет распределения файлов по документам.'
    fields(plan, 'drawing version revision documents vn documentation', 'описание комплекта')
    need(plan['drawing'] == code and plan['version'] == version and plan['revision'] == revision,
         'Заявленные чертёж, версия КД или ревизия платы расходятся с исходниками')
    docs, vn, spec = plan['documents'], plan['vn'], plan['documentation']
    need(isinstance(docs, list) and docs and isinstance(spec, list) and all(clean(v) for v in spec),
         'Задай документы и их регистрацию в разделе «Документация»')
    assigned, used, ids = {}, {code.casefold()}, []
    for doc in docs:
        fields(doc, 'code version roles', 'документ на носителе')
        label = doc['code']
        need(clean(label) and label.casefold() not in used and clean(doc['version']),
             'Обозначения КД должны быть различны. Проверь версии документов')
        used.add(label.casefold())
        ids.append(label)
        need(isinstance(doc['roles'], list) and doc['roles'], f'{label}. Нет файлов документа')
        for role in doc['roles']:
            need(isinstance(role, str) and role in ROLES and role not in assigned,
                 f'{label}. Повтор или неизвестная роль файла')
            assigned[role] = (label, doc['version'])
    need(set(assigned) == set(ROLES), 'Не распределены файлы · '+', '.join(sorted(set(ROLES)-set(assigned))))
    if vn is None:
        need(len(docs) <= 3, 'ГОСТ 2.123-93, п. 4.5. Более трёх документов на носителях. Проверь ВН')
        need(sorted(spec) == sorted(ids), 'Проверь запись программ без ВН по п. 4.6')
        note = 'Указано до трёх документов. Заявлен вариант без ВН с прямой записью по п. 4.6.'
    else:
        fields(vn, 'code entries', 'ведомость')
        need(clean(vn['code']) and vn['code'].casefold() not in used, 'Проверь обозначение ВН')
        need(isinstance(vn['entries'], list) and all(clean(x) for x in vn['entries'])
             and sorted(vn['entries']) == sorted(ids), 'Состав ВН не совпал с заявленными документами')
        need(spec == [vn['code']], 'Укажи ВН в разделе «Документация» по п. 4.6')
        note = f"Указана ведомость {vn['code']}. В ней перечислены все заявленные документы."
    return assigned, note


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)+'\n'


def rendered_csv(header, rows):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\r\n')
    def escape(value):
        s = str(value)
        return "'" + s if re.match(r'\s*[=+@-]', s) else s
    writer.writerow(header)
    for row in rows:
        writer.writerow([escape(v) for v in row])
    return stream.getvalue().encode('utf-8-sig')


def save(path, data):
    with path.open('xb') as f:
        f.write(data if isinstance(data, bytes) else data.encode('utf-8'))


def digest(raw):
    return hashlib.sha256(raw if isinstance(raw,bytes) else raw.encode('utf-8')).hexdigest()


def roles_csv(cam, assigned):
    headers = ('Роль','Назначение','Файл','Документ по заявке','Версия КД','Ревизия платы','SHA-256')
    return rendered_csv(headers, [(key, title, cam['files'][key]['name'],
                                   *assigned.get(key, ('Уточнить','')), cam['revision'],
                                   cam['files'][key]['sha256']) for key,title in ROLES.items()])


def action_csv(cam):
    ids = ('B-Agreement','B-NoCopper','B-MissingInfo','B-Carrier','B-VNLimit','B-VNLocation',
           'B-SetLocation','B-CadT1','B-CadT2','B-CadT3','B-CadT4','B-HoleTable','B-Keepout','B-Marking')
    _, cards = norms.database()
    lines = []
    for key in ids:
        r = cards[key]
        clause = r['clause'] if r['clause'].startswith('табл.') else 'п. '+r['clause']
        lines.append([key,r['standard'],clause,norms.KINDS[r['kind']],r['subject'],r['rule'],r['check'],'','',''])
    lines.append(['DRC','KiCad',cam['kicad'],'проверка САПР','Ошибки и ограничения',str(cam['drc']['errors']),
                  'Проверь неразведённые цепи, активные правила, исключения и актуальность заполнения зон.','','',''])
    return rendered_csv(('Карточка','Источник','Место','Основание','Вопрос','Сведения','Что проверить',
                         'Решение','Ответственный','Подтверждение'), lines)


def information(cam, drawing, code, version, plan):
    assigned, note = register(plan,code,version,cam['revision'])
    n = len(plan['documents']) if plan is not None else None
    d = cam['drc']
    counts = cam['holes']
    dim = cam['geometry_mm']
    info = ['# Сверка данных печатной платы', '',
            '**Контрольный экземпляр. Для изготовления не утверждён.**', '',
            f"Чертёж {code}, версия {version}. Ревизия KiCad {cam['revision'] or 'не задана'}.",
            f"KiCad CLI {cam['kicad']}. Сопоставлены обе стороны меди и маски, маркировка, контур и программы сверления.", '',
            '## Что проверено', '',
            f"- По осевым линиям контура платы получено {dim['width']:g} × {dim['height']:g} мм. Толщина {dim['thickness']:g} мм.",
            f"- Площадки с металлизацией · {counts.get('PTH',0)}. Переходные отверстия · {counts.get('VIA',0)}. Без металлизации · {counts.get('NPTH',0)}.",
            f"- [Эскиз](PCB/PCB.pdf) и [координаты](PCB/holes.csv) сверены с платой. "
            f"Проверено центров на листе · {drawing['pdf_centres_checked']}. Максимальное расхождение координат и диаметров с Excellon · {cam['drill_delta_mm']:g} мм.",
            '- На главном виде начало координат в левом нижнем углу. X вправо, Y вверх, вид со стороны F.Cu.',
            '- [Состав файлов](files.csv) включает контрольные суммы и назначения. '
            'Данные задания Gerber содержат размеры с учётом толщины штриха. Контур проверен по траектории.',
            '', '## Документы на носителях данных', '',
            f"Файлов CAM · {len(cam['files'])}. Документов по заявке · {n if n is not None else 'уточнить'}. {note}",
            'Проверены внутренние связи заявки, если она представлена. Её строки сами по себе не подтверждают утверждение спецификации и ВН.',
            '', '## Незакрытые вопросы', '',
            f"- DRC по сохранённой плате. Ошибок · {d['errors']}. Предупреждений · {d['warnings']}. "
            f"Исключений · {d['exclusions']}. Неразведённых соединений в отчёте · {d['unconnected_items']}.",
            '- Проверь настройки проекта, исключения и заполнение зон. Плату со схемой и цепями контрольной программы здесь не сравнивали.',
            '- Подтверди допуски, материал, покрытие, металлизацию, стек, зеркальность, технологию и условия изготовителя.',
            '- Проверь состав КД, ссылки из ТТ, программу контроля и реальные записи в спецификации. '
            'Скопируй [лист проверки](review.csv) отдельно и внеси решения в свою копию.']
    if not cam['project_file']:
        info.insert(-2,'- Файл проекта KiCad отсутствовал. Сопоставь значения по умолчанию с требованиями изделия.')
    if drawing.get('print_font_warning'):
        info.append('- '+drawing['print_font_warning'])
    return {'files.csv':roles_csv(cam, assigned),'review.csv':action_csv(cam),'README.md':'\n'.join(info)+'\n'}


def checked_drawing(board, folder, code, version, cam):
    proof = boardexport._project(boardexport._plain(folder/'checks.json'))
    bounds, t, holes = pcb.geometry(board)
    layout, styles = pcb.view_layout(bounds,holes,proof['layout']['scale'])
    mapping = {g:i for i,g in enumerate(sorted(set(h.group for h in holes)),1)}
    groups = len(mapping)
    pages = 1 if 26+8*(groups+1)+1+18+8*(len(holes)+1)+1<=193 else 1+(len(holes)+74)//75
    names = {('PCB' if not i else f'PCB-{i+1:02}') for i in range(pages)}
    expected = {base+'.svg' for base in names}|{'PCB.pdf','holes.csv'}
    if 'PCB-print.svg' in proof['sha256']:
        expected |= {base+'-print.svg' for base in names}
    compare_directory(folder,expected|{'checks.json'})
    need(proof['sha256'] == {n:pcb.digest(folder/n) for n in expected},
         'Файлы чертежа изменились после сборки')
    need(proof['source'] == board.name and proof['input_sha256'] == pcb.digest(board)
         and proof['pdf_centres_checked'] == proof['holes'] == len(holes) and proof['pages'] == pages
         and proof['groups'] == groups and proof['thickness_mm'] == t and proof['layout'] == layout
         and proof['hole_counts'] == cam['holes'] and proof['origin_kicad_mm'] == cam['origin_kicad_mm']
         and proof['excellon_delta_mm'] == cam['drill_delta_mm']
         and proof['drill_sha256'] == {item['name']:item['sha256'] for key,item in cam['files'].items()
                                         if key in ('PTH','NPTH')}, 'Происхождение данных чертежа не подтверждено')
    head = ['Index','Code','Source','Kind','X_mm','Y_mm','Drill_mm','Pad','KiCadX_mm','KiCadY_mm']
    with (folder/'holes.csv').open(encoding='utf-8-sig',newline='') as stream:
        obs = list(csv.reader(stream,strict=True))
    need(len(obs)==len(holes)+1 and obs[0]==head, 'Проверь таблицу координат')
    for i, hole in enumerate(holes,1):
        row = [i,mapping[hole.group],hole.source,hole.kind,hole.x,hole.y,hole.diameter,hole.pad,
               round(bounds[0]+hole.x,6),round(bounds[3]-hole.y,6)]
        need(list(map(str,row)) == obs[i], f'Проверь координаты или данные отверстия {hole.source}')
    pcb.check_pdf(folder/'PCB.pdf',code,version,layout,pages,holes,styles)
    return proof


def manifest(cam, code, version, plan, files, drawing_hash):
    return {'format':'pcb-review-1', 'document':code, 'version':version, 'declaration':plan, 'cam':cam,
            'drawing_sha256':drawing_hash, 'reports':{k:digest(v) for k,v in files.items()},
            'release_approved':False, 'drawing_kind':'эскиз контура и сверления'}


def declaration(path):
    if path is not None:
        return boardexport._project(boardexport._plain(path))
    return None


def verify_inputs(board, cam):
    for k, expected in cam['inputs'].items():
        source = boardexport._local(board.parent, board.parent, k)
        need(source.is_file() and pcb.digest(source)==expected, f'В ходе работы изменился источник {k}')


def build(board, out, *, code, version, register_file=None, **options):
    board, out = boardexport._plain(board), boardexport._plain(out)
    need(not out.exists(), 'Нужен новый выходной каталог')
    need(clean(code) and clean(version), 'Проверь обозначение и версию чертежа')
    plan = declaration(register_file)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        dest=Path(tmp)/'proof'
        dest.mkdir()
        cam=export(board,dest/'CAM')
        register(plan,code,version,cam['revision'])
        folder = dest/'PCB'
        drill = {k.lower():dest/'CAM'/cam['files'][k]['name'] for k in ('PTH','NPTH')}
        pcb.build(board,folder,code=code,version=version,**drill,**options)
        proof = checked_drawing(board,folder,code,version,cam)
        reports = information(cam,proof,code,version,plan)
        for name,value in reports.items():
            save(dest/name,value)
        result = manifest(cam,code,version,plan,reports,pcb.digest(folder/'checks.json'))
        save(dest/'package.json',canonical(result))
        verify_inputs(board, cam)
        need(declaration(register_file)==plan, 'Заявка изменилась во время сборки')
        need(not out.exists(), 'Выходной каталог уже занят')
        dest.rename(out)
    return result


def compare(board, folder):
    """Compare a separate, unchanged export from the same KiCad version and profile."""
    board, folder = boardexport._plain(board), boardexport._plain(folder)
    observed = inspect_cam(board,folder)
    with tempfile.TemporaryDirectory() as tmp:
        reference = export(board,Path(tmp)/'CAM')
    verify(reference,observed)
    verify_inputs(board,reference)
    return dict(reference, files=observed['files'])


def check(board, folder, register_file=None):
    board, folder = boardexport._plain(board), boardexport._plain(folder)
    need(folder.is_dir(), 'Укажи каталог проверочного комплекта')
    names = {'files.csv','review.csv','README.md','package.json','CAM','PCB'}
    need({p.name for p in folder.iterdir()}==names, 'Пропущенные или лишние файлы комплекта')
    for key in names:
        path = boardexport._plain(folder/key)
        need(path.is_dir() if key in ('CAM','PCB') else path.is_file(), f'Проверь {key}')
    ref = boardexport._project(folder/'package.json')
    code, version, plan = ref['document'],ref['version'],ref['declaration']
    need(clean(code) and clean(version), 'Проверь обозначение и версию чертежа')
    if register_file:
        need(plan==declaration(register_file), 'Заявка отличается от исходной')
    # Compare CAM against the board, not only against the package's own hashes.
    cam = compare(board,folder/'CAM')
    need(cam == ref['cam'], 'Изменились файлы CAM, исходники, версия KiCad или результат DRC')
    proof = checked_drawing(board,folder/'PCB',code,version,cam)
    reports = information(cam,proof,code,version,plan)
    result = manifest(cam,code,version,plan,reports,pcb.digest(folder/'PCB'/'checks.json'))
    need(canonical(result)==canonical(ref), 'Состав или контрольные суммы комплекта расходятся')
    need(all(pcb.digest(folder/name) == result['reports'][name] for name in reports),
         'Изменены перечень, памятка или лист проверки. Вноси решения в отдельную копию')
    verify_inputs(board,cam)
    return result


def main(args=None):
    cli=argparse.ArgumentParser(description=__doc__)
    modes=cli.add_subparsers(dest='mode',required=True)
    for name,purpose in [('build','Подготовить сверочный комплект'),('check','Повторить проверку комплекта'),
                         ('compare','Сверить отдельный каталог CAM с платой')]:
        cmd=modes.add_parser(name,help=purpose)
        cmd.add_argument('board',type=Path)
        cmd.add_argument('folder',type=Path,help='Для build нужен новый каталог')
        cmd.add_argument('--fail-on-drc',action='store_true',help='Код 1 при любом замечании в отчёте DRC')
        if name!='compare':
            cmd.add_argument('--register',dest='register_file',type=Path,help='Состав документов по заявке JSON')
        if name=='build':
            cmd.add_argument('--code',required=True,help='Обозначение чертежа')
            cmd.add_argument('--version',required=True,help='Версия документа в графе 35')
            cmd.add_argument('--material',help='Материал из согласованного источника')
            cmd.add_argument('--organization')
            cmd.add_argument('--scale',choices=['auto',*pcb.SCALES],default='auto')
            print_arguments(cmd)
    cfg=vars(cli.parse_args(args))
    mode=cfg.pop('mode')
    strict=cfg.pop('fail_on_drc')
    board,folder=cfg.pop('board'),cfg.pop('folder')
    try:
        if mode=='compare':
            cam=compare(board,folder)
        else:
            result=(build if mode=='build' else check)(board,folder,**cfg)
            cam=result['cam']
        s=cam['drc']
        print(f"Проверено файлов CAM · {len(cam['files'])}. Отверстий · {sum(cam['holes'].values())}. "
              f"Максимальное расхождение Excellon · {cam['drill_delta_mm']:g} мм.")
        print(f"DRC · ошибок {s['errors']}, предупреждений {s['warnings']}, исключений {s['exclusions']}. "
              f"Неразведённых соединений · {s['unconnected_items']}. Выпуск не подтверждён.")
        return int(strict and bool(s['total']))
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,AttributeError,csv.Error) as err:
        print(f'Не удалось подтвердить комплект. {err}',file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
