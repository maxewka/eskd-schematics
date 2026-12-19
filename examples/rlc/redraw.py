"""Recreate the checked, fixed-layout RLC Rev C teaching example."""
from pathlib import Path
import sys
import argparse

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]/'scripts'))
from circuit import Circuit
from connectors import header_lines

cli=argparse.ArgumentParser(description=__doc__)
cli.add_argument('out',type=Path)
cli.add_argument('--double-head',action='store_true',help='Двойная черта под головкой таблиц контактов')
cli.add_argument('--reference',type=Path,default=here/'pins.csv')
args=cli.parse_args()
d=Circuit('A3')
d.frame('ПРИМЕР Э3','Плата RLC',1,1,'1')
t,l,b,wire,dot=d.label,d.line,d.box,d.wire,d.dot
t(390,284.5,'Учебный пример',3.3)
aliases={'J1':'XT1','J2':'XP1','J3':'XT2','JP1':'X1'}
def item(ref,a,z):
 global start,cur,pins
 start=len(d.data);cur=ref;pins={'1':a,'2':z}
def close():
 art=''.join(d.data[start:]);del d.data[start:]
 d.part(cur,pins,art,aliases.get(cur),values.get(cur))
values={'C1': '47 нФ', 'C10': '1 нФ', 'C11': '100 нФ', 'C12': '100 нФ', 'C13': '100 нФ', 'C14': '47 нФ', 'C15': '15 нФ', 'C16': '15 нФ', 'C17': '15 нФ', 'C2': '47 нФ', 'C3': '47 нФ', 'C4': '47 нФ', 'C5': '47 нФ', 'C6': '47 нФ', 'C7': '47 нФ', 'C8': '10 нФ', 'C9': '1,8 нФ', 'L1': '6,8 мкГн', 'L2': '6,8 мкГн', 'L3': '6,8 мкГн', 'L4': '10 мкГн', 'L5': '10 мкГн', 'L6': '1 мкГн', 'L7': '1 мкГн', 'R1': '10 Ом', 'R2': '10 Ом', 'R3': '10 Ом', 'R4': '10 Ом', 'R5': '10 Ом'}
def val(ref):return values[ref]
def coil(i,x,y):
 ref=f'L{i}';item(ref,(x-8,y),(x+8,y))
 d.data.append(f'<path d="M{x-8} {y}'+4*' a2 2 0 0 1 4 0'+'"/>')
 l(x-8,y-3.6,x+8,y-3.6,.65)
 t(x,y-14,ref);t(x,y-8,val(ref),3.5,upright=True)
 close()
def cap(i,x,y,hor=False):
 ref=f'C{i}'
 if hor:
  item(ref,(x-.75,y),(x+.75,y))
  for a in [x-.75,x+.75]:l(a,y-4,a,y+4)
  t(x-8,y-7,ref,3.5);t(x+8,y-7,val(ref),3.5,upright=True)
 else:
  item(ref,(x,y-.75),(x,y+.75))
  for a in [y-.75,y+.75]:l(x-4,a,x+4,a)
  t(x+5,y-5,ref,3.2,0,'start');t(x+4,y+5,val(ref),2.5,0,'start',True)
 close()
def conn(n,edge,y,names,title,right=False):
 ref='J'+str(n)
 return d.terminal(ref,[(str(k),name) for k,name in enumerate(names,1)],edge,y,
                   left=right,shown=aliases[ref],title=title,double=args.double_head)
# Filter
t(144,17,'Выходной фильтр',4.6)
t(284,17,'Батарея конденсаторов',4.6)
j1=conn(1,66,45,['PH_A','PH_B'],'Вход')
j3=conn(3,368,45,['OUT_A','PH_B'],'Выход',True)
wire(j1['1'],(92,45));dot(80,45)
for i,x in enumerate([100,130,160,190],4):
 coil(i,x,45)
 if i!=7:wire((x+8,45),(x+22,45))
