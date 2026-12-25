"""Synchronise selected reference sections inside the standalone skill entry point."""
import argparse
from pathlib import Path
import re
from norms import ROOT, REF, database

START = '<!-- handbook:begin -->'
END = '<!-- handbook:end -->'
# Keep the source sections whole. The skill remains usable without running this script.
SECTIONS = [
    ('workflow', ['Компоновка','Позиции, УГО и проверки']),
    ('electrical',['Принципиальная схема Э3','Коды элементов и цепи','Монтаж, подключение и размещение']),
    ('grounds',['Выбор обозначения','Проверка до и после отрисовки']),
    ('connector-standards',['Когда подходит таблица']),
    ('multisheet',['Что рисовать']),
    ('pe3-print',['Что подготовить в CSV','Группы и обозначения']),
    ('forms',['2. Построй лист','3. Сверь сетку по приложению Б','4. Заполни реквизиты','5. Настрой линии, шрифт и зоны']),
    ('technical-requirements',['3. Состав и порядок ТТ','4. Как написать проверяемый пункт','5. Графическое оформление и размещение']),
    ('variants',['3. Корпус, крышка, панель и другие детали']),
    ('drawing-standards',['Плата и печатный узел']),
    ('graphs',['Практические проверки электроники']),
]


def section(name, title):
    text = (REF/(name+'.md')).read_text(encoding='utf8')
    match = re.search(r'^(#{2,3}) '+re.escape(title)+r'$',text,re.M)
    if not match:
        raise ValueError(f'{name} / {title}')
    body = re.split(r'^#{1,'+str(len(match[1]))+r'} ',text[match.end():],maxsplit=1,flags=re.M)[0]
    def link(m):
        url = m[1]
        if url.startswith(('http:', 'https:')):
            return m[0]
        if url.startswith('#'):
            url = name+'.md'+url
        return ']('+(url[3:] if url.startswith('../') else 'references/'+url)+')'
    body = re.sub(r'\]\(([^)]+)\)',link,body.strip())
    heading = {'Что рисовать':'Межлистовые связи по ГОСТ 2.701-2008',
               'Принципиальная схема Э3':'Принципиальная схема Э3 по ГОСТ 2.702-2011',
               'Монтаж, подключение и размещение':'Монтаж, подключение и размещение по ГОСТ 2.702-2011',
               '3. Состав и порядок ТТ':'Состав и порядок ТТ по ГОСТ Р 2.316-2023',
               '3. Корпус, крышка, панель и другие детали':'Групповые чертежи по ГОСТ 2.113-75. Корпус, крышка и панель',
               '3. Сверь сетку по приложению Б':'Сетка по приложению Б ГОСТ Р 2.104-2023'}
    title = heading.get(title, title)
    return '## '+re.sub(r'^\d+\. ','',title)+'\n\n'+body


def material():
    blocks = [section(n,t) for n,titles in SECTIONS for t in titles]
    _,cards = database()
    rows = ['## Контрольные решения по видам КД', '',
            'Рабочие пересказы для указанных редакций. В последней графе приведён способ проверки. '
            'Для Э3 и ПЭ3 используй также подробные разделы выше.', '',
            '| Область | Источник | Решение | Как проверить |','|---|---|---|---|']
    for key,r in cards.items():
        if key.startswith(('D-','N-','V-','M-','B-')) or key in ('E1','E2','S-Path','P-Inline','P-Zone'):
            rows.append('| '+' | '.join((r['scope'],r['standard']+', п. '+r['clause'],r['rule'],r['check']))+' |')
    return '\n\n'.join(blocks+['\n'.join(rows)])


def sync(text):
    before, tail = text.split(START)
    _, after = tail.split(END)
    return before+START+'\n\n'+material()+'\n\n'+END+after


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--write',action='store_true')
    args = cli.parse_args()
    file = ROOT/'SKILL.md'
    text = file.read_text(encoding='utf8')
    updated = sync(text)
    if updated != text:
        if not args.write:
            raise SystemExit('Изменились разделы справочника. Проверь разницу и запусти handbook.py --write')
        file.write_text(updated,encoding='utf8')
