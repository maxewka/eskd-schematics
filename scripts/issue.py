"""Assemble an auditable E3 and PE3 draft from a trusted copy of a prepared KiCad project."""
import argparse
import csv
from datetime import date
import json
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import codes
import inventory
import issuecad
import issueframe
import issueprint
import kicadprint
import normscope
import norms
import partfields
import partproof
import papertrace
import pe3
import pe3pdf
import projectaudit
import stamp
from fontpaths import drawing_font
from printfont import describe


def draft(parts,target):
    rows=[dict(Reference=ref,Value=partfields.draft_value(ref,p),MPN=p["mpn"],in_bom=p["in_bom"],DNP=p["dnp"])
          for ref,p in parts.items()]
    with target.open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(pe3pdf.HEADER)
        writer.writerows(pe3.grouped_rows(pe3.transform(rows,[])))


def identities(root,args,add):
    titles=inventory.children(inventory.parse(root),'title_block')
    if len(titles)>1:
        raise ValueError("Повтор основной надписи")
    title=titles[0] if titles else []
    original_name=inventory.field(title,"title").strip()
    name=args.name or original_name or 'Черновик'
    if not original_name or name!=original_name:
        add("review","name","Реквизиты","Сверь наименование изделия в Э3 и ПЭ3")
    def comment(number):
        values=[c[2].strip() for c in inventory.children(title,'comment') if len(c)==3 and c[1]==number]
        if len(values)>1:
            raise ValueError("Повтор комментария "+number)
        return values[0] if values else ''
    if args.title:
        if any((args.stamp,args.e3_code,args.code,args.version,args.frame,args.name,args.organization,args.e3_version)):
            raise ValueError("--title заполняет обе надписи. Не совмещай его с отдельными реквизитами и --frame")
        cfg=issueframe.read(args.title)
        if args.electronic and not cfg["version"]:
            raise ValueError("Для электронного бланка задай version в --title")
        cfg["name"]=cfg["name"] or name
        for key,source in (("name",original_name),("code",comment('1')),("version",comment('7'))):
            if source and source!=cfg[key]:
                add("review","override","Реквизиты",f"Печатный бланк меняет {key} с «{source}» на «{cfg[key]}». Подтверди по заданию")
        if not cfg["organization"]:
            add("review","organization","Э3 и ПЭ3","Уточни организацию по заданию")
        derived=cfg["code"][:-2]+"ПЭ3"
        code=cfg.pop("pe3_code",derived)
        version=cfg.pop("pe3_version",cfg["version"])
        if code!=derived:
            add("review","code","ПЭ3",f"Сверь применяемость схемы «{cfg['code']}» и перечня «{code}» по исполнениям")
        if version!=cfg["version"]:
            add("review","version","ПЭ3",f"Подтверди совместимость версий Э3 «{cfg['version']}» и ПЭ3 «{version}»")
        return cfg,dict(cfg,code=code,version=version)
    source_code=args.e3_code or comment('1')
    derived=source_code[:-2]+'ПЭ3' if re.fullmatch(r'.+(?<!П)Э3',source_code) else ''
    code=args.code or derived or 'ПЭ3'
    if source_code.endswith("ПЭ3") or code.endswith("ППЭ3"):
        add("review","suffix","Реквизиты","Сверь суффиксы. Для схемы ожидается Э3, для отдельного перечня ПЭ3")
    if not code.endswith("ПЭ3"):
        raise ValueError("--code. Для отдельного перечня нужно обозначение с суффиксом ПЭ3")
    if not derived:
        add("review","code","Э3","Уточни обозначение и поле шаблона Э3. По умолчанию используется комментарий 1")
    if not args.code:
        add("review","code","ПЭ3","Подтверди производное обозначение ПЭ3" if derived else "Уточни полное обозначение ПЭ3")
    elif derived and code!=derived:
        add("review","code","ПЭ3",f"Сверь различие обозначений «{source_code}» и «{code}»")
    if not args.organization:
        add("review","organization","ПЭ3","Уточни организацию по заданию")
    if not args.version:
        add("review","version","ПЭ3","Версия ПЭ3 не задана. Уточни носитель и графу 35")
    version=(args.e3_version or comment('7')) if args.electronic else ''
    if args.electronic and not version:
        add("review","version","Э3","Укажи версию Э3. Комментарий 7 пуст")
    return (dict(name=original_name,code=source_code,version=version),
            dict(name=name,code=code,version=args.version,organization=args.organization,stamp=stamp.load(args.stamp)))


