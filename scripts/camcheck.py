"""Reproduce the KiCad X2 and Excellon output for the rectangular two-layer drawing profile."""
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile

import boardexport
from inventory import children, field, parse
from pastecheck import _commands
import pcb_drawing as pcb
import rulecheck


# FileFunction in KiCad's job omits the profile plating attribute. Mask case
# differs between the X2 file attribute and the job in KiCad 9.
LAYERS = {
    'F.Cu': ('Copper,L1,Top', 'Positive', 'Медь верхнего слоя'),
    'B.Cu': ('Copper,L2,Bot', 'Positive', 'Медь нижнего слоя'),
    'F.Mask': ('SolderMask,Top', 'Negative', 'Окна верхней маски'),
    'B.Mask': ('SolderMask,Bot', 'Negative', 'Окна нижней маски'),
    'F.Silkscreen': ('Legend,Top', 'Positive', 'Верхняя маркировка'),
    'B.Silkscreen': ('Legend,Bot', 'Positive', 'Нижняя маркировка'),
    'Edge.Cuts': ('Profile', 'Positive', 'Контур платы'),
}
ROLES = {**{k: row[2] for k, row in LAYERS.items()}, 'PTH': 'Металлизированные отверстия',
         'NPTH': 'Неметаллизированные отверстия', 'Job': 'Описание задания Gerber'}
_TIME = r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:[+-]\d\d:?\d\d|Z)'


def need(test, message):
    if not test:
        raise ValueError(message)


def project_revision(pcb_file):
    blocks = children(parse(pcb_file, 'kicad_pcb'), 'title_block')
    need(len(blocks) <= 1, 'Повторена основная надпись KiCad')
    if not blocks:
        return ''
    fields = children(blocks[0], 'rev')
    need(not fields or len(fields) == 1 and len(fields[0]) == 2, 'Проверь поле ревизии KiCad')
    return field(blocks[0], 'rev')


def contour(lines, bounds):
    """Measure centre-line segments rather than the stroked extent in GeneralSpecs.Size."""
    x0, y0, x1, y1 = bounds
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    expected = Counter(frozenset(pair) for pair in zip(corners, corners[1:]))
    actual = Counter()
    current = None
    for cmd in lines:
        if cmd in ('G01', 'M02') or re.fullmatch(r'D[1-9]\d+', cmd) or cmd.startswith('G04 '):
            continue
        row = re.fullmatch(r'X(-?\d+)Y(-?\d+)D0([12])', cmd)
        need(row, f'Неподдерживаемая команда контура {cmd[:64]}')
        point = int(row[1])/1_000_000, -int(row[2])/1_000_000
        if row[3] == '1':
            need(current is not None, 'Не задана начальная точка контура')
            actual[frozenset((current, point))] += 1
        current = point
    need(actual == expected, 'Границы или число отрезков Gerber не совпали с Edge.Cuts')


