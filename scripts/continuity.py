"""Explain recorded continuity on a passive, disconnected assembly.

The observation matrix may be partial. Explicit negatives that contradict
recorded paths are evidence to revisit, never permission to fill a gap. Only
compare partitions for complete, internally consistent binary observations.
"""
from collections import deque
from shopdata import mdrow
from wiring import natural


def ordered(items):
    return sorted(items,key=lambda name:(natural(name),name))


def components(nodes,edges):
    adjacent={v:set() for v in nodes}
    for a,b in edges:
        adjacent[a].add(b)
        adjacent[b].add(a)
    label={}
    groups=[]
    for node in ordered(nodes):
        if node in label:
            continue
        todo=[node]
        group=[]
        while todo:
            p=todo.pop()
            if p not in label:
                label[p]=node
                group.append(p)
                todo.extend(adjacent[p])
        groups.append(ordered(group))
    return groups,label,adjacent


def path(start,end,graph):
    """Shortest recorded chain, with a deterministic tie break."""
    prev={start:None}
    todo=deque([start])
    while todo:
        node=todo.popleft()
        if node==end:
            break
        for other in ordered(graph[node]):
            if other not in prev:
                prev[other]=node
                todo.append(other)
    result=[]
    node=end
    while node is not None:
        result.append(node)
        node=prev[node]
    return result[::-1]


def pattern(planned,actual):
    # The caller separates independent components of the union. Unchanged
    # subcircuits are omitted. Test for shields before considering permutations.
    if len(planned)==1:
        return "SPLIT"
    if len(actual)==1:
        return "MERGE"
    pairs=planned+actual
    if all(len(group)==2 and all(":" in p for p in group) for group in pairs):
        sides=[frozenset(p.split(":",1)[0] for p in group) for group in pairs]
        if len(set(sides))==1 and len(sides[0])==2:
            return "SWAP" if len(planned)==2 else "CYCLE"
    return "MIXED"


def compare(expected,observed,lines,closed):
    nodes={point for pair in expected for point in pair}
    wanted={k for k,state in expected.items() if state==closed}
    seen={k for k,state in observed.items() if state==closed}
    measured,label,graph=components(nodes,seen)
    witnesses=[]
    conflicts=[]
    by_pair={frozenset(pair):line for pair,line in lines.items()}
    for a,b in expected:
        if (a,b) not in observed or (a,b) in seen or label[a]!=label[b]:
            continue
        conflicts.append((a,b))
        if len(witnesses)<8:
            chain=path(a,b,graph)
            witnesses.append(dict(pair=[a,b],negative=lines[a,b],path=chain,
                positive=[by_pair[frozenset((u,v))] for u,v in zip(chain,chain[1:])]))
    result=dict(state="CONFLICT" if conflicts else "INCOMPLETE" if len(observed)<len(expected) else "COMPARED",
                conflicts=len(conflicts),witnesses=witnesses,groups=[])
    if result["state"]!="COMPARED":
        return result,conflicts
    planned=components(nodes,wanted)[0]
    blocks,root,_=components(nodes,wanted|seen)
    for block in blocks:
        here=lambda pair:root[pair[0]]==block[0]
        before=list(filter(here,planned))
        after=list(filter(here,measured))
        if before==after:
            continue
        changes=[dict(a=a,b=b,line=lines[a,b],expected=state,actual=observed[a,b])
                 for (a,b),state in expected.items() if here((a,b)) and state!=observed[a,b]]
        result["groups"].append(dict(kind=pattern(before,after),expected=before,observed=after,
            shield=any(p=="Экран" or p.endswith(" корпус") for p in block),changes=changes))
    return result,conflicts


HINTS={
    "SPLIT":("Цепь разделена","Проверь доступ к обоим концам, контакт с оснасткой, заделку и целость проводника."),
    "MERGE":("Цепи объединены","Проверь отсутствие внешних соединений, перемычек и свободных проволок у зажимов."),
    "SWAP":("Две пары переставлены","Сверь вид разъёмов, положение ключа, номера мест и бирки обоих концов."),
    "CYCLE":("Циклическая перестановка","Проследи каждую жилу по обеим маркировкам и проверь нумерацию оснастки."),
    "MIXED":("Состав связей изменён","Сверь каждый адрес с контрольным документом и осмотри все затронутые концы."),
}


def describe(groups):
    return " / ".join(" ↔ ".join(group) for group in groups)


def review(analysis):
    out=["## Разбор прозвонки",""]
    if analysis["state"]=="CONFLICT":
        out+=["Противоречий в записях — "+str(analysis["conflicts"])+". Сначала повтори прямую проверку и "
              "каждое звено показанной цепочки в одном состоянии снятой сборки. Проверь оснастку и критерии. "
              "Ниже приведено до восьми примеров. Номера строк относятся к исходному CSV.","",
              mdrow("Нет связи, строка","Цепочка записанных связей","Строки по порядку"),
              mdrow("---","---","---")]
        for item in analysis["witnesses"]:
            out.append(mdrow(item["negative"]," ↔ ".join(item["path"]),", ".join(map(str,item["positive"]))))
        out+=["","До снятия противоречий определять вид дефекта по матрице нельзя.",""]
    elif analysis["state"]=="INCOMPLETE":
        out+=["Для сравнения групп недостаточно прямых наблюдений. Пропущенные пары остаются без результата.",""]
    elif not analysis["groups"]:
        out+=["В полной матрице состав связей совпал с ожидаемым. Отдельно сверь маркировку, заделку и изоляцию.",""]
    else:
        out+=["Каждая группа показана отдельно. Знак ↔ связывает точки одной группы, косая черта отделяет "
              "её от следующей. Названия описывают рисунок связей. По нему нельзя однозначно определить "
              "физическое место дефекта или выбрать конец для переделки.",""]
        for i,group in enumerate(analysis["groups"],1):
            label,hint=HINTS[group["kind"]]
            out+=[f"### {i}. {label}","",mdrow("По контрольному документу","По наблюдениям"),mdrow("---","---"),
                  mdrow(describe(group["expected"]),describe(group["observed"])),"",hint,""]
            if group["shield"]:
                out+=["Сверь заделку экрана и его изоляцию от корпусов по обоим концам. "
                      "Корпус, общий провод и защитный проводник проверяй раздельно.",""]
            out+=[mdrow("Строка CSV","Пара","Ожидается","Записано"),mdrow("---","---","---","---")]
            for item in group["changes"]:
                out.append(mdrow(item["line"],item["a"]+" — "+item["b"],item["expected"],item["actual"]))
            out.append("")
    return out
