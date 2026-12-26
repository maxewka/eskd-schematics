"""Tie a trusted board copy to the issued sheet by physical pad membership and KiCad DRC."""
from collections import defaultdict
import json
from pathlib import Path
import subprocess

from compare_xml import kind
from connectivity import read_pins
from grounds import check as check_domains, read_profile
import rulecheck


def _tag(pin):
    return pin[0]+"."+pin[1]


def partition(expected,actual):
    """Compare equivalence classes in both directions. A rename is not a short circuit."""
    common=sorted(expected.keys() & actual.keys())
    result=dict(shared=len(common),
                missing=sorted(map(_tag,expected.keys()-actual.keys())),
                extra=sorted(map(_tag,actual.keys()-expected.keys())),
                split=[],merged=[],renamed=[])
    for source,target,key in ((expected,actual,"split"),(actual,expected,"merged")):
        groups=defaultdict(dict)
        for pin in common:
            groups[source[pin]].setdefault(target[pin],_tag(pin))
        for net,witness in sorted(groups.items()):
            if len(witness)>1:
                result[key].append(dict(net=net,contacts=witness))
            elif key=="split":
                name=next(iter(witness))
                if kind(net,False)!=kind(name,False):
                    result["renamed"].append(dict(schematic=net,board=name,contact=witness[name]))
    return result


def _drc(board,root,out):
    adjacent=board.with_suffix(".kicad_sch")
    parity=adjacent.is_file() and adjacent.samefile(root)
    flags=["--severity-all","--all-track-errors"]
    if parity:
        flags.append("--schematic-parity")
    args=["kicad-cli","pcb","drc","--format","json",*flags,"--output",str(out),str(board)]
    result=subprocess.run(args,cwd=board.parent,capture_output=True,timeout=300)
    if result.returncode:
        raise ValueError(f"KiCad DRC, код {result.returncode}. Проверь плату и правила проекта")
    report=rulecheck.inspect_report(out)
    if report["kind"]!="drc" or Path(report["source"]).name!=board.name:
        raise ValueError("Отчёт DRC относится к другому файлу")
    report["flags"]=flags
    report["parity_requested"]=parity
    report["configured_ignore"]=[]
    pro=board.with_suffix(".kicad_pro")
    if pro.exists():
        config=json.loads(pro.read_text(encoding="utf-8-sig"))
        levels=config.get("board",{}).get("design_settings",{}).get("rule_severities",{})
        if not isinstance(levels,dict):
            raise ValueError("Невозможно прочитать настройки платы")
        report["configured_ignore"]=sorted(k for k,v in levels.items() if v in ("ignore","ignored"))
    return report


def inspect(path,root,audit,pins,profile,out):
    board=path.resolve(strict=True)
    data=dict(file=board.name,domains=[])
    try:
        nc=set()
        pads=read_pins(board,unassigned=nc)
        data["unassigned"]=sorted(map(_tag,nc))
        should={pin:net for pin,net in pins.items()
                if audit["parts"].get(pin[0],{}).get("on_board")!="no"}
        data["membership"]=partition({p:v for p,v in should.items() if p not in nc},pads)
        data["lost"]=sorted(_tag(p) for p in should.keys() & nc if kind(should[p],False)!=("auto","unconnected"))
        if profile:
            try:
                data["domains"]=check_domains(read_profile(profile.read_bytes()),pads)
            except ValueError as exc:
                data["domain_error"]=str(exc)
    except ValueError as exc:
        data["pin_error"]=str(exc)
    try:
        data["drc"]=_drc(board,root,out)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        data["drc_error"]=str(exc)
    return data


def findings(data):
    where="Плата · "+data["file"]
    if "domain_error" in data:
        yield "conflict","board_ground",where,data["domain_error"]
    if "pin_error" in data:
        yield "review","board_pins",where,"Связи площадок не сверены. "+data["pin_error"]
    if data.get("unassigned"):
        yield "review","board_nc",where,"Без цепи, проверь NC · "+", ".join(data["unassigned"][:12])
    if data.get("lost"):
        yield "conflict","board_lost",where,"Цепь схемы не назначена площадке · "+", ".join(data["lost"][:12])
    if "membership" in data:
        match=data["membership"]
        if not match["shared"]:
            yield "conflict","board_no_common",where,"Нет общих контактов схемы и платы"
        for key,text in [("missing","Нет на плате"),("extra","Только на плате")]:
            if match[key]:
                names=", ".join(match[key][:12])
                yield "review","board_"+key,where,f"{text} · {len(match[key])} шт. · {names}"
        for key,text in [("split","Разделена цепь схемы"),("merged","Объединены цепи на плате")]:
            for row in match[key]:
                witness=", ".join(f"{p} ({net})" for net,p in list(row["contacts"].items())[:5])
                yield "conflict","board_"+key,where,f"{text} «{row['net']}» · {witness}"
        if match["renamed"]:
            yield "review","board_renamed",where,f"Различаются имена цепей · {len(match['renamed'])}. См. CAD.json"
    if "drc_error" in data:
        yield "review","drc_unavailable",where,"Проверка DRC не подтверждена. "+data["drc_error"]
    else:
        drc=data["drc"]
        counts=drc["summary"]
        for key,text,level in (("errors","Ошибок","conflict"),("warnings","Предупреждений","review"),
                               ("exclusions","Исключений","review")):
            if counts[key]:
                yield level,"drc_"+key,where,f"DRC · {text} {counts[key]}. См. CAD.json"
        if not drc["parity_requested"]:
            yield "review","drc_parity",where,"У платы и основной схемы разные имена или каталоги. DRC без --schematic-parity"
        if drc["configured_ignore"] or counts["ignored_checks"]:
            names=", ".join(drc["configured_ignore"]) or "См. CAD.json"
            yield "review","drc_ignored",where,"DRC · Отключённые проверки. "+names