wire((198,45),j3['1'])
wire((80,45),(80,92));wire((210,45),(210,113),(34,113),(34,139),(57,139));dot(210,45)
for i,y in enumerate([62,77,92],8):
 cap(i,145,y,True);wire((80,y),(144.25,y));wire((145.75,y),(210,y));dot(210,y)
 if i!=10:dot(80,y)
wire(j1['2'],(71,j1['2'][1]),(71,102),(397,102),(397,209),(258,209))
wire(j3['2'],(361,j3['2'][1]),(361,102));dot(361,102)
for i,x in enumerate([225,245,265,285,305,325,345],11):
 cap(i,x,75);wire((x,45),(x,74.25));wire((x,75.75),(x,102));dot(x,45);dot(x,102)
t(227,40,'OUT_A',3.2);t(380,97,'PH_B',3.2)
# Load
for i,x in enumerate([65,95,125],1):
 coil(i,x,139)
 if i!=3:wire((x+8,139),(x+22,139))
wire((133,139),(231,139))
t(189,125,'Резистивная нагрузка',4.4)
t(305,125,'Ёмкость нагрузки',4.4)
for i,x in enumerate([151,171,191,211,231],1):
 item('R'+str(i),(x,161),(x,171));b(x-2,161,4,10)
 t(x+5,163,'R'+str(i),3.3,0,'start');t(x+5,169,val('R'+str(i)),2.5,0,'start',True);close()
 wire((x,139),(x,161));wire((x,171),(x,193));dot(x,193)
 if i!=5:dot(x,139)
j2=conn(2,80,171,['R_SENSE_P','R_SENSE_N'],'Отводы Кельвина')
wire(j2['1'],(140,171),(140,139));dot(140,139)
wire(j2['2'],(102,j2['2'][1]),(102,193),(247,193),(247,139),(348,139))
t(111,166,'R_SENSE_P',3.1);t(121,188,'R_SENSE_N',3.1)
for i,x in enumerate([258,280,302,324],1):
 cap(i,x,173);wire((x,139),(x,172.25));wire((x,173.75),(x,209));dot(x,139)
 if i>1:dot(x,209)
for i,y in enumerate([150,176,197],5):cap(i,348,y)
for y,z in [(139,149.25),(150.75,175.25),(176.75,196.25),(197.75,209)]:wire((348,y),(348,z))
dot(348,209);dot(348,163)
wire((348,163),(377,163),(377,180));wire((377,188),(377,209));dot(377,209)
item('JP1',(377,188),(377,180))
for y in [180,188]:d.data.append(f'<circle cx="377" cy="{y}" r=".92" fill="black" stroke="none"/>')
l(377,180,377,188,.35)
t(381,184,'X1',3.5,0,'start');close()
t(268,204,'PH_B',3.1)
b(32,224,77,45,.55)
for h in header_lines(239,True):l(32,h,109,h,.35)
l(32,254,109,254);l(65,224,65,269,.5)
for y,a,v in [(231.5,'X1','Ёмкость C1–C7'),(246.5,'Замкнута','235 нФ'),(261.5,'Разомкнута','203,67 нФ')]:
 t(48.5,y,a,3.5);t(87,y,v,3.5,upright=y>235)
b(118,224,96,45,.55)
for h in header_lines(239,True):l(118,h,214,h,.35)
l(118,254,214,254);l(173,224,173,269,.5)
for y,a,v in [(231.5,'Цепь','Контакты'),(246.5,'Напряжение нагрузки','XT2:1 – XT2:2'),(261.5,'Напряжение на R1–R5','XP1:1 – XP1:2')]:
 t(145.5,y,a,3.5);t(193.5,y,v,3.5)
t(123,278,'Отводы XP1 выполнены от площадок R3.',3.5,0,'start')
for i,s in enumerate(['1. Перемычка X1 (на плате JP1) показана замкнутой для режима 100 кГц, 50 Вт.',
                      '2. Изменять состояние X1 пайкой после отключения питания и разряда конденсаторов.',
                      '3. Резисторы R1–R5 установить на радиатор.']):
 t(238,216+7.5*i,s,3.5,0,'start')
d.checked_write(args.out,args.reference)
