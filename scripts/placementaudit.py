"""Сверка монтажной BOM и координат CPL. Профиль заказа с верхней установкой и графикой F.Fab."""
import argparse
from collections import Counter
import csv
import json
from math import cos, sin, radians, hypot
from pathlib import Path
import re
import sys
import tempfile

import mountcheck as mc
from inventory import parse, children, field, props
from projectaudit import identifiers, bom_rows, natural


# Conventions of order/build_order.py. These are comparison settings, not process tolerances.
SNAP_MM = .01
XY_MM = .00001
ANGLE_DEG = .00051


def read_cpl(path):
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        headers = [x.strip().casefold() for x in next(reader, [])]
        if len(set(headers)) != len(headers) or not {"designator","mid x","mid y","rotation","layer"} <= set(headers):
            raise ValueError("Проверь заголовок CPL. Нужны Designator, Mid X, Mid Y, Layer и Rotation")
        for raw in reader:
            if not any(x.strip() for x in raw):
                continue
            if len(raw) != len(headers):
                raise ValueError(f"CPL, строка {reader.line_num}. Число граф отличается")
            row = dict(zip(headers, (v.strip() for v in raw)))
            ref = row["designator"]
            side = {"top":"F","bottom":"B"}.get(row["layer"].casefold())
            if not re.fullmatch(r"[A-Za-z_]+[0-9]+",ref) or ref in rows or not side:
                raise ValueError(f"CPL, строка {reader.line_num}. Проверь уникальную позицию {ref!r} и сторону")
            rows[ref] = dict(x=mc.number(row["mid x"]), y=mc.number(row["mid y"]),
                             rotation=mc.number(row["rotation"]), side=side, line=reader.line_num)
    if not rows:
        raise ValueError("Пустой CPL")
    return rows


def fab_center(fp, item):
    """Centre of the union's axis-aligned bounding box, in board coordinates."""
    a = radians(item["rotation"])
    c, s = cos(a), sin(a)
    bounds = []
    for shape in fp[1:]:
        if not isinstance(shape,list) or not shape or field(shape,"layer") != item["side"]+".Fab":
            continue
        kind = shape[0]
        if kind in ("property","fp_text","fp_text_box"):
            continue
        stroke = next(iter(children(shape,"stroke")),shape)
        margin = mc.number(field(stroke,"width",0))/2
        if margin < 0:
            return None
        def xy(tag):
            _, x, y = children(shape,tag)[0]
            return mc.number(x), mc.number(y)
        if kind in ("fp_rect","fp_line"):
            (x,y),(u,v) = xy("start"),xy("end")
            points = [(x,y),(u,v)]
            if kind == "fp_rect":
                points.extend([(x,v),(u,y)])
        elif kind == "fp_circle":
            (x,y),(u,v) = xy("center"),xy("end")
            margin += hypot(x-u,y-v)
            points = [(x,y)]
        elif kind == "fp_poly":
            vertices = children(shape,"pts")[0][1:]
            if len(vertices)<3 or any(v[0]!="xy" for v in vertices):
                return None
            points = [(mc.number(x),mc.number(y)) for _,x,y in vertices]
        else:
            return None
        for x,y in points:
            u,v = c*x+s*y, -s*x+c*y
            bounds.extend([(u-margin,v-margin),(u+margin,v+margin)])
    if not bounds:
        return None
    return [round(item[k]+(min(axis)+max(axis))/2, 8) for k,axis in zip(("x","y"),zip(*bounds))]


