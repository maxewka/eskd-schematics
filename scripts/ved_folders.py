"""One-sided paper profile. Unknown external sheet counts remain unknown."""
from shopdata import fields, require

LIMIT=500


def prepare(ved,docs,boxes,sources):
    profile=fields(ved["paper"],"printing temporary_changes","Бумажный комплект")
    require(profile["printing"]=="односторонняя печать","ВЭ. Для иной печати заново установи число листов")
    require(type(profile["temporary_changes"]) is bool,"ВЭ. Уточни наличие временных изменений")
    missing=["Лист регистрации изменений"]
    if profile["temporary_changes"]:
        missing.append("Лист регистрации временных изменений")
    by_role={p["role"]:p for p in sources}
    issues=[]
    folders=[]
    for box_key,box in boxes.items():
        if box["type"]!="Папка":
            continue
        items=[]
        for d in docs:
            for copy in d["copies"]:
                if copy["place"]!=box_key:
                    continue
                proof=by_role[d["role"]]
                self_record=d["role"]=="basis"
                count=2 if self_record else proof.get("pages")
                state=("План" if self_record else "Макет" if proof["verified"] else "Нет данных")
                items.append(dict(key=d["role"],name=d["document"],number=copy["number"],state=state,
                                  pages=count))
        # Count every expected document and each service insert at least once.
        # Nothing here asserts that these pages have actually been printed or received.
        unseen=[x["name"] for x in items if x["pages"] is None]
        sheets=sum(x["pages"] or 0 for x in items)
        additions=["Содержание папки","Обозначения и сокращения"]
        lower=sheets+len(unseen)+len(additions)+len(missing)
        if lower>LIMIT:
            issues.append(dict(code="VE_CAPACITY",at=box["name"],actual=lower,expected=LIMIT))
        folders.append(dict(name=box["name"],key=box_key,copy=box["copy"],items=items,
                            inserts=additions,unissued=list(missing),unknown=unseen,
                            planned_pages=sheets,minimum=lower,limit=LIMIT,actual=None))
    return issues,folders


def check_volume(where,value,folder):
    """Return one discrepancy if the total contradicts the plan or the paper limit."""
    if value>folder["limit"]:
        return dict(code="VE_LIMIT",at=where,actual=value,expected="не более "+str(folder["limit"]))
    if value<folder["minimum"]:
        return dict(code="VE_SHORT",at=where,actual=value,expected="не менее "+str(folder["minimum"]))
