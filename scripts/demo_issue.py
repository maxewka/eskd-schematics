"""Build a synthetic three-page KiCad project from the included RC example."""
import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile
from uuid import NAMESPACE_URL, uuid5


def uid(label):
    return str(uuid5(NAMESPACE_URL, 'eskd-schematics/synthetic-rc/'+label))


def generate(out):
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    src = Path(__file__).resolve().parents[1]/'examples'/'kicad-rc'
    template = (src/'rc.kicad_sch').read_text(encoding='utf8')
    main = uid('root')
    title = '(title_block (title "Два канала RC")(rev "A")(comment 1 "ПРИМЕР Э3")(comment 7 "1"))'
    root = [f'''(kicad_sch (version 20250114)(generator "eeschema")(generator_version "9.0")
(uuid "{main}") (paper "A4" portrait) {title}
(lib_symbols)''']
    # The traversal and file names intentionally do not specify the page order.
    for i in [3, 2]:
        y = 80+(i-2)*65
        root.append(f'''(sheet (at 67.31 {y}) (size 91.44 38.1)
(stroke (width 0.35)(type solid)) (fill (color 0 0 0 0))
(uuid "{uid(str(i))}")
(property "Sheetname" "Канал {i-1}" (at 67.31 {y-3.81} 0)
(effects (font (size 2.5 2.5)) (justify left bottom)))
(property "Sheetfile" "filter.kicad_sch" (at 67.31 {y+42} 0)
(effects (font (size 2.5 2.5)) (justify left top) (hide yes)))
(instances (project "twin" (path "/{main}" (page "{i}")))))''')
    for i,(label,y) in enumerate([('Два независимых канала',48),('Фильтр на листе 2',99),
                                  ('Фильтр на листе 3',164),('Учебный пример',207)]):
        root.append(f'''(text "{label}" (exclude_from_sim no) (at 113 {y} 0)
(effects (font (size 3.5 3.5) (thickness 0.35))) (uuid "{uid("text"+str(i))}"))''')
    root.append('(sheet_instances(path "/" (page "1")))(embedded_fonts no))')
    def repeat(m):
        names = {"R1":"R2","C1":"C2","XS1":"XS3","XS2":"XS4"}
        first = m[1]
        return (f'(instances(project "twin"(path "/{main}/{uid("3")}" (reference "{names[first]}")(unit 1))'
                f'(path "/{main}/{uid("2")}" (reference "{first}")(unit 1))))')
    child = re.sub(r'\(instances\(project "rc"\(path "/[^"]+" \(reference "([^"]+)"\)\(unit 1\)\)\)\)',
                   repeat,template)
    child = re.sub(r'^\(title_block.*$',title,child,flags=re.M)
    child = child.replace('(sheet_instances(path "/" (page "1")))','')
    child = re.sub(r'^\(text "Учебный пример".*$','',child,flags=re.M)
    if child.count('(project "twin"') != 4:
        raise ValueError('Изменился формат учебного RC')
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)/'demo'
        stage.mkdir()
        for f in ('sym-lib-table','ESKD_RC.kicad_sym','eskd-e3-electronic.kicad_wks'):
            shutil.copyfile(src/f,stage/f)
        project = json.loads((src/'rc.kicad_pro').read_text(encoding='utf8'))
        project['meta']['filename'] = 'twin.kicad_pro'
        (stage/'twin.kicad_pro').write_text(json.dumps(project,indent=2),encoding='utf8')
        (stage/'twin.kicad_sch').write_text('\n'.join(root)+'\n',encoding='utf8')
        (stage/'filter.kicad_sch').write_text(child,encoding='utf8')
        (stage/'grounds.csv').write_text('Domain,Role,Reference,Pin\n'
                  'A,RETURN,XS1,2\nA,RETURN,XS2,2\nA,RETURN,C1,2\n'
                  'B,RETURN,XS3,2\nB,RETURN,XS4,2\nB,RETURN,C2,2\n',encoding='utf8')
        (stage/'eskd-contacts.csv').write_text('Reference,Pin,Circuit\n'+
                 ''.join(f'XS{i},1,{"Вх." if i%2 else "Вых."}\nXS{i},2,Общ.\n' for i in range(1,5)),encoding='utf8')
        (stage/'title.json').write_text(json.dumps(dict(code="ПРИМЕР Э3",version="1",
                 organization="Учебная лаборатория",stamp=dict(developer="Автор А.",checker="Эксперт Б.",
                 group="Группа А-01")),ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        stage.rename(out)
    return out/'twin.kicad_sch'


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    try:
        print(generate(cli.parse_args().out))
    except (OSError,ValueError) as err:
        cli.error(str(err))
