"""Resolve KiCad board pad nets without turning a numeric label into a net code."""
from inventory import children


class PadNetError(ValueError):
    """Contradictory or invalid board connectivity data."""


def net_table(board):
    """Use inventory.parse(..., net_codes=True). Zero means unassigned in coded records."""
    return declared_nets(children(board, "net"))


def declared_nets(rows):
    """Validate net declarations from inventory or sexpdata without conflating symbols and names."""
    names, labels = {}, set()
    for row in rows:
        if len(row) not in (2, 3) or type(row[-1]) is not str:
            raise PadNetError("Неверная запись в таблице цепей платы")
        label = row[-1]
        if label in labels:
            raise PadNetError(f"Повтор имени цепи {label!r}")
        labels.add(label)
        if len(row) == 3:
            code = row[1]
            if type(code) is not int or code < 0 or bool(code) != bool(label):
                raise PadNetError(f"Проверь код и имя цепи {code!r} {label!r}")
            if code in names:
                raise PadNetError(f"Повтор номера цепи {code}")
            names[code] = label
    names.setdefault(0, "")
    return names


def net_name(pad, names):
    """Accept an explicit name, a declared code or a consistent code and name."""
    nodes = children(pad, "net")
    if not nodes:
        return ""
    if len(nodes) > 1 or len(nodes[0]) not in (2, 3):
        raise PadNetError(f"Неоднозначная цепь вывода {pad[1]}")
    values = nodes[0][1:]
    key = values[0]
    if not isinstance(key, (int, str)):
        raise PadNetError(f"Недопустимый код цепи вывода {pad[1]}")
    if key in names:
        if len(values) == 2 and values[1] != names[key]:
            raise PadNetError(f"Расходятся номер и имя цепи {values}. В таблице {names[key]!r}")
        return names[key]
    if isinstance(key, int) or len(values) == 2:
        raise PadNetError(f"Неизвестный код цепи {key!r} у вывода {pad[1]}")
    return key
