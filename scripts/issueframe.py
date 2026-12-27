"""Produce a print-only KiCad drawing sheet from explicitly supplied, single-line metadata."""
import json
from pathlib import Path
import re

import pe3pdf
import stamp

ASSETS=Path(__file__).resolve().parents[1]/"assets"


def _unique(items):
    result={}
    for k,v in items:
        if k in result:
            raise ValueError(f"--title. Повтор поля {k}")
        result[k]=v
    return result


def _literal(s):
    if not isinstance(s,str) or not s.isprintable() or re.search(r"%|\$|[~_^]\{|[\\]",s):
        raise ValueError("Для печатного бланка нужны однострочные значения без подстановок KiCad")
    return " ".join(s.split())


def read(path):
    data=json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=_unique)
    if not isinstance(data,dict):
        raise ValueError("--title. Нужен объект JSON")
    unexpected=set(data)-{"code","version","name","organization","stamp","pe3_code","pe3_version"}
    if unexpected:
        raise ValueError("--title. Неизвестные реквизиты "+", ".join(sorted(unexpected)))
    values={k:_literal(data.get(k,"")) for k in ("name","code","organization","version")}
    if not re.fullmatch(r".+(?<!П)Э3",values["code"]):
        raise ValueError("--title. Укажи полное обозначение с суффиксом Э3")
    if "pe3_code" in data:
        values["pe3_code"] = _literal(data["pe3_code"])
        if not re.fullmatch(r".+(?<!П)ПЭ3",values["pe3_code"]):
            raise ValueError("--title. Проверь полное обозначение pe3_code с суффиксом ПЭ3")
    if "pe3_version" in data:
        values["pe3_version"] = _literal(data["pe3_version"])
        if bool(values["pe3_version"]) != bool(values["version"]):
            raise ValueError("--title. Для разных носителей задай реквизиты Э3 и ПЭ3 раздельно")
    fields=stamp.validate(data.get("stamp"))
    values["stamp"]={k:_literal(v) for k,v in fields.items()}
    return values


def asset(electronic):
    return ASSETS/("eskd-e3-electronic.kicad_wks" if electronic else "eskd-e3.kicad_wks")


def generate(target,cfg,font):
    """Fixed fields stay in the output sheet. Source project and working libraries are untouched."""
    face=pe3pdf.Lettering(font)
    electronic=bool(cfg["version"])
    template=asset(electronic)
    text=template.read_text(encoding="utf-8").rstrip()
    if not text.endswith("\n)"):
        raise ValueError("Неизвестный формат заготовки основной надписи")
    def q(s):
        return json.dumps(_literal(s),ensure_ascii=False)
    def fitted(s,heights,w,room):
        if not s:
            raise ValueError("Для печати нужно непустое значение")
        unknown=set(s)-set(face.glyph)
        if unknown:
            raise ValueError("Нет знаков в выбранном шрифте "+", ".join(sorted(unknown)))
        return stamp._size(face,s,heights,w,room)
    def subst(match):
        key=match[1]
        line=match[0]
        if key=="%C0":
            upper="ltcorner" in line
            s=cfg["code"]
            h=fitted(s,(3.5,2.5) if upper else (5,3.5,2.5),66 if upper else 105,11)
        elif key=="%T":
            s=cfg["name"]
            h=fitted(s,(3.5,2.5),66,6.6)
        else:
            s=cfg["version"]
            h=fitted(s,(2.5,),8,8)
        line=line.replace('"'+key+'"',q(s),1)
        line=re.sub(r'\(size [\d.]+ [\d.]+\)',f'(size {h} {h})',line)
        return re.sub(r' \(maxlen [\d.]+\)(?=\)$)','',line)
    text,n=re.subn(r'^  \(tbtext "(%T|%C0|%C6)" .+$',subst,text,flags=re.M)
    if n!=5+2*electronic:
        raise ValueError("Не совпадают переменные основной надписи. Проверь заготовку")
    lines=[text[:-1].rstrip()]
    def append(key,s,x,y,h):
        lines.append(f'  (tbtext {q(s)} (name "fixed_{key}") (option page1only) '
                     f'(pos {x} {y} rbcorner) (rotate 0) (justify center) '
                     f'(font (size {h} {h}) (linewidth 0.25)))')
    for key,y in zip(stamp.ROLE_KEYS,(32.5,27.5,22.5,12.5,7.5)):
        if key in cfg["stamp"]:
            s=cfg["stamp"][key]
            append(key,s,161.5,y,fitted(s,(2.5,),21,4.7))
    org=stamp.organization_lines(cfg["organization"],cfg["stamp"])
    for i,s in enumerate(org):
        append("org_"+str(i),s,30,16.25-i*7.5 if len(org)==2 else 12.5,
               fitted(s,(3.5,2.5),47,7))
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    target.write_text("\n".join(lines+[')','']),encoding="utf8")
    return target
