"""Read selected KiCad alternate functions, including types absent from XML."""
from collections import Counter, defaultdict
from functools import lru_cache
import re

from inventory import children, field, parse
from sheetlinks import source_pins


def _one(items, label):
    if len(items) != 1:
        raise ValueError(f'{label}. Нужна одна запись, найдено {len(items)}')
    return items[0]


def _by_number(symbol, library, unit, label):
    styles = children(symbol, 'body_style') + children(symbol, 'convert')
    style = _one(styles, label)[1] if styles else '1'
    if children(library, 'extends'):
        raise ValueError(f'{label}. Для наследуемого символа сверь alternate вручную')
    # Section zero is common to the package. Style zero is common to both bodies.
    found = defaultdict(list)
    for section in children(library, 'symbol'):
        suffix = re.search(r'_(\d+)_(\d+)$', section[1])
        if not suffix or suffix[1] not in ('0', unit) or suffix[2] not in ('0', style):
            continue
        for pin in children(section, 'pin'):
            found[_one(children(pin, 'number'), label)[1]].append(pin)
    return found


def _definition(found, unit, number, choice, label):
    pin = _one(found[number], f'{label}, вывод секции {unit}')
    entry = _one([a for a in children(pin, 'alternate') if a[1] == choice],
                 f'{label}, alternate {choice}')
    if len(entry) != 4 or not all(isinstance(s, str) and s for s in entry[1:]):
        raise ValueError(f'{label}. Проверь тип и графику alternate {choice}')
    return dict(unit=unit, function=choice, type=entry[2], shape=entry[3])


def selected(root, xml, export):
    """Require matching sheets, UUIDs, annotations and physical pin numbers."""
    root = root.resolve()
    _, parts, pages, _ = source_pins(root, xml, check_source=True)

    @lru_cache(None)
    def index(filename):
        doc = parse(root.parent / filename)
        symbols, libraries = defaultdict(list), defaultdict(list)
        options = set()
        for symbol in children(doc, 'symbol'):
            symbols[field(symbol, 'uuid')].append(symbol)
        for table in children(doc, 'lib_symbols'):
            for symbol in children(table, 'symbol'):
                libraries[symbol[1]].append(symbol)
                for section in children(symbol, 'symbol'):
                    for pin in children(section, 'pin'):
                        for alt in children(pin, 'alternate'):
                            options.add((symbol[1], field(pin, 'number'), alt[1]))
        return symbols, libraries, options

    active, mismatches = {}, []
    for ref, part in parts.items():
        for unit, place in part['units'].items():
            symbols, libraries, options = index(place['file'])
            stamp = place['path'].rsplit('/', 1)[-1]
            symbol = _one(symbols[stamp], f'{ref}, секция {unit}')
            pins = children(symbol, 'pin')
            numbers = Counter(pin[1] for pin in pins)
            name = field(symbol, 'lib_name', field(symbol, 'lib_id'))
            definitions = None
            for pin in pins:
                choices = children(pin, 'alternate')
                key = (ref, pin[1])
                function, xml_type = export.pins[key]
                if not choices and (not function or (name, pin[1], function) not in options):
                    continue
                label = f'{ref}.{pin[1]} на листе {place["page"]}'
                if definitions is None:
                    library = _one(libraries[name], f'{label}, символ {name}')
                    definitions = _by_number(symbol, library, unit, label)
                if not choices:
                    # Check the reverse direction too. The instance may have
                    # lost its selection since export. Match this body and
                    # section exactly, without stripping suffixes from names.
                    for entry in definitions[pin[1]]:
                        if function != field(entry, 'name') and any(
                                a[1] == function for a in children(entry, 'alternate')):
                            raise ValueError(f'{label}. В XML указана функция {function!r}, '
                                             'в схеме нет выбора alternate. Повтори экспорт')
                    continue
                choice = _one(choices, label)
                if (len(choice) != 2 or not choice[1] or key in active or numbers[pin[1]] != 1
                        or pages.get(key) != int(place['page'])):
                    raise ValueError(f'{label}. Неоднозначный вывод с alternate')
                declared = export.parts[ref]['libsource']
                if declared and all(declared) and ':'.join(declared) != field(symbol, 'lib_id'):
                    raise ValueError(f'{label}. Разные символы в XML и схеме')
                info = _definition(definitions, unit, pin[1], choice[1], label)
                if function != choice[1]:
                    raise ValueError(f'{label}. Выбрано {choice[1]!r}, в XML {function!r}. '
                                     'Сверь экземпляр и повтори экспорт')
                active[key] = info
                if xml_type.split('+', 1)[0] != info['type']:
                    mismatches.append(dict(pin=key, page=place['page'], source=info, xml=xml_type))
    return active, mismatches
