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
from dataclasses import dataclass
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

import partfields


def required(elem, key):
    value = elem.get(key, '')
    if not value.strip():
        raise ValueError(f'Нет атрибута {key} в <{elem.tag}>')
    if key in ('ref', 'pin', 'num') and value != value.strip():
        raise ValueError(f'Лишние пробелы в {key}={value!r} в <{elem.tag}>')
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


@dataclass
class Export:
    parts: dict
    pins: dict
    groups: dict
    sheet_names: set
    instances: dict
    library_names: dict
    source: str


def check_source(root, tree, sheets):
    """Match XML to a hierarchy after checking page numbers and instance UUIDs.

    Compare recorded paths as text only. KiCad stores the original location
    in design/source and a basename in each sheet's title block. Copies of
    different revisions can retain the same sheet and component UUIDs.
    """
    def scalar(node, key, label):
        rows = node.findall(key)
        if len(rows) > 1 or (rows and len(rows[0])):
            raise ValueError(f'{label}. Неоднозначное поле {key} в XML. Повтори экспорт')
        return (rows[0].text or '') if rows else ''

    root = root.resolve()
    recorded = scalar(tree, 'design/source', root.name).replace('\\', '/')
    if recorded and recorded.rsplit('/', 1)[-1] != root.name:
        raise ValueError(f'{root.name}. XML выгружен из другой корневой схемы. Повтори экспорт')
    # Older exports may record only the basename or omit the path entirely.
    moved = bool(recorded) and PurePosixPath(recorded).as_posix() not in (root.name, root.as_posix())
    by_page = {entry.get('number'): entry for entry in tree.findall('design/sheet')}
    for sheet in sheets:
        label = f'{sheet["file"]}, лист {sheet["page"]}'
        entry = by_page.get(sheet['page'])
        if entry is None or len(entry.findall('title_block')) > 1:
            raise ValueError(f'{label}. Неоднозначный штамп листа в XML. Повтори экспорт')
        filename = scalar(entry, 'title_block/source', label).replace('\\', '/')
        if filename and filename.rsplit('/', 1)[-1] != PurePosixPath(sheet['file']).name:
            raise ValueError(f'{label}. В XML указан другой файл листа. Повтори экспорт')
        rev = sheet['revision'].strip()
        xml_rev = scalar(entry, 'title_block/rev', label).strip()
        if rev != xml_rev:
            raise ValueError(f'{label}. Ревизия схемы {rev!r}, в XML {xml_rev!r}. Повтори экспорт')
        if moved and sheet is sheets[0] and (not rev or '$' in rev):
            raise ValueError(f'{label}. Путь изменился, ревизия корня не подтверждена. '
                             'Повтори экспорт из указанной схемы')


def _pin_definitions(owner, location):
    definitions = {}
    for pin in owner.findall('pins/pin'):
        num = required(pin, 'num')
        if num in definitions:
            raise ValueError(f'{location}. Повтор номера вывода {num}')
        definitions[num] = pin.get('name')
    return definitions


def _instance(component, sheets, ref):
    """Return a path and symbol stamp only when they identify one instance."""
    sheet = component.find('sheetpath')
    if sheet is None or not sheet.get('tstamps'):
        return None
    sheet_id = sheet.get('tstamps')
    if sheets and (sheet_id not in sheets or (
            sheets[sheet_id] and sheet.get('names') and sheet.get('names') != sheets[sheet_id])):
        raise ValueError(f'{ref}, не подтверждён путь листа {sheet_id}')
    # A package spread over several sheets may have only the first sheetpath.
    stamps = (component.findtext('tstamps') or '').split()
    return (sheet_id, stamps[0]) if len(stamps) == 1 else None


def _unit_pins(component, ref):
    """A common pin can legitimately appear in more than one section."""
    units, pins = {}, set()
    sections = component.findall('units/unit')
    for unit in sections:
        name = unit.get('name', '') if len(sections) == 1 else required(unit, 'name')
        if name in units:
            raise ValueError(f'{ref}, повтор секции {name}')
        numbers = _pin_definitions(unit, f'{ref} {name}')
        units[name] = tuple(sorted(numbers))
        pins.update(numbers)
    return tuple(sorted(units.items())), pins


