#!/usr/bin/env python3
"""Read-only KiCad PCB audit of coincident and partially overlapping straight traces and reused segment/via UUIDs."""
import argparse
from collections import defaultdict
from decimal import Decimal
import heapq
from itertools import islice
import hashlib
import json
import math
from pathlib import Path
import sys

import sexpdata

from padnets import declared_nets


def items(node, tag):
    return [v for v in node[1:] if isinstance(v, list) and v and v[0] == sexpdata.Symbol(tag)]


def read_segment(node, index):
    def field(name, size=1):
        rows = items(node, name)
        if len(rows) != 1 or len(rows[0]) != size + 1:
            raise ValueError(f"Сегмент №{index}. Проверь поле {name}")
        return rows[0][1] if size == 1 else tuple(rows[0][1:])

    start, end = field("start", 2), field("end", 2)
    width = field("width")
    if not all(isinstance(v, (int, float)) and math.isfinite(v)
               for v in (*start, *end, width)) or width <= 0:
        raise ValueError(f"Сегмент №{index}. Проверь координаты и ширину")
    layer, uid, net = field("layer"), field("uuid"), field("net")
    if (not isinstance(layer, str) or not layer or not isinstance(uid, str) or
            not uid.strip() or type(net) not in (str, int)):
        raise ValueError(f"Сегмент №{index}. Проверь слой, UUID и цепь")
    return dict(segment=index, layer=str(layer), net=net, start=list(start), end=list(end),
                width=width, uuid=str(uid))


NM_PER_MM = 1_000_000
PARTIAL_LIMIT = 200


def point_nm(point, index):
    """KiCad PCB coordinates lie on an integer nanometre grid."""
    coords = []
    for value in point:
        numerator, denominator = Decimal(str(value)).as_integer_ratio()
        nm, rest = divmod(numerator * NM_PER_MM, denominator)
        if rest:
            raise ValueError(f"Сегмент №{index}. Координата вне сетки 1 нм")
        coords.append(nm)
    return tuple(coords)


def partial_record(a, b, first, second):
    return dict(kind="same_width" if first["width"] == second["width"] else "mixed_width",
                start=[v / NM_PER_MM for v in a], end=[v / NM_PER_MM for v in b],
                tracks=sorted((first, second), key=lambda r: r["segment"]))


def mixed_example(active, group, a, b):
    # A mismatch exists. Compare against one representative on each side,
    # avoiding a Cartesian product even for thousands of duplicate segments.
    for end, _, previous in active:
        for first in previous:
            if first["width"] != group[0]["width"]:
                return partial_record(a, min(end, b), first, group[0])
    end, _, previous = active[0]
    second = next(r for r in group if r["width"] != previous[0]["width"])
    return partial_record(a, min(end, b), previous[0], second)


def partial_pairs(axes):
    """Sweep distinct axis keys, counting all pairs but only expanding a sample."""
    lines = defaultdict(list)
    for (net, layer, a, b), group in axes.items():
        # Sorted endpoints give one direction, even for vertical or reversed traces.
        dx, dy = b[0] - a[0], b[1] - a[1]
        scale = math.gcd(dx, dy)
        if not scale:
            continue
        dx, dy = dx // scale, dy // scale
        offset = dx * a[1] - dy * a[0]
        lines[net, layer, dx, dy, offset].append((a, b, group))

    total, mixed, sample = 0, 0, []
    for intervals in lines.values():
        if len(intervals) < 2:
            continue
        active, count = [], 0
        widths = defaultdict(int)
        # A line is strictly ordered lexicographically by (x, y).
        # Each unique interval joins only after pairing with the earlier ones.
        for a, b, group in sorted(intervals):
            while active and active[0][0] <= a:
                expired = heapq.heappop(active)[2]
                count -= len(expired)
                for row in expired:
                    widths[row["width"]] -= 1
            mixed_here = sum(count - widths[row["width"]] for row in group)
            total += count * len(group)
            if count and len(sample) < PARTIAL_LIMIT:
                pairs = ((end, first, second) for end, _, previous in active
                         for first in previous for second in group)
                for end, first, second in islice(pairs, PARTIAL_LIMIT - len(sample)):
                    sample.append(partial_record(a, min(end, b), first, second))
            if mixed_here and not mixed and all(p["kind"] == "same_width" for p in sample):
                sample[-1] = mixed_example(active, group, a, b)
            mixed += mixed_here
            for row in group:
                widths[row["width"]] += 1
            heapq.heappush(active, (b, a, group))
            count += len(group)
    return total, mixed, sample


