#!/usr/bin/env python3
"""Compare KiCad XML exports across reference changes, without external libraries.

Usage: python compare_xml.py OLD.xml NEW.xml [refs.csv]
The optional UTF-8 CSV contains old,new columns (or set --old / --new).
Omitted references retain their names. Use one CSV per independent board.
No writes to inputs. Exit 0 = identical, 1 = differences, 2 = invalid data.
"""
import argparse
import collections
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def required(elem, key):
    value = elem.get(key, '').strip()
    if not value:
        raise ValueError(f'Нет атрибута {key} в <{elem.tag}>')
    return value


def mapping(path, old_col, new_col):
    if not path:
        return {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        first = stream.readline()
        stream.seek(0)
        if not first:
            raise ValueError(f'Задана пустая таблица соответствия {path}')
        reader = csv.DictReader(stream, delimiter=max(',;\t', key=first.count), strict=True)
        fields = [k.strip() for k in reader.fieldnames or []]
        if (old_col == new_col or not old_col or not new_col or
                fields.count(old_col) != 1 or fields.count(new_col) != 1):
            raise ValueError(f'Ожидаются столбцы {old_col} и {new_col} в {path}')
        reader.fieldnames = fields
        table = {}
        for row in reader:
            before = (row[old_col] or '').strip()
            after = (row[new_col] or '').strip()
            if not before or not after or before in table or None in row:
                raise ValueError(f'Некорректная или повторная строка {reader.line_num} в {path}')
            table[before] = after
        if not table:
            raise ValueError(f'Нет строк соответствия в {path}')
        return table


def load(path, *, component_fields=()):
    """Read the electrical graph. Allow explicit extra fields for PE3 review."""
    component_fields = tuple(dict.fromkeys(("MPN", "LCSC", *component_fields)))
    doc = ET.parse(path)
    if doc.getroot().tag != "export":
        raise ValueError(f"{path}. Нужен экспорт KiCad XML")
    parts, pins, groups, net_ids = {}, {}, {}, set()
    lib = {}
    for symbol in doc.findall('libparts/libpart'):
        source = symbol.get('lib'), symbol.get('part')
        if source in lib:
            raise ValueError(f'{path}. Неоднозначное описание символа {source}')
        lib[source] = {required(p, 'num') for p in symbol.findall('pins/pin')}
    for c in doc.findall('components/comp'):
        ref = required(c, 'ref')
        if ref in parts:
            raise ValueError(f'{path}: повторное обозначение {ref}')
        for tag in ("value", "footprint", "libsource"):
            if len(c.findall(tag)) > 1:
                raise ValueError(f"{ref}. Повтор поля {tag}")
        for tag in ("property", "fields/field"):
            keys = [required(node, "name") for node in c.findall(tag)]
            if len(keys) != len(set(keys)):
                raise ValueError(f"{ref}. Повтор поля {tag}")
        props = {p.get('name'): p.get('value', '') for p in c.findall('property')}
        fields = {p.get('name'): p.text or '' for p in c.findall('fields/field')}
        meta = {key: c.findtext(key) or '' for key in ('value', 'footprint')}
        for flag in ('dnp', 'exclude_from_bom', 'exclude_from_board'):
            meta[flag] = flag in props and props[flag].strip().lower() not in ('no', 'false', '0')
        for key in component_fields:
            if key in meta:
                raise ValueError(f"{ref}. Поле {key} совпадает с основным свойством")
            if key in props and key in fields and props[key] != fields[key]:
                raise ValueError(f'{path}: {ref}, несогласованное поле {key}')
            meta[key] = props.get(key, fields.get(key, ''))
        parts[ref] = meta
        source = c.find('libsource')
        symbol = None if source is None else lib.get((source.get('lib'), source.get('part')))
        unit_pins = {required(p, 'num') for p in c.findall('units/unit/pins/pin')}
        if not symbol and not unit_pins:
            raise ValueError(f'{path}: нет сведений о выводах {ref}')
        if symbol and unit_pins and symbol != unit_pins:
            raise ValueError(f'{path}: {ref}, выводы символа и секций расходятся')
        for pin in symbol or unit_pins:
            pins[(ref, pin)] = None
    if not parts:
        raise ValueError(f'{path}: нет компонентов')
    labels = set()
    for net in doc.findall('nets/net'):
        label = required(net, "name")
        if label in labels:
            raise ValueError(f"{path}. Повтор имени цепи {label}")
        labels.add(label)
        code = required(net, 'code')
        if code in net_ids:
            raise ValueError(f'{path}: повторный код цепи {code}')
        net_ids.add(code)
        group = []
        for n in net.findall('node'):
            key = (required(n, 'ref'), required(n, 'pin'))
            if key not in pins or pins[key] is not None:
                raise ValueError(f'{path}: неизвестный или повторный вывод {key}')
            pins[key] = (n.get('pinfunction', ''), n.get('pintype', ''))
            group.append(key)
        if not group:
            raise ValueError(f'{path}: пустая цепь {code}')
        groups[tuple(sorted(group))] = net.get('name', '')
    missing = [k for k, v in pins.items() if v is None]
    if missing:
        raise ValueError(f'{path}: выводы без XML-узла {missing}')
    return parts, pins, groups


def kind(name, ignore_path):
    # KiCad generated names can include '/' as part of a pin name (e.g. SCK/CLK).
    m = re.search(r'(?:^|/)(Net|unconnected)-\(.*\)$', name)
    if m:
        return ('auto', m[1])
    return ('named', name.rsplit('/', 1)[-1] if ignore_path else name)


def signal_review(before, after):
    """Describe naming differences only between identical sets of terminals."""
    unchanged_groups = before.keys() & after.keys()
    tally = collections.Counter()
    inspect = []
    for group in sorted(unchanged_groups):
        old, new = before[group], after[group]
        if old == new:
            continue
        a, b = kind(old, True), kind(new, True)
        if a[0] == b[0] == 'auto':
            category = 'auto' if a == b else 'auto_kind_changed'
        elif a[0] == 'auto':
            category = 'name_added'
        elif b[0] == 'auto':
            category = 'name_lost'
        elif a == b:
            category = 'path_only'
        else:
            category = 'name_changed'
        tally[category] += 1
        if category not in ('path_only', 'auto'):
            inspect.append(dict(change=category, before=old, after=new, sample_pin=group[0],
                                contacts=len(group)))
    return dict(matched_groups=len(unchanged_groups),
                unmatched_before=len(before) - len(unchanged_groups),
                unmatched_after=len(after) - len(unchanged_groups),
                counts=dict(sorted(tally.items())), inspect=inspect)


def _examples(items, limit=4):
    """Keep the brief report useful for a large power net."""
    data = {"count": 0, "examples": []}
    for item in items:
        data["count"] += 1
        if data["count"] <= limit:
            data["examples"].append(item)
    return data


def _breaks(groups, opposite):
    # One pin per distinct surviving destination is enough to prove a split.
    # A missing contact alone does not establish a split among surviving pins.
    for group in sorted(groups):
        branches = {}
        for pin in group:
            if pin in opposite:
                branches.setdefault(opposite[pin], pin)
        if len(branches) > 1:
            yield dict(net=groups[group], contacts=len(group), branches=len(branches),
                       witnesses=[dict(pin=pin, net=name)
                                  for name, pin in list(branches.items())[:4]])


def topology_review(before, after):
    """Explain changes to the partition, independently of signal names.

    Keys are sorted tuples of physical pins already translated by the map.
    KiCad net names are unique in each export (checked at load time).
    """
    old = {key: name for group, name in before.items() for key in group}
    new = {key: name for group, name in after.items() for key in group}
    return dict(equal=before.keys() == after.keys(),
                splits=_examples(_breaks(before, new)), merges=_examples(_breaks(after, old)),
                missing=_examples(dict(pin=k, net=old[k]) for k in sorted(old.keys()-new.keys())),
                added=_examples(dict(pin=k, net=new[k]) for k in sorted(new.keys()-old.keys())))


def pin_review(before, after):
    """Split display-like differences out for triage only. Never waive them."""
    findings = collections.defaultdict(list)
    for key in sorted(before.keys() & after.keys()):
        (a, ty), (b, new_ty) = before[key], after[key]
        if ty != new_ty:
            findings["type"].append(dict(pin=key, before=ty, after=new_ty))
        if a != b:
            category = "function"
            if re.fullmatch(r"[0-9]+", key[1]) and {a, b} == {"", "~_" + key[1]}:
                category = "blank_to_marker" if not a else "marker_to_blank"
            findings[category].append(dict(pin=key, before=a, after=b))
    return {k: _examples(findings[k]) for k in sorted(findings)}


def part_review(before, after):
    """A changed type, footprint or DNP must remain actionable in --brief."""
    findings = collections.defaultdict(list)
    for ref in sorted(before.keys() & after.keys()):
        for key, value in before[ref].items():
            if value != after[ref][key]:
                findings[key].append(dict(ref=ref, before=value, after=after[ref][key]))
    return dict(missing=sorted(before.keys() - after.keys()), added=sorted(after.keys() - before.keys()),
                fields={k:_examples(findings[k]) for k in sorted(findings)})


def compare(args):
    fields = tuple(dict.fromkeys(getattr(args, 'fields', ())))
    if any(not key.strip() or key != key.strip() for key in fields):
        raise ValueError("Укажи точное имя поля без пробелов по краям")
    p1, pins1, g1 = load(args.original, component_fields=fields)
    p2, pins2, g2 = load(args.updated, component_fields=fields)
    for key in fields:
        if not any(item[key].strip() for source in (p1,p2) for item in source.values()):
            raise ValueError(f'В обоих файлах нет значений поля «{key}». Проверь имя и экспорт')
    names = mapping(args.csv, args.old, args.new)
    extra = sorted(names.keys() - p1.keys())
    if extra:
        raise ValueError(f'В таблице нет таких исходных элементов в XML: {extra}')
    translate = {r: names.get(r, r) for r in p1}
    count = collections.Counter(translate.values())
    duplicates = sorted(k for k, v in count.items() if v > 1)
    if duplicates:
        raise ValueError(f'Слияние обозначений после замены: {duplicates}')
    errors = []

    def diff(a, b, label):
        for k in sorted(a.keys() - b.keys()):
            errors.append(f'{label} {k} отсутствует в новом файле')
        for k in sorted(b.keys() - a.keys()):
            errors.append(f'{label} {k} отсутствует в исходном файле')
        for k in sorted(a.keys() & b.keys()):
            if a[k] != b[k]:
                if isinstance(a[k], dict):
                    for key in a[k]:
                        if a[k][key] != b[k][key]:
                            errors.append(f'{label} {k} {key} {a[k][key]!r} -> {b[k][key]!r}')
                else:
                    errors.append(f'{label} {k} {a[k]!r} -> {b[k]!r}')

    old_parts = {translate[k]: v for k, v in p1.items()}
    diff(old_parts, p2, 'Позиция')
    pins = {(translate[ref], pin): value for (ref, pin), value in pins1.items()}
    diff(pins, pins2, 'Вывод')
    # The key is the entire set of linked terminals, not XML net numbers or strings.
    # This catches splits, joins and exchanged pins, including singleton NC terminals.
    old_groups = {tuple(sorted((translate[r], pin) for r, pin in group)): name
                  for group, name in g1.items()}
    # Local labels on repeated sheets can have identical tails. Ignoring
    # the path would conceal a swap of /left/EN and /right/EN.
    repeated = set()
    if args.ignore_sheet_path:
        for groups in (old_groups, g2):
            tails = collections.Counter(kind(name, True) for name in groups.values())
            repeated.update(k for k, count in tails.items() if k[0] == "named" and count > 1)

    def norm(groups):
        return {group:kind(name, args.ignore_sheet_path and kind(name, True) not in repeated)
                for group, name in groups.items()}

    diff(norm(old_groups), norm(g2), 'Цепь')
    common = pins.keys() & pins2.keys()
    pin_changes = dict(missing=len(pins) - len(common), added=len(pins2) - len(common),
                       function=sum(pins[k][0] != pins2[k][0] for k in common),
                       type=sum(pins[k][1] != pins2[k][1] for k in common))
    return dict(ok=not errors, components=len(p1),
                checked_fields=list(next(iter(p1.values()))),
                retained_paths=sorted(name for _, name in repeated),
                topology=topology_review(old_groups, g2),
                pin_review=pin_review(pins, pins2), part_review=part_review(old_parts, p2),
                signal_review=signal_review(old_groups, g2), pin_changes=pin_changes,
                renamed=sum(r != translate[r] for r in p1),
                dnp=sorted(r for r in p1 if p1[r]['dnp']),
                exclude_from_bom=sorted(r for r in p1 if p1[r]['exclude_from_bom']),
                pins=len(pins1), nets=len(g1),
                nc_pins=sum('no_connect' in typ for _, typ in pins1.values()),
                net_labels_changed=sum(old_groups[g] != g2[g] for g in old_groups.keys() & g2.keys()),
                errors=errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('updated', type=Path)
    parser.add_argument('csv', nargs='?', type=Path)
    parser.add_argument('--old', default='old')
    parser.add_argument('--new', default='new')
    parser.add_argument('--field', dest='fields', action='append', default=[],
                        help='Дополнительное свойство XML. Повтори для нескольких полей')
    parser.add_argument('--brief', action='store_true',
                        help='Сводка расхождений и имён. Код возврата сохраняется')
    parser.add_argument('--ignore-sheet-path', action='store_true',
                        help='Игнорировать путь только у однозначных имён сигналов')
    args = parser.parse_args()
    try:
        result = compare(args)
    except (ValueError, KeyError, ET.ParseError, OSError, csv.Error) as exc:
        print(json.dumps({'ok': False, 'invalid': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    if args.brief:
        result['error_count'] = len(result.pop('errors'))
    print(json.dumps(result, indent=None if args.brief else 2, ensure_ascii=False))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