def read_export(path, *, component_fields=(), allow_minimal=False, ratings=False):
    """Keep sheet and instance evidence separate from electrical connectivity."""
    component_fields = tuple(dict.fromkeys(("MPN", "LCSC", *component_fields)))
    doc = ET.parse(path)
    if doc.getroot().tag != "export":
        raise ValueError(f"{path}. Нужен экспорт KiCad XML")
    for tag in ('design', 'components', 'libparts', 'nets'):
        if len(doc.findall(tag)) > 1:
            raise ValueError(f'{path}. Повтор раздела {tag}')
    # Older, reduced input for netdiff.snapshot has only references and nodes.
    # Never infer the pin list from nodes when the export declares its symbols.
    minimal = allow_minimal and not doc.getroot().get('version') and all(
        doc.find(tag) is None for tag in ('design', 'libparts', 'components/comp/units',
                                         'components/comp/libsource'))
    sheets, instances = {}, {}
    sheet_names = set()
    for sheet in doc.findall('design/sheet'):
        stamp = sheet.get('tstamps')
        name = sheet.get('name')
        if stamp:
            if stamp in sheets:
                raise ValueError(f'{path}. Повтор пути экземпляра листа {stamp}')
            sheets[stamp] = name
        if name:
            sheet_names.add(name.rstrip('/') + '/')
    parts, pins, groups, net_ids = {}, {}, {}, set()
    lib, library_names = {}, {}
    for symbol in doc.findall('libparts/libpart'):
        source = symbol.get('lib'), symbol.get('part')
        if source in lib:
            raise ValueError(f'{path}. Неоднозначное описание символа {source}')
        lib[source] = _pin_definitions(symbol, source)
    for c in doc.findall('components/comp'):
        ref = required(c, 'ref')
        if ref in parts:
            raise ValueError(f'{path}: повторное обозначение {ref}')
        for tag in ("value", "footprint", "libsource", "sheetpath", "tstamps", "units"):
            if len(c.findall(tag)) > 1:
                raise ValueError(f"{ref}. Повтор поля {tag}")
        instance = _instance(c, sheets, ref)
        if instance:
            if instance in instances:
                raise ValueError(f'{path}. Один экземпляр у {instances[instance]} и {ref}')
            instances[instance] = ref
        for tag in ("property", "fields/field"):
            keys = [required(node, "name") for node in c.findall(tag)]
            if len(keys) != len(set(keys)):
                raise ValueError(f"{ref}. Повтор поля {tag}")
        props = {p.get('name'): p.get('value', '') for p in c.findall('property')}
        fields = {p.get('name'): p.text or '' for p in c.findall('fields/field')}
        meta = {key: c.findtext(key) or '' for key in ('value', 'footprint')}
        source = c.find('libsource')
        meta['libsource'] = None if source is None else (source.get('lib'), source.get('part'))
        symbol = lib.get(meta['libsource'])
        meta['units'], unit_pins = _unit_pins(c, ref)
        for flag in ('dnp', 'exclude_from_bom', 'exclude_from_board'):
            meta[flag] = flag in props and props[flag].strip().lower() not in ('no', 'false', '0')
        for key in component_fields:
            if ratings and partfields.canonical_field(key) in partfields.FIELDS:
                # Read both field containers together, even with an explicit
                # --field. Missing English spelling must not mask a Russian one.
                continue
            if key in meta:
                raise ValueError(f"{ref}. Поле {key} совпадает с основным свойством")
            if key in props and key in fields and props[key] != fields[key]:
                raise ValueError(f'{path}: {ref}, несогласованное поле {key}')
            meta[key] = props.get(key, fields.get(key, ''))
        if ratings:
            meta.update(partfields.attributes([*props.items(), *fields.items()], ref))
        parts[ref] = meta
        if minimal:
            continue
        if not symbol and not unit_pins:
            raise ValueError(f'{path}: нет сведений о выводах {ref}')
        if symbol is not None and meta['units'] and symbol.keys() != unit_pins:
            raise ValueError(f'{path}: {ref}, выводы символа и секций расходятся')
        if symbol:
            library_names.update({(ref, pin): name for pin, name in symbol.items() if name is not None})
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
        code = label if minimal else required(net, 'code')
        if code in net_ids:
            raise ValueError(f'{path}: повторный код цепи {code}')
        net_ids.add(code)
        group = []
        for n in net.findall('node'):
            key = (required(n, 'ref'), required(n, 'pin'))
            if minimal and key[0] in parts:
                pins.setdefault(key, None)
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
    if not groups:
        raise ValueError(f'{path}: нет цепей')
    return Export(parts, pins, groups, sheet_names, instances, library_names,
                  doc.findtext('design/source') or '')


