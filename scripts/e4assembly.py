"""Cross-check a parent Э4 with exact extracts and independent assembly controls."""
from pathlib import Path
from collections import defaultdict

from cable_model import INPUTS, audit, object_input
from shopdata import require


def sources(roots):
    return {f"assembly-{k}/{name}":Path(root)/name for k,root in enumerate(roots,1) for name in INPUTS}


def validate(roots,rows,code,version):
    """Use every source row once. A reused reference in two physical assemblies is ambiguous."""
    groups=defaultdict(list)
    for row in rows:
        groups[row.kind,row.group].append(row)
    baseline=None
    refs=set()
    parts=[]
    pins={}
    for root in roots:
        _,_,d,c,items,local=object_input(root)
        label=d["designation"]
        key=d["kind"],d["group"]
        require(d["source"]==code and d["source_revision"]==version,
                label+". Проверь обозначение и версию исходной схемы соединений")
        require(key in groups,label+". Повтор сборки или отсутствующая в Э4 группа")
        require(local==groups.pop(key),label+". Данные выписки отличаются от полной схемы Э4")
        control=c["basis"],c["basis_revision"]
        baseline=baseline or control
        require(baseline==control,label+". Разные основания проверки цепей")
        result=audit(d,c,items,local)
        require(not result["issues"],label+". Проверь сборку. "+str(result["issues"][:3]))
        for ref,plug in c["plugs"].items():
            require(ref not in refs,ref+". Обозначение повторено в разных сборках")
            refs.add(ref)
            for pin,net in plug["pins"].items():
                if net is not None:
                    pins[ref,pin]=net
        parts.append(dict(designation=label,revision=d["revision"],kind=key[0],group=key[1],
                          plugs=d["layout"],conductors=len(local),reserved=c["spare_cores"],
                          shield=c["shield"],basis=c["basis"],basis_revision=c["basis_revision"]))
    require(not groups,"В комплекте не проверены все группы проводников исходной Э4")
    return pins,parts


def notes(assemblies):
    """Keep spare cores and shield dispositions traceable without fictitious pins."""
    for item in assemblies:
        if item["reserved"] or item["shield"]:
            parts=[item["kind"]+" "+item["group"]+"."]
            if item["reserved"]:
                parts.append("Резервные жилы "+", ".join(item["reserved"])+"." if len(item["reserved"])>1
                             else "Жила "+item["reserved"][0]+" резервная.")
            if item["shield"]:
                where=[f"у {ref} "+("на корпус" if action=="корпус" else "изолировать")
                       for ref,action in item["shield"].items()]
                parts.append("Экран "+", ".join(where)+".")
            yield " ".join(parts)
