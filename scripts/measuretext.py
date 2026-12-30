"""Nonbreaking spaces between numerical quantities and common engineering units."""
import re

# Finite writing profile. Do not rewrite identifiers or join an entire line.
# The lookbehind also handles the last factor in 4×0,25 мм².
UNIT = re.compile(
    r"(?<=\d) +(?=(?:°[CС]|%|кг|мг|г|мл|л|Н·м|Н|шт\.|(?:мк|[пнмкМГТpuµμnmkMGсc])?"
    r"(?:Ом|Вт|Гн|Гц|Ф|В|А|с|м[²³]?|F|Ω|V|A|W|H|Hz|s|m[²³]?))(?=$|[\s,.:;!?)/\]]))"
)


def keep_units(text):
    return UNIT.sub("\u00a0",text)