def audit(board, cpl, bom, revision=None, plan=None):
    mount = mc.audit(board,plan,revision)
    parts = mount["positions"]
    fps = {props(f)["reference"].strip():f for f in children(parse(board,"kicad_pcb"),"footprint")}
    ordered, columns = bom_rows(bom,comment_mpn=True)
    if not {"mpn","lcsc","footprint"} <= set(columns):
        raise ValueError("Для BOM нужны Designator, Comment (MPN), Footprint и LCSC Part #")
    coords = read_cpl(cpl)
    issues = list(mount["issues"])
    result = {}
    for ref in sorted(parts.keys() | coords.keys() | ordered.keys(),key=natural):
        p, pos, sku = parts.get(ref), coords.get(ref), ordered.get(ref)
        record = result[ref] = dict(cpl=pos, bom=sku, origin=None, center=None, target=None,
                                     offset=None, difference=None, basis="excluded")
        def add(code,message,level="conflict"):
            issues.append(dict(refs=[ref],code=code,message=message,level=level))
        if not p:
            record["basis"] = "unverified"
            add("outside","Позиции заказа нет на плате.")
            continue
        flags = p["flags"]
        fitted = not p["dnp"] and p["process"] not in ("FEATURE","DNP")
        want_pos = fitted and "exclude_from_pos_files" not in flags
        want_bom = fitted and "exclude_from_bom" not in flags
        if bool(pos) != want_pos:
            add("cpl_set","Позиция в CPL лишняя." if pos else "Нет ожидаемой позиции в CPL.")
        if bool(sku) != want_bom:
            add("bom_set","Позиция в BOM лишняя." if sku else "Нет ожидаемой позиции в монтажной BOM.")
        if bool(pos) != bool(sku):
            add("pair","Состав CPL и монтажной BOM различается.")
        origin = [p["x"],p["y"]]
        record.update(origin=origin,rotation=p["rotation"],side=p["side"],geometry=p["geometry"],
                      process=p["process"],dnp=p["dnp"],flags=flags,mpn=p["mpn"],
                      lcsc=identifiers(props(fps[ref]),ref)["lcsc"],footprint=p["footprint"])
        if sku:
            if sku["footprint"] != p["footprint"].split(":")[-1]:
                add("footprint","Корпус в BOM отличается от посадочного места на плате.")
            for key in ("mpn","lcsc"):
                if not record[key] or not sku[key]:
                    add(key,f"Не хватает данных для сравнения {key.upper()}.","review")
                elif record[key] != sku[key]:
                    add(key,f"Плата и заказ расходятся по {key.upper()}. Проверь разрешение замены.")
            if sku.get("dnp")=="yes" or sku.get("quantity",sku["group_size"])!=sku["group_size"]:
                add("order","Проверь количество и DNP в монтажной BOM.")
        if not want_pos and not pos:
            continue
        record["basis"] = "unverified"
        if pos and pos["side"] != p["side"]:
            add("side","Сторона в CPL отличается от платы.")
        if p["side"]!="F":
            add("bottom","Для нижней стороны согласуй оси, отражение и углы отдельно. Сверена только сторона.","review")
            continue
        if pos and abs((pos["rotation"]-p["rotation"]+180)%360-180) > ANGLE_DEG:
            add("rotation","Угол в CPL отличается от угла платы по модулю 360°.")
        center = fab_center(fps[ref],p)
        if not center:
            add("fab","Нет поддерживаемого контура F.Fab. Координаты не проверены.","review")
            continue
        offset = [round(x-y,8) for x,y in zip(center,origin)]
        shifted = max(map(abs,offset)) > SNAP_MM
        x,y = center if shifted else origin
        record.update(center=center, offset=offset, target=[x,-y], basis="fab" if shifted else "origin")
        if pos:
            diff = [round(pos["x"]-x,9),round(pos["y"]+y,9)]
            record["difference"] = diff
            if max(map(abs,diff)) > XY_MM:
                add("xy","Mid X или Mid Y отличается от расчёта. Проверь оси, начало и центр корпуса.")
    summary = dict(footprints=len(parts), cpl=len(coords), bom=len(ordered),
                   skus=len({i["lcsc"] for i in ordered.values() if i["lcsc"]}),
                   sides=dict(Counter(r["side"] for r in coords.values())),
                   basis=dict(Counter(r["basis"] for r in result.values())),
                   conflicts=sum(i["level"]=="conflict" for i in issues),
                   review=sum(i["level"]=="review" for i in issues))
    return dict(board=mount["board"],plan=mount["plan"],cpl=mc.file_info(cpl),bom=mc.file_info(bom),
                summary=summary,settings=dict(snap_mm=SNAP_MM,xy_mm=XY_MM,angle_deg=ANGLE_DEG),
                positions=result,issues=issues)