def scope_for(args,parts,add):
    kinds=['Э3','ПЭ3']
    if args.electronic or args.version:
        kinds.append('ЭЛЕКТРОННЫЙ')
    selected=normscope.selection(kinds,refs=parts,extra=args.standard)
    scope=normscope.run(selected,args.store,args.refresh,args.at)
    for conflict in scope['conflicts']:
        add("review","instruction",f"{conflict['file']} · {conflict['line']}",conflict['message'])
    for row in scope['standards']:
        if row["attention"]:
            add("review","norm",row['name'],". ".join(row['attention']))
    return scope


def prepare(root,args,add):
    audit=projectaudit.audit(root,args.board,args.bom,args.revision,args.fitted,args.comment_mpn)
    audit["sheets"]=kicadprint.ordered_sheets(audit["sheets"])
    for item in audit["issues"]:
        add(item["level"],item["code"],projectaudit.compact(item["refs"]),item["message"])
    known=codes.catalog()
    for ref,part in audit["parts"].items():
        if not re.fullmatch(r"[A-Z]+[1-9][0-9]*",ref):
            raise ValueError(f"{ref}. Для плоского ПЭ3 нужна согласованная аннотация A…Z с номером от 1")
        if not part["value"]:
            add("review","value",ref,"Проверь незаполненное поле Value")
        messages,valid=codes.explain(ref,known)
        if not valid:
            add("review","position",ref,". ".join(messages))
    first=audit["sheets"][0]
    for sheet in audit["sheets"][1:]:
        if sheet["revision"]!=first["revision"]:
            add("review","revision","Лист "+sheet["page"],"Ревизия отличается от основной схемы")
    return audit


