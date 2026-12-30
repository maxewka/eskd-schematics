"""Small instances checked against full enumeration, independent of the search algorithm."""
from dataclasses import replace
from itertools import product
from random import Random
import unittest

from reel_model import BY_ORDER, BY_UNIT, FREE, Material, Piece, Reel, Rule, mm, ticks
from reel_plan import check_plan, optimise, solve


KEY = Material("КТ","1","А")
RULE = Rule(("1","2"),FREE,0,0,1)


def order(lengths):
    return [Piece(KEY,"Провод","У-1","1",str(i//2),i+1,str(i+1),n,0)
            for i,n in enumerate(lengths)]


def stock(capacities):
    return [Reel(str(i),KEY,"1","годен",n,0,0,0) for i,n in enumerate(capacities)]


def enumerate_scores(pieces,reels,rule,side):
    for selected in product([None,*reels],repeat=len(pieces)):
        lots,amounts = {},{}
        uncovered = missing = waste = capacity = 0
        for p,r in zip(pieces,selected):
            width = p.nominal+side*p.dev+rule.kerf+side*rule.error
            if r is None:
                uncovered += width
                missing += 1
                continue
            group = p.unit if rule.scope==BY_UNIT else "*"
            if rule.scope!=FREE and lots.setdefault(group,r.lot)!=r.lot:
                break
            waste += rule.kerf+side*rule.error
            amounts[r] = amounts.get(r,0)+width
        else:
            for r,amount in amounts.items():
                usable = r.length-side*r.error-r.head-r.tail
                if amount>usable:
                    break
                capacity += usable
                waste += r.head+r.tail+(usable-amount if usable-amount<rule.keep else 0)
            else:
                yield uncovered,missing,waste,len(amounts),capacity


class Search(unittest.TestCase):
    def test_exact_agrees_with_independent_enumeration(self):
        rand = Random(303)
        for i in range(120):
            with self.subTest(case=i):
                rule = replace(RULE,scope=rand.choice((BY_ORDER,BY_UNIT,FREE)),kerf=rand.randint(1,3),
                               error=rand.randint(0,1),keep=rand.randint(0,8))
                pieces = [replace(p,dev=rand.randint(0,1)) for p in
                          order([rand.randint(3,10) for _ in range(rand.randint(2,5))])]
                reels = [replace(r,lot=rand.choice(rule.lots),head=rand.randint(0,2),
                                 tail=rand.randint(0,2),error=rand.randint(0,1)) for r in
                         stock([rand.randint(7,22) for _ in range(rand.randint(0,3))])]
                for side in (-1,1):
                    _,score,_ = solve(pieces,reels,rule,side=side)
                    self.assertEqual(score,min(enumerate_scores(pieces,reels,rule,side)))
                results = optimise(pieces,reels,{KEY:rule})
                check_plan(results,pieces,reels,{KEY:rule})

    def test_repeated_blanks_allow_only_one_lot_per_unit_even_when_partial(self):
        rand = Random(501)
        for i in range(40):
            sizes = rand.choice((1,2,3))
            rule = replace(RULE,scope=rand.choice((BY_UNIT,BY_ORDER,FREE)),kerf=1,error=1,keep=7)
            pieces = [replace(p,unit=str(j//sizes),dev=1) for j,p in enumerate(order([5]*6))]
            reels = [replace(r,lot=rand.choice(rule.lots),head=1,error=1) for r in
                     stock([rand.randint(7,25) for _ in range(rand.randint(1,3))])]
            with self.subTest(case=i):
                for side in (-1,1):
                    _,score,_ = solve(pieces,reels,rule,side=side)
                    self.assertEqual(score,min(enumerate_scores(pieces,reels,rule,side)))
                a = optimise(pieces,reels,{KEY:rule})
                check_plan(a,pieces,reels,{KEY:rule})

    def test_series_of_180_panels(self):
        pieces = order([100]*360)
        reels = [replace(r,lot=str(i+1)) for i,r in enumerate(stock([1110]*40))]
        rule = replace(RULE,lots=tuple(r.lot for r in reels),scope=BY_UNIT)
        a = optimise(pieces,reels,{KEY:rule})
        runs = check_plan(a,pieces,reels,{KEY:rule})
        self.assertEqual(len(runs),36)
        self.assertEqual([len(r.cuts) for r in runs],[10]*36)
        self.assertLess(a[0].states,10_000)

    def test_greedy_packing_would_leave_one_short(self):
        pieces = order([6,5,3,2,2,2])
        reels = stock([10,10])
        a = optimise(pieces,reels,{KEY:RULE})
        runs = check_plan(a,pieces,reels,{KEY:RULE})
        self.assertEqual(a[0].score,(0,0,0,2,20))
        self.assertEqual(sorted(sorted(p.nominal for p in r.cuts) for r in runs),[[2,2,6],[2,3,5]])
        self.assertTrue(all(r.fate=="израсходовано" for r in runs))
        self.assertEqual(a,optimise(list(reversed(pieces)),list(reversed(reels)),{KEY:RULE}))

    def test_exact_threshold_and_one_tick_excess(self):
        rule = replace(RULE,kerf=5,error=1,keep=8)
        pieces = [replace(p,dev=2) for p in order([20,20])]
        r = replace(stock([63])[0],error=2,head=3,tail=2)
        self.assertEqual(optimise(pieces,[r],{KEY:rule})[0].status,"OK")
        self.assertEqual(optimise(pieces,[replace(r,length=62)],{KEY:rule})[0].status,"TOLERANCE")
        larger = [replace(r,length=71)]
        a = optimise(pieces,larger,{KEY:rule})
        run, = check_plan(a,pieces,larger,{KEY:rule})
        self.assertEqual((run.low,run.high,run.fate),(8,24,"возврат"))

    def test_scope_and_single_whole_piece(self):
        a,b = stock([12,12])
        both = [a,replace(b,lot="2")]
        pieces = order([6,6,6,6])
        for scope,expected in [(FREE,"OK"),(BY_UNIT,"OK"),(BY_ORDER,"LOT")]:
            result, = optimise(pieces,both,{KEY:replace(RULE,scope=scope)})
            self.assertEqual(result.status,expected)
        result, = optimise(order([7,7,5,5]),both,{KEY:replace(RULE,scope=BY_UNIT)})
        self.assertEqual(result.status,"LOT")
        result, = optimise(order([13]),both,{KEY:RULE})
        self.assertEqual(result.status,"FRAGMENT")
        result, = optimise(order([25]),both,{KEY:RULE})
        self.assertEqual(result.status,"LENGTH")

    def test_solver_budget_is_not_a_shortage(self):
        with self.assertRaisesRegex(ValueError,"не установлена"):
            solve(order([2]*8),stock([12,11,10]),RULE,budget=2)
        with self.assertRaisesRegex(ValueError,"360"):
            solve(order([1]*361),stock([999]),RULE)
        self.assertEqual(solve(order([1]*360),stock([360]),RULE)[1][0],0)

    def test_audit_catches_corrupt_allocation(self):
        pieces = order([6,6])
        a,b,c = stock([6,6,6])
        c = replace(c,lot="2")
        reels = [a,b,c]
        rules = {KEY:replace(RULE,scope=BY_ORDER)}
        for problem in ("лот","остаток","повтор","подмена","изменение","статус"):
            with self.subTest(problem=problem):
                x, = optimise(pieces,reels,rules)
                if problem=="лот":
                    x.allocation[1] = pieces[1],c
                elif problem=="остаток":
                    x.allocation[1] = pieces[1],a
                elif problem=="повтор":
                    x.allocation.append(x.allocation[0])
                elif problem=="подмена":
                    x.allocation[1] = pieces[1],replace(b,length=500)
                elif problem=="изменение":
                    x.allocation[1] = replace(pieces[1],nominal=5),b
                else:
                    x.status = "FRAGMENT"
                with self.assertRaises(ValueError):
                    check_plan([x],pieces,reels,rules)

    def test_no_substitution_by_equal_looking_material(self):
        pieces = order([20])
        r = stock([150])[0]
        for x in [replace(r,status="карантин"),replace(r,status="резерв"),replace(r,lot="9"),
                  replace(r,material=replace(KEY,revision="2")),replace(r,material=replace(KEY,catalog="ДР")),
                  replace(r,material=replace(KEY,code="A"))]:
            with self.subTest(reel=x):
                self.assertEqual(optimise(pieces,[x],{KEY:RULE})[0].status,"LENGTH")

    def test_length_reading(self):
        for value,unit in [("0.0012345","м"),("0,12345","см"),("1.2345","мм"),(1.2345,"мм")]:
            self.assertEqual(ticks(value,unit),12345)
        for value in (0,1,12345,100000000):
            self.assertEqual(ticks(mm(value)),value)
        self.assertEqual(mm(-10500),"-1,05")
        for value,unit in [("1","шт."),("1","m"),("0.00001","мм"),("-4","мм"),("1e4","м"),
                           (True,"м"),("","м"),(" 2","мм"),("1 000","мм")]:
            with self.subTest(value=value,unit=unit),self.assertRaises(ValueError):
                ticks(value,unit)


if __name__=="__main__":
    unittest.main()
