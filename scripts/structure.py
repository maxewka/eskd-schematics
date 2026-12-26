"""Generate an editable single-sheet electrical structural diagram Э1."""
import argparse
import json
from pathlib import Path
import sys
import subprocess
from diagram_sheet import DiagramOutput
from drawing_print import PrintCircuit, centred_span, print_arguments
from pe3pdf import Lettering


def title_size(font, text, width):
    for h in (5,3.5,2.5):
        _,b,_,d = font.bounds(text,h)
        if centred_span(font, text, h) <= width and d-b <= h*1.6:
            return h
    raise ValueError(f"Слишком длинная надпись {text!r}. Сократи или перенеси вручную")


def diagram(cfg, font=None):
    name, code = cfg["name"].strip(), cfg["code"].strip()
    if not name or not code.endswith("Э1") or not code[:-2].strip() or code.endswith(("ПЭ1","ТЭ1")):
        raise ValueError("Нужны имя изделия и обозначение с кодом Э1")
    font = font or Lettering()
    sheet = PrintCircuit(cfg.get("format","A3"), font)
    sheet.frame(code,name,1,1,cfg.get("version"),"структурная")
    org = cfg.get("organization","")
    if org:
        sheet.label(sheet.w-30,sheet.h-12.5,org,min(3.5,title_size(font,org,46)))
    positions, cells = {}, set()
    for item in cfg["blocks"]:
        key = item["id"]
        col,row = item["col"],item["row"]
        if not (isinstance(key,str) and key.strip() and key not in positions
                and all(type(n) is int and n>0 for n in (row,col)) and (col,row) not in cells):
            raise ValueError(f"Проверь идентификатор и ячейку блока {key!r}")
        cells.add((col,row))
        positions[key] = (col,row)
    if len(cells)<2:
        raise ValueError("Нужны хотя бы два блока")
    cols,rows = map(max,zip(*cells))
    notes = cfg.get("notes",[])
    if not isinstance(notes,list) or len(notes)>3:
        raise ValueError("Можно добавить до трёх пояснений строками")
    x0,y0 = 30,30
    sx,sy = (sheet.w-45)/cols, (sheet.h-100-len(notes)*8)/rows
    if sx<74 or sy<48:
        raise ValueError("Выбери больший лист или сократи сетку")
    width, height = min(77,sx*.61), min(34,sy*.53)
    centers = {}
    for item in cfg["blocks"]:
        key = item["id"]
        col,row = positions[key]
        x,y = x0+sx*(col-.5),y0+sy*(row-.5)
        centers[key] = (x,y)
        sheet.box(x-width/2,y-height/2,width,height)
        lines = item["name"].strip().splitlines()
        if not 1<=len(lines)<=3 or any(not s.strip() for s in lines):
            raise ValueError(f"Нужно от одной до трёх строк в блоке {key}")
        h = min(title_size(font,line,width-6) for line in lines)
        if len(lines)*9>height-2:
            h = min(h,3.5)
        spacing = min(9,(height-4)/len(lines))
        for i,line in enumerate(lines):
            sheet.label(x,y+(i-(len(lines)-1)/2)*spacing,line,h)
    edges = set()
    used = set()
    for link in cfg["links"]:
        start,stop = link["from"],link["to"]
        a,b = positions[start]
        c,d = positions[stop]
        dx,dy = c-a,d-b
        edge = frozenset((start,stop))
        if abs(dx)+abs(dy)!=1 or edge in edges:
            raise ValueError(f"Нужны разные соседние блоки по одной оси без повторов. Проверь {start} и {stop}")
        edges.add(edge)
        used.update(edge)
        x1,y1 = centers[start]
        x2,y2 = centers[stop]
        x,y = (x1+x2)/2,(y1+y2)/2
        sheet.line(x1+dx*width/2,y1+dy*height/2,x2-dx*width/2,y2-dy*height/2)
        # Open arrow placed on the continuous line, ГОСТ 2.721-74, табл. 1, поз. 1а.
        for sign in (-1,1):
            sheet.line(x+dx*2,y+dy*2,x-dx*2+sign*dy*2,y-dy*2+sign*dx*2)
        text = link.get("label","").strip()
        if text:
            room = (sx-width if dx else sy-height)-4
            sheet.label(x if dx else x-6,y-6 if dx else y,text,
                        min(title_size(font,text,room),3.5),0 if dx else -90)
    if used!=set(positions):
        raise ValueError(f"Проверь блоки без связей {sorted(set(positions)-used)}")
    for i,line in enumerate(notes):
        sheet.label(x0,sheet.h-74-(len(notes)-1-i)*8,line,
                    min(3.5,title_size(font,line,sheet.w-45)),anchor="start")
    return sheet


def build(source, dest, pdf=None, *, font=None, draft_osifont=False, print_svg=False):
    cfg = json.loads(source.read_text(encoding="utf-8-sig"))
    output = DiagramOutput(dest, pdf, font, draft_osifont, print_svg)
    sheet = diagram(cfg, output.font)
    output.publish(sheet, cfg.get("version"), ("структурная",))


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--pdf",type=Path)
    print_arguments(cli)
    args = cli.parse_args()
    try:
        build(args.source, args.out, args.pdf, font=args.font_path,
              draft_osifont=args.draft_osifont, print_svg=args.print_svg)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError) as err:
        sys.exit(f"Проверь Э1. {err}")
