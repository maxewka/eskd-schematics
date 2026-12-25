"""Проверка выбранных смысловых ограничений в инструкции, справке и карточках."""
import argparse
import csv
import json
import re
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Entries use ID:modality+clause. The same clause may support distinct claims.
SOURCES = {
    "ГОСТ 2.701-2008": """S-Scale:!5.3.1 S-Flow:!5.3.2 S-Gap:!5.3.4 S-Stroke:!5.4.3 S-Rotate:+5.4.4
            S-Width:!5.5.1 S-Preferred:~5.5.1 S-Path:!5.5.2 S-Link:!5.5.3 P-Separate:!5.7.1
            P-Inline:!5.7.3 P-A4:!5.7.4 P-Zone:!5.7.5 P-Sort:!5.7.6 P-Blank:+5.7.6""",
    "ГОСТ 2.702-2011": """E1:!5.1.1 E2:!5.2.1 E3:!5.3.1 E-State:!5.3.3 E-Symbol:!5.3.4 E-Number:!5.3.9
            E-Order:!5.3.10 E-Label:!5.3.11 E-Split:!5.3.14 E-List:!5.3.18 E-Pin:!5.3.21
            E-Port:~5.3.25 E-Sum:!5.3.28 E4:!5.4.1 E5:!5.5.1 E6:!5.6.1 E7:!5.7.1""",
    "ГОСТ 2.710-81": "E-Code:!2.1",
    "ГОСТ 2.721-74": "E-Ground:!табл.6б",
    "ГОСТ 2.728-74": "E-R:!2",
    "ГОСТ 2.301-68": "F-Paper:!4",
    "ГОСТ 2.304-81": "F-Height:!1.2 F-Size:!2.2",
    "ГОСТ Р 2.104-2023": "F-Frame:+5.1",
    "ГОСТ Р 2.316-2023": "T-Place:!6.2 T-Large:+6.3 T-Items:!6.6 T-Spec:!6.8 T-Title:!6.9",
    "ГОСТ Р 2.102-2023": "D-Main:!5.5 D-Set:!5.10 D-SB:!4.2.5 D-VO:!4.2.6 D-GCH:!4.2.8 D-Use:>4.2.30",
    "ГОСТ Р 2.106-2019": "D-SP:!4.2.2 D-Family:>4.2.22 D-Tests:!4.11.8",
    "ГОСТ 2.114-2016": "D-TU:!4.4",
    "ГОСТ 2.113-75": "V-Common:!1.2 V-Table:!4.1.1",
    "ГОСТ 2.305-2008": "M-View:!4.4",
    "ГОСТ 2.307-2011": "M-Dim:!4.6",
    "ГОСТ 2.417-91": "B-Board:!5 B-Series:~6",
    "ГОСТ 2.111-2013": "N-Date:!7.1 N-Log:!7.7",
}
EXPECTED = {
    key: (standard, spec[1:], spec[0])
    for standard, entries in SOURCES.items()
    for key, spec in (entry.split(":") for entry in entries.split())
}
# Only anchors whose loss changes the applicability of the rule.
QUALIFIERS = {
    "S-Scale": (r"без масштаба",),
    "S-Path": (r"наклонн.{0,30}(?<!не )\bдопустим",),
    "S-Link": (r"без стрел",),
    "P-Separate": (r"электрон.{0,40}самостоят", r"бумаг.{0,30}возмож"),
    "P-Inline": (r"минимум 12 мм",),
    "P-A4": (r"\b[аa]4\b",),
    "P-Zone": (r"при .{0,30}зон",),
    "P-Blank": (r"допускает", r"число не задано"),
    "E-State": (r"отключенн", r"обоснован", r"пояснен"),
    "E-Port": (r"(?<!не )рекоменд",),
    "E-Label": (r"(?<!не )допускается внутри",),
    "E-Pin": (r"оба источника.{0,15}не дают",),
    "E-Sum": (r"для заданного значени",),
    "E-Code": (r"прописные латинские",),
    "F-Size": (r"1[.,]8 только для б и не рекоменду",),
    "F-Frame": (r"2а (?:либо|или) (?:снова )?1\b",),
    "T-Large": (r"(?:крупнее|больше) [аa]4", r"от 10 мм", r"до 185 мм", r"15-20 мм"),
    "T-Title": (r"при наличии", r"иначе.{0,15}опускают"),
    "M-Dim": (r"исключения для справочных",),
    "N-Date": (r"на момент контроля",),
}
NUM = r"(\d+(?:[.,]\d+)?)"
RANGE = re.compile(r"(?<![\d.])" + NUM + r"\s*(?:-|до|…)\s*" + NUM + r"(?![\d.]\d)")
GAPS = {
    r"лини(?:ями|й) (?:одного )?уго": 1,
    r"отдельн\w* уго": 2,
    r"параллельн\w* (?:лини\w* )?(?:взаимо)?связ\w*": 3,
}
PROFILE = {
    r"головка и (?:каждая )?строк[аи] (?:\| )?по ": 8,
    r"«конт\.?» (?:\| )?": 10,
    r"«цепь» (?:\| )?(?:от )?": 15,
    r"высота (?:прописной буквы|букв) ": "2.5",
}


