"""Read back KiCad ERC and XML. Never silently infer galvanic isolation."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import compare_xml
import grounds
import inventory
import issueboard
import partfields
import projectaudit
import projectpick
import rulecheck

SYMBOL_LIBRARY_SUFFIXES = {".kicad_sym", ".lib"}
AUTO_PROFILES = {"contacts": "eskd-contacts.csv", "grounds": "grounds.csv"}


def profile_input(root, role, explicit):
    """Keep automatic profile selection tied to an ordinary file next to the root."""
    path = explicit if explicit is not None else root.parent / AUTO_PROFILES[role]
    try:
        mode = projectpick.kind(path)
    except FileNotFoundError:
        if explicit is None:
            return None
        raise
    if mode != "file":
        raise ValueError(f"{path.name} · Для --{role} укажи обычный файл без ссылки")
    return path


def digest(path):
    with path.open('rb') as f:
        h = sha256()
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def sources(root, sheets, *, frame=None, extra=None, locations=None):
    """Fingerprint relevant local inputs, keeping absolute paths out of the report."""
    base = root.parent
    files = {}
    project_dir = '$'+'{KIPRJMOD}'
    for sheet in sheets:
        rel = sheet['file']
        if digest(base/rel) != sheet['sha256']:
            raise ValueError(f"{rel}. Файл изменился после чтения схемы")
        files['sch/'+rel] = sheet['sha256']
    pro = root.with_suffix('.kicad_pro')
    if pro.exists():
        files['pro/'+pro.name] = digest(pro)
        config = json.loads(pro.read_text(encoding="utf-8-sig"))
        name = config.get("schematic",{}).get("page_layout_descr_file")
        if not frame and name:
            path = base/str(name).replace(project_dir,str(base))
            if path.is_file():
                frame=path
    lib = base/'sym-lib-table'
    if lib.exists():
        files['lib/'+lib.name]=digest(lib)
        for node in inventory.children(inventory.parse(lib, "sym_lib_table"),"lib"):
            raw = inventory.field(node,"uri")
            if raw:
                path = (base/raw.replace(project_dir,str(base))).resolve()
                if (path.is_relative_to(base) and path.suffix.casefold() in SYMBOL_LIBRARY_SUFFIXES
                        and path.is_file()):
                    files['lib/'+path.relative_to(base).as_posix()]=digest(path)
    for key, path in dict(extra or {}, frame=frame).items():
        if path is not None:
            label = key+'/'+path.name
            files[label]=digest(path)
            if locations is not None and key not in {"template", "font"}:
                # Never store external directory names, even for an explicit input.
                local = path.resolve()
                locations[label] = local.relative_to(base).as_posix() if local.is_relative_to(base) else None
    return files


def _run(*args):
    try:
        subprocess.run(["kicad-cli","sch",*map(str,args)], cwd=args[-1].parent, capture_output=True,
                       check=True, timeout=180)
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or e.stdout or b'').decode('utf8','replace')[-600:]
        raise ValueError(f"KiCad {args[0]} завершился с кодом {e.returncode}. {msg}") from e


def _read_erc(root, sheets, out):
    _run("erc","--format","json","--severity-all","--output",out,root)
    result = rulecheck.inspect_report(out)
    if (result["kind"]!="erc" or Path(result["source"]).name != root.name or
            set(result["sheets"]) != {s["path"] for s in sheets}):
        raise ValueError("ERC относится к другому файлу или не покрывает все экземпляры листов")
    pro = root.with_suffix(".kicad_pro")
    configured = {}
    if pro.exists():
        data = json.loads(pro.read_text(encoding='utf-8-sig'))
        configured = data.get("erc",{}).get("rule_severities",{})
        if not isinstance(configured,dict):
            raise ValueError("Проверь настройки ERC проекта")
    result["configured_ignore"] = sorted(k for k,v in configured.items() if v in ("ignore","ignored"))
    result["configured_levels"] = configured
    return result


def _order_codes(component):
    """Keep manufacturer and distributor codes separate, preserving case and suffixes."""
    data = {}
    for key in ("mpn", "lcsc"):
        names = projectaudit.ALIASES[key]
        rows = [node for tag in ("property","fields/field") for node in component.findall(tag)
                if node.get("name","").strip().casefold() in names]
        values = {node.get("value",node.text or "").strip() for node in rows}
        values.discard("")
        if len(values)>1:
            raise ValueError(f"{component.get('ref')}. Разные значения {key.upper()} в XML")
        data[key] = next(iter(values),"")
    return data


def _read_net(root, sheets, xml):
    _run("export","netlist","--format","kicadxml","--output",xml,root)
    doc = ET.parse(xml)
    total = doc.findall("design/sheet")
    prefix = sheets[0]['path']
    paths = {(s["page"] or "1",s["path"]) for s in sheets}
    layout = {(s.get("number"),prefix+s.get("tstamps","").rstrip("/")) for s in total}
    if (not doc.findtext("design/source") or Path(doc.findtext("design/source")).name!=root.name or
            len(total)!=len(sheets) or layout!=paths):
        raise ValueError("Состав или нумерация листов в списке цепей отличается от схемы")
    parts, contacts, groups = compare_xml.load(xml, ratings=True)
    for comp in doc.findall("components/comp"):
        parts[comp.get("ref")].update(_order_codes(comp))
    return parts, contacts, groups


def mismatch(parts, xml_parts, contacts):
    """Compare direct fields with what the EDA tool actually exported."""
    notes=[]
    for ref in sorted(parts.keys() ^ xml_parts.keys(),key=projectaudit.natural):
        notes.append(f"{ref}. Позиция только в " + ("схеме" if ref in parts else "экспорте цепей"))
    grouped = {}
    for ref,pin in contacts:
        grouped.setdefault(ref,set()).add(pin)
    for ref in sorted(parts.keys() & xml_parts.keys(),key=projectaudit.natural):
        part = parts[ref]
        actual = xml_parts[ref]
        for field in ("value","footprint"):
            if part[field] != actual[field].strip():
                notes.append(f"{ref}. Расходится {field} в схеме и экспорте цепей")
        for field in partfields.FIELDS:
            if part.get(field, "") != actual.get(field, "").strip():
                notes.append(f"{ref}. {field} в схеме «{part.get(field, '')}», в XML «{actual.get(field, '')}». Сверь исполнение")
        for field in ("mpn","lcsc"):
            if field in actual and part.get(field,"") != actual[field]:
                notes.append(f"{ref}. Сверь {field.upper()} в схеме и экспорте цепей")
        for field,flag,yes in (("dnp","dnp","yes"),("in_bom","exclude_from_bom","no"),
                               ("on_board","exclude_from_board","no")):
            if part[field] in ("yes","no") and (part[field]==yes) != actual[flag]:
                notes.append(f"{ref}. Расходится {field} в схеме и экспорте цепей")
        if part["pins"] and set(part["pins"])!=grouped.get(ref,set()):
            notes.append(f"{ref}. Проверь номера контактов экземпляра и экспорта цепей")
    return notes


def _grounds(pins, profile, contacts=None):
    groups = grounds.read_profile(profile.read_bytes()) if profile else None
    return grounds.review(pins, groups, pin_data=contacts, strict_singletons=True)


def _alternates(root, xml, parts, contacts):
    """Keep the original XML type and the active function from the symbol separate."""
    from activepins import selected
    try:
        active, differences = selected(root, xml, SimpleNamespace(parts=parts, pins=contacts))
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        # A failed binding must never look like a checked project with zero alternates.
        return dict(complete=False, items=[], review=[
            f"Выбор функций выводов не подтверждён. Сверь исходник и XML. {exc}"])
    chosen = [dict(reference=ref, pin=pin, **info)
              for (ref,pin),info in sorted(active.items())]
    notes = []
    for row in differences:
        ref,pin = row["pin"]
        info = row["source"]
        notes.append(f"{ref}.{pin}, лист {row['page']}. Для {info['function']} выбран тип "
                     f"{info['type']}, в XML передан {row['xml']}. Сверь назначение вывода")
    return dict(complete=True, items=chosen, review=notes)


def assembly(root, audit, *, profile=None, baseline=None, mapping=None, board=None, frame=None):
    """Run on a trusted working copy. Raw XML may contain private paths, keep it temporary."""
    if mapping and not baseline:
        raise ValueError("Для таблицы перенумерации укажи --baseline")
    sheets=audit["sheets"]
    with TemporaryDirectory() as work:
        tmp=Path(work)
        xml=tmp/"new.xml"
        erc=_read_erc(root,sheets,tmp/"erc.json")
        parts, contacts, groups=_read_net(root,sheets,xml)
        pins={key:label for members,label in groups.items() for key in members}
        result=dict(erc=erc, grounds=_grounds(pins,profile,contacts),
                    netlist=dict(parts=len(parts), pins=len(contacts), nets=len(groups),
                                 discrepancies=mismatch(audit["parts"],parts,contacts),
                                 alternates=_alternates(root,xml,parts,contacts),
                                 contacts=[dict(reference=r,pin=p,net=pins[r,p],function=fn,type=kind)
                                           for (r,p),(fn,kind) in sorted(contacts.items())]))
        if board:
            result["board"]=issueboard.inspect(board,root,audit,pins,profile,tmp/"drc.json")
        if baseline:
            before=baseline.resolve(strict=True)
            if before.samefile(root):
                raise ValueError("Эталон и рабочая копия указывают на один файл")
            old_sheets, old_parts = projectaudit.hierarchy(before)
            paths={}
            original=sources(before,old_sheets,locations=paths)
            old_xml=tmp/"old.xml"
            old_erc=_read_erc(before,old_sheets,tmp/"old.json")
            old_components, old_pins, _=_read_net(before,old_sheets,old_xml)
            args=SimpleNamespace(original=old_xml,updated=xml,csv=mapping,
                                 old='old',new='new',ignore_sheet_path=False,sources=(before, root))
            diff=compare_xml.compare(args)
            diff["base_files"]=original
            diff["base_locations"]=paths
            diff["base_root"]=before.name
            now=sources(root,sheets,frame=frame)
            diff["graphics_changed"]=[k for k in sorted(now.keys()|original.keys())
                       if k.startswith(("lib/","frame/")) and original.get(k)!=now.get(k)]
            def embedded(path,items):
                result={}
                for item in items:
                    doc=inventory.parse(path.parent/item["file"])
                    result[item["path"]]=sha256(json.dumps(inventory.children(doc,"lib_symbols"),
                                                          ensure_ascii=False).encode()).hexdigest()
                return result
            diff["embedded_changed"]=embedded(before,old_sheets)!=embedded(root,sheets)
            diff["base_discrepancies"]=mismatch(old_parts,old_components,old_pins)
            diff["base_erc"]=old_erc
            diff["same_settings"]=old_erc["configured_levels"]==erc["configured_levels"]
            try:
                diff["erc_delta"]=rulecheck.compare_reports(old_erc,erc)
            except ValueError as exc:
                diff["erc_unavailable"]=str(exc)
            if sources(before,old_sheets)!=original:
                raise ValueError("Эталон изменился при сравнении")
            result["comparison"]=diff
    return result


def group_review(audit, netlist, items):
    """Replay the PE3 calculation on the saved, uniquely named KiCad nets."""
    from collections import defaultdict
    from pe3review import check_totals

    if netlist["discrepancies"]:
        return dict(status="unverified", review=[], candidates_to_review=[], total_checks=[])
    rows = {f"{item.prefix}{item.start}":item for item in items}
    by_name = defaultdict(list)
    for pin in netlist["contacts"]:
        by_name[pin["net"]].append((pin["reference"],pin["pin"]))
    groups = {tuple(sorted(nodes)): name for name,nodes in by_name.items()}
    parts, excluded = {}, []
    for ref, part in sorted(audit["parts"].items()):
        # Do not silently include uncertain fitting or a DNP in the order.
        order = audit.get("bom_rows", {}).get(ref, {})
        if order.get("dnp") == "yes" or not rows[ref].quantity:
            excluded.append(ref)
        parts[ref] = dict(value=part["value"], MPN=part["mpn"], dnp=part["dnp"] != "no",
                          exclude_from_bom=part["in_bom"] != "yes",
                          exclude_from_board=part["on_board"] != "yes")
    result = dict(status="checked", review=[], fit_check=dict(excluded=excluded))
    check_totals(parts, groups, rows, result)
    # Tuples of nets and reference ranges must compare equal after the
    # bundle has been read from disk. Use exactly the JSON representation.
    return json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))


def group_findings(data):
    if data["status"] == "unverified":
        yield "review", "total_unverified", "ПЭ3", "Сначала устрани расхождения с XML. Суммы групп не проверены"
        return
    for problem in data["review"]:
        locations = problem.get("refs") or [problem["ref"]]
        text = problem["message"]
        if problem.get("note"):
            text = f"«{problem['note']}». {text}"
        if problem.get("expected"):
            text += f". Расчёт для указанного состава {problem['expected']}"
        if problem["code"] == "total_overlap":
            groups = data["candidates_to_review"]
            text += " · " + " / ".join(projectaudit.compact(groups[i]["refs"]) for i in problem["candidates"])
        for label, key in (("Нет в Э3", "absent"), ("Проверь монтаж", "excluded")):
            if problem.get(key):
                text += f". {label} · " + projectaudit.compact(problem[key])
        yield "review", problem["code"], projectaudit.compact(locations)+" · ПЭ3", text


def report_issues(cad):
    """Yield level, stable key, location, explanation."""
    if "pe3_groups" in cad:
        yield from group_findings(cad["pe3_groups"])
    if "board" in cad:
        yield from issueboard.findings(cad["board"])
    summary=cad["erc"]["summary"]
    for field,label,level in (("errors","ошибок","conflict"),("warnings","предупреждений","review"),
                              ("exclusions","исключений","review")):
        if summary[field]:
            yield level,"erc_"+field,"ERC",f"{label.capitalize()} {summary[field]}. См. CAD.json"
    ignored=cad["erc"]["configured_ignore"]
    if ignored or summary["ignored_checks"]:
        yield "review","erc_ignored","ERC","Отключённые проверки. "+(", ".join(ignored) or "См. CAD.json")
    for msg in cad["netlist"]["discrepancies"]:
        yield "review","net_export","XML",msg
    for msg in cad["netlist"].get("alternates",{}).get("review",[]):
        yield "review","alternate","Выводы KiCad",msg
    if cad["grounds"]["profile"] and not cad["grounds"]["errors"]:
        if len(cad["grounds"]["domains"])<2:
            yield "review","domain_count","Общие провода","Меньше двух групп. Разделение сетей не проверено"
        for domain in cad["grounds"]["domains"]:
            for role,sign in domain["signs"].items():
                if sign:
                    yield "review","domain_sign",domain["domain"],f"{role}. Сверь назначение по ТЗ и видимый знак на Э3. Профиль определяет контакты, графика проверяется отдельно"
            if domain["contacts"]<2:
                yield "review","domain_anchor",domain["domain"],"Один контакт. Разрыв внутри группы не проверен"
            if domain.get("net_contacts", 0) > domain["contacts"]:
                yield "review","domain_scope",domain["domain"],(
                    f"В профиле {domain['contacts']} из {domain['net_contacts']} контактов "
                    f"цепи «{domain['net']}». Сверь остальные по назначению")
    for msg in cad["grounds"]["errors"]:
        yield "conflict","ground","Общие провода",msg
    unseen=cad["grounds"]["review"]
    if unseen and (cad["grounds"]["profile"] or len(unseen)>1):
        yield "review","no_domain","Общие провода","Проверь назначение и профиль цепей "+", ".join(unseen)
    if "comparison" in cad:
        diff=cad["comparison"]
        if diff.get("graphics_changed") or diff.get("embedded_changed"):
            yield "review","graphics","Эталон","Изменены библиотеки, встроенные УГО или бланк. Сверь геометрию, подписи контактов и реквизиты"
        for msg in diff["errors"]:
            yield "conflict","baseline","Эталон",msg
        for msg in diff["base_discrepancies"]:
            yield "review","baseline_xml","Эталон",msg
        if not diff["same_settings"] or "erc_unavailable" in diff:
            yield "review","erc_delta","Эталон",diff.get("erc_unavailable","Различаются настройки ERC")
        if diff.get("net_labels_changed"):
            yield "review","net_labels","Эталон",f"Изменены имена цепей, всего {diff['net_labels_changed']}. Включены имена, создаваемые САПР при перенумерации"
        delta=diff.get("erc_delta",{})
        if any(delta.get(k) for k in ("added","removed","uuid_only","disabled_checks","enabled_checks")):
            yield "review","erc_changed","Эталон","Изменились замечания ERC или набор проверок. См. CAD.json"
