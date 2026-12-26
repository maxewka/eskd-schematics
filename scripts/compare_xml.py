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
            return {}
        reader = csv.DictReader(stream, delimiter=max(',;\t', key=first.count))
        fields = [k.strip() for k in reader.fieldnames or []]
        if old_col == new_col or fields.count(old_col) != 1 or fields.count(new_col) != 1:
            raise ValueError(f'Ожидаются столбцы {old_col} и {new_col} в {path}')
        reader.fieldnames = fields
        table = {}
        for row in reader:
            before = (row[old_col] or '').strip()
            after = (row[new_col] or '').strip()
            if not before or not after or before in table or None in row:
                raise ValueError(f'Некорректная или повторная строка {reader.line_num} в {path}')
            table[before] = after
        return table


def load(path, *, component_fields=()):
    """Read the electrical graph. Allow explicit extra fields for PE3 review."""
    component_fields = tuple(dict.fromkeys(("MPN", "LCSC", *component_fields)))
    doc = ET.parse(path)
    if doc.getroot().tag != "export":
        raise ValueError(f"{path}. Нужен экспорт KiCad XML")
    parts, pins, groups, net_ids = {}, {}, {}, set()
    lib = {(s.get('lib'), s.get('part')): {required(p, 'num') for p in s.findall('pins/pin')}
           for s in doc.findall('libparts/libpart')}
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
            meta[flag] = flag in props and props[flag].lower() not in ('no', 'false', '0')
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


def compare(args):
    p1, pins1, g1 = load(args.original)
    p2, pins2, g2 = load(args.updated)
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

    diff({translate[k]: v for k, v in p1.items()}, p2, 'Позиция')
    pins = {(translate[ref], pin): value for (ref, pin), value in pins1.items()}
    diff(pins, pins2, 'Вывод')
    # The key is the entire set of linked terminals, not XML net numbers or strings.
    # This catches splits, joins and exchanged pins, including singleton NC terminals.
    old_groups = {tuple(sorted((translate[r], pin) for r, pin in group)): name
                  for group, name in g1.items()}
    norm = lambda groups: {group: kind(name, args.ignore_sheet_path) for group, name in groups.items()}
    diff(norm(old_groups), norm(g2), 'Цепь')
    common = pins.keys() & pins2.keys()
    pin_changes = dict(missing=len(pins) - len(common), added=len(pins2) - len(common),
                       function=sum(pins[k][0] != pins2[k][0] for k in common),
                       type=sum(pins[k][1] != pins2[k][1] for k in common))
    return dict(ok=not errors, components=len(p1),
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
    parser.add_argument('--brief', action='store_true',
                        help='Сводка расхождений и имён. Код возврата сохраняется')
    parser.add_argument('--ignore-sheet-path', action='store_true',
                        help='Допустить переименование листов с сохранением имён сигналов')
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