def normalized(path):
    """Only generation timestamps and line endings may differ between equivalent exports."""
    if path.suffix == '.gbrjob':
        record = boardexport._project(path)
        stamp = record['Header'].pop('CreationDate')
        need(isinstance(stamp, str) and re.fullmatch(_TIME, stamp), 'Проверь дату задания Gerber')
        text = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
    else:
        text = path.read_text(encoding='utf-8-sig')
        patterns = ((r'(%TF\.CreationDate,)' + _TIME + r'(\*%)',
                     r'(G04 Created by KiCad \(PCBNEW [^()\r\n]+\) date )\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\*)')
                    if path.suffix == '.gbr' else
                    ((r'(; #@! TF\.CreationDate,)' + _TIME + '()',
                      r'(; DRILL file \{KiCad [^{}\r\n]+\} date )' + _TIME + '()')))
        for patt in patterns:
            text, total = re.subn('^' + patt + '$', r'\1#\2', text, flags=re.M)
            need(total == 1, f'{path.name}. Проверь заголовок даты KiCad')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def x2(path, key, guid, bounds):
    attrs = {}
    ordinary = []
    extended_seen = set()
    for extended, cmd in _commands(path.read_text(encoding='utf-8-sig')):
        need(not ordinary or ordinary[-1] != 'M02', f'{key}. Команды после M02')
        if not extended:
            ordinary.append(cmd)
        elif cmd.startswith('TF.'):
            name, sep, value = cmd.partition(',')
            need(sep and name not in attrs and '*' not in value, f'{key}. Проверь атрибут {name}')
            attrs[name] = value
        elif cmd.startswith(('MO', 'FS')):
            label = cmd[:2]
            need(label not in extended_seen and cmd in ('MOMM', 'FSLAX46Y46'),
                 f'{key}. Нужны миллиметры в формате 4.6')
            extended_seen.add(label)
        elif cmd.startswith(('LM', 'LR', 'LS', 'MI', 'OF', 'SR', 'SF', 'IR', 'AS')):
            raise ValueError(f'{key}. Смещение, поворот, зеркало, масштаб и повтор вне профиля проверки')
    need(ordinary and ordinary[-1] == 'M02' and extended_seen == {'MO','FS'},
         f'{key}. Оборванный файл или нет формата')
    need(attrs.get('TF.SameCoordinates') == 'Original', f'{key}. Другая система координат')
    project = attrs.get('TF.ProjectId', '').split(',')
    need(len(project) == 3 and project[1] == guid, f'{key}. Проверь идентификатор проекта Gerber')
    role, polarity, _ = LAYERS[key]
    expected = role + ',NP' if key == 'Edge.Cuts' else role
    need(attrs.get('TF.FileFunction', '').lower() == expected.lower(), f'{key}. Неверный слой Gerber')
    if key == 'Edge.Cuts':
        need(attrs.get('TF.FilePolarity', 'Positive') == 'Positive', 'Проверь полярность контура')
        contour(ordinary, bounds)
    else:
        need(attrs.get('TF.FilePolarity') == polarity, f'{key}. Неверная полярность Gerber')
    return project


def compare_directory(folder, names):
    need(folder.is_dir(), f'Нет каталога {folder.name}')
    items = list(folder.iterdir())
    need({p.name for p in items} == set(names), f'Пропущенные или лишние файлы в {folder.name}')
    for path in items:
        need(not path.is_symlink() and path.is_file(), f'Проверь файл {path.name}')


def inspect_cam(board, folder):
    """Check all roles, profile, coordinates and drills before comparing against a fresh run."""
    bounds, thickness, holes = pcb.geometry(board)
    name = board.stem
    files = {k: folder/(name + '-' + k.replace('.', '_') + '.gbr') for k in LAYERS}
    files.update({k: folder/f'{name}-{k}.drl' for k in ('PTH','NPTH')})
    files['Job'] = folder/(name + '-job.gbrjob')
    compare_directory(folder, [p.name for p in files.values()])
    job = boardexport._project(files['Job'])
    header, spec = job['Header'], job['GeneralSpecs']
    project = spec['ProjectId']
    software = header['GenerationSoftware']
    need(software['Vendor'] == 'KiCad' and software['Application'] == 'Pcbnew', 'Нужно задание Pcbnew KiCad')
    revision = project_revision(board)
    need(isinstance(revision, str) and project['Name'] == name and project['Revision'] == (revision or 'rev?'),
         'Проверь имя и ревизию платы в задании')
    need(spec['LayerNumber'] == 2 and math.isclose(spec['BoardThickness'], thickness, abs_tol=1e-6),
         'Число слоёв или толщина платы не совпали с KiCad')
    need([v['Name'] for v in job['MaterialStackup'] if v['Type'] == 'Copper'] == ['F.Cu', 'B.Cu'],
         'Проверь порядок слоёв меди в задании')
    rows = job['FilesAttributes']
    expected = {(files[k].name, role.lower(), pol) for k,(role,pol,_) in LAYERS.items()}
    found = {(r['Path'], r['FileFunction'].lower(), r['FilePolarity']) for r in rows}
    need(len(rows) == len(expected) and found == expected, 'Неверный состав, назначение или полярность файлов задания')
    identities = [x2(files[k], k, project['GUID'], bounds) for k in LAYERS]
    need(all(p == identities[0] for p in identities), 'Разные ревизии в файлах Gerber')
    delta = pcb.verify_drills(holes, bounds, files['PTH'], files['NPTH'])
    sizes = dict(width=bounds[2]-bounds[0], height=bounds[3]-bounds[1], thickness=thickness)
    return dict(name=name, revision=revision, geometry_mm=sizes, origin_kicad_mm=[bounds[0], bounds[3]],
                holes=dict(Counter(h.kind for h in holes)), drill_delta_mm=delta,
                files={k: dict(name=p.name, sha256=pcb.digest(p), normalized=normalized(p)) for k,p in files.items()})