def clean(text):
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text)
    text = text.casefold().replace("ё", "е").replace("**", "").replace("`", "")
    return " ".join(re.sub("[‑–—−]", "-", text).split())


def numbers(values):
    return tuple(Decimal(v.replace(",", ".")) for v in values)


def dimensions(text, key):
    """Match quantities by object, never by order of appearance."""
    if key in ("S-Width", "S-Preferred") or re.search(
            r"(?:толщин|диапазон|рекоменд).{0,50}(?:связ|проводник)|(?:связ|проводник).{0,40}(?:диапазон|толщин|рекоменд)", text):
        found = False
        for match in RANGE.finditer(text):
            prefix = text[:match.start()].rsplit(" мм", 1)[-1][-55:]
            if not key and not re.search(r"связ|толщин|диапазон|рекоменд|обязател", prefix):
                continue
            if re.search(r"\d\.\d+\.$|гост (?:р )?$", prefix) or re.match(r"\.\d", text[match.end():]):
                continue
            found = True
            recommended = bool(re.search(r"рекоменд\w*(?: диапазон| толщина)? (?:- )?(?:от )?$", prefix))
            if (key == "S-Preferred" and not recommended) or (key == "S-Width" and recommended):
                yield f"{key}. Проверь различие рекомендации и допустимого диапазона"
            expected = ("0.3", "0.4") if recommended else ("0.2", "1.0")
            if numbers(match.groups()) != numbers(expected):
                yield "S-Preferred. Рекомендация 0,3–0,4 мм" if recommended else "S-Width. Диапазон 0,2–1,0 мм"
        if key in ("S-Width", "S-Preferred") and not found:
            yield f"{key}. Не удалось сверить диапазон толщины"
    for obj, value in GAPS.items():
        matches = re.findall(obj + r" (?:- )?(?:от |не менее |минимум )?" + NUM, text)
        if (key == "S-Gap" and not matches) or any(numbers([v])[0] != value for v in matches):
            yield f"S-Gap. Проверь минимум {value} мм для соответствующего вида просвета"
    if "6.8.5" in text:
        for value in re.findall(r"высота строк (?:должна быть )?(?:не менее |от )" + NUM + " мм", text):
            if numbers([value])[0] != 8:
                yield "ГОСТ Р 2.105-2019, п. 6.8.5. Минимум высоты строки 8 мм"
    if "верхн" in text and "угол" in text and "рамк" in text:
        for obj, value in ((r"верхней рамки (?:от |не менее )", 10), (r"ширин\w* (?:каждой )?до ", 185)):
            for n in re.findall(obj + NUM, text):
                if numbers([n])[0] != value:
                    yield f"T-Large. Проверь размер {value} мм по п. 6.3"
        for pair in re.findall(r"промежут\w* (?:от )?" + RANGE.pattern, text):
            if numbers(pair) != (15, 20):
                yield "T-Large. Между колонками ТТ 15–20 мм"
    if re.search(r"«конт\.?»|«цепь»|клеммник|таблиц\w* контакт|компактн\w* профил|головка и (?:каждая )?строк", text):
        for obj, value in PROFILE.items():
            for n in re.findall(obj + NUM + r" мм", text):
                if numbers([n])[0] != Decimal(value):
                    yield f"Профиль соединителя. Проверь {value} мм, указано {n} мм"
    if "стартовые ширины" in text and "конт." in text:
        for pair in re.findall("стартовые ширины " + NUM + " и " + NUM + " мм", text):
            if numbers(pair) != (10, 15):
                yield "Профиль соединителя. Стартовые ширины граф 10 и 15 мм"
    if "контакт" in text or "сетк" in text:
        for w, h in re.findall(NUM + r"\s*[×хx]\s*" + NUM + r" мм", text):
            if re.search(r"двухконтакт|двух (?:коротких строк|контактов)|два контакта", text) and numbers([w, h]) != (25,24):
                yield "Профиль соединителя. Начальная сетка двух контактов 25 × 24 мм"


