"""Read back KiCad ERC and XML. Never silently infer galvanic isolation."""
from collections import Counter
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
import projectaudit
import rulecheck


def digest(path):
    with path.open('rb') as f:
        h = sha256()
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def sources(root, sheets, *, frame=None, extra=None):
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
                if path.is_relative_to(base) and path.suffix=='.kicad_sym' and path.is_file():
                    files['lib/'+path.relative_to(base).as_posix()]=digest(path)
    for key, path in dict(extra or {}, frame=frame).items():
        if path is not None:
            files[key+'/'+path.name]=digest(path)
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
    return compare_xml.load(xml)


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
        for field,flag,yes in (("dnp","dnp","yes"),("in_bom","exclude_from_bom","no"),
                               ("on_board","exclude_from_board","no")):
            if part[field] in ("yes","no") and (part[field]==yes) != actual[flag]:
                notes.append(f"{ref}. Расходится {field} в схеме и экспорте цепей")
        if part["pins"] and set(part["pins"])!=grouped.get(ref,set()):
            notes.append(f"{ref}. Проверь номера контактов экземпляра и экспорта цепей")
    return notes


def _grounds(pins, profile):
    result = dict(candidates=grounds.candidates(pins),profile=bool(profile),errors=[],review=[],domains=[])
    if not profile:
        result["review"]=sorted(result["candidates"])
        return result
    groups=grounds.read_profile(profile.read_bytes())
    totals=Counter(pins.values())
    try:
        result["domains"]=grounds.check(groups,pins)
    except ValueError as exc:
        result["errors"].append(str(exc))
        return result
    for d in result["domains"]:
        net=d["net"]
        if totals[net]<2 or compare_xml.kind(net,False)==("auto","unconnected"):
            result["errors"].append(f"{d['domain']}. Одиночный или неподключённый вывод в цепи «{net}»")
    result["independent_pairs"]=len(groups)*(len(groups)-1)//2
    result["review"]=sorted(result["candidates"].keys()-{d["net"] for d in result["domains"]})
    return result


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
        result=dict(erc=erc, grounds=_grounds(pins,profile),
                    netlist=dict(parts=len(parts), pins=len(contacts), nets=len(groups),
                                 discrepancies=mismatch(audit["parts"],parts,contacts),
                                 contacts=[dict(reference=r,pin=p,net=pins[r,p],function=fn,type=kind)
                                           for (r,p),(fn,kind) in sorted(contacts.items())]))
        if board:
            result["board"]=issueboard.inspect(board,root,audit,pins,profile,tmp/"drc.json")
        if baseline:
            before=baseline.resolve(strict=True)
            if before.samefile(root):
                raise ValueError("Эталон и рабочая копия указывают на один файл")
            old_sheets, old_parts = projectaudit.hierarchy(before)
            original=sources(before,old_sheets)
            old_xml=tmp/"old.xml"
            old_erc=_read_erc(before,old_sheets,tmp/"old.json")
            old_components, old_pins, _=_read_net(before,old_sheets,old_xml)
            args=SimpleNamespace(original=old_xml,updated=xml,csv=mapping,
                                 old='old',new='new',ignore_sheet_path=False)
            diff=compare_xml.compare(args)
            diff["base_files"]=original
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


def report_issues(cad):
    """Yield level, stable key, location, explanation."""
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
    if cad["grounds"]["profile"] and not cad["grounds"]["errors"]:
        if len(cad["grounds"]["domains"])<2:
            yield "review","domain_count","Общие провода","Меньше двух групп. Разделение сетей не проверено"
        for domain in cad["grounds"]["domains"]:
            for role,sign in domain["signs"].items():
                if sign:
                    yield "review","domain_sign",domain["domain"],f"{role}. Сверь назначение по ТЗ и видимый знак на Э3. Профиль определяет контакты, графика проверяется отдельно"
            if domain["contacts"]<2:
                yield "review","domain_anchor",domain["domain"],"Один контакт. Разрыв внутри группы не проверен"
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
