"""Synthesize a review from a PCB, assembly evidence and KiCad reports. No design edits."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import mountcheck
import pastecheck
import projectaudit
import rulecheck
import trackcheck


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _base(name):
    return name.replace("\\", "/").split("/")[-1]


def _layer_counts(positions, layer):
    pads = {}
    for ref, part in positions.items():
        count = sum(layer in pad["layers"] or "*.Paste" in pad["layers"] for pad in part["pads"])
        if count:
            pads[ref] = count
    return pads


def _version(label):
    """Only explicit multi-part version markers. A project name is not a revision."""
    match = re.search(r"(?i)\b(?:версия|ревизия|version|rev[.]?)\s+([0-9]+(?:[.][0-9]+)+)(?![.\w])",label)
    return match[1] if match else None


def _rules(report, source, kind):
    result = rulecheck.inspect_report(report)
    if result["kind"] != kind or _base(result["source"]) != source.name:
        raise ValueError(f"{report.name}. Нужен отчёт {kind.upper()} для {source.name}")
    return result


def _where(finding, units):
    loc = [finding.get("sheet") or "", finding.get("layer") or ""]
    if "pos" in finding:
        loc.append(f'({finding["pos"]["x"]}, {finding["pos"]["y"]} {units})')
    for item in finding["items"]:
        p = item["pos"]
        loc.append(f'{item["description"]} ({p["x"]}, {p["y"]} {units})')
    if finding.get("comment"):
        loc.append(finding["comment"])
    return " · ".join(filter(None, loc)) or "—"


def review(board, *, schematic=None, bom=None, plan=None, fit=None, revision=None, fitted=False,
           paste=(), erc=None, drc=None, diagnostic_erc=None, diagnostic_drc=None, generated=None):
    """Return a JSON record. An empty section is never counted as a successful inspection."""
    board = Path(board)
    if board.suffix != ".kicad_pcb":
        raise ValueError("Нужен файл .kicad_pcb")
    if erc and not schematic:
        raise ValueError("Для ERC укажи исходный файл --schematic")
    if (diagnostic_drc and not drc) or (diagnostic_erc and not erc):
        raise ValueError("Сначала укажи штатный отчёт того же вида")
    mount = mountcheck.audit(board, plan=plan, revision=revision, bom=bom, fitted=fitted, fit=fit)
    data = mount["board"]
    checks, issues = [], []
    details = {"mount": mount, "paste": [], "rules": {}, "comparisons": {}}
    limitations = [
        "Заключение по файлам не подтверждает монтаж, безопасность, работу защит и соответствие всем нормам.",
        "Координаты относятся к исходным файлам. Проверка дорожек охватывает прямые отрезки одной цепи.",
        "Объект Gerber и окно трафарета не всегда соответствуют друг другу один к одному.",
    ]
    if generated:
        limitations.extend(generated["limitations"])
        details["export"] = {key:generated[key] for key in ("parity","refill","input_sha256")
                             if key in generated}
    elif paste or drc or erc:
        limitations.append("Получены готовые экспорты. Даже при совпадении имён проверь их дату и ревизию относительно исходников.")
    def add(level, source, code, location, message, action):
        issues.append(dict(level=level, source=source, code=code, location=location,
                           message=message, action=action))

    def check(name, start, detail, *, partial=False, missing=False):
        notes = any(i["level"] != "info" for i in issues[start:])
        status = ("нет данных" if missing else "частично" if partial else
                  "есть замечания" if notes else "проверено")
        checks.append(dict(name=name, status=status, detail=detail))

    def group(src, records, action):
        for i in records:
            add(i["level"], src, i["code"], ", ".join(i["refs"]), i["message"], action)

    pcb_title = projectaudit.field(next(iter(projectaudit.children(
        projectaudit.parse(board, "kicad_pcb"), "title_block")), []), "title")
    data["title"] = pcb_title
    if not data["revision"]:
        add("review", "Реквизиты", "no_revision", board.name, "Ревизия платы не задана.",
            "Уточнить исполнение до объединения документов.")
    named = _version(pcb_title)
    actual = re.search(r"(?:^|\s)([0-9]+(?:[.][0-9]+)+)$",data["revision"])
    if named and actual and named != actual[1]:
        add("review","Реквизиты","title_version",board.name,
            f'В названии «{pcb_title}» и поле ревизии «{data["revision"]}» разные номера.',
            "Уточнить, относятся ли оба номера к одной версии изделия.")
    revision_rows = [r for r in mount["issues"] if r["code"] == "revision"]
    group("Реквизиты", revision_rows, "Сопоставить ревизию с обозначением в документах.")
    check("Реквизиты",0,pcb_title or "Нет заголовка платы.",partial=not pcb_title or not data["revision"])
    start = len(issues)
    ms = mount["summary"]
    group("Монтаж", [r for r in mount["issues"] if r["code"] != "revision"], "Сверить исполнение, корпус и технологию с монтажными данными.")
    check("Монтаж", start, f'Мест {ms["footprints"]}, площадок {ms["pads"]}, DNP на плате {ms["dnp_board"]}. '
          + ("Есть план установки." if plan else "Нет плана установки."), partial=not plan)
    start = len(issues)
    check("BOM", start, (f'{len(mount["bom_rows"])} поз. · ' + ("монтажная" if fitted else "полная"))
          if bom else "Нет ведомости для сверки с платой.", missing=not bom)
    if bom and any(i["code"].startswith("bom_") or i["code"] == "external" for i in issues):
        checks[-1]["status"] = "есть замечания"
    sch = None
    if schematic:
        sch = projectaudit.audit(schematic, board=board, bom=bom, revision=revision, fitted=fitted)
        details["scheme"] = sch
        group("Схема", sch["issues"], "Сверить иерархию, состав и статусы установки одной ревизии.")
        if any(i["code"] in ("unexpected_bom","absent_bom","extra_bom") or "BOM" in i["message"]
               for i in sch["issues"] if i["level"] != "info") and bom:
            checks[-1]["status"] = "есть замечания"
    check("Состав схемы", start, f'Листов {sch["summary"]["sheets"]}, позиций {sch["summary"]["parts"]}.'
          if sch else "Схема не передана.", missing=not sch)

    start = len(issues)
    tracks = trackcheck.audit(board, include_axes=True)
    details["tracks"] = tracks
    if tracks["sha256"] != data["sha256"] or (sch and sch["board"]["sha256"] != data["sha256"]):
        raise ValueError("Плата изменилась во время проверки")
    ts = tracks["summary"]
    for field, label in (("coincident", "Совпадение по всей оси"), ("partial_overlaps", "Частичное перекрытие")):
        for record in tracks[field]:
            a = record["tracks"][0]
            net = a.get("net_name") or a["net"]
            ends = f'{record.get("start",a["start"])} → {record.get("end",a["end"])}'
            add("review", "Дорожки", field, f'{a["layer"]} · {net} · {ends} мм',
                label + ". Ширина, мм — " + ", ".join(str(r["width"]) for r in record["tracks"]),
                "Проверить назначение перекрытия. После правок сопоставить медь, заливки и DRC.")
            issues[-1]["points_mm"] = [record.get("start",a["start"]), record.get("end",a["end"])]
    for record in tracks["duplicate_uuids"]:
        places = [f'№{a["segment"]} {a["layer"]} · {a.get("net_name") or a["net"]} · '
                  f'{a["start"]} → {a["end"]} мм' for a in record["tracks"]]
        vias = record.get("vias", [])
        places.extend(f'Переход №{a["via"]} · {a["at"]} мм' for a in vias)
        text = " · ".join(places[:5])
        if len(places) > 5:
            text += f" · и ещё {len(places)-5}"
        add("conflict", "Дорожки", "uuid", text, "Повтор UUID. " + record["uuid"],
            "Проверить ссылки на объекты и идентификаторы в копии проекта.")
        issues[-1]["points_mm"] = [a[k] for a in record["tracks"] for k in ("start", "end")]
        # Each via is a point, never a line joining two independent holes.
        for via in vias:
            issues[-1]["points_mm"].extend([via["at"], via["at"]])
    if ts["partial_overlaps_truncated"]:
        limitations.append(f'Частичных пар всего {ts["partial_overlap_pairs"]}, показано {len(tracks["partial_overlaps"])}.')
    check("Дорожки", start, f'Прямых участков {ts["segments"]}, переходов {ts["vias"]} (без UUID {ts["vias_without_uuid"]}), полных групп {ts["coincident_groups"]}, '
          f'частичных пар {ts["partial_overlap_pairs"]} (разной ширины {ts["partial_mixed_width_pairs"]}), повторных UUID {ts["duplicate_uuid_groups"]}.',
          missing=not (ts["segments"] or ts.get("vias")), partial=ts["partial_overlaps_truncated"] or bool(ts.get("vias_without_uuid")))

    for kind, primary, extra, source in [("erc", erc, diagnostic_erc, schematic), ("drc", drc, diagnostic_drc, board)]:
        src = kind.upper()
        start = len(issues)
        if not primary:
            check(src, start, "Отчёт не передан.", missing=True)
            continue
        r = _rules(primary, source, kind)
        details["rules"][kind] = r
        mismatch = False
        if kind == "erc" and set(r["sheets"]) != {s["path"] for s in sch["sheets"]}:
            mismatch = True
            add("conflict",src,"sheet_paths",source.name,
                "Идентификаторы листов в ERC и иерархии схемы расходятся.",
                "Получить новый отчёт по этой ревизии, проверить охват подлистов.")
        if generated and kind == "drc":
            r["limitations"] = [s for s in r["limitations"] if s != rulecheck.DRC_SCOPE]
            if not generated["parity"]:
                r["limitations"].append("DRC без сопоставления со схемой.")
            if not generated["refill"]:
                r["limitations"].append("DRC без перезаливки зон.")
        for f in r["findings"]:
            cat = f["category"]
            add("conflict" if cat == "error" else "review", src, f["type"],
                _where(f, r["coordinate_units"]),
                ("Исключено в KiCad. " if f["excluded"] else "") + f["description"],
                "Проверить основание исключения." if f["excluded"] else "Открыть указанное место в KiCad и повторить проверку.")
        for row in r["ignored_checks"] or []:
            add("review", src, row["key"], "Настройки проекта", "Отключено. " + row.get("description",row["key"]),
                "Уточнить причину отключения и результат диагностического прогона.")
        for note in r["limitations"]:
            add("review", src, "coverage", r["source"], note, "Проверить параметры запуска и набор правил.")
        rs = r["summary"]
        ignored = rs["ignored_checks"]
        coverage = f'Отключено правил — {ignored if ignored is not None else "неизвестно"}.'
        if kind == "drc":
            coverage += (f' Неподключённых групп {rs["unconnected_items"]}, '
                         f'замечаний сверки со схемой {rs["schematic_parity"]}.')
            if not generated or not generated["parity"]:
                coverage += " Сверка со схемой не подтверждена."
        else:
            coverage += f' Листов в отчёте {rs["sheets"]}.'
        check(src, start, f'Ошибок {rs["errors"]}, предупреждений {rs["warnings"]}, исключений {rs["exclusions"]}. '
              + coverage,
              partial=bool(not generated or mismatch or revision_rows or r["limitations"] or ignored))
        if extra:
            start = len(issues)
            ext = _rules(extra, source, kind)
            if generated and kind == "drc":
                ext["limitations"] = [s for s in ext["limitations"] if s != rulecheck.DRC_SCOPE]
                if not generated["parity"] or not generated["refill"]:
                    ext["limitations"].append("Охват DRC ограничен как в штатном прогоне.")
            delta = rulecheck.compare_reports(r, ext)
            details["rules"]["diagnostic_" + kind] = ext
            details["comparisons"][kind] = delta
            label = src + " · сравнение"
            for f in delta["added"]:
                add("conflict" if f["category"] == "error" else "review", label, f["type"],
                    _where(f, ext["coordinate_units"]),
                    ("Исключено в KiCad. " if f["excluded"] else "") + f["description"],
                    "Сверить правило и уровень в двух прогонах. Отделить новый результат от смены фильтра.")
            for note in ext["limitations"]:
                add("review", label, "coverage", ext["source"], note, "Уточнить охват диагностики.")
            filters_changed = set(ext["included_severities"] or []) != set(r["included_severities"] or [])
            if filters_changed:
                add("review",label,"severity_filter",ext["source"],"Уровни отобраны по-разному.",
                    "Повторить оба прогона с одинаковой фильтрацией.")
            if delta["uuid_only"]:
                add("review", label, "uuid_only", source.name,
                    f'Только идентификаторы объектов различаются в {len(delta["uuid_only"])} парах.',
                    "Сверить UUID в исходном файле. Сопоставление по остальным полям предварительное.")
            if delta["removed"]:
                add("review", label, "removed", source.name, f'Исчезло записей {len(delta["removed"])}.',
                    "Проверить одинаковость входов и фильтров.")
            for note in delta["limitations"]:
                if note not in limitations:
                    limitations.append(note)
            info = " Набор отключённых правил неизвестен."
            if delta["enabled_checks"] is not None:
                info = (f' Включено правил {len(delta["enabled_checks"])}, '
                        f'отключено дополнительно {len(delta["disabled_checks"])}.')
            for key in delta["disabled_checks"] or []:
                add("review", label, key, "Настройки проекта", "Отключено при диагностике.",
                    "Проверить различия файлов настроек и восстановить сопоставимый набор правил.")
            check(label, start, f'Добавлено {len(delta["added"])}, исчезло {len(delta["removed"])}, '
                  f'совпало {delta["unchanged"]}, только UUID {len(delta["uuid_only"])}.' + info, partial=bool(
                      not generated or mismatch or filters_changed or revision_rows or r["limitations"]
                      or ext["limitations"] or ext["ignored_checks"]))

    # Use the union so that disagreement over a DNP cannot hide paste.
    dnp = {k for k,p in mount["positions"].items() if p["dnp"] or p["process"] == "DNP"}
    dnp.update(k for k,p in mount["bom_rows"].items() if p.get("dnp") == "yes")
    if sch:
        dnp.update(k for k,p in sch["parts"].items() if p["dnp"] == "yes")
    seen = set()
    for path in paste:
        start = len(issues)
        p = pastecheck.inspect_paste(path, dnp)
        layer = p["layer"]
        if not layer or layer in seen:
            raise ValueError(f"{path.name}. Неизвестный или повторный слой пасты")
        seen.add(layer)
        details["paste"].append(p)
        fields = p["project_id"]
        lossy = False
        if not fields:
            add("review", layer, "project_id", path.name, "Реквизиты проекта X2 не подтверждены.",
                "Проверить источник и совпадение ревизии.")
        else:
            def match(actual, expected):
                if actual == expected:
                    return "exact"
                if actual == re.sub(r"[^ -~]|,", "_", expected):
                    return "lossy"
                return "mismatch"

            results = [match(fields[0], board.stem)]
            if data["revision"]:
                results.append(match(fields[2],data["revision"]))
            lossy = "lossy" in results
            if "mismatch" in results:
                add("conflict", layer, "project_id", path.name,
                    "Реквизиты X2 расходятся с платой. " + ", ".join(fields),
                    "До выводов по трафарету сверить имя и ревизию или повторить экспорт.")
            elif lossy:
                add("review", layer, "project_encoding", path.name,
                    "Реквизиты X2 совпали лишь после замены символов подчёркиваниями.",
                    "Проверить ревизию по исходникам. При переводе в ASCII разные имена могут совпасть.")
        for note in p["warnings"]:
            add("review", layer, "coverage", path.name, note, "Проверить слой, атрибуты и полноту в просмотрщике Gerber.")
        for ref, n in p["dnp_hits"].items():
            add("review", layer, "dnp", ref, f'Паста на DNP. D03 — {n["flashes"]}, линий — {n["draws"]}, областей — {n["regions"]}.',
                "Уточнить вариант трафарета у изготовителя. Сохранить медь и маску при согласовании.")
        extra_refs = sorted(p["by_ref"].keys() - mount["positions"].keys())
        if extra_refs:
            add("conflict", layer, "extra", ", ".join(extra_refs), "Обозначения из Gerber отсутствуют на плате.",
                "Сверить таблицу переименований, исполнение и источник слоя.")
        if p["complete"]:
            expected = _layer_counts(mount["positions"], layer)
            missing = expected.keys() - dnp - p["by_ref"].keys()
            for ref in sorted(p["by_ref"].keys() & mount["positions"].keys()):
                obj = p["by_ref"][ref]
                if ref not in expected:
                    add("review",layer,"unexpected_side",ref,
                        "Есть объекты пасты без площадок этой стороны в корпусе.",
                        "Проверить сторону, графические апертуры и нанесение по плану монтажа.")
                elif not (obj["regions"] or obj["draws"]) and obj["flashes"] != expected[ref]:
                    add("review",layer,"flash_count",ref,
                        f'Площадок со слоем {layer} — {expected[ref]}, нанесений D03 — {obj["flashes"]}.',
                        "Сверить разделение, подавление и расположение окон в CAM.")
            if missing:
                add("review", layer, "missing", ", ".join(sorted(missing)),
                    "Площадка имеет слой Paste, компонент не найден среди атрибутов слоя.",
                    "Проверить технологию, ручную установку и трафарет.")
        check(layer, start, f'Команд D03 {p["flashes"]}, из них у DNP {p["dnp_flashes"]}. '
              f'Позиций DNP с пастой {len(p["dnp_hits"])}.', partial=bool(
                  not generated or lossy or not fields or not data["revision"] or revision_rows or not p["complete"]))
    for layer in sorted({"F.Paste","B.Paste"}-seen):
        check(layer,len(issues),"Слой не передан.",missing=True)
    for issue in issues:
        if issue["code"] == "dnp" and issue["source"] in ("F.Paste","B.Paste"):
            fp = mount["positions"].get(issue["location"])
            if fp:
                issue["points_mm"] = [[fp["x"],fp["y"]]]
    order = ("conflict","review","info")
    issues.sort(key=lambda i: order.index(i["level"]))
    for index, issue in enumerate(issues, 1):
        issue["number"] = index
    counts = Counter(i["level"] for i in issues)
    if any(c["status"] in ("частично","нет данных") for c in checks):
        limitations.append("Есть непроверенные данные. Нулевое число конфликтов не даёт разрешения на выпуск.")
    if bom and sch and mount["bom"]["sha256"] != sch["bom"]["sha256"]:
        raise ValueError("Во время проверки изменилась ведомость")
    if generated and "input_sha256" in generated:
        for inputs, parent in (("pcb",board.parent),("sch",schematic.parent if schematic else None)):
            for rel, expected in generated["input_sha256"][inputs].items():
                if parent is None:
                    raise ValueError("Экспорт содержит данные отсутствующей схемы")
                path = (parent/rel).resolve()
                if not path.is_relative_to(parent.resolve()) or _sha(path) != expected:
                    raise ValueError(f"Исходники изменились после запуска KiCad. Проверь {rel}")
    if _sha(board) != data["sha256"]:
        raise ValueError("Во время проверки изменился файл платы")
    return dict(format="eskd-boardreview/1",board=data, checks=checks, issues=issues,
                summary={k:counts[k] for k in order}, dnp=sorted(dnp), limitations=limitations,
                details=details, kicad_version=generated["version"] if generated else None)


def run(board, out, *, kicad=False, diagnostic=False, **options):
    """Build the journal in a staging directory. Never fill an existing output."""
    from boardhtml import render
    import boardbook
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"Нужен новый каталог вместо {out}")
    if diagnostic and not kicad:
        raise ValueError("--diagnostic требует --kicad")
    if kicad and any(options.get(k) for k in ("erc","drc","diagnostic_drc","diagnostic_erc","paste")):
        raise ValueError("Для одного выпуска выбери свежий расчёт --kicad либо готовые файлы")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp)/"report"
        stage.mkdir()
        if kicad:
            import boardexport
            snapshot = _sha(board)
            exports = boardexport.export(board, options.get("schematic"), stage/"exports", diagnostic=diagnostic)
            if snapshot != _sha(board):
                raise ValueError("Исходная плата изменилась во время экспорта")
            for key in ("erc","drc","diagnostic_drc","diagnostic_erc","paste"):
                options[key] = exports[key]
            options["generated"] = exports
        doc = review(board, **options)
        (stage/"review.json").write_text(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False)+"\n",
                                         encoding="utf-8")
        (stage/"review.html").write_text(render(doc), encoding="utf-8")
        boardbook.write(doc,stage/"review.xlsx")
        if out.exists() or out.is_symlink():
            raise FileExistsError("Каталог назначения уже занят")
        stage.rename(out)
    return doc


def main(argv=None):
    cli = argparse.ArgumentParser(description="Сводная проверка одной платы KiCad. HTML, Excel и JSON.")
    cli.add_argument("board",type=Path)
    cli.add_argument("out",type=Path,help="Новый каталог результатов")
    for option, description in (
        ("schematic","Корневая схема этой же ревизии"), ("plan","План установки mountcheck"),
        ("fit","Данные отверстий и выводов, нужен --plan"), ("bom","Одна полная BOM или --fitted"),
        ("erc","Штатный отчёт ERC в JSON, нужна --schematic"), ("drc","Штатный отчёт DRC в JSON"),
        ("diagnostic-erc","Второй отчёт по той же схеме, нужен --erc"),
        ("diagnostic-drc","Второй отчёт по той же плате, нужен --drc")):
        cli.add_argument("--"+option,type=Path,help=description)
    cli.add_argument("--paste",type=Path,action="append",default=[],help="Слой Gerber X2. Повтори для второй стороны")
    cli.add_argument("--revision",help="Ожидаемая ревизия")
    cli.add_argument("--fitted",action="store_true",help="BOM только устанавливаемых компонентов")
    cli.add_argument("--kicad",action="store_true",help="Сделать свежие экспорты в копии доверенного проекта")
    cli.add_argument("--diagnostic",action="store_true",help="Дополнительный прогон KiCad с включением пропущенных правил")
    cli.add_argument("--strict",action="store_true",help="Код 1 также при замечаниях или неполноте")
    args = vars(cli.parse_args(argv))
    strict = args.pop("strict")
    try:
        doc = run(**args)
    except (OSError,ValueError,csv.Error,subprocess.SubprocessError,OverflowError) as err:
        print("Проверка не завершена. "+str(err), file=sys.stderr)
        return 2
    s = doc["summary"]
    incomplete = any(c["status"] in ("частично","нет данных") for c in doc["checks"])
    print(f'Конфликтов {s["conflict"]}, проверить {s["review"]}, справочно {s["info"]}. '
          f'Охват {"неполный" if incomplete else "по переданным файлам"}. {args["out"]/"review.html"}')
    return int(bool(s["conflict"] or (strict and (s["review"] or incomplete))))


if __name__=="__main__":
    sys.exit(main())
