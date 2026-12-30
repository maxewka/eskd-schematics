"""Non-normative A4 worksheets. Proportional bars are explanatory, never cutting gauges."""
import pymupdf as fitz
from reportlab.lib.units import mm as unit
from reportlab.pdfgen.canvas import Canvas

from drawing_print import check_print, print_settings
from pdfcheck import MM
from pe3pdf import Lettering, Sheet
from reel_model import band, mm
from reel_plan import REASONS, reserve, OK
from shopdata import require
import visualaudit

TEAL, MUTED, RED = (.02,.27,.25), (.14,.21,.23), (.54,.11,.08)
INK, SILVER, LINE = (.01,.03,.04), (.93,.95,.95), (.55,.62,.62)
X0, WIDTH = 13,184
BLOCK, STEP, HEIGHT, CHUNK = 43,8,222,20


def paginate(runs):
    """Keep a reel together when possible. Balance adjacent sheets in a second pass."""
    groups = [(run,start,run.cuts[start:start+CHUNK]) for run in runs for start in range(0,len(run.cuts),CHUNK)]
    split = {len(groups):(0,0,None)}
    for i in reversed(range(len(groups))):
        best,space = None,HEIGHT
        for j in range(i,len(groups)):
            space -= BLOCK+STEP*len(groups[j][2])
            if space<0:
                break
            pages,waste,_ = split[j+1]
            item = pages+1,waste+space*space,j+1
            if best is None or item<best:
                best = item
        split[i] = best
    result = []
    i = 0
    while i<len(groups):
        j = split[i][2]
        result.append(groups[i:j])
        i = j
    return result


class Worksheet(Sheet):
    def __init__(self,c,font):
        super().__init__(c,font)
        self.need = []

    def rect(self,x,y,w,h,color):
        self.c.setFillColorRGB(*color)
        self.c.rect(x,297-y-h,w,h,stroke=0,fill=1)

    def put(self,x,y,w,value,heights=(3.5,2.5),color=INK,center=False):
        self.c.setFillColorRGB(*color)
        self.label(x,y,w,str(value),heights,left=not center,room=11)
        self.need.append((str(value),x,y,center))

    def stripe(self,y):
        self.c.setStrokeColorRGB(*LINE)
        self.line(X0,y,X0+WIDTH,y,.2)

    def header(self,report,page,total):
        ok = report["ok"]
        title = "Раскрой проводников" if ok else "Дефицит по заказу"
        self.put(13,15,113,title,(7,),TEAL if ok else RED)
        self.put(139,14,58,f'{report["order"]}    ред. {report["revision"]}',(5,3.5))
        self.put(13,26,112,"Учебная рабочая ведомость     /     срез "+report["snapshot"],color=MUTED)
        self.put(139,26,58,report["process"]+"    ред. "+report["process_revision"],color=MUTED)
        self.stripe(32)
        self.put(13,38,182,("Резать по номиналам таблиц. Полосы показывают резерв длины и расчётный остаток."
                     if ok else "Задание на резку не выдано. До раскроя уточнить запас и ограничения партий."),
                 color=MUTED if ok else RED)
        self.stripe(271)
        self.put(13,278,182,("Замерить каждый отрезок, потерю при резе и остаток бухты. Результаты перенести в бланки."
                 if ok else "В shortage.csv перечислены необходимые цельные отрезки с учётом потерь на рез."),
                 color=MUTED)
        self.put(13,286,114,"Расчёт    "+report["identity"][:16],(2.5,),MUTED)
        self.put(180,286,33,f"Лист {page} из {total}",(3.5,),MUTED,True)

    def bar(self,y,run,rule):
        r = run.reel
        k = WIDTH/(r.length-r.error)
        pos = X0
        self.rect(pos,y,WIDTH,6,SILVER)
        self.rect(pos,y,k*r.head,6,MUTED)
        pos += k*r.head
        for j,p in enumerate(run.cuts,1):
            width = k*reserve(p,rule)
            self.rect(pos,y,width,6,(.64,.82,.79) if j%2 else (.81,.91,.89))
            if width>10:
                self.put(pos+width/2,y+3,width-2,j,(2.5,),center=True)
            pos += width
            if width>1:
                self.rect(pos-.15,y,.15,6,TEAL)
        self.rect(X0+WIDTH-k*r.tail,y,k*r.tail,6,MUTED)

    def block(self,y,run,start,portion,rule):
        r = run.reel
        k = r.material
        title = r.reel+"    /    "+k.code
        if len(portion)<len(run.cuts):
            title += f"    {start+1}–{start+len(portion)} из {len(run.cuts)}"
        self.put(13,y+4,91,title,(5,3.5,2.5),TEAL)
        self.put(108,y+4,88,k.catalog+"   ред. "+k.revision+"     /     партия "+r.lot,color=MUTED)
        self.put(13,y+13,56,"Длина "+band(r.length,r.error)+" мм")
        self.put(72,y+13,62,"Торцы "+mm(r.head)+" и "+mm(r.tail)+" мм")
        self.put(136,y+13,61,"На рез "+band(rule.kerf,rule.error)+" мм")
        self.bar(y+18,run,rule)
        columns = (13,24,65,78,100,113,139,172,197)
        names = ("№","Изделие","Вер.","Экз.","Поз.","Проводник","Отрезать, мм","Замер, мм")
        for a,b,name in zip(columns,columns[1:],names):
            self.put((a+b)/2,y+29,b-a-1,name,(2.5,),MUTED,True)
        self.stripe(y+33)
        for i,p in enumerate(portion):
            row = (start+i+1,p.designation,p.revision,p.unit,p.pos,p.mark,band(p.nominal,p.dev))
            for a,b,value in zip(columns,columns[1:],row):
                self.put((a+b)/2,y+37+i*STEP,b-a-1.6,value,center=True)
            self.stripe(y+41+i*STEP)
        end = y+33+len(portion)*STEP
        self.put(13,end+6,115,"Остаток после всех резов от "+mm(run.low)+" до "+mm(run.high)+" мм",color=MUTED)
        self.put(132,end+6,65,"Порог "+mm(rule.keep)+" мм    /    "+run.fate,
                 color=RED if run.fate=="перемерить" else TEAL)
        return y+BLOCK+len(portion)*STEP

    def shortage(self,report,rows):
        count = sum(x["unplaced"] for x in report["materials"])
        self.put(13,50,184,f'Экземпляров {report["units"]}     /     заготовок {report["pieces"]}     /     не размещено {count}',
                 (5,3.5))
        columns = (13,49,82,104,136,166,197)
        names = ("Марка","Каталог","Не хватило, шт.","В наличии от, мм","Нужно до, мм","Не покрыто, мм")
        for a,b,name in zip(columns,columns[1:],names):
            self.put((a+b)/2,62,b-a-1,name,(2.5,),MUTED,True)
        self.stripe(66)
        for i,v in enumerate(rows):
            y = 66+i*21
            row = (v["code"],v["catalog"]+" / "+v["revision"],v["unplaced"],v["available_mm"],
                   v["required_mm"],v["unplaced_mm"])
            for a,b,value in zip(columns,columns[1:],row):
                self.put((a+b)/2,y+5,b-a-2,value,center=True)
            self.put(15,y+14,179,REASONS[v["status"]],color=TEAL if v["status"]==OK else RED)
            self.stripe(y+21)
        self.put(13,248,184,"Для недостающих заготовок указана длина с потерями на рез, без подготовки новой бухты.")
        self.put(13,257,184,"Не сращивать остатки. Проверить требуемую партию и повторить расчёт по уточнённому срезу.")