def markdown(doc):
    s = doc["summary"]
    basis = s["basis"]
    lines = ["# Сверка CPL с платой и монтажной BOM", "",
             "Плата "+mc.md(doc["board"]["file"])+". Файлы заказа "+mc.md(doc["cpl"]["file"])+" и "+mc.md(doc["bom"]["file"])+".", "",
             f'Ревизия {mc.md(doc["board"]["revision"]) or "не задана"}. На плате {s["footprints"]} мест. '
             f'В CPL {s["cpl"]} позиций ({mc.listing(s["sides"])}), в BOM {s["bom"]}, артикулов LCSC {s["skus"]}.',
             f'Расхождений — {s["conflicts"]}. Групп ручной проверки — {s["review"]}.', "",
             "## Откуда берутся координаты", "",
             "Верхняя сторона. X вправо, Y в KiCad вниз, в CPL вверх. Угол сравнивается по модулю 360°. "
             "Координаты в мм. Если центр габарита F.Fab смещён от начала посадочного места более чем "
             "на 0,01 мм хотя бы по одной оси, берём центр. При меньшем или равном смещении берём начало.",
             "", f'По началу посадочного места — {basis.get("origin",0)}, по центру F.Fab — {basis.get("fab",0)}. '
             f'Исключено из сверки координат — {basis.get("excluded",0)}, требуют уточнения — {basis.get("unverified",0)}.', "",
             "В таблице показаны смещения и расхождения по координатам. Все места перечислены в placement.csv.",
             "", "| Позиция | Начало KiCad | Центр F.Fab | Ожидается CPL | Получено CPL | Разность CPL |",
             "|---|---|---|---|---|---|"]
    def fmt(xy):
        return " / ".join("0" if n==0 else f"{n:.8f}".rstrip("0").rstrip(".") for n in xy) if xy else "—"
    for ref,r in doc["positions"].items():
        if r["basis"]!="fab" and not (r["difference"] and max(map(abs,r["difference"])) > XY_MM):
            continue
        got = [r["cpl"][k] for k in ("x","y")] if r["cpl"] else None
        lines.append("| "+" | ".join([mc.md(ref)]+[fmt(v) for v in
                     (r["origin"],r["center"],r["target"],got,r["difference"])])+" |")
    lines += ["","## Проверки",""]
    for i in doc["issues"]:
        tag = "Расхождение" if i["level"]=="conflict" else "Проверка"
        lines.append(f'- **{tag}** · {mc.md(", ".join(i["refs"]))} · {mc.md(i["message"])}')
    lines += ["","Габарит графики F.Fab даёт расчётный ориентир. Уточни точку захвата, первый вывод, "
              "ключи и полярность в предпросмотре подрядчика. Общая база с Gerber отдельно не проверялась."]
    return "\n".join(lines)+"\n"


def save(doc,dest):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Выбери новый каталог. Уже есть {dest}")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"stage"
        stage.mkdir()
        (stage/"placement.json").write_text(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        (stage/"placement.md").write_text(markdown(doc),encoding="utf-8")
        rows = []
        for ref,r in doc["positions"].items():
            cpl = r["cpl"] or {}
            codes = sorted({i["code"] for i in doc["issues"] if ref in i["refs"]})
            rows.append([ref,r["basis"],r.get("geometry"),r.get("process"),r.get("dnp"),
                         *(r["origin"] or [None,None]),*(r["center"] or [None,None]),*(r["target"] or [None,None]),
                         cpl.get("x"),cpl.get("y"),*(r["difference"] or [None,None]),r.get("side"),cpl.get("side"),
                         r.get("rotation"),cpl.get("rotation"),cpl.get("line"),(r["bom"] or {}).get("line")," ".join(codes)])
        mc.write_csv(stage/"placement.csv",
            "Reference Basis Geometry Process DNP KiX KiY FabX FabY TargetX TargetY MidX MidY dX dY KiSide CplSide KiDeg CplDeg CplLine BomLine Issues".split(),rows)
        stage.rename(dest)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("board",type=Path)
    cli.add_argument("out",type=Path,help="Новый каталог результатов")
    cli.add_argument("--cpl",required=True,type=Path)
    cli.add_argument("--bom",required=True,type=Path,help="Монтажная BOM с Comment = MPN")
    cli.add_argument("--revision")
    cli.add_argument("--plan",type=Path,help="Дополнительный план mountcheck")
    cli.add_argument("--strict",action="store_true",help="Код 1 и при ручных проверках")
    args = cli.parse_args(argv)
    try:
        doc = audit(args.board,args.cpl,args.bom,args.revision,args.plan)
        save(doc,args.out)
    except (OSError,ValueError,TypeError,KeyError,IndexError,csv.Error,OverflowError) as err:
        cli.error(str(err))
    print(json.dumps(doc["summary"],ensure_ascii=False))
    return int(bool(doc["summary"]["conflicts"] or (args.strict and doc["summary"]["review"])))


if __name__=="__main__":
    sys.exit(main())