def load(path, *, component_fields=(), ratings=False):
    """Read the electrical graph. Allow explicit extra fields for PE3 review."""
    data = read_export(path, component_fields=component_fields, ratings=ratings)
    return data.parts, data.pins, data.groups


def _generated_for(body, group):
    """Require a reference from this net, allowing KiCad's gate suffix U1A."""
    for ref, pin in group:
        if not body.startswith(ref):
            continue
        gate, dash, tail = body[len(ref):].partition('-')
        if not dash or not tail or (gate and not re.fullmatch('[A-Z]+', gate)):
            continue
        if '-Pad' not in body or body.endswith('-Pad' + pin):
            return True
    return False


def kind(name, ignore_path, sheet_names=None, group=None):
    # '/' can occur in an actual label (DATA/CLK) or a generated pin name.
    # Only a leading slash can start a sheet path in KiCad XML.
    local = name
    if name.startswith('/'):
        if sheet_names:
            for i in range(len(name) - 1, -1, -1):
                if name[i] == '/' and name[:i + 1] in sheet_names:
                    local = name[i + 1:]
                    break
        elif name.count('/') == 2:
            # Reduced XML with no design section: accept a simple /leaf/label.
            local = name.rsplit('/', 1)[-1]
    m = re.fullmatch(r'(Net|unconnected)-\((.*)\)', local)
    if m and (group is None or _generated_for(m[2], group)):
        return ('auto', m[1])
    return ('named', local if ignore_path else name)


def signal_review(before, after, *, local=None, compared=None):
    """Describe naming differences only between identical sets of terminals."""
    unchanged_groups = before.keys() & after.keys()
    tally = collections.Counter()
    inspect = []
    for group in sorted(unchanged_groups):
        old, new = before[group], after[group]
        relevant = compared and compared[0][group] != compared[1][group]
        if old == new and not relevant:
            continue
        a, b = ((local[0][group], local[1][group]) if local else (kind(old, True), kind(new, True)))
        if old == new:
            category = 'scope_changed'
        elif a[0] == b[0] == 'auto':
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
        if category not in ('path_only', 'auto') or relevant:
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


def connection_status(data):
    """Distinguish KiCad's electrical type, the explicit marker and net size."""
    pins, groups = data.pins, data.groups
    declared, marked, shared = set(), set(), []
    for key, (_, kind_name) in pins.items():
        base, *flags = kind_name.split('+')
        if base == 'no_connect':
            declared.add(key)
        if 'no_connect' in flags:
            marked.add(key)
    for group, net in sorted(groups.items()):
        if len(group) > 1:
            shared.extend(dict(pin=k, net=net) for k in group if k in declared or k in marked)
    # Alternate functions can differ legitimately. Some exporters retain the
    # default electrical type even when they emit the selected function name.
    review = _examples(dict(pin=k, library=name, node=pins[k][0])
                       for k, name in sorted(data.library_names.items()) if pins[k][0] != name)
    return dict(singletons=sum(len(group) == 1 for group in groups),
                no_connect_type=len(declared), no_connect_flag=len(marked),
                missing_pintype=sum(not typ for _, typ in pins.values()),
                library_names_checked=len(data.library_names), library_name_differences=review,
                nc_pins=len(declared | marked), nc_on_shared_net=_examples(shared))


def part_review(before, after):
    """A changed type, footprint or DNP must remain actionable in --brief."""
    findings = collections.defaultdict(list)
    for ref in sorted(before.keys() & after.keys()):
        for key, value in before[ref].items():
            if value != after[ref][key]:
                findings[key].append(dict(ref=ref, before=value, after=after[ref][key]))
    return dict(missing=sorted(before.keys() - after.keys()), added=sorted(after.keys() - before.keys()),
                fields={k:_examples(findings[k]) for k in sorted(findings)})


def alternate_review(args, old, new, translate, errors):
    from activepins import selected
    # Compare recorded paths as text. Never follow a source link from an XML.
    recorded = [item.source.replace('\\', '/') for item in (old, new)]
    supplied = [root.resolve().as_posix() for root in args.sources]
    if recorded[0] != recorded[1] and (recorded[0] == supplied[1] or recorded[1] == supplied[0]):
        raise ValueError('Перепутаны корневые схемы для двух экспортов XML')
    try:
        before, old_types = selected(args.sources[0], args.original, old)
        after, new_types = selected(args.sources[1], args.updated, new)
    except (IndexError, TypeError) as exc:
        raise ValueError('Неполная или неоднозначная запись в корневой схеме или подлисте') from exc
    mapped = {(translate[ref], pin): value for (ref, pin), value in before.items()}
    changes = []
    for key in sorted(mapped.keys() | after.keys()):
        a, b = mapped.get(key), after.get(key)
        if a != b:
            changes.append(dict(pin=key, before=a, after=b))
            errors.append(f'Вывод {key}, alternate {a!r} -> {b!r}')
    return dict(before=len(before), after=len(after), changes=_examples(changes),
                xml_type_differs_before=_examples(old_types), xml_type_differs_after=_examples(new_types))