def verify(path,labels,face,settings):
    with fitz.open(path) as doc:
        require(len(doc)==len(labels),"Изменилось число страниц рабочей ведомости")
        check_print(doc,face,settings)
        for page,expected in zip(doc,labels):
            require(abs(page.rect.width*MM-210)<.01 and abs(page.rect.height*MM-297)<.01,
                    "Проверь формат рабочей ведомости")
            _,notes = visualaudit.inspect(page,layers=True)
            require(not notes,"Видимость рабочей ведомости. "+str(notes[:2]))
            seen = visualaudit.visible_labels(page)
            for value,x,y,center in expected:
                found = next((i for i,v in enumerate(seen) if "".join(v.text.split())=="".join(value.split())
                              and abs((v.rect.x0+v.rect.x1 if center else 2*v.rect.x0)*MM/2-x)<1.5
                              and abs((v.rect.y0+v.rect.y1)*MM/2-y)<1.5),None)
                require(found is not None,f"Лист {page.number+1}. Проверь видимую надпись «{value}»")
                seen.pop(found)


def draw(folder,report,runs,rules,font_path=None,draft_osifont=False):
    face,settings = print_settings(font_path,draft_osifont)
    font = Lettering(face)
    ok = report["ok"]
    path = folder/("CUT.pdf" if ok else "SHORTAGE.pdf")
    canvas = Canvas(str(path),pagesize=(210*unit,297*unit),initialFontName=font.key,invariant=1)
    canvas.setTitle(("Раскрой" if ok else "Дефицит")+" · "+report["order"])
    canvas.setAuthor("Учебный пример")
    groups = paginate(runs) if ok else [report["materials"][i:i+8] for i in range(0,len(report["materials"]),8)]
    labels = []
    for page,entries in enumerate(groups,1):
        canvas.scale(unit,unit)
        s = Worksheet(canvas,font)
        s.header(report,page,len(groups))
        if ok:
            y = 47
            free = HEIGHT-sum(BLOCK+STEP*len(p) for _,_,p in entries)
            gap = min(12,free/max(1,len(entries)-1))
            for run,start,portion in entries:
                y = s.block(y,run,start,portion,rules[run.reel.material])+gap
        else:
            s.shortage(report,entries)
        labels.append(s.need)
        canvas.showPage()
    canvas.save()
    verify(path,labels,face,settings)
    return dict(name=path.name,pages=len(labels),labels=sum(map(len,labels)),**settings)
