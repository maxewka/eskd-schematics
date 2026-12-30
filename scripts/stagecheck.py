"""Сверка монтажной карты XLSX, групповых BOM и страниц инструкции без правки исходников."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from projectaudit import bom_refs, MAX_EXPANDED_REFS


# The profile describes a supported export, not a normative document format.
BOM = ("Монтаж", "Позиции", "Шт.", "Номинал / функция", "Тип", "MPN", "Посадочное место")
JOBS = ("Плата", "Поз.", "Этап", "Номинал", "Тип", "MPN")
ACTIONS = {"Установить": "fit", "DNP": "skip", "Пайка": "bridge"}
REF = re.compile(r"[A-Za-zА-Яа-яЁё_]+[0-9]+[A-Za-zА-Яа-яЁё]?")
SCOPE = ("Сверены только перечисленные источники. Фактический монтаж, распиновка, "
         "режим включения, безопасность и готовность к выпуску требуют отдельной проверки.")


def exact(value):
    """Keep punctuation, scale, signs, case and internal spaces in identifiers."""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"Нужно текстовое поле или целое число, получено {value!r}")
    return str(value).strip()


def integer(v, loc, lower=0):
    if not re.fullmatch(r"[0-9]{1,7}", exact(v)) or int(v) < lower:
        raise ValueError(f"{loc}. Нужно целое число от {lower}")
    return int(v)


def rows(book, sheet, fields, optional=()):
    if sheet not in book.sheetnames:
        raise ValueError("Нет листа "+sheet)
    src = book[sheet]
    if (src.max_column or 0) > 256 or (src.max_row or 0) > MAX_EXPANDED_REFS+1:
        raise ValueError(f"{sheet}. Нужна выгрузка таблицы без лишних строк или столбцов")
    # Ignore stale dimensions recorded by some writers. Never trust cached formula values.
    src.reset_dimensions()
    it = iter(src.iter_rows())
    first = next(it, ())
    header = [exact(c.value) for c in first]
    if len(header)>256 or any(x and header.count(x)>1 for x in header):
        raise ValueError(f"{sheet}. Неоднозначные заголовки таблицы")
    indexes = {}
    for key in (*fields, *optional):
        if key in header:
            indexes[key] = header.index(key)
        elif key in fields:
            raise ValueError(f"{sheet}. Нет графы «{key}»")
    n = 0
    for i, cells in enumerate(it, 2):
        where = f"{sheet} · {i}"
        if i > MAX_EXPANDED_REFS+1 or len(cells)>256:
            raise ValueError(f"{where}. Превышены пределы чтения таблицы")
        if not any(c.value is not None for c in cells):
            continue
        row = {}
        for k, j in indexes.items():
            c = cells[j] if j < len(cells) else None
            if c is not None and c.data_type in ("f", "e"):
                raise ValueError(f"{where}. В графе {k} формула или ошибка, нужна проверенная выгрузка значений")
            row[k] = exact(c.value if c is not None else None)
        n += 1
        yield where, row
    if not n:
        raise ValueError(f"{sheet}. Нет записей")


def expand(s, loc, remaining):
    refs, _ = bom_refs(s, loc, remaining)
    if not refs or len(refs)>remaining or not all(REF.fullmatch(x) for x in refs):
        raise ValueError(f"{loc}. Некорректный список позиций или превышен лимит")
    if len(set(refs)) != len(refs):
        raise ValueError(f"{loc}. Повтор позиции в группе")
    return refs


def stamp(path):
    path = Path(path)
    return dict(name=path.name, sha256=sha256(path.read_bytes()).hexdigest())


class Review:
    def __init__(self):
        self.bom, self.jobs, self.stages = {}, {}, {}
        self.issues = []
        self.evidence = {}
        self.counts = {}

    def add(self, code, loc, text, key=None, *, note=False):
        self.issues.append(dict(level="review" if note else "error", code=code, location=loc,
                                board=key[0] if key else "", ref=key[1] if key else "", text=text))

    def compare_text(self, code, loc, key, a, b):
        if " ".join(a.split()) != " ".join(b.split()):
            self.add(code, loc, f"Номинал или функция «{a}» и «{b}». Сверь исполнение и назначение.",
                     key, note=True)

    def read(self, path, boards, jobs="Пайка", stages="Этапы", page_col="Стр. PDF"):
        sheets = [*boards, jobs, stages]
        if not boards or len(set(sheets)) != len(sheets) or any(not s.strip() for s in sheets):
            raise ValueError("Задай разные листы для плат, карты и этапов")
        if not page_col.strip() or page_col in ("Этап", "Позиции", "Плата"):
            raise ValueError("Задай отдельную графу для номера страницы")
        self.evidence["workbook"] = dict(**stamp(path), boards=list(boards), jobs=jobs, stages=stages,
                                         page_column=page_col)
        variants = defaultdict(lambda: defaultdict(list))
        with closing(load_workbook(path, read_only=True, data_only=False, keep_links=False)) as book:
            for board in boards:
                for loc, row in rows(book, board, BOM, ("LCSC",)):
                    refs = expand(row["Позиции"], loc, MAX_EXPANDED_REFS-len(self.bom))
                    action = ACTIONS.get(row["Монтаж"])
                    if not action or not all(row[k] for k in ("Тип", "Номинал / функция", "Посадочное место")):
                        raise ValueError(f"{loc}. Проверь вид монтажа, тип, номинал и посадочное место")
                    count = len(refs) if action=="fit" else 0
                    if integer(row["Шт."], loc) != count:
                        self.add("quantity", loc, f"Ожидалось {count} шт. в группе {row['Позиции']}")
                    if action == "fit" and not row["MPN"]:
                        self.add("missing-mpn", loc, "У устанавливаемой детали нет артикула")
                    if action == "bridge" and (row["MPN"] or row.get("LCSC")):
                        self.add("bridge-part", loc, "У операции с припоем указан покупной компонент")
                    for ref in refs:
                        key = (board, ref)
                        if key in self.bom:
                            raise ValueError(f"{loc}. Повтор {ref}, ранее {self.bom[key]['loc']}")
                        self.bom[key] = dict(row, loc=loc, action=action)
                        if action=="fit" and row["MPN"]:
                            variants[row["MPN"]][row["Посадочное место"]].append(f"{board} / {ref}")
            for loc, row in rows(book, jobs, JOBS, ("LCSC", "Статус")):
                board, ref, step = row["Плата"], row["Поз."], row["Этап"]
                key = (board, ref)
                if (board not in boards or not REF.fullmatch(ref) or not step or
                        not row["Номинал"] or not row["Тип"]):
                    raise ValueError(f"{loc}. Проверь плату, позицию, этап, номинал и тип")
                if key in self.jobs:
                    raise ValueError(f"{loc}. Повтор {board} / {ref}, ранее {self.jobs[key]['loc']}")
                self.jobs[key] = dict(row, loc=loc)
            step_boards = defaultdict(set)
            for k, item in self.jobs.items():
                step_boards[item["Этап"]].add(k[0])
            remaining = MAX_EXPANDED_REFS
            for loc, row in rows(book, stages, ("Этап", page_col, "Позиции"), ("Плата",)):
                step = row["Этап"]
                if not step or step=="DNP":
                    raise ValueError(f"{loc}. Ожидается этап монтажа")
                board = row.get("Плата")
                if board is None:
                    owners = step_boards[step]
                    if len(owners)!=1:
                        raise ValueError(f"{loc}. Этап {step} не определяет плату однозначно. Нужна графа «Плата»")
                    board = next(iter(owners))
                if board not in boards or (board, step) in self.stages:
                    raise ValueError(f"{loc}. Проверь плату и уникальность этапа {step}")
                refs = expand(row["Позиции"], loc, remaining)
                remaining -= len(refs)
                self.stages[board, step] = dict(refs=refs, page=integer(row[page_col], loc, 1), loc=loc)
        self.counts.update(bom=len(self.bom), jobs=len(self.jobs), stages=len(self.stages),
                           **{a:sum(r["action"]==a for r in self.bom.values()) for a in ACTIONS.values()})
        for mpn, types in variants.items():
            if len(types)>1:
                parts = " · ".join(f"{fp} — {', '.join(entries)}" for fp,entries in types.items())
                self.add("several-footprints", "BOM",
                         f"Один артикул {mpn} имеет разные посадочные места. Сохрани их в сводке. {parts}", note=True)
        for key in sorted(self.bom.keys() | self.jobs.keys()):
            b, j = self.bom.get(key), self.jobs.get(key)
            if not (b and j):
                self.add("membership", (b or j)["loc"], "Только в "+("BOM" if b else "карте"), key)
                continue
            loc = b["loc"]+" ↔ "+j["loc"]
            if (j["Этап"]=="DNP") != (b["action"]=="skip"):
                self.add("population", loc, "Этап и признак DNP расходятся", key)
            status = j.get("Статус", "").casefold()
            if ((b["action"]=="skip" and status in ("установлено", "запаяно", "припаяно", "смонтировано"))
                    or (b["action"]!="skip" and status in ("пропуск", "dnp", "не устанавливать"))):
                self.add("status", loc, f"Сверь отметку «{j['Статус']}» с заданием «{b['Монтаж']}»", key, note=True)
            for attr, code in (("MPN","mpn"), ("Тип","type"), ("LCSC","stock")):
                if b.get(attr) != j.get(attr):
                    self.add(code, loc, f"{attr} — «{b.get(attr)}» и «{j.get(attr)}»", key)
            self.compare_text("value",loc,key,b["Номинал / функция"],j["Номинал"])
        expected = defaultdict(set)
        for (board,ref), j in self.jobs.items():
            if j["Этап"]!="DNP":
                expected[board,j["Этап"]].add(ref)
        for k in sorted(self.stages.keys() | expected.keys()):
            group = self.stages.get(k, {})
            for ref in sorted(expected[k] ^ set(group.get("refs", []))):
                self.add("step-member", group.get("loc", stages), f"Проверь состав этапа {k[1]}", (k[0],ref))

    def compare_board(self, name, rev, path):
        from mountcheck import read_board
        self.evidence.setdefault("boards", {})
        bom = {ref:r for (board,ref),r in self.bom.items() if board==name}
        if name in self.evidence["boards"] or not bom or not rev.strip():
            raise ValueError("Проверь обозначение, повтор или ревизию платы "+name)
        source, items = read_board(Path(path))
        self.evidence["boards"][name] = source
        if source["revision"]!=rev:
            self.add("revision",name, f"Указана ревизия «{rev}», в плате «{source['revision']}». Сверка остановлена.")
            return
        excluded, compared = [], 0
        for ref in sorted(bom.keys() | items.keys()):
            key = (name, ref)
            item, b = items.get(ref), bom.get(ref)
            if not b and "exclude_from_bom" in item["flags"]:
                excluded.append(ref)
                continue
            if not (item and b):
                self.add("pcb-member",name,"Только в "+("BOM" if b else "плате"),key)
                continue
            compared += 1
            if item["dnp"] != (b["action"]=="skip"):
                self.add("pcb-dnp",b["loc"],"Проверь DNP на плате и в заказе",key,note=True)
            if "exclude_from_bom" in item["flags"] and b["action"]=="fit":
                self.add("pcb-excluded",b["loc"],"Устанавливаемая позиция исключена из BOM платы",key,note=True)
            fp = b["Посадочное место"]
            if fp not in (item["footprint"],item["footprint"].split(":")[-1]):
                self.add("pcb-footprint",b["loc"],f"В плате «{item['footprint']}», в BOM «{fp}»",key,note=True)
            if item["mpn"] != b["MPN"]:
                self.add("pcb-mpn",b["loc"],f"Плата «{item['mpn']}» и BOM «{b['MPN']}». Найди основание замены.",key,note=True)
        source.update(compared=compared,excluded=excluded,items=len(items))

    def compare_pdf(self, path, tables=(), columns=None):
        import pymupdf as fitz
        self.evidence["pdf"] = dict(**stamp(path), tables=tables or [], bounds=columns)
        if bool(tables)!=bool(columns):
            raise ValueError("Для печатного BOM нужны одновременно диапазоны страниц и границы граф")
        with fitz.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass:
                raise ValueError("Нужен доступный для чтения PDF")
            self.counts.update(pdf_pages=len(doc), stages_found=0)
            same_step = Counter(step for _,step in self.stages)
            for (name, step), s in self.stages.items():
                n = s["page"]
                place = f"{s['loc']} · PDF {n}"
                if n>len(doc):
                    self.add("no-page",place,f"Нет страницы для {name} / {step}")
                    continue
                text = doc[n-1].get_text()
                if same_step[step] > 1:
                    self.add("page-board", place, f"Этап {step} есть у нескольких плат. Сверь исполнение {name} по странице.",
                             note=True)
                # Exact label, never a numeric substring in another designator.
                if not re.search(r"(?<![\w.-])"+re.escape(step)+r"(?![\w.-])", text):
                    self.add("page-step",place,f"Не прочитана метка этапа {name} / {step}")
                else:
                    self.counts["stages_found"] += 1
                for ref in s["refs"]:
                    if not re.search(r"(?<![\w.-])"+re.escape(ref)+r"(?!\w)",text):
                        self.add("page-ref",place,"Нет отдельного обозначения в тексте страницы",
                                 (name, ref),note=True)
            if tables:
                self._tables(doc,tables,columns)

    def _tables(self, doc, tables, columns):
        # Four columns in page coordinates: stage, references, value/function, MPN.
        if len(columns)!=7 or not all(isfinite(x) and x>=0 for x in columns):
            raise ValueError("Нужны пять границ по X и две по Y в пунктах PDF")
        edges = columns[:5]
        top, bottom = columns[5:]
        if any(a>=b for a,b in zip(edges, edges[1:])) or top>=bottom:
            raise ValueError("Проверь порядок границ таблицы")
        boards = {b for b,_ in self.bom}
        found, pages = {}, set()
        printed_rows = 0
        for board, first, last in tables:
            first, last = integer(first,"PDF",1), integer(last,"PDF",1)
            if board not in boards or last<first or last>len(doc):
                raise ValueError(f"{board}. Проверь плату и диапазон страниц печатного BOM")
            for n in range(first, last+1):
                page = doc[n-1]
                if n in pages or page.rotation or edges[-1]>page.rect.width or bottom>page.rect.height:
                    raise ValueError(f"PDF {n}. Повтор, поворот или выход таблицы за страницу")
                pages.add(n)
                # Compare words by physical row, independent of stored text order.
                words = sorted((w for w in page.get_text("words") if top<=w[1]<bottom
                                and edges[0]<=w[0]<edges[-1]),key=lambda w:(round(w[1]),w[0]))
                seeds = [(w[1],w[4]) for w in words if w[0]<edges[1]]
                if not seeds or any(y2-y<4 for (y,_),(y2,_) in zip(seeds,seeds[1:])):
                    raise ValueError(f"PDF {n}. Не выделены отдельные строки по графе этапа")
                printed_rows += len(seeds)
                cells = [[[] for _ in range(3)] for _ in seeds]
                k = 0
                for x,y,x2,_,s,*_ in words:
                    if y<seeds[0][0]-2:
                        raise ValueError(f"PDF {n}. Данные выше первой строки этапа")
                    while k+1<len(seeds) and y>=seeds[k+1][0]-2:
                        k += 1
                    j = next(j for j in range(4) if x<edges[j+1])
                    if x2>edges[j+1]+.5:
                        raise ValueError(f"PDF {n}. Слово пересекает границу графы {j+1}")
                    if j:
                        cells[k][j-1].append(s)
                for k, (_,step) in enumerate(seeds):
                    loc = f"PDF {n} · строка {k+1}"
                    refs, label, mpn = (" ".join(v) for v in cells[k])
                    for ref in expand(refs,loc,MAX_EXPANDED_REFS-len(found)):
                        key = (board,ref)
                        if key in found:
                            raise ValueError(f"{loc}. Повтор {board} / {ref}, ранее {found[key]}")
                        found[key] = loc
                        b, job = self.bom.get(key), self.jobs.get(key)
                        if not job or not b or b["action"]=="skip":
                            self.add("print-extra",loc,"Лишняя, пропущенная в карте или DNP",key)
                            continue
                        if step!=job["Этап"]:
                            self.add("print-step",loc,f"Напечатано {step}, в карте {job['Этап']}",key)
                        if b["action"]=="fit" and mpn!=" ".join(job["MPN"].split()):
                            self.add("print-mpn",loc,f"Артикул «{mpn}» и «{job['MPN']}»",key)
                        elif b["action"]=="bridge" and mpn:
                            self.add("print-bridge",loc,f"У операции в графе артикула «{mpn}»",key,note=True)
                        self.compare_text("print-value",loc,key,label,job["Номинал"])
        expected = {key for key,b in self.bom.items() if b["action"]!="skip"}
        for key in sorted(expected-found.keys()):
            self.add("print-missing",self.bom[key]["loc"],"Позиция не найдена в таблицах PDF",key)
        self.counts.update(print_expected=len(expected),print_found=len(found.keys()&expected),
                           print_rows=printed_rows,print_positions=len(found),table_pages=len(pages))

    def select_stage(self, board, step):
        group = self.stages.get((board, step))
        if group is None:
            raise ValueError(f"Такого этапа нет в таблице этапов {board} / {step}")
        items = []
        for ref in group["refs"]:
            key = (board,ref)
            b, j = self.bom.get(key,{}), self.jobs.get(key,{})
            items.append(dict(ref=ref, action=b.get("Монтаж"), kind=j.get("Тип"), label=j.get("Номинал"),
                              mpn=j.get("MPN"), status=j.get("Статус"), step=j.get("Этап"),
                              bom=b.get("loc"), job=j.get("loc")))
        return dict(board=board, stage=step, page=group["page"], parts=items)

    def result(self):
        levels = Counter(row["level"] for row in self.issues)
        return dict(evidence=self.evidence, counts=self.counts, errors=levels["error"],
                    review=levels["review"], issues=self.issues, scope=SCOPE)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workbook",type=Path)
    cli.add_argument("--board",action="append",required=True,help="Лист BOM одной платы. Повтори для каждой")
    cli.add_argument("--jobs",default="Пайка")
    cli.add_argument("--stages",default="Этапы")
    cli.add_argument("--page-column",default="Стр. PDF")
    cli.add_argument("--step",nargs=2,metavar=("ЛИСТ","ЭТАП"),
                     help="Показать план этапа с номиналами. Замечания по всему комплекту сохраняются")
    cli.add_argument("--pcb",action="append",nargs=3,metavar=("ЛИСТ","РЕВИЗИЯ","ФАЙЛ"))
    cli.add_argument("--pdf", type=Path, help="Сверить текст на указанных в карте страницах")
    cli.add_argument("--table", action="append",nargs=3,metavar=("ЛИСТ","С","ПО"),
                     help="Лист BOM и страницы его печатной таблицы включительно")
    cli.add_argument("--bounds",nargs=7,type=float,metavar=("X0","X1","X2","X3","X4","Y0","Y1"))
    cli.add_argument("--json",action="store_true")
    args = cli.parse_args(argv)
    if (args.table or args.bounds) and not args.pdf:
        cli.error("Для таблиц нужен --pdf")
    check = Review()
    try:
        check.read(args.workbook,args.board,args.jobs,args.stages,args.page_column)
        for group in args.pcb or ():
            check.compare_board(*group)
        if args.pdf:
            check.compare_pdf(args.pdf,args.table,args.bounds)
        selected = check.select_stage(*args.step) if args.step else None
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,InvalidFileException,BadZipFile,
            ParseError,SyntaxError,ImportError) as exc:
        cli.error(str(exc))
    r = check.result()
    if selected:
        r["selected"] = selected
    if args.json:
        print(json.dumps(r,ensure_ascii=False,indent=2))
    else:
        m=r["counts"]
        print("BOM",m["bom"],"· в карте",m["jobs"],"· деталей",m["fit"],"· DNP",m["skip"],
              "· перемычек припоем",m["bridge"],"· этапов",m["stages"])
        for board, source in r["evidence"].get("boards",{}).items():
            print(board,"· ревизия",source["revision"],"· сопоставлено",source.get("compared",0),
                  "· исключено из BOM и отсутствует в ведомости",len(source.get("excluded",[])))
        if args.pdf:
            print("Метки этапов на указанных страницах",m["stages_found"],"из",m["stages"])
        if args.table:
            print("Найдены позиции в таблицах PDF",m["print_found"],"из",m["print_expected"])
        if selected:
            print("План по карте ·",selected["board"],selected["stage"],"· страница",selected["page"],
                  "· перед монтажом разбери замечания")
            for entry in selected["parts"]:
                print(" · ".join(entry[k] or "—" for k in ("ref","action","kind","label","mpn","status","job")))
        for row in r["issues"]:
            print(" · ".join(x for x in ("Проверить" if row["level"]=="review" else "Ошибка",
                              row["location"],row["board"],row["ref"],row["text"]) if x))
        print("Ошибок",r["errors"],"· проверить вручную",r["review"])
        print(SCOPE)
    return 1 if r["issues"] else 0


if __name__=="__main__":
    raise SystemExit(main())
