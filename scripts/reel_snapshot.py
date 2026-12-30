"""Checked handoff to a later order. Never post receipts or overwrite warehouse data."""
from dataclasses import replace
from pathlib import Path

from reel_model import STOCK, band, inventory, mm, tag, ticks
from reel_records import recorded
from shopdata import array, fields, fingerprints, load, require, token, write_csv

MOVEMENT = ("Срез","Новый срез","Бухта","Каталог","Ред.","Марка","Партия","Было, мм","Торцы, мм",
            "Заготовки с потерями, мм","Остаток, мм","Решение по длине","Новый статус")
RELEASE = ("Срез","Бухта","Каталог","Ред.","Марка","Партия","Длина, мм","Порог, мм",
           "План SHA-256","Начало, мм","Конец, мм","Основание","Запись")


def stock_row(snapshot,r):
    k = r.material
    return (snapshot,r.reel,k.catalog,k.revision,k.code,r.lot,r.status,"мм",
            mm(r.length),mm(r.error),mm(r.head),mm(r.tail))


def inspection(snapshot,reels,pending,identity):
    token(identity,r"[0-9a-f]{64}","План предыдущего заказа")
    keys = {}
    for r in reels:
        if r.reel not in pending:
            continue
        limit = ticks(pending[r.reel])
        require(r.status=="карантин" and r.head==r.tail==0 and r.length-r.error>=limit,
                "Запись не соответствует возвращённому остатку "+r.reel)
        key = stock_row(snapshot,r)[:6]+(band(r.length,r.error),mm(limit),identity)
        keys[key] = r
    require(len(keys)==len(pending),"Нет возвращённой бухты в составе среза")
    return keys


def project(folder,snapshot,reels,pending,report):
    """Only confirmed positive remnants are carried over, always under quarantine."""
    require(report["mode"]=="records" and report["ok"],"Нужна полная сверка замеров")
    actual = {v["reel"]:v for v in report["records"]["returns"]}
    eligible = dict(pending)
    movement,stock = [],[]
    for r in reels:
        obs = actual.pop(r.reel,None)
        if obs is None:
            action,spent,left,status,ends = "без расхода","0",band(r.length,r.error),r.status,"0"
            stock.append(r)
        else:
            action,spent,left = obs["action"],obs["spent_mm"],obs["reading_mm"]
            ends,status = mm(r.head+r.tail),"выбыл"
            require(action in ("возврат","короткий остаток","израсходовано"),
                    "Решение по остатку не принято")
            if action!="израсходовано":
                status = "карантин"
                stock.append(replace(r,length=ticks(obs["length_mm"]),error=ticks(obs["error_mm"]),
                                     head=0,tail=0,status=status))
            if action=="возврат":
                eligible[r.reel] = obs["minimum_mm"]
        movement.append((report["snapshot"],*stock_row(snapshot,r)[:6],band(r.length,r.error),
                         ends,spent,left,action,status))
    require(not actual,"Остаток неизвестной бухты")
    write_csv(folder/"movement.csv",MOVEMENT,movement)
    write_csv(folder/"next-stock.csv",STOCK,[stock_row(snapshot,r) for r in stock])
    require(stock==list(inventory(folder/"next-stock.csv",{"snapshot":snapshot})),
            "Изменились сведения об остатках после записи")
    candidates = inspection(snapshot,stock,eligible,report["identity"])
    write_csv(folder/"release.csv",RELEASE,[(*key,"","","","") for key in candidates])
    return dict(snapshot=snapshot,pending=eligible,reels=len(stock))


def continue_order(previous,release,files,hashes,reels,plan,pieces,next_snapshot):
    """Validate the prior handoff before any optimisation, including repeat orders."""
    chain,pending,released = [],{},[]
    require(bool(previous)==("previous_order" in plan),"Укажи previous_order и --previous вместе")
    if previous:
        data = {"previous/checks.json":Path(previous)/"checks.json"}
        if release:
            data["release.csv"] = Path(release)
        files.update(data)
        hashes.update(fingerprints(data))
        parent = load(data["previous/checks.json"])
        require(isinstance(parent,dict) and parent.get("mode")=="records" and parent.get("ok") is True
                and parent.get("order")==plan["previous_order"] and not parent.get("issues"),
                "Предыдущий заказ не подтверждён записями или подменён")
        projection = fields(parent.get("next"),"snapshot pending reels","Проект следующего среза")
        require(projection["snapshot"]==plan["snapshot"] and projection["reels"]==len(reels),
                "Другой срез предыдущего заказа")
        require(isinstance(parent.get("sha256"),dict) and
                parent["sha256"].get("next-stock.csv")==hashes["stock.csv"],
                "Изменены остатки предыдущего заказа")
        chain = array(parent.get("history"),"История заказов",1,1000)
        for link in chain:
            fields(link,"order snapshot units","История заказов")
            tag(link["order"],"Заказ")
            tag(link["snapshot"],"Срез")
            for u in array(link["units"],"Номера экземпляров",1,540):
                tag(u,"Экземпляр")
        require(chain[-1]["order"]==parent["order"] and chain[-1]["snapshot"]==parent.get("snapshot"),
                "Неверная связь заказов")
        require(isinstance(projection["pending"],dict),"Проверь перечень остатков на осмотр")
        pending = projection["pending"].copy()
        candidates = inspection(plan["snapshot"],reels,pending,parent.get("identity"))
        accepted = {}
        if release:
            for key,nums,method,entry,where in recorded(data["release.csv"],RELEASE,candidates,4):
                r = candidates[key]
                opened = replace(r,head=nums[0],tail=nums[1],status="годен")
                require(opened.available(1)>=ticks(pending[r.reel]) and opened.available(1)>0,
                        where+". После обработки торцов остаток короче порога")
                del pending[r.reel]
                accepted[r.reel] = opened
                released.append(dict(reel=r.reel,method=method,entry=entry,head_mm=mm(nums[0]),tail_mm=mm(nums[1])))
        reels = [accepted.get(r.reel,r) for r in reels]
    chain.append(dict(order=plan["id"],snapshot=plan["snapshot"],units=sorted({p.unit for p in pieces})))
    units = [u for link in chain for u in link["units"]]
    require(len({v["order"] for v in chain})==len(chain),"Повтор уже обработанного заказа")
    require(len(set(units))==len(units),"Повтор уже раскроенного экземпляра")
    snapshots = [v["snapshot"] for v in chain]
    if next_snapshot is not None:
        snapshots.append(tag(next_snapshot,"Новый срез"))
    require(len(set(snapshots))==len(snapshots),"Повтор складского среза")
    return reels,chain,pending,released