def audit(path, *, include_axes=False):
    path = Path(path)
    data = path.read_bytes()
    try:
        roots = sexpdata.parse(data.decode("utf-8-sig"), nil=None, true=None)
    except Exception as exc:
        raise ValueError("Не удалось прочитать S-выражение платы") from exc
    if (len(roots) != 1 or not isinstance(roots[0], list) or not roots[0] or
            roots[0][0] != sexpdata.Symbol("kicad_pcb")):
        raise ValueError("Ожидается один документ kicad_pcb")
    board = roots[0]
    names = declared_nets(items(board, "net"))
    axes, uuids = defaultdict(list), defaultdict(list)
    tracks = items(board, "segment")
    for number, node in enumerate(tracks, 1):
        row = read_segment(node, number)
        net = row["net"]
        if isinstance(net, int):
            if net not in names:
                raise ValueError(f"Сегмент №{number}. Неизвестный код цепи {net}")
            net = row["net_name"] = names[net]
        a, b = sorted(point_nm(row[name], number) for name in ("start", "end"))
        axes[net, row["layer"], a, b].append(row)
        uuids[row["uuid"].casefold()].append(row)

    vias = items(board, "via")
    via_ids = defaultdict(list)
    missing = 0
    for number, node in enumerate(vias, 1):
        ids = items(node, "uuid")
        if not ids:
            missing += 1
            continue
        if (len(ids) != 1 or len(ids[0]) != 2 or not isinstance(ids[0][1], str)
                or not ids[0][1].strip()):
            raise ValueError(f"Переход №{number}. Проверь UUID")
        uid = ids[0][1]
        at = items(node, "at")
        if (len(at) != 1 or len(at[0]) != 3 or
                not all(isinstance(v, (int, float)) and math.isfinite(v) for v in at[0][1:])):
            raise ValueError(f"Переход №{number}. Проверь координаты")
        via_ids[uid.casefold()].append(dict(via=number, at=at[0][1:], uuid=uid))

    overlaps = []
    for group in axes.values():
        if len(group) < 2:
            continue
        same = len({row["width"] for row in group}) == 1
        overlaps.append(dict(kind="same_width" if same else "mixed_width", tracks=group))
    reused = []
    for uid in dict.fromkeys([*uuids, *via_ids]):
        segments, holes = uuids.get(uid, []), via_ids.get(uid, [])
        if len(segments) + len(holes) > 1:
            reused.append(dict(uuid=uid, tracks=segments, vias=holes))
    pair_count, mixed_count, pairs = partial_pairs(axes)
    summary = dict(segments=len(tracks), vias=len(vias), vias_without_uuid=missing,
                   partial_same_width_pairs=pair_count - mixed_count, partial_mixed_width_pairs=mixed_count,
                   coincident_groups=len(overlaps),
                   same_width_groups=sum(g["kind"] == "same_width" for g in overlaps),
                   mixed_width_groups=sum(g["kind"] == "mixed_width" for g in overlaps),
                   duplicate_uuid_groups=len(reused), partial_overlap_pairs=pair_count,
                   partial_overlaps_truncated=pair_count > len(pairs))
    result = dict(board=path.name, sha256=hashlib.sha256(data).hexdigest(), units="mm",
                summary=summary, coincident=overlaps, duplicate_uuids=reused, partial_overlaps=pairs)

    if include_axes and len(tracks) <= 25000:
        # Draw straight centre lines only. Do not copy all net/UUID data into the map.
        result["axes"] = [[*a["start"], *a["end"]] for group in axes.values() for a in group]
    return result


def net_label(row):
    """Distinguish no net (code 0) from the valid name "0" in text reports."""
    return row.get("net_name", row["net"]) or "без цепи"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Проверить совпадения прямых дорожек и UUID дорожек и переходов KiCad")
    parser.add_argument("board", type=Path)
    parser.add_argument("--json", type=Path, help="Сохранить подробности в новом файле JSON")
    parser.add_argument("--strict", action="store_true", help="Код 1 при обнаружении совпадений")
    args = parser.parse_args(argv)
    try:
        doc = audit(args.board)
        if args.json:
            with args.json.open("x", encoding="utf-8") as out:
                json.dump(doc, out, ensure_ascii=False, indent=2, allow_nan=False)
                out.write("\n")
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Проверка не завершена. {exc}", file=sys.stderr)
        return 2
    s = doc["summary"]
    print(f'{doc["board"]} · сегментов {s["segments"]} · совпадений осей {s["coincident_groups"]}'
          f' · из них разной ширины {s["mixed_width_groups"]} · частичных пар {s["partial_overlap_pairs"]}'
          f' · из них разной ширины {s["partial_mixed_width_pairs"]}'
          f' · переходов {s["vias"]} · без UUID {s["vias_without_uuid"]}'
          f' · повторов UUID {s["duplicate_uuid_groups"]}')
    for group in doc["coincident"]:
        row = group["tracks"][0]
        tracks = ", ".join(f'№{r["segment"]} ({r["width"]} мм)' for r in group["tracks"])
        print(row["layer"], net_label(row), row["start"], "→", row["end"], tracks)
    for pair in doc["partial_overlaps"]:
        row, other = pair["tracks"]
        print("Перекрытие", row["layer"], net_label(row),
              pair["start"], "→", pair["end"],
              f'№{row["segment"]} ({row["width"]} мм), №{other["segment"]} ({other["width"]} мм)')
    if s["partial_overlaps_truncated"]:
        print(f'Показано {len(doc["partial_overlaps"])} из {s["partial_overlap_pairs"]} частичных пар')
    for group in doc["duplicate_uuids"]:
        places = [f'сегмент №{r["segment"]}' for r in group["tracks"]]
        places.extend(f'переход №{r["via"]} {r["at"]} мм' for r in group["vias"])
        print("UUID", group["uuid"], ", ".join(places))
    if args.strict and (doc["coincident"] or doc["duplicate_uuids"] or s["partial_overlap_pairs"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