def build(args):
    import issuereport
    args=argparse.Namespace(**vars(args))
    root=args.sch.resolve(strict=True)
    dest=args.out.absolute()
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    if args.e3_version and not args.electronic:
        raise ValueError("--e3-version требует --electronic")
    if args.mapping and not args.baseline:
        raise ValueError("--mapping требует --baseline")
    for key in ("organization","name","version","code","e3_code","e3_version"):
        if getattr(args,key):
            setattr(args,key,stamp.clean_organization(getattr(args,key)))
    events=[]
    def add(level,code,where,message):
        events.append(dict(level=level,code=code,where=where,message=message))
    font=drawing_font(args.font)
    audit=prepare(root,args,add)
    parts=audit["parts"]
    sheets=audit["sheets"]
    profile=issuecad.profile_input(root,"grounds",args.grounds)
    circuits=issuecad.profile_input(root,"contacts",args.contacts)
    inputs=dict(font=font,board=args.board,bom=args.bom,stamp=args.stamp,grounds=profile,contacts=circuits,
                mapping=args.mapping,pe3=args.list,title=args.title)
    if args.board:
        for ext in (".kicad_pro",".kicad_dru"):
            candidate=args.board.resolve().with_suffix(ext)
            if candidate.exists():
                inputs["board_"+ext[1:]]=candidate
    def snapshot(locations=None):
        for role in issuecad.AUTO_PROFILES:
            if issuecad.profile_input(root,role,getattr(args,role)) != inputs[role]:
                raise ValueError(f"Изменился профиль {role} во время сборки")
        return issuecad.sources(root,sheets,frame=args.frame,extra=inputs,locations=locations)
    locations={}
    initial=snapshot(locations)
    for k in ("board","bom"):
        if audit[k] and initial[k+'/'+audit[k]['file']]!=audit[k]['sha256']:
            raise ValueError(f"{k}. Источник изменился при чтении")
    identity,list_cfg=identities(root,args,add)
    if args.title:
        if initial["title/"+args.title.name]!=issuecad.digest(args.title):
            raise ValueError("Реквизиты изменились во время чтения")
        args.electronic=bool(identity["version"])
        args.version=list_cfg["version"]
        inputs["template"]=issueframe.asset(args.electronic)
        initial["template/"+inputs["template"].name]=issuecad.digest(inputs["template"])
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/'draft'
        stage.mkdir()
        table=stage/'PE3.csv'
        if args.list:
            table.write_bytes(args.list.read_bytes())
        else:
            draft(parts,table)
        items=pe3pdf.read_items(table)
        trace=partproof.assess(parts,items)
        grouped={}
        for row in trace:
            for finding in row["issues"]:
                key=(finding["level"],finding["code"],finding["message"])
                grouped.setdefault(key,[]).append(row["reference"])
        for (lvl,key,description),refs in grouped.items():
            add(lvl,key,projectaudit.compact(refs)+" · ПЭ3",description)
        frame=args.frame
        if args.title:
            frame=issueframe.generate(stage/"ESKD.kicad_wks",identity,font)
        cad=issuecad.assembly(root,audit,profile=profile,baseline=args.baseline,mapping=args.mapping,
                             board=args.board,frame=frame)
        cad["pe3_groups"]=issuecad.group_review(audit,cad["netlist"],items)
        for issue in issuecad.report_issues(cad):
            add(*issue)
        audit["anchors"]=papertrace.collect(root,sheets)
        trace_map={row["reference"]:row for row in trace}
        contacts={(row["reference"],row["pin"]):row["net"] for row in cad["netlist"]["contacts"]}
        cad["circuits"]=papertrace.pin_profile(circuits,contacts)
        projectaudit.save(audit,stage/'Audit')
        issuereport.save_json(stage/'CAD.json',cad)
        kicadprint.export(root,stage/'E3.pdf',font,drawing_sheet=frame,sheets=sheets)
        issueprint.make_list(stage,list_cfg,font,args.compact,trace)
        drawings=issueprint.review(stage/'E3.pdf','E3',font,identity,add,sheets=sheets,electronic=args.electronic,
                                    anchors=audit["anchors"],trace=trace_map,contacts=contacts,circuits=cad["circuits"])
        lists=issueprint.review(stage/'PE3.pdf','PE3',font,list_cfg,add,zones=bool(items[0].zone),
                                electronic=bool(args.version))
        scope=scope_for(args,parts,add)
        normscope.save(scope,stage)
        manual=['Проверить применимость редакций, поправок и оговорок по ТЗ. См. NORM.md',
                'Сверить УГО и полярность с документацией производителя, переходы и штампы на каждом листе',
                'Сверить физические контакты и столбец «Цепь» с назначением по ТЗ. Автоматически сверяются номера только для поддерживаемой геометрии таблиц',
                'Подтвердить границы изделия, исполнение, полномочия и подписи. Проверить пробную печать 1:1']
        if args.title:
            manual.append("Печатный бланк ESKD.kicad_wks содержит фиксированные реквизиты. Сверить и перенести в рабочую копию проекта при необходимости")
        if not args.baseline:
            manual.append('Исходник до оформления не передан. Изменения электрических связей между версиями не проверены')
        if not profile:
            manual.append('Профиль общих проводов не передан. Независимость сетей не проверена')
        if not circuits and any(r.startswith("X") for r in parts):
            manual.append("Профиль --contacts не передан. Надписи «Цепь» не сопоставлены с внешним назначением контактов")
        if cad["pe3_groups"]["candidates_to_review"]:
            manual.append("Проверить назначение групп R и C, монтаж и область примечаний ПЭ3 по CAD.json, раздел pe3_groups")
        manual.extend(cad["erc"]["limitations"])
        if args.board:
            manual.append('Сверить состав и правила платы, заполнение зон, исключения DRC, трассировку и технологию. Повторить DRC после перезаливки зон')
            manual.extend(cad["board"].get("drc",{}).get("limitations",[]))
        _,cards=norms.database()
        ids=['E-List','E-Symbol','E-Pin','P-A4','F-Frame','F-Size','N-Date','E-Code','P-Blank']
        findings=[f"{e['where']} — {e['message']}" for e in events if e['level']!='info']
        report=dict(schema=2,status='Черновик',source_sha256=sheets[0]['sha256'],sources=initial,
                    source_locations=locations,
                    profile_overrides=[r for r in issuecad.AUTO_PROFILES if getattr(args,r) is not None],
                    positions=sorted(parts,key=projectaudit.natural),identity=identity,list_identity=list_cfg,
                    fixed_frame=bool(args.title),frame_override=bool(args.frame),
                    trace=trace,drawings=drawings,lists=lists,compact=args.compact,electronic=args.electronic,
                    events=events,findings=findings,manual=manual,rules=[cards[k] for k in ids],
                    font=describe(font),norms=scope["summary"])
        issuereport.write(stage,report,cad,scope)
        if snapshot()!=initial:
            raise ValueError("Источник изменился во время сборки. Повтори проверку на неизменной копии")
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        stage.rename(dest)
        return findings


