"""Keep the agent's reading map, engineering notes and rule cards in sync."""
import argparse
import re
from norms import ROOT, REF, database

START = '<!-- handbook:begin -->'
END = '<!-- handbook:end -->'
MAP_START = '<!-- routes:begin -->'
MAP_END = '<!-- routes:end -->'

# Reference sections stay whole. Their order here defines the single-file guide.
# The installed skill does not need to run the builder.
CHAPTERS = [
    ('Документ и редакция', 'Вид схемы, дата, территория, замена, поправки и ИУС', [
        ('standards', ['Какой документ нужен']),
        ('text-revisions', ['Что проверять по редакции 2019 года']),
        ('edition-cases', ['Как проверять редакцию и поправки']),
    ]),
    ('Электрические схемы', 'Э1–Э7, Э3, функциональные связи, нумерация, разрывы и переходы', [
        ('electrical', ['Состав и процессы', 'Принципиальная схема Э3', 'Коды элементов и цепи',
                        'Монтаж, подключение и размещение']),
        ('workflow', ['Компоновка', 'Позиции, УГО и проверки']),
        ('multisheet', ['Что рисовать']),
        ('catalog', ['Носитель и номиналы']),
    ]),
    ('Условные графические обозначения', 'Вид элемента, геометрия, свойства, полярность и выводы', [
        ('symbols', ['Выбор и проверка формы', 'Пассивные элементы и источники',
                     'Как выбрать вариант на шестом листе', 'Полупроводники и оптроны',
                     'Цифровые и аналоговые элементы', 'Контакты, земля и линии',
                     'Привязка к четырём корпусам']),
    ]),
    ('Земли и соединители', 'Независимые общие провода, PE, корпус, таблицы контактов', [
        ('grounds', ['Выбор обозначения', 'Проверка до и после отрисовки']),
        ('connector-standards', ['Когда подходит таблица', 'Какие требования относятся к геометрии',
                                 'Профиль навыка и контроль отпечатка']),
    ]),
    ('Сохранность схемы', 'До и после правки, иерархия, шины, скрытые выводы, плата и жгуты', [
        ('cad-cases', ['Контроль электрического смысла']),
    ]),
    ('Перечень элементов', 'Э3 ↔ ПЭ3, подбор, группы, DNP, количество и зоны', [
        ('pe3-print', ['Формирование перечня по Э3']),
    ]),
    ('Оформление листов', 'Носитель, форматы, рамки, шрифты, графы и проверка масштаба', [
        ('forms', ['1. Выбери документ и носитель', '2. Построй лист', '3. Сверь сетку по приложению Б',
                   '4. Заполни реквизиты', '5. Настрой линии, шрифт и зоны',
                   '7. Проверь результат в масштабе печати']),
    ]),
    ('Чертежи и монтаж', 'Платы, СБ, жгуты, кабели, МЭ, МЧ, ИМ и спецификации', [
        ('drawing-standards', ['Какую работу должен обеспечить документ', 'СБ с электромонтажом',
                               'Как составить спецификацию', 'Плата и печатный узел',
                               'Проверка листа и предел доказательств']),
        ('installation', ['Как различить МЧ, МЭ, СБ жгута, Э4, Э5 и ИМ',
                          'Проверка монтажного чертежа', 'Инструкция по монтажу или раздел РЭ']),
        ('ved', ['Выбор и порядок']),
        ('instruction', ['Что определяет содержание', 'Работа с незаполненным протоколом']),
        ('reels', ['Как читать раскрой', 'Когда дефицит нельзя закрыть общей длиной']),
        ('electromount-shop', ['Документы варианта В', 'Откуда берётся длина']),
        ('station', ['Как различить два одинаковых поста']),
        ('termination', ['Как проверить оба конца кабеля']),
        ('panel-template', ['Как сверить переднюю сторону и масштаб']),
        ('workshop', ['Как проверить один комплект']),
        ('install-fit', ['Как проверить посадку на объекте']),
        ('specification', ['Как проверить состав на одно изделие']),
        ('continuity', ['Как обнаружить перестановку и противоречие']),
        ('cable', ['От схемы до заготовки']),
        ('mounting', ['Как выбрать документ', 'Инженерная проверка']),
    ]),
    ('Исполнения', 'Групповые и базовые документы, корпуса, платы, применяемость', [
        ('variants', ['1. Выбор комплекта', '2. Обозначение и основная надпись',
                      '3. Корпус, крышка, панель и другие детали',
                      '4. СБ, спецификация и связанные документы', '5. Схемы и перечни']),
    ]),
    ('Технические требования', 'ТТ, ТХ, местные указания, запись и размещение на чертеже', [
        ('technical-requirements', ['1. Перед набором текста', '2. Выбор способа задания',
                                    '3. Состав и порядок ТТ', '4. Как написать проверяемый пункт',
                                    '5. Графическое оформление и размещение',
                                    '6. Подсказки по видам изделия', '7. Контроль перед выдачей']),
    ]),
    ('Текстовые документы и изменения', 'ТУ, ПМ, РЭ и ПС, критерии, доказательства и связанные правки', [
        ('document-decisions', ['Требование, проверка и фактический результат',
                                'Какие документы меняются вместе']),
    ]),
    ('Графики и измерения', 'Оси, шкалы, единицы, точность, осциллограммы и спектры', [
        ('graphs', ['Выбери способ представления', 'Оси и линии', 'Единицы и точность',
                    'Три координаты и характерные точки', 'Практические проверки электроники']),
    ]),
    ('Спорные случаи', 'Рекомендации и требования, ошибки масштаба, таблицы и примеры замечаний', [
        ('rule-cases', ['Разбор спорных требований']),
    ]),
]
REVIEW = 'Основания по видам КД'
TITLES = {
    'Состав и процессы': 'Структурная Э1 и функциональная Э2 по ГОСТ 2.702-2011',
    'Что рисовать': 'Межлистовые связи по ГОСТ 2.701-2008',
    'Принципиальная схема Э3': 'Принципиальная схема Э3 по ГОСТ 2.702-2011',
    'Монтаж, подключение и размещение': 'Монтаж, подключение и размещение по ГОСТ 2.702-2011',
    'Как выбрать вариант на шестом листе': 'Мощность резистора, отводы и измерительные приборы',
    'Как выбрать документ': 'Исходные данные для монтажа электронного узла',
    '3. Состав и порядок ТТ': 'Состав и порядок ТТ по ГОСТ Р 2.316-2023',
    '3. Корпус, крышка, панель и другие детали': 'Групповые чертежи по ГОСТ 2.113-75. Корпус, крышка и панель',
    '3. Сверь сетку по приложению Б': 'Сетка по приложению Б ГОСТ Р 2.104-2023',
}


