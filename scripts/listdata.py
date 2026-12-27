"""Flat PE3 positions and quantity policy, independent of printing libraries."""
import csv
from dataclasses import dataclass
import re

from partproof import zero_mount_note

HEADER = ["Поз. обозначение", "Наименование", "Кол.", "Примечание"]


@dataclass(frozen=True)
class Item:
    prefix: str
    start: int
    end: int
    name: str
    note: str
    zone: str
    adjustable: bool = False
    zero_mount: bool = False

    @property
    def positions(self):
        return self.end - self.start + 1

    @property
    def quantity(self):
        return 0 if self.zero_mount else self.positions

    @property
    def label(self):
        first = f"{self.prefix}{self.start}"
        if self.positions == 1:
            return first + ("*" if self.adjustable else "")
        separator = ", " if self.positions == 2 else "–"
        return f"{first}{separator}{self.prefix}{self.end}"


def read_items(path, compact=False):
    """Validate the flat pe3.py format. Never remove excluded or DNP items."""
    return read_sequence(path, compact)[0]


def read_sequence(path, compact=False):
    """Keep record order for audit before sorting or merging the input for print."""
    items = []
    sequence = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if header not in (HEADER, ["Зона"] + HEADER):
            raise ValueError(f"Ожидаются графы {HEADER}, перед ними возможна графа «Зона»")
        zones = header[0] == "Зона"
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(header):
                raise ValueError(f"Строка {reader.line_num}. Число граф не совпадает с шапкой")
            ref, name, qty, note = (s.strip() for s in row[-4:])
            zone = row[0].strip() if zones else ""
            match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)([*]?)", ref)
            if not match or qty not in {"0", "1"} or (not name and not note) or (zones and not zone):
                raise ValueError(f"Строка {reader.line_num}. Нужна одна позиция с латинским "
                                 "кодом, наименованием или пояснением, количеством 1 "
                                 "(0 только для DNP) и заполненной зоной при её наличии")
            if qty == "0" and (match[3] or not name or not zero_mount_note(note)):
                raise ValueError(f"{ref}. Ноль требует отдельной позиции без подбора, "
                                 "с наименованием и явным примечанием «Не устанавливать»")
            prefix, n = match[1], int(match[2])
            if match[3] and not note:
                raise ValueError(f"{ref} требует указания допустимых пределов подбора в примечании")
            items.append(Item(prefix, n, n, name, note, zone, bool(match[3]), qty == "0"))
            # A quoted multiline cell occupies several physical lines.
            sequence.append(((prefix, n), reader.line_num))
    if not items:
        raise ValueError("Нет элементов")
    result = []
    for item in sorted(items, key=lambda x: (x.prefix, x.start)):
        if result and result[-1].prefix == item.prefix:
            prev = result[-1]
            if prev.end >= item.start:
                raise ValueError(f"Повтор позиции {item.label}")
            if (compact and item.name and not prev.adjustable and not item.adjustable
                    and not prev.zero_mount and not item.zero_mount
                    and prev.end + 1 == item.start
                    and (prev.name, prev.note, prev.zone) == (item.name, item.note, item.zone)):
                result[-1] = Item(item.prefix, prev.start, item.end, item.name, item.note, item.zone)
                continue
        result.append(item)
    return result, sequence