def clauses(text):
    return re.split(r"(?<!\bп)(?<!\bрис)(?<!\bсм)\. +|[;|]", text)


def polarities(text):
    """Compare only complete, equally scoped propositions with one modality."""
    modal = r"\b(не допускается|запрещается|нельзя|разрешается|допускается|можно|необходимо|требуется)\b"
    for phrase in clauses(text):
        parts = re.split(modal, phrase.strip(" .-"))
        if len(parts) != 3 or parts[0].endswith("не ") or "?" in phrase:
            continue
        left, mode, right = parts
        if len(right.split()) < 3:
            continue
        forbidden = mode in {"не допускается", "запрещается", "нельзя"}
        yield (left, right), forbidden


def statements(text):
    """Local clauses keep paper, electronic, general and special cases separate."""
    for phrase in clauses(text):
        if not phrase:
            continue
        def has(pattern):
            return re.search(pattern, phrase)
        if has(r"межлистов|на другой лист|у обрыва") and has(
                r"\bсо? стрелк|(?<!не )(?:ставь|поставь|поставить|нужна|требуется|добавь) стрелк|стрелк\w* обязательн"):
            yield "S-Link. Межлистовой обрыв выполняют без стрелки"
        if has(r"электронн") and has(r"переч|пэ3") and has(
                r"(?<!не )на первом листе|\bне (?:нужен|требуется|обязательно|выполняют)|можно (?:встроить|поместить)|лишь рекоменд"):
            yield "P-Separate. В электронной КД перечень самостоятельный"
        if has(r"(?:последующ|втором|второго)") and has(r"только 2а|только форм\w* 2а|исключительно 2а|форм\w* 1 (?:нельзя|запрещ|недопуст)") and not has(
                r"генератор|шаблон|профил|пример|макет|переч|пэ3|текстов"):
            yield "F-Frame. Для последующих графических листов допустима также форма 1"
        if has(r"(?:5\.3\.25|взамен уго|вместо уго|для всех разъемов)") and has(
                r"(?<!не )обязательн\w* таблиц|таблиц\w*.{0,25}(?<!не )обязательн|(?<!не )требует таблиц"):
            yield "E-Port. Таблица взамен входного или выходного УГО рекомендована"
        if has(r"гост|стандарт|5\.3\.25") and has(r"«конт\.?»|«цепь»|25\s*×\s*24|головк\w* и строк") and has(
                r"(?<!не )требует|(?<!не )предписыва|(?<!не )обязательн|по гост") and not has(r"профил|предпочтен|шаблон"):
            yield "Профиль соединителя. Размеры сетки не заданы п. 5.3.25"
        if has(r"групп|буквенн|пэ3|переч|5\.7\.6|гост|стандарт") and has(
                r"(?:пуст\w*|свободн\w*|незаполненн\w*) строк"):
            if has(r"групп|буквенн|пэ3|переч") and has(r"\b(?:две|двух|двумя|три|несколько|[02-9]|\d{2,}) (?:пуст|свободн)|без пуст|\bне оставляй|\bне нужна|\bне требуется"):
                yield "Профиль ПЭ3. Между буквенными группами в пределах листа одна пустая строка"
            if has(r"гост|стандарт|5\.7\.6") and not has(r"не требует|не предписыв|не обязательн|не задан") and has(r"(?<!не )требует|(?<!не )предписыва|(?<!не )обязательн|по гост") and not has(r"пользовател|профил"):
                yield "P-Blank. Резерв допускается, точное число строк выбрал пользователь"
        if has(r"на (?:формате |листе )?[аa]4\b") and has(r"прав\w* верхн\w* угол|верхн\w* прав\w* угол") and not has(r"не допуска|нельзя|запрещ"):
            yield "T-Large. Вариант размещения ТТ относится к форматам крупнее А4"
        if has(r"1[.,]8(?: мм)? ") and has(r"для (?:типа )?а\b|(?<!не )рекомендуется") and has(r"шрифт|тип[а]? [аб]\b"):
            yield "F-Size. Размер 1,8 только для типа Б и не рекомендуется"
        if has(r"не допускаются наклонные|наклонные участки (?:запрещены|недопустимы)|диагонали всегда запрещены"):
            yield "S-Path. Отдельные наклонные участки допустимы"
        if has(r"между (?:буквенными )?группами|при смене буквенных групп") and has(r"без разделител|не ставь разделител"):
            yield "Профиль ПЭ3. Разделитель нужен при смене буквенной группы в пределах листа"
        if has(r"(?<!не )обязательн\w* (?:только )?форм\w* 2а") and has(r"э3|графическ"):
            yield "F-Frame. Проверь допуск повторной формы 1"
        if has(r"6\.8\.5|в таблицах раздела 6") and has(r"головк") and has(
                r"отделя\w*.{0,35}одинарн|требует одинарн|обязательн\w* одинарн"):
            yield "ГОСТ Р 2.105-2019, п. 6.8.5. В общей таблице головку отделяют двойной линией"
        if has(r"5\.3\.25") and has(r"по возрастанию") and has(r"обязательн|только|строго") and not has(r"5\.3\.26"):
            yield "E-Port. Проверь различие порядка контактов в пп. 5.3.25 и 5.3.26"
        if has(r"пэ3|самостоятельн\w* переч") and has(r"(?:используй|выполня\w*|формат\w*) (?:на )?[аa][0123]\b") and not has(
                r"э3 на|формат\w* схемы|э4"):
            yield "P-A4. Для самостоятельного перечня проверь формат А4"
        if has(r"зон") and has(r"для графическ") and has(r"(?<!не )обязательн") and has(r"больше [аa]4|крупнее [аa]4"):
            yield "ГОСТ Р 2.104-2023, п. 5.4. Зоны для форматов крупнее А4 рекомендованы"
        if has("osifont") and has(r"для пэ3 нужен|печатн\w* копии э3 используй|для (?:итогов\w*|выпуска).*используй|используй.*для выпуска") and not has(
                r"чернов|старого|не используй|архив"):
            yield "Профиль печати. Для выпуска по умолчанию нужен GOST, проверь указание OSIFont"


