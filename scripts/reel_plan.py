"""Small cutting-stock problems. Complete search with memoisation or no conclusion."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache

from reel_model import BY_ORDER, BY_UNIT, FREE, Material, Piece, Reel
from shopdata import require

OK = "OK"
REASONS = {
    OK:"Полный раскрой в худшем случае",
    "TOLERANCE":"При неблагоприятных отклонениях длины не хватает",
    "LOT":"Запас есть только при смешении партий",
    "FRAGMENT":"Сумма достаточна, но нет нужных цельных отрезков",
    "LENGTH":"Недостаточна даже суммарная длина годных отрезков"
}


@dataclass
class Assignment:
    material: Material
    status: str
    allocation: list
    states: int
    score: tuple
    available: int
    required: int


@dataclass
class Run:
    reel: Reel
    cuts: list
    low: int
    high: int
    fate: str


def reserve(piece, rule, side=1):
    return piece.nominal+rule.kerf+side*(piece.dev+rule.error)


def group(piece, scope):
    if scope==BY_ORDER:
        return ("*",)
    return (piece.designation,piece.unit) if scope==BY_UNIT else piece.key


def repeated(ordered,stocks,rule,side,scope,width,budget):
    """For equal blanks, pack by quantity per reel, then allocate complete units to lots.

    A unit slot is the opportunity to meet up to g equal demands of one unit,
    all from a single lot. Even a partially satisfied unit consumes one slot.
    """
    if scope==BY_UNIT:
        sizes = Counter((p.designation,p.unit) for p in ordered)
        if len(set(sizes.values()))>1:
            return None
        g = next(iter(sizes.values()))
    else:
        g = len(ordered)
    capacity = len(ordered)//g
    lots = defaultdict(list)
    for r in stocks:
        if r.available(side)>=width:
            lots[r.lot if scope!=FREE and g>1 else "*"].append(r)
    count = 1
    # Slots already occupied -> (-placed, loss, reels, opened capacity), assignment.
    plans = {0:((0,0,0,0),())}
    for _,supply in sorted(lots.items()):
        # Within this lot retain only the cheapest way of cutting a given number.
        by_count = {0:((0,0,0),())}
        for r in supply:
            available = r.available(side)
            updated = by_count.copy()
            for done,((cost,number,total),picked) in by_count.items():
                largest = min(available//width,len(ordered)-done)
                fixed = cost+r.head+r.tail
                for take in range(1,largest+1):
                    left = available-take*width
                    score = fixed+(left if left<rule.keep else 0),number+1,total+available
                    amount = done+take
                    if amount not in updated or score<updated[amount][0]:
                        updated[amount] = score,picked+((r,take),)
            by_count = updated
            count += len(by_count)
            require(count<=budget,"Достигнут предел поиска. Возможность раскроя не установлена")
        limit = max(by_count)
        updated = plans.copy()
        for used,((negative,cost,number,total),chain) in plans.items():
            for slots in range(1,min(capacity-used,(limit+g-1)//g)+1):
                # Fewer cuts for the same slot count can never improve primary coverage.
                quantity = min(limit,slots*g)
                (w,n,d),taken = by_count[quantity]
                score = negative-quantity,cost+w,number+n,total+d
                k = used+slots
                if k not in updated or score<updated[k][0]:
                    updated[k] = score,chain+((taken,slots*g-quantity),)
        plans = updated
        count += len(plans)
        require(count<=budget,"Достигнут предел поиска. Возможность раскроя не установлена")
    (negative,loss,number,opened),chain = min(plans.values(),key=lambda v:v[0])
    sequence = []
    for picked,shortage in chain:
        for r,n in picked:
            sequence.extend([r]*n)
        sequence.extend([None]*shortage)
    sequence.extend([None]*(len(ordered)-len(sequence)))
    missing = len(ordered)+negative
    loss -= negative*(rule.kerf+side*rule.error)
    score = missing*width,missing,loss,number,opened
    return list(zip(ordered,sequence)),score,count


def solve(pieces, reels, rule, *, side=1, scope=None, budget=50_000):
    """Minimise uncovered length, count, trim+loss at risk, reels and stock touched.

    Each transition assigns an entire blank or records it as missing. Scope is
    kept across consecutive pieces of one assembly or a whole material group.
    A budget exception is not evidence that a cut cannot be made.
    """
    scope = scope or rule.scope
    require(scope in (FREE,BY_ORDER,BY_UNIT) and side in (-1,1),"Проверь режим раскроя")
    require(0<len(pieces)<=360 and len(reels)<=100,
            "Профиль рассчитан на 1…360 отрезков и до 100 бухт одной марки")
    ordered = sorted(pieces,key=lambda p:(group(p,scope) if scope==BY_UNIT else (),-reserve(p,rule,side),p.key))
    stocks = sorted(reels,key=lambda r:r.reel)
    needs = [reserve(p,rule,side) for p in ordered]
    if len(set(needs))==1:
        result = repeated(ordered,stocks,rule,side,scope,needs[0],budget)
        if result is not None:
            return result
    groups = [group(p,scope) for p in ordered]+[None]
    capacities = tuple(r.available(side) for r in stocks)
    end_cost = [r.head+r.tail for r in stocks]
    kerf = rule.kerf+side*rule.error
    count = 0

    def step(i,left,lock,j):
        if j>=0:
            left = left[:j]+(left[j]-needs[i],)+left[j+1:]
            lock = stocks[j].lot
        return i+1,left,lock if groups[i]==groups[i+1] else None

    @lru_cache(maxsize=None)
    def visit(i,left,lock):
        nonlocal count
        count += 1
        require(count<=budget,"Достигнут предел поиска. Возможность раскроя не установлена")
        if i==len(ordered):
            used = [j for j,n in enumerate(left) if n!=capacities[j]]
            loss = sum(end_cost[j]+(left[j] if left[j]<rule.keep else 0) for j in used)
            return (0,0,loss,len(used),sum(capacities[j] for j in used)),None
        best = choice = None
        seen = set()
        for j,reel in enumerate(stocks):
            if left[j]<needs[i] or (lock is not None and reel.lot!=lock):
                continue
            signature = reel.lot,capacities[j],left[j],end_cost[j]
            if signature in seen:
                continue
            seen.add(signature)
            lost,missing,waste,n,total = visit(*step(i,left,lock,j))[0]
            score = lost,missing,waste+kerf,n,total
            if best is None or score<best:
                best,choice = score,j
        # A skip cannot improve a complete solution, even if opening costs differ.
        if best is None or best[0]>0:
            lost,missing,waste,n,total = visit(*step(i,left,lock,-1))[0]
            score = lost+needs[i],missing+1,waste,n,total
            if best is None or score<best:
                best,choice = score,-1
        return best,choice

    try:
        state = (0,capacities,None)
        score = visit(*state)[0]
        allocation = []
        for p in ordered:
            j = visit(*state)[1]
            allocation.append((p,stocks[j] if j>=0 else None))
            state = step(*state,j)
        return allocation,score,count
    finally:
        visit.cache_clear()


def optimise(pieces, reels, rules, budget=50_000):
    """Only worst-case plans become instructions. Optimistic runs just diagnose shortages."""
    demand,stock = defaultdict(list),defaultdict(list)
    for p in pieces:
        demand[p.material].append(p)
    for r in reels:
        if not r.excluded(rules):
            stock[r.material].append(r)
    results = []
    for key in sorted(demand):
        items,supply,rule = demand[key],stock[key],rules[key]
        allocation,score,states = solve(items,supply,rule,budget=budget)
        state = OK
        if score[0]:
            possible = sum(r.available(-1) for r in supply)
            minimum = sum(reserve(p,rule,-1) for p in items)
            if possible<minimum:
                state = "LENGTH"
            else:
                _,favourable,count = solve(items,supply,rule,side=-1,budget=budget)
                states += count
                state = "TOLERANCE" if not favourable[0] else "FRAGMENT"
                if favourable[0] and rule.scope!=FREE:
                    _,relaxed,count = solve(items,supply,rule,side=-1,scope=FREE,budget=budget)
                    states += count
                    if not relaxed[0]:
                        state = "LOT"
        results.append(Assignment(key,state,allocation,states,score,sum(r.available(1) for r in supply),
                                  sum(reserve(p,rule) for p in items)))
    return results


def required_lots(assignment, rule):
    return {group(p,rule.scope):r.lot for p,r in assignment.allocation if r}


def check_plan(choices, pieces, reels, rules):
    """Audit the returned placement against the original orders, independently of solver state."""
    expected = {p.key:p for p in pieces}
    stock = {r.reel:r for r in reels}
    require(len(expected)==len(pieces) and len(stock)==len(reels),"Повтор идентификатора")
    lots,groups = {},defaultdict(list)
    seen = set()
    for assignment in choices:
        key = assignment.material
        require(key in rules and key not in seen and assignment.allocation,"Проверь набор марок")
        seen.add(key)
        rule = rules[key]
        missing = total = uncovered = 0
        for p,r in assignment.allocation:
            require(expected.pop(p.key,None)==p and p.material==key,
                    "Повтор или изменение заготовки "+p.mark)
            amount = p.nominal+p.dev+rule.kerf+rule.error
            total += amount
            if r is None:
                missing += 1
                uncovered += amount
                continue
            require(r==stock.get(r.reel) and not r.excluded(rules) and r.material==key,
                    "Бухта не соответствует потребности "+r.reel)
            limit = (key,group(p,rule.scope))
            require(lots.setdefault(limit,r.lot)==r.lot,"Смешаны партии "+key.code)
            groups[r.reel].append(p)
        require(assignment.required==total and assignment.score[:2]==(uncovered,missing)
                and (assignment.status==OK)==(missing==0),"Неверный остаток задания "+key.code)
    require(not expected,"Часть заявки потеряна")
    runs = []
    for name in sorted(groups):
        cuts = groups[name]
        r = stock[name]
        rule = rules[r.material]
        rest = r.length-r.head-r.tail-sum(p.nominal for p in cuts)-len(cuts)*rule.kerf
        dev = r.error+sum(p.dev for p in cuts)+len(cuts)*rule.error
        low,high = rest-dev,rest+dev
        require(low>=0,"Превышен полезный остаток бухты "+name)
        fate = ("израсходовано" if high==0 else "возврат" if low>=rule.keep and low>0 else
                "короткий остаток" if high<rule.keep else "перемерить")
        runs.append(Run(r,cuts,low,high,fate))
    return runs