def compare(args):
    fields = tuple(dict.fromkeys(partfields.canonical_field(k) for k in getattr(args, 'fields', ())))
    if any(not key.strip() or key != key.strip() for key in fields):
        raise ValueError("Укажи точное имя поля без пробелов по краям")
    old = read_export(args.original, component_fields=fields, ratings=True)
    new = read_export(args.updated, component_fields=fields, ratings=True)
    p1, pins1, g1 = old.parts, old.pins, old.groups
    p2, pins2, g2 = new.parts, new.pins, new.groups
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
    # Identity corroborates a map only when both the sheet instance and the
    # symbol UUID survived. Do not equate repeated children by symbol UUID.
    common_ids = old.instances.keys() & new.instances.keys()
    conflicts = []
    for key in sorted(common_ids):
        source, actual = old.instances[key], new.instances[key]
        expected = translate[source]
        if actual != expected:
            conflicts.append(dict(before=source, expected=expected, actual=actual,
                                  sheet=key[0], symbol=key[1]))
            errors.append(f'Экземпляр {source} на листе {key[0]}: ожидалось {expected}, '
                          f'в новом XML {actual}')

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
    # Check generated-looking labels against the original reference in each
    # file, before translating the old terminals into the new numbering.
    old_groups, old_local = {}, {}
    for group, name in g1.items():
        mapped = tuple(sorted((translate[r], pin) for r, pin in group))
        old_groups[mapped] = name
        old_local[mapped] = kind(name, True, old.sheet_names, group)
    new_local = {g: kind(name, True, new.sheet_names, g) for g, name in g2.items()}
    # Local labels on repeated sheets can have identical tails. Ignoring
    # the path would conceal a swap of /left/EN and /right/EN.
    repeated = set()
    if args.ignore_sheet_path:
        for labels in (old_local, new_local):
            tails = collections.Counter(labels.values())
            repeated.update(k for k, count in tails.items() if k[0] == "named" and count > 1)

    def norm(groups, labels):
        return {g: label if label[0] == 'auto' or (args.ignore_sheet_path and label not in repeated)
                else ('named', groups[g]) for g, label in labels.items()}

    compared = norm(old_groups, old_local), norm(g2, new_local)
    diff(*compared, 'Цепь')
    status = dict(before=connection_status(old), after=connection_status(new))
    common = pins.keys() & pins2.keys()
    pin_changes = dict(missing=len(pins) - len(common), added=len(pins2) - len(common),
                       function=sum(pins[k][0] != pins2[k][0] for k in common),
                       type=sum(pins[k][1] != pins2[k][1] for k in common))
    extra_checks = {}
    if getattr(args, 'sources', None):
        extra_checks['alternate_review'] = alternate_review(args, old, new, translate, errors)
    return dict(ok=not errors, components=len(p1), **extra_checks,
                checked_fields=list(next(iter(p1.values()))),
                retained_paths=sorted(name for _, name in repeated),
                topology=topology_review(old_groups, g2),
                pin_review=pin_review(pins, pins2), part_review=part_review(old_parts, p2),
                signal_review=signal_review(old_groups, g2, local=(old_local, new_local),
                                            compared=compared),
                pin_changes=pin_changes, connection_status=status,
                identity_review=dict(common=len(common_ids), conflicts=_examples(conflicts),
                                     unverified_before=len(p1)-len(common_ids),
                                     unverified_after=len(p2)-len(common_ids)),
                renamed=sum(r != translate[r] for r in p1),
                dnp=sorted(r for r in p1 if p1[r]['dnp']),
                exclude_from_bom=sorted(r for r in p1 if p1[r]['exclude_from_bom']),
                pins=len(pins1), nets=len(g1),
                nc_pins=status['before']['nc_pins'],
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
    parser.add_argument('--sources', nargs=2, type=Path, metavar=('OLD_SCH', 'NEW_SCH'),
                        help='Дополнительно сверить выбранные alternate по двум корневым схемам KiCad')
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
