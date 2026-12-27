"""Сборка комплекта Э3 и ПЭ3 или проверка целостности готового каталога."""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path
from fontpaths import drawing_font
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from connectivity import read_pins, verify

FORMAT = "eskd-electronics/3"
MANIFEST = "manifest.json"
REQUIRED = {"E3.pdf", "PE3.pdf", "PE3.xlsx", "Review.pdf", "checks.json", "connections.csv",
            "source/E3.svg", "source/PE3.csv", "source/project.json", "source/pins.csv", "report.md"}


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 512), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def files(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Нужен каталог без ссылок. {folder}")
    paths = {}
    for p in sorted(folder.rglob("*")):
        name = p.relative_to(folder).as_posix()
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError(f"Недопустимый объект {name}")
        if p.is_file() and name != MANIFEST:
            paths[name] = digest(p)
    return paths


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"В описи повторяется ключ {key}")
        result[key] = value
    return result


def read_manifest(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_pairs)


def verify_release(folder):
    """Match the inventory, then check whether it describes a complete export."""
    actual = files(folder)
    data = read_manifest(folder / MANIFEST)
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("files"), dict):
        raise ValueError("Неизвестный формат manifest.json")
    expected = data["files"]
    required = REQUIRED.copy()
    # Do not dereference a path from the incoming manifest, even for an optional file.
    diffs = sorted(k for k in expected.keys() | actual.keys() if
                   k not in actual or k not in expected or actual[k] != expected[k])
    if diffs:
        raise ValueError(f"Состав или SHA-256 изменились. {', '.join(diffs)}")
    if "reference" in data:
        ref = data["reference"]
        if (not isinstance(ref, dict) or not isinstance(ref.get("name"), str)
                or not ref["name"].strip() or not isinstance(ref.get("sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}",ref["sha256"])):
            raise ValueError("Проверь имя и SHA-256 эталона reference")
    subset = {"print_svg":"E3-print.svg" in expected,
              "native":any(k.startswith("KiCad/") for k in expected),
              "visual":any(k.startswith("Review/") for k in expected)}
    for flag, in_files in subset.items():
        # Prior releases may omit a flag. Their actual files still need checking.
        if flag in data and (type(data[flag]) is not bool or data[flag] != in_files):
            raise ValueError(f"Флаг {flag} противоречит составу комплекта")
    has_audit = any(k.startswith("Audit/") for k in expected)
    if "cad" in data and ((data["cad"] is not None and not isinstance(data["cad"], dict))
                          or (data["cad"] is not None) != has_audit):
        raise ValueError("Раздел cad противоречит составу комплекта")
    if has_audit:
        required.update(("Audit/audit.json", "Audit/audit.md", "Audit/trace.csv"))
    if subset["native"]:
        required.update(("KiCad/scheme.kicad_sch", "KiCad/erc.json", "KiCad/checks.json",
                         "KiCad/connections.xml", "KiCad/mapping.csv", "source/native.json",
                         "KiCad/ESKD_Local.kicad_sym", "KiCad/scheme.kicad_pro", "KiCad/sym-lib-table",
                         "KiCad/native.pdf"))
        forms = {"KiCad/eskd-e3.kicad_wks", "KiCad/eskd-e3-electronic.kicad_wks"}
        if len(forms & expected.keys()) != 1:
            raise ValueError("Нужна одна рамка KiCad с расширением .kicad_wks")
    if subset["visual"]:
        required.update(("Review/report.json", "Review/review.pdf"))
    if not required.issubset(expected):
        raise ValueError(f"В описи отсутствуют {sorted(required - expected.keys())}")
    if subset["native"]:
        cfg = read(folder/"source/project.json")
        key = "eskd-e3-electronic" if cfg.get("version") else "eskd-e3"
        if f"KiCad/{key}.kicad_wks" not in expected:
            raise ValueError(f"Проверь соответствие формы KiCad версии документа. Нужна {key}")
    return len(actual)


def snapshot(project, source, reference, native):
    source.mkdir()
    names = ["project.json", "E3.svg", "PE3.csv"]
    if (project/"grounds.csv").exists() or (project/"grounds.csv").is_symlink():
        names.append("grounds.csv")
    if native or (project / "native.json").is_file():
        names.append("native.json")
    for name in names:
        shutil.copyfile(project / name, source / name)
    baseline = reference or project / "pins.csv"
    checksum = digest(baseline)
    pins = read_pins(baseline)
    if checksum != digest(baseline):
        raise ValueError("Эталон изменился во время чтения")
    changes = []
    if reference and (project / "pins.csv").is_file():
        prior = read_pins(project / "pins.csv")
        verify(prior, pins)
        changes = sorted({(name, pins[key]) for key, name in prior.items() if pins[key] != name})
    if not reference:
        shutil.copyfile(baseline, source / "pins.csv")
    else:
        with (source / "pins.csv").open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Reference", "Pin", "Net"])
            for (ref, pin), name in sorted(pins.items()):
                writer.writerow([ref, pin, name])
    if read_pins(source / "pins.csv") != pins:
        raise ValueError("Изменились контакты эталона")
    return dict(name=baseline.name, sha256=checksum, renamed=changes)


def reconcile(source, stage, schematic, board, bom, revision, checksum):
    """Match the actual hierarchical CAD inventory to the independently drawn E3."""
    import projectaudit
    doc = projectaudit.audit(schematic, board=board, bom=bom, revision=revision)
    if board and checksum != doc["board"]["sha256"]:
        raise ValueError("Плата изменилась в ходе сверки")
    notes = []
    for item in doc["issues"]:
        text = f'{projectaudit.compact(item["refs"])} · {item["message"]}'
        if item["level"] == "conflict":
            raise ValueError(text + ". Подробно проверь исходники через projectaudit.py")
        if item["level"] == "review":
            notes.append(text)
    parts = doc["parts"]
    info = read(source / "native.json").get("parts", {}) if (source / "native.json").is_file() else {}
    rows = {el.get("data-ref"): el for el in ET.parse(source / "E3.svg").getroot().iter()
            if el.get("data-eskd") == "part"}
    if set(parts) != set(rows):
        raise ValueError(f"Разный состав у схемы KiCad и Э3. {sorted(parts.keys() ^ rows.keys())}")
    with (source / "PE3.csv").open(encoding="utf-8-sig", newline="") as stream:
        listed = {r["Поз. обозначение"].strip().rstrip("*"):r["Наименование"] for r in csv.DictReader(stream)}
    checked = dict(parts=len(parts), ratings=0, mpn=0)
    trace = []
    for ref, part in parts.items():
        el = rows[ref]
        pos, rating = el.get("data-position", ref), el.get("data-value", "")
        if set(json.loads(el.attrib["data-pins"])) != set(part["pins"]):
            raise ValueError(f"{ref}. Набор выводов отличается от KiCad")
        if rating:
            a = projectaudit.value_si(ref, part["value"])
            b = projectaudit.value_si(ref, rating)
            if a is not None and b is not None:
                if a != b:
                    raise ValueError(f'{ref}. В KiCad «{part["value"]}», на Э3 «{rating}»')
                checked["ratings"] += 1
            elif rating != part["value"]:
                notes.append(f'{ref}. Вручную сверь запись «{part["value"]}» и «{rating}»')
        meta = info.get(ref, {})
        mpn = part["mpn"]
        if mpn and re.search(r"(?<![\w.-])" + re.escape(mpn) + r"(?![\w.-])", listed[pos]):
            checked["mpn"] += 1
        elif mpn:
            raise ValueError(f"{ref}. В ПЭ3 отсутствует артикул {mpn} из схемы")
        if "mpn" in meta and meta["mpn"] != mpn:
            raise ValueError(f"{ref}. В native.json и схеме разные MPN")
        if (source / "native.json").exists():
            if part["in_bom"] in ("yes","no") and (part["in_bom"]=="yes") != meta.get("in_bom", True):
                raise ValueError(f"{ref}. Не совпадает включение в BOM")
            if part["dnp"] == "yes":
                raise ValueError(f"{ref}. В генераторе электрической копии нет поддержки DNP")
        order = doc["bom_rows"].get(ref, {})
        sheets = sorted({u["page"] for u in part["units"].values()})
        trace.append([ref, pos, ", ".join(sheets), part["value"], rating, mpn, part["in_bom"],
                      part["dnp"], order.get("mpn",""), order.get("line","")])
    projectaudit.save(doc, stage / "Audit")
    with (stage / "Audit/trace.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Reference","ESKD","Sheet","Value","RatingESKD","MPN","InBOM","DNP","OrderMPN","BOMLine"])
        writer.writerows(trace)
    return checked, notes