def navigation():
    rows = ['| Раздел | Когда открыть |', '|---|---|']
    topics = [(title, hint) for title, hint, _ in CHAPTERS]
    topics.append((REVIEW, 'Краткая сверка решения с пунктом стандарта'))
    for i, (title, hint) in enumerate(topics, 1):
        label = f'{i:02} {title}'
        anchor = label.lower().replace(' ', '-')
        rows.append(f'| [{label}](#{anchor}) | {hint} |')
    return '\n'.join(rows)


def section(name, title, definitions=None):
    text = (REF/(name+'.md')).read_text(encoding='utf8')
    matches = list(re.finditer(r'^(#{2,3}) '+re.escape(title)+r'$', text, re.M))
    if len(matches) != 1:
        raise ValueError(f'{name} / {title}: {len(matches)} matches')
    match = matches[0]
    level = len(match[1])
    body = re.split(r'^#{1,'+str(level)+r'} ',text[match.end():],maxsplit=1,flags=re.M)[0].strip()
    if not body:
        raise ValueError(f'{name} / {title}: empty section')
    if level == 2:
        body = re.sub(r'^(#{3,}) ', r'#\1 ', body, flags=re.M)

    def link(m):
        url = m[1]
        if url.startswith(('http:', 'https:')):
            return m[0]
        if url.startswith('#'):
            url = name+'.md'+url
        return ']('+(url[3:] if url.startswith('../') else 'references/'+url)+')'

    body = re.sub(r'\]\(([^)]+)\)', link, body)
    # Copy only the reference links used by the selected section. Never silently
    # keep a stale definition when merging content from different documents.
    refs = dict(re.findall(r'^\[([^]\n]+)\]:\s+(\S+)', text, re.M))
    if definitions is not None:
        for key in re.findall(r'\]\[([^]\n]+)\]', body):
            if key not in refs:
                raise ValueError(f'{name} / {title}: unresolved link [{key}]')
            # Keep long mirror URLs in the source guide. The instruction retains
            # standard designations, clauses, and direct official links.
            if name == 'graphs' and refs[key].startswith('https://github.com/'):
                body = re.sub(r'\[([^]\n]+)\]\['+re.escape(key)+r'\]', r'\1', body)
                continue
            if definitions.setdefault(key, refs[key]) != refs[key]:
                raise ValueError(f'{name} / {title}: conflicting link [{key}]')
    if name == 'graphs' and title == 'Выбери способ представления':
        body += '\n\n[Источники по диаграммам и границы проверки](references/graphs.md#где-проверять-требования).'
    title = TITLES.get(title, title)
    return '### '+re.sub(r'^\d+\. ', '', title)+'\n\n'+body


def material():
    parts, definitions = [], {}
    for i, (heading, _, sources) in enumerate(CHAPTERS, 1):
        parts.append(f'## {i:02} {heading}')
        for name, titles in sources:
            parts.extend(section(name, title, definitions) for title in titles)
    _, cards = database()
    rows = [f'## {len(CHAPTERS)+1:02} {REVIEW}', '',
            'Рабочие пересказы для указанных редакций. В последней графе приведён способ проверки. '
            'Для Э3 и ПЭ3 используй также подробные разделы выше.', '',
            '| Область | Источник | Решение | Как проверить |','|---|---|---|---|']
    for key, r in cards.items():
        if key.startswith(('D-', 'N-', 'V-', 'M-', 'B-')) or key in ('E1', 'E2', 'S-Path', 'P-Inline', 'P-Zone'):
            anchor = r['clause'].replace('табл.', 'табл. ') if r['clause'].startswith('табл.') else 'п. '+r['clause']
            cells = (r['scope'], r['standard']+', '+anchor, r['rule'], r['check'])
            rows.append('| '+' | '.join(cell.replace('|', r'\|') for cell in cells)+' |')
    parts.append('\n'.join(rows))
    if definitions:
        parts.append('\n'.join(f'[{key}]: {value}' for key, value in definitions.items()))
    return '\n\n'.join(parts)


def sync(text):
    # Reject duplicate, swapped or missing boundaries before any write.
    for marker in (MAP_START, MAP_END, START, END):
        if text.count(marker) != 1:
            raise ValueError(f'Expected exactly one {marker}')
    head, tail = text.split(MAP_START)
    _, tail = tail.split(MAP_END)
    lead, tail = tail.split(START)
    _, foot = tail.split(END)
    return (head+MAP_START+'\n\n'+navigation()+'\n\n'+MAP_END+lead+
            START+'\n\n'+material()+'\n\n'+END+foot)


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
