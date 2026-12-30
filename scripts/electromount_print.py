"""Printed ME and ordinary specification of a panel with spring-clamped wires."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as fitz

from drawing_print import check_print, print_settings
from electromount import HEADER, TYPE
from electromount_path import box_for_block
from pdfcheck import MM
from pe3pdf import Lettering
from shopdata import dimension, number, require, write_csv
from shopproof import WorkshopSheet, issue_sheet
from specification import rows as specification_rows
import specmodel
import specprint

MAIN, THIN = .7, .28
COLUMNS = (34,62,78,112,148,168,216)


def table_rows(info):
    """No sector instructions to populate the length column of this document."""
    return [(v["mark"],str(v["pos"]),v["a"],v["b"],"","Пазы "+v["slot"]) for v in info]


class PanelSheet(WorkshopSheet):
    """A3, wires and the actual connection sites in main weight. No solder symbols."""

    def __init__(self, panel, info, paths, font):
        d = panel.job
        super().__init__(d,font,"МЭ",TYPE,"1:1",number(d["mass_g"])+" г")
        self.panel = panel
        w,h = panel.base["plate"]["size"]
        self.origin = (217.5-w/2, 96-h/2)
        self.expected_tracks = {}
        self.connection_table = table_rows(info)
        self.panel_view()
        for row in info:
            self.track(row,paths[row["mark"]])
        self.table()
        self.preparation()
        self.requirements()

    def panel_view(self):
        ox, oy = self.origin
        p = self.panel.base["plate"]
        self.start("basis")
        self.box(ox,oy,*p["size"],THIN)
        self.label(217.5,15,"Вид со стороны монтажа",5)
        self.label(ox+5,oy+8,p["name"],anchor="start")
        x,y,w,h = p["boss"]
        self.box(ox+x,oy+y,w,h,THIN)
        self.label(ox+x+w/2,oy+y+h/2,"Упор")
        self.end()
        for b in self.panel.blocks:
            self.block(b)
        g = self.panel.base["guide"]
        self.start("saddles")
        half, a, l = g["saddle_width"]/2,g["opening"][0]/2,g["length"]
        for code, slot in self.panel.slots.items():
            y = oy+slot["y"]
            for x,sign in zip(slot["x"],(1,-1)):
                x += ox
                # Integral open guides. An uninterrupted line can be seen in the slot.
                self.box(x-half,y-l/2,half-a,l,THIN)
                self.box(x+a,y-l/2,half-a,l,THIN)
                self.label(x+sign*(half+4.5),y,code)
        self.end()

    def block(self,b):
        ox, oy = self.origin
        term = self.panel.terminal
        x1,y1,x2,y2 = box_for_block(b,term)
        x,sign = ox+b["mouth"][0], 1 if b["rotation"]==0 else -1
        self.start(b["ref"])
        self.box(ox+x1,oy+y1,x2-x1,y2-y1,THIN)
        self.label(ox+(x1+x2)/2,oy+y1-6,b["ref"],5)
        for i,pin in enumerate(b["pins"]):
            address = b["ref"]+":"+str(pin)
            y = oy+self.panel.pins[address][1]
            if i:
                level = y-term["pitch"]/2
                self.line(ox+x1,level,ox+x2,level,THIN)
            self.label(x-sign*(term["width"]-4),y,pin)
            self.circle(x-sign*term["button_depth"],y,term["button_diameter"]/2,THIN)
            self.box(x-5 if sign==1 else x,y-2,5,4,MAIN if address not in self.panel.spares else THIN)
        self.end()

    def track(self, row, points):
        ox, oy = self.origin
        path = [(ox+x,oy+y) for x,y in points]
        mark = row["mark"]
        self.expected_tracks[mark] = path
        self.start("wire-"+mark)
        self.path(path,MAIN)
        for (x,y),sign in ((path[0],1),(path[-1],-1)):
            self.label(x+sign*11,y-4,mark)
        self.end()

    def table(self):
        self.start("connections")
        xs,y,h = COLUMNS,187,8
        self.label((xs[0]+xs[-1])/2,y-7,"Таблица соединений",5)
        self.box(xs[0],y,xs[-1]-xs[0],9+h*len(self.connection_table),MAIN)
        for i,x in enumerate(xs[:-1]):
            span = xs[i+1]-x
            if i:
                self.line(x,y,x,y+9+h*len(self.connection_table),THIN)
            self.cell(x+span/2,y+4,HEADER[i],span-3)
            for k,record in enumerate(self.connection_table):
                self.cell(x+span/2,y+13+h*k,record[i],span-3)
        for dy in [8]+[9+k*h for k in range(len(self.connection_table))]:
            self.line(xs[0],y+dy,xs[-1],y+dy,THIN)
        self.end()

    def preparation(self):
        self.start("ends")
        x, y = 121, 272
        detail = next(iter(self.panel.parts.values()))
        r, s = 2.5*detail["od"][0], 2.5*detail["core_od"]
        end = x+5*self.d["strip"][0]
        self.label((COLUMNS[0]+COLUMNS[-1])/2,243,"Разделка обоих концов (5:1)",5)
        self.path([(x-48,y-r),(x,y-r),(x,y+r),(x-48,y+r)],MAIN)
        self.path([(x-48,y-r),(x-47,y-r/2),(x-49,y+r/2),(x-48,y+r)],THIN)
        self.path([(x,y-s),(end,y-s),(end,y+s),(x,y+s)],MAIN)
        self.dim(x,end,y-r-1,y-14,dimension(self.d["strip"]),other=y-s-1)
        self.end()

    def requirements(self):
        free = " и ".join(self.panel.spares)
        self.notes([
            "Электромонтаж выполнять на обесточенной панели.",
            "Длина каждой заготовки "+dimension(self.d["cut"])+" мм.",
            "Зачистить концы без повреждения проволок жилы.",
            "Ввести жилы без наконечников до упора, зажимы закрыть.",
            "Закрепить провода в пазах основания. Радиус изгибов по оси "+dimension(self.d["bend_axis"])+" мм.",
            "Смещение оси среднего участка от оси каждого ввода "+dimension(self.d["offset"])+" мм.",
            free+" оставить свободными.",
            "Проверить соединения и отсутствие посторонних связей."
        ])

    def verify_ink(self,page):
        result = super().verify_ink(page)
        # One continuous main-weight path per distinct wire. A masked path is
        # rejected earlier by the raster checks even if its vector data survive.
        printed = []
        for obj in page.get_drawings():
            if abs((obj.get("width") or 0)*MM-MAIN)>.02:
                continue
            lines = [(*item[1],*item[2]) for item in obj["items"] if item[0]=="l"]
            if lines:
                printed.append(lines)
        checked = 0
        for mark, points in self.expected_tracks.items():
            expected = [(*a,*b) for a,b in zip(points,points[1:])]
            hits = [path for path in printed if len(path)==len(expected) and all(
                    abs(actual*MM-target)<.035 for line,want in zip(path,expected)
                    for actual,target in zip(line,want))]
            require(len(hits)==1,"Проверь непрерывный путь и толщину провода "+mark)
            checked += len(expected)
        return dict(**result,wires=len(self.expected_tracks),wire_segments=checked,
                    terminals=len(self.panel.pins))


def compare_me(pdf, expected, sheet, face, settings):
    with fitz.open(pdf) as doc, fitz.open(expected) as ref:
        require(len(doc)==1,"Ожидался один лист МЭ")
        check_print(doc,face,settings)
        result = sheet.verify_ink(doc[0])
        opts = dict(matrix=fitz.Matrix(2,2),colorspace=fitz.csGRAY,annots=True)
        a,b = doc[0].get_pixmap(**opts), ref[0].get_pixmap(**opts)
        require(a.irect==b.irect and a.samples==b.samples, "Печатный вид МЭ отличается от источников")
        return result


def print_documents(folder, panel, report, paths, *, font_path=None, draft_osifont=False,
                    print_svg=False, verify=None):
    face, settings = print_settings(font_path,draft_osifont)
    def create(font):
        return PanelSheet(panel,report["wires"],paths,font)
    if verify:
        spec_path = Path(verify)/"SP.pdf"
        with TemporaryDirectory(dir=folder) as temp:
            issue_sheet(Path(temp),"ME",create,font_path,draft_osifont,False)
            drawing = compare_me(Path(verify)/"ME.pdf",Path(temp)/"ME.pdf",
                                 create(Lettering(face)),face,settings)
    else:
        drawing = issue_sheet(folder,"ME",create,font_path,draft_osifont,print_svg)
        spec_path = folder/"SP.pdf"
        spec_path.write_bytes(specprint.render(panel.spec,panel.entries,face)[0])
        write_csv(folder/"SP.csv",specmodel.HEADER,specification_rows(panel.entries))
    pages = specprint.verify(spec_path,panel.spec,panel.entries,face,settings)
    return dict(me=drawing,spec=pages,**settings)