def parser():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('sch', type=Path)
    cli.add_argument('out', type=Path)
    cli.add_argument('--name')
    cli.add_argument('--code',help='Полное обозначение перечня')
    cli.add_argument('--organization',default='')
    cli.add_argument('--version',default='',help='Версия ПЭ3')
    cli.add_argument('--electronic',action='store_true',help='Проверять графу 35 на Э3')
    cli.add_argument('--e3-code',help='Ожидаемое обозначение схемы вместо комментария 1')
    cli.add_argument('--e3-version',help='Ожидаемая графа 35 Э3 вместо комментария 7')
    cli.add_argument('--font',type=Path)
    cli.add_argument('--frame',type=Path)
    cli.add_argument('--title',type=Path,help='Реквизиты в JSON. Сформировать отдельный печатный бланк Э3 и заполнить ПЭ3')
    cli.add_argument('--list',type=Path,help='CSV, по одной позиции в строке, состав как в схеме')
    cli.add_argument('--stamp',type=Path,help='JSON исполнителей ПЭ3 без подписей')
    cli.add_argument('--compact',action='store_true',help='Свести одинаковые последовательные позиции при печати')
    cli.add_argument('--contacts',type=Path,help='CSV Reference,Pin,Circuit[,Net], иначе eskd-contacts.csv рядом со схемой')
    cli.add_argument('--grounds',type=Path,help='CSV независимых сетей, иначе grounds.csv рядом со схемой')
    cli.add_argument('--baseline',type=Path,help='Исходная схема для сравнения с рабочей копией')
    cli.add_argument('--mapping',type=Path,help='CSV old,new для перенумерации по --baseline')
    cli.add_argument('--board',type=Path)
    cli.add_argument('--bom',type=Path)
    cli.add_argument('--revision',help='Поле rev проекта')
    cli.add_argument('--fitted',action='store_true',help='В BOM только монтируемые позиции')
    cli.add_argument('--comment-mpn',action='store_true',help='Считать графу Comment артикулом в BOM')
    cli.add_argument('--standard',action='append',default=[],help='Дополнительная редакция из каталога')
    cli.add_argument('--store',type=Path,help='Каталог наблюдений Росстандарта')
    cli.add_argument('--refresh',action='store_true',help='Сверить выбранные карточки через сеть')
    cli.add_argument('--at',type=date.fromisoformat,help='Дата контроля ГГГГ-ММ-ДД')
    cli.add_argument('--strict',action='store_true')
    return cli


if __name__=='__main__':
    cli=parser()
    a=cli.parse_args()
    try:
        findings=build(a)
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError,csv.Error,ET.ParseError,KeyError,TypeError) as e:
        cli.error(str(e))
    print('Черновик',a.out/'CHECK.html','Замечаний',len(findings))
    for msg in findings[:10]:
        print(msg)
    raise SystemExit(int(a.strict and bool(findings)))
