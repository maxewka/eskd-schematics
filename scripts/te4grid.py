"""Explicit TE4 horizontal bands in millimetres from the displayed top left."""
import json
import math
from pathlib import Path


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f'ТЭ4. Повтор поля {key}')
        result[key] = value
    return result


def read(path, count):
    pages = json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
    if not isinstance(pages, list) or len(pages) != count:
        raise ValueError('ТЭ4. Нужен массив описаний по числу листов PDF')
    for i, rows in enumerate(pages, 1):
        if not isinstance(rows, list) or not rows:
            raise ValueError(f'ТЭ4. Нет строк листа {i}')
        y = 5
        for n, row in enumerate(rows, 1):
            where = f'ТЭ4. Лист {i}, полоса {n}'
            if not isinstance(row, dict) or set(row)-{'to','x','required','empty','bottom'}:
                raise ValueError(where + '. Проверь поля описания')
            end, xs = row.get('to'), row.get('x')
            if (not isinstance(xs,list) or len(xs)>92 or
                    not all(type(v) in (float,int) and 0<v<300 and math.isfinite(v) for v in [end,*xs])
                    or not y+1 <= end <= (252 if i==1 else 277)
                    or any(b-a<1 for a,b in zip([20,*xs],[*xs,205]))):
                raise ValueError(where + '. Проверь границы полосы и порядок вертикалей')
            bottom = row.get('bottom',[])
            if not isinstance(bottom,list) or len(bottom)>93:
                raise ValueError(where + '. Нужен список отрезков нижней границы')
            for span in bottom:
                if (not isinstance(span,list) or len(span)!=2 or
                        not all(type(v) in (float,int) and 20<=v<=205 for v in span)
                        or span[1]-span[0]<1):
                    raise ValueError(where + '. Проверь отрезок нижней границы')
            if not xs and not bottom and not row.get('required') and not row.get('empty'):
                raise ValueError(where + '. Для объединённой строки задай границу или проверку поля')
            seen = set()
            for field in ('required','empty'):
                cols = row.get(field,[])
                if not isinstance(cols,list):
                    raise ValueError(where + '. Нужен список номеров граф')
                for col in cols:
                    if type(col)!=int or not 1<=col<=len(xs)+1 or col in seen:
                        raise ValueError(where + '. Неверная или повторная графа')
                    seen.add(col)
            y = end
    return pages


def checks(page, rows, mm):
    from visualaudit import visible_labels
    segments, issues = [], []
    labels = [r.rect * page.rotation_matrix for r in visible_labels(page)]
    y = 5
    for n,row in enumerate(rows,1):
        end, xs = row['to'], row['x']
        name = f'ТЭ4, полоса {n}'
        for x in xs:
            segments.append((f'{name}, x={x}',x,y,x,end))
        for a,b in row.get('bottom',[]):
            segments.append((f'{name}, y={end}, x={a}…{b}',a,end,b,end))
        edges = [20,*xs,205]
        for field in ('required','empty'):
            for col in row.get(field,[]):
                left,right = edges[col-1:col+1]
                inside = [r for r in labels if left < (r.x0+r.x1)*mm/2 < right
                          and y < (r.y0+r.y1)*mm/2 < end]
                if field=='required' and not any(
                        left <= r.x0*mm and r.x1*mm <= right and
                        y <= r.y0*mm and r.y1*mm <= end for r in inside):
                    issues.append(f'{name}, графа {col}. Нет подтверждённой видимой надписи')
                if field=='empty' and inside:
                    issues.append(f'{name}, графа {col}. Ожидалась пустая графа')
        y = end
    return segments, issues