def build(project, out, *, reference=None, kicad=False, visual=False, strict=False,
          schematic=None, bom=None, revision=None, font=None):
    if (revision or bom) and not schematic:
        raise ValueError("Для сверки BOM или ревизии нужен --schematic")
    import bundle
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"Выбери новый каталог. Уже есть {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        root = Path(temp)
        source, stage = root / "source", root / "result"
        ref = snapshot(project, source, reference, kicad)
        cfg = bundle.read_settings(source / "project.json")
        pe_cfg = bundle.list_settings(cfg)
        if font is not None:
            # One immutable font snapshot for SVG, both PDFs and the workbook.
            # Do not distribute TTFs in a release or copy the user's home path.
            local_font = root / "print.ttf"
            shutil.copyfile(font, local_font)
            font = local_font
        result = bundle.build(source, stage, print_font=font)
        from readback import add_workbook
        add_workbook(source/"PE3.csv", stage/"PE3.xlsx", pe_cfg, result, font)
        printed, lists = result["pdf_list_checked"], result["xlsx_checked"]
        qty, pages = lists["positions"], lists["pages"]
        result["sha256"]["PE3.xlsx"] = digest(stage/"PE3.xlsx")
        (stage/"checks.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        notes = list(result["warnings"])
        info = [f'# {cfg["name"]} · {cfg["code"]}', "",
                f'Э3 «{cfg["code"]}», версия {cfg.get("version") or "—"}. '
                f'Перечень «{pe_cfg["pe3_code"]}», версия {pe_cfg["version"] or "—"}. '
                'Применяемость обоих документов сверь по спецификации.',
                f'Эталон соединений — {ref["name"]}. SHA-256 `{ref["sha256"]}`.',
                f'Проверено позиций — {qty}, контактов — {result["contacts"]}, цепей — {result["nets"]}. '
                f'Проверено номиналов по разметке Э3 и перечню — {result["values_checked"]}.',
                f'ПЭ3 в PDF и XLSX · листов {pages}, суммарное количество {qty}.',
                "", "Основные файлы — E3.pdf, PE3.pdf и PE3.xlsx. Объединённая копия для чтения — Review.pdf.",
                "В source лежат входные данные. Для повторной сборки используй release.py и укажи новый каталог."]
        info.append(f'Повторное чтение XLSX. Сверено позиций — {qty}. Записей с учётом свёртки — '
                    f'{lists["entries"]}, разделителей на листах — {lists["separators"]}.')
        info.append(f'Повторное чтение PDF. Проверены текст и сетка ПЭ3. Строк с заголовками, '
                    f'переносами и разделителями — {printed["rows"]}. '
                    'Позиции по листам — ' + ", ".join(map(str, printed["positions_by_page"])) + '.')
        if result["aliases_checked"]:
            info.append(f'Проверено подписей контактов по contact_aliases — {result["aliases_checked"]}.')
        if result.get("stamp_checked"):
            info.extend(["", "Реквизиты первых листов Э3 и ПЭ3 сверены с заданием в обоих PDF и XLSX. "
                         "Подписи и даты не создавались."])
        if (stage/"E3-print.svg").exists():
            info.extend(["", "E3-print.svg — копия для печати. Для повторной сборки правь исходники в source."])
        if font:
            metrics = result["lettering"]
            heights = ", ".join(f"{letter} — {h:g}" for letter, h in metrics["height_mm_at_3_5"].items())
            info.extend(["", f'Гарнитура в PDF — {metrics["postscript"]}. Высоты знаков по контурам '
                         f'при высоте прописной Н 3,5 мм — {heights}.',
                         f'Общий TTF, SHA-256 `{result["print_font_sha256"]}`. '
                         "Для повторной сборки укажи тот же файл через --font. "
                         "Для просмотра SVG и XLSX установи шрифт. Сам TTF не включён в комплект."])
        if result.get("connectors"):
            info.extend(["","## Соединители","",
                         "Профиль пользователя. Головка и строки по 8 мм, высота прописной буквы 2,5 мм.",
                         "Размеры сетки указаны без позиционного обозначения и внешних линий.","",
                         "| Позиция | Ширина × высота, мм | Конт., мм | Цепь, мм | Линия под головкой |",
                         "|---|---|---|---|---|"])
            for c in result["connectors"]:
                info.append(f'| {c["ref"]} | {c["width"]:g} × {c["height"]:g} | '
                            f'{c["columns"]["Конт."]} | {c["columns"].get("Цепь","—")} | '
                            f'{"Двойная" if c["header"]=="double" else "Одинарная"} |')
        cad = None
        if schematic:
            board = reference if reference and reference.suffix.lower() == ".kicad_pcb" else None
            cad, observations = reconcile(source, stage, schematic, board, bom, revision, ref["sha256"])
            notes.extend(observations)
            info.extend(["", "## Сверка с исходной схемой KiCad", "",
                         f'Сверено позиций — {cad["parts"]}, номиналов после пересчёта единиц — '
                         f'{cad["ratings"]}, артикулов схемы в ПЭ3 — {cad["mpn"]}.',
                         "Таблица соответствия находится в Audit/trace.csv, подробности — в Audit/audit.md. "
                         "Для повторения этой сверки понадобятся те же внешние файлы проекта."])
        if ref["renamed"]:
            notes.extend(f'Изменилось имя цепи {a} → {b}' for a, b in ref["renamed"])
        if (source / "native.json").exists():
            note = read(source / "native.json").get("edition_note")
            if note:
                info.extend(["", "## Исполнение", "", note])
        if kicad:
            import native_e3
            data = native_e3.build(source, stage / "KiCad", font=font)
            ink = data["wire_ink"]
            if ink["missing"]:
                notes.append(f'KiCad. В PDF не подтверждено участков {len(ink["missing"])}. '
                             f'Первый — {ink["missing"][0]} мм.')
            if ink["conflicts"]:
                first = ink["conflicts"][0]["stroke_mm"][0]
                notes.append(f'KiCad. Возможное наложение штрихов на проводники, участков '
                             f'{len(ink["conflicts"])}. Проверь вблизи {first} мм.')
            info.extend(["", "## Электрическая копия", "",
                         f'KiCad {data["kicad"]}. По XML сверены связи и позиции. Проверено значений — {data["values"]}, '
                         f'артикулов MPN — {data["mpn"]}. Замечаний ERC — {data["erc_issues"]}.',
                         f'В KiCad/native.pdf найдено прямых участков {ink["found"]} из {ink["expected"]}. '
                         'Наложения проверяются вне концевых зон по 1,15 мм. См. KiCad/checks.json.',
                         "Исключены из BOM по заданию проекта — " + (", ".join(data["excluded"]) or "нет") + ".",
                         "Открывай KiCad/scheme.kicad_pro в рабочей копии. Связи с исходными позициями есть "
                         "в KiCad/mapping.csv. Посадочные места не назначены. Не обновляй плату из этой схемы.",
                         f"Для печати используй E3.pdf. KiCad/native.pdf собран из SVG KiCad. Шрифт {data['lettering']['postscript']}."])
        if visual:
            import visualaudit
            review = visualaudit.audit(stage / "Review.pdf", stage / "Review", positions=True, font=font)
            count = len(review["findings"])
            info.extend(["", f"Обзор макета — Review/review.pdf. Возможных дефектов — {count}."])
            if count:
                notes.append(f"Просмотри {count} отметок в Review/review.pdf")
        if strict and notes:
            raise ValueError("Замечания при сборке. " + " / ".join(notes))
        info.extend(["", "## Автоматические проверки", ""])
        info.extend([f"- {s}" for s in notes] or ["Замечаний в выполненных проверках нет."])
        grounds = result["grounds"]
        if grounds["profile"]:
            info.append(f'По grounds.csv проверено независимых пар цепей — {grounds["independent_pairs"]}. '
                        f'Цепей для ручной проверки по именам — {len(grounds["review"])}.')
        else:
            info.append(f'Нет grounds.csv. Независимость земель отдельно не проверялась. '
                        f'По именам найдено кандидатов — {len(grounds["candidates"])}.')
        info.extend(["", result["limitations"], "Проверь применимые редакции стандартов и получи нормоконтроль. "
                     "Сохрани исходный архив отдельно. Опись помогает найти изменения после передачи. "
                     "Для подтверждения подлинности нужна отдельная доверенная подпись.", ""])
        (stage / "report.md").write_text("\n".join(info), encoding="utf-8")
        source.rename(stage / "source")
        manifest = dict(format=FORMAT, reference=ref, cad=cad, native=kicad, visual=visual,
                        print_svg=(stage/"E3-print.svg").exists(), files=files(stage))
        (stage / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        total = verify_release(stage)
        stage.rename(out)
    return total, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Каталог проекта или собранного комплекта")
    parser.add_argument("out", type=Path, nargs="?", help="Новый каталог комплекта")
    parser.add_argument("--font", type=Path, help="Один TTF для печати Э3, ПЭ3 и оформления XLSX")
    parser.add_argument("--reference", type=Path, help="Плата, XML или таблица контактов")
    parser.add_argument("--schematic", type=Path, help="Сверить состав и номиналы с корневой схемой KiCad")
    parser.add_argument("--bom", type=Path, help="Сверить полный закупочный BOM CSV с исходной схемой")
    parser.add_argument("--revision", help="Ожидаемая ревизия исходной схемы и платы")
    parser.add_argument("--kicad", action="store_true", help="Добавить редактируемую копию KiCad 9 и проверить ERC")
    parser.add_argument("--visual", action="store_true", help="Приложить обзор макета с отметками")
    parser.add_argument("--strict", action="store_true", help="Остановить сборку при замечаниях")
    parser.add_argument("--verify", action="store_true", help="Только сверить имеющийся комплект с описью")
    a = parser.parse_args()
    if a.verify:
        if a.out or a.font or a.reference or a.kicad or a.visual or a.strict or a.schematic or a.bom or a.revision:
            parser.error("--verify принимает только каталог комплекта")
        print("Совпали состав и SHA-256. Файлов", verify_release(a.project))
    else:
        if not a.out:
            parser.error("Нужен новый каталог для результата")
        total, notes = build(a.project, a.out, reference=a.reference, kicad=a.kicad, visual=a.visual, strict=a.strict,
                             schematic=a.schematic, bom=a.bom, revision=a.revision, font=drawing_font(a.font))
        print(f"Готово файлов {total} и опись. Замечаний {len(notes)}. {a.out / 'report.md'}")
        for note in notes:
            print(note)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ImportError, KeyError, TypeError, ValueError, RuntimeError,
            ET.ParseError, subprocess.SubprocessError) as error:
        sys.exit(f"Проверка комплекта остановлена. {error}")
