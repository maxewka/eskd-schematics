"""Generate and inspect a draft from a trusted, already annotated single-sheet KiCad copy."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

import fitz
import gostcheck
import inventory
import kicadprint
import listcheck
import listpdf
import norms
import pdfcheck
import pe3
import pe3pdf
import pe3xlsx
import visualaudit
from fontpaths import drawing_font
from printfont import describe


def draft(parts, target):
    rows = []
    for ref, (fields, _) in parts.items():
        value, mpn, _, included, dnp, _ = fields
        rows.append(dict(Reference=ref, Value=value, MPN=mpn, in_bom=included, DNP=dnp))
    result = pe3.transform(rows, [])
    with target.open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(pe3pdf.HEADER)
        writer.writerows(pe3.grouped_rows(result))
    return [f'{r} — {note}' for r,_,_,note in result if note]


def review(path, form, font, electronic, zones, notes):
    folder = path.with_suffix('.review')
    report = visualaudit.audit(path, folder, positions=form=='E3', font=font, frame=True, layers=True)
    if report['findings']:
        notes.append(f"{form} — см. {folder.name}/review.pdf, замечаний {len(report['findings'])}")
    info = describe(font)
    gostcheck.verify_metrics(info)
    notes.extend(gostcheck.audit(path, info))
    refs = set()
    with fitz.open(path) as doc:
        for i, page in enumerate(doc, 1):
            _, found, flags = pdfcheck.inspect(page,'A4' if form=='PE3' else None,None,visible_only=True)
            refs.update(found)
            flags.extend(pdfcheck.check_frame(page, form, i==1, electronic, zones))
            notes.extend(f'{form} лист {i} — {s}' for s in flags)
            scale = min(120/72, 3000/max(page.rect.width,page.rect.height))
            page.get_pixmap(matrix=fitz.Matrix(scale,scale)).save(folder/f'{i:03}.png')
    return refs


def build(args):
    input_file = args.sch.resolve(strict=True)
    digest = sha256(input_file.read_bytes()).hexdigest()
    dest = args.out.absolute()
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    parts, sheets = inventory.collect(input_file)
    if len(sheets)!=1:
        raise ValueError('Нужен один лист. Для иерархии используй projectaudit.py и отдельный маршрут.')
    font = drawing_font(args.font)
    _, cards = norms.database()
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/'draft'
        stage.mkdir()
        table = stage/'PE3.csv'
        notes = []
        titles = inventory.children(inventory.parse(input_file), 'title_block')
        title = titles[0] if len(titles)==1 else []
        original_name = inventory.field(title,'title').strip()
        name = args.name or original_name or 'Черновик'
        if not original_name or name != original_name:
            notes.append('Сверь наименование изделия в Э3 и ПЭ3.')
        codes = [c[2].strip() for c in inventory.children(title,'comment')
                 if len(c)==3 and c[1]=='1' and c[2].strip().endswith(' Э3')]
        derived = codes[0][:-2]+'ПЭ3' if len(codes)==1 else ''
        code = args.code or derived or 'ПЭ3'
        if not args.code:
            notes.append('Подтверди обозначение ПЭ3 из комментария 1.' if derived else
                         'Уточни полное обозначение ПЭ3.')
        elif derived and code != derived:
            notes.append('Проверь различие обозначений с комментарием 1 схемы.')
        if args.list:
            table.write_bytes(args.list.read_bytes())
        else:
            notes.extend(draft(parts, table))
        items = pe3pdf.read_items(table)
        zones = bool(items[0].zone)
        refs = {f'{i.prefix}{i.start}' for i in items}
        if set(parts) != refs:
            raise ValueError(f'Только Э3 {sorted(set(parts)-refs)}, только ПЭ3 {sorted(refs-set(parts))}')
        kicadprint.export(input_file, stage/'E3.pdf', font, drawing_sheet=args.frame)
        for mod, ext in [(pe3pdf,'pdf'), (pe3xlsx,'xlsx')]:
            mod.generate(table, stage/('PE3.'+ext), name, code, font_path=font,
                         version=args.version, organization=args.organization)
        listpdf.check(table, stage/'PE3.pdf', font_path=font)
        listcheck.check(table, stage/'PE3.xlsx')
        seen = review(stage/'E3.pdf','E3',font,args.electronic,False,notes)
        review(stage/'PE3.pdf','PE3',font,bool(args.version),zones,notes)
        for missing in sorted(refs-seen):
            notes.append(f'{missing} — не распознано отдельно в Э3, проверь видимость')
        if not args.version:
            notes.append('Версия ПЭ3 не задана. Уточни носитель и графу 35.')
        if sha256(input_file.read_bytes()).hexdigest()!=digest:
            raise ValueError('Схема изменилась во время сборки')
        manual = ['Подтвердить актуальные редакции, изменения и состав по ТЗ',
                  'Проверить ревизию, коды, штамп и полномочия подписантов',
                  'Сверить УГО, значения, выводы, перечень, DNP, сети, ERC и печать 1:1']
        ids = ['E-List','E-Symbol','E-Pin','P-A4','F-Frame','F-Size','N-Date']
        report = dict(status='Черновик', source_sha256=digest, positions=sorted(refs),
                      findings=notes, manual=manual, rules=[cards[k] for k in ids],
                      files={p.relative_to(stage).as_posix():sha256(p.read_bytes()).hexdigest()
                             for p in stage.rglob('*') if p.is_file()})
        (stage/'checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        (stage/'CHECK.md').write_text('# Черновик Э3 и ПЭ3\n\nСверены позиции исходника и CSV, '
            'строки PDF и XLSX. Рендер и пометки находятся в папках review.\n\n'
            + '\n'.join('- '+s for s in notes+manual)+'\n',encoding='utf8')
        stage.rename(dest)
        return notes


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('sch', type=Path)
    cli.add_argument('out', type=Path)
    cli.add_argument('--name')
    cli.add_argument('--code', help='Полное обозначение перечня')
    cli.add_argument('--organization', default='')
    cli.add_argument('--version', default='', help='Версия ПЭ3')
    cli.add_argument('--electronic', action='store_true',help='Проверять графу 35 на Э3')
    cli.add_argument('--font',type=Path)
    cli.add_argument('--frame',type=Path)
    cli.add_argument('--list',type=Path,help='Проверенный плоский CSV с тем же набором позиций')
    cli.add_argument('--strict',action='store_true')
    a = cli.parse_args()
    try:
        findings = build(a)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, csv.Error) as e:
        cli.error(str(e))
    print('Черновик',a.out/'CHECK.md','Замечаний',len(findings))
    raise SystemExit(int(a.strict and bool(findings)))