def markdown(path):
    fence = None
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        marker = re.match(r"\s*(`{3,}|~{3,})", line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = None
        elif not fence and not re.match(r"\s*\[.*?\]:", line):
            yield n, clean(line)


def scan(root=None):
    """Return file, physical line and finding. No network or project access."""
    root = Path(root) if root is not None else ROOT
    ref = root / "references"
    issues = []

    def report(message):
        issues.append(dict(file=path.relative_to(root).as_posix(), line=n, message=message))

    claims = {}

    def compare_claims(text):
        for claim, forbidden in polarities(text):
            prior = claims.get((claim, not forbidden))
            if prior:
                report(f"Противоположные указания для одной формулировки, сверь также {prior}")
            claims.setdefault((claim, forbidden), f"{path.relative_to(root).as_posix()}:{n}")

    path = ref / "rules.csv"
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        for row in reader:
            n = reader.line_num
            key = row["id"]
            if key in seen:
                report(f"{key}. Повтор идентификатора")
            seen.add(key)
            if key in EXPECTED:
                standard, clause, kind = EXPECTED[key]
                if (row["standard"], row["clause"]) != (standard, clause):
                    report(f"{key}. Проверь основание, ожидалось {standard}, {clause}")
                if row["kind"] != kind:
                    report(f"{key}. Проверь модальность, ожидалось {kind}, указано {row['kind']}")
            text = clean(row["rule"])
            compare_claims(text)
            if key == "S-Preferred" and re.search(r"(?<!не )обязат|(?<!не )требует|запрещ", text):
                report("S-Preferred. Превращение рекомендации в требование")
            if key in {"E-Port", "P-Blank"} and re.search(r"(?<!не )обязательн|(?<!не )требует|не допускает", text):
                report(f"{key}. Проверь обязательность решения")
            if any(not re.search(p, text) for p in QUALIFIERS.get(key, ())):
                report(f"{key}. Не подтверждено условие или исключение, сверь п. {row['clause']}")
            for message in dimensions(text, key):
                report(message)
            for message in statements(text + ". " + clean(row["check"])):
                report(message)
    n = 1
    for key in sorted(EXPECTED.keys() - seen):
        report(f"{key}. Отсутствует контрольная карточка")
    for path in [root / "SKILL.md", *sorted(ref.glob("*.md"))]:
        for n, text in markdown(path):
            compare_claims(text)
            for message in dict.fromkeys([*dimensions(text, None), *statements(text)]):
                report(message)
    return issues


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args()
    issues = scan()
    if args.json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
    else:
        for item in issues:
            print("{file}:{line} {message}".format(**item))
        print(f"Замечаний по выбранным проверкам — {len(issues)}")
    raise SystemExit(int(bool(issues)))