def verify(reference, observed):
    for k in ('name','revision','geometry_mm','origin_kicad_mm','holes','drill_delta_mm'):
        need(reference[k] == observed[k], 'Данные платы изменились · '+k)
    for k in ROLES:
        need(reference['files'][k]['normalized'] == observed['files'][k]['normalized'],
             f'{k}. Файл отличается от контрольного экспорта KiCad. Проверь версию, настройки, плату и содержимое')


def export(board, folder):
    """Export a new set from a staged board. Preserve real DRC findings separately."""
    board, folder = boardexport._plain(board), boardexport._plain(folder)
    need(board.suffix == '.kicad_pcb' and board.is_file(), 'Укажи доверенную локальную плату KiCad')
    need(not folder.exists(), 'Нужен новый каталог CAM')
    pcb.geometry(board)
    exe = shutil.which(os.environ.get('KICAD_CLI', 'kicad-cli'))
    need(exe and Path(exe).suffix.lower() not in ('.bat','.cmd'), 'Нужен KiCad CLI')
    exe = str(Path(exe).absolute())
    run = boardexport._run
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix='cam-') as tmp:
        work = Path(tmp)
        stage = work/'cam'
        version = run(exe, work, 'version')
        need(re.fullmatch(r'(?:9|10)\.\d+\.\d+', version), 'Стабильный KiCad CLI 9 или 10 не найден')
        inputs = boardexport._Inputs(board.parent, work/'source')
        source, _ = boardexport._stage(board, inputs)
        # Gerber and DRC must both refer to the stored zone fill. Do not edit the project
        # or recompute zones in just one of these two commands.
        report = work/'report.json'
        run(exe, source.parent, 'pcb', 'drc', '--all-track-errors', '--format', 'json',
            '--severity-all', '-o', report, source)
        drc = rulecheck.inspect_report(report)
        need(drc['source'] == source.name and drc['kind'] == 'drc' and drc['kicad_version'] == version
             and (drc['included_severities'] is None or set(drc['included_severities']) == set(rulecheck.LEVELS)),
             'DRC не относится к контрольному экспорту')
        out = str(stage)+os.sep
        run(exe, source.parent, 'pcb', 'export', 'gerbers', '--no-protel-ext', '--precision', '6',
            '--layers', ','.join(LAYERS), '-o', out, source)
        run(exe, source.parent, 'pcb', 'export', 'drill', '--excellon-separate-th', '-o', out, source)
        meta = inspect_cam(source, stage)
        hashes = inputs.verify()
        need(all(pcb.digest(work/'source'/k) == v for k,v in hashes.items()),
             'Контрольные входы изменились при запуске KiCad')
        meta.update(inputs=hashes, kicad=version, drc=drc['summary'], by_type=drc['counts_by_type'],
                    project_file=source.with_suffix('.kicad_pro').is_file())
        stage.rename(folder)
        return meta
