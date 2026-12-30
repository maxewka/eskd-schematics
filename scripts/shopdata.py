"""Small, strict inputs and atomic output directories for workshop examples."""
import csv
from contextlib import contextmanager
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unicodedata


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    d = {}
    for k, v in pairs:
        require(k not in d, f"Повтор поля {k!r}")
        d[k] = v
    return d


def bad_number(value):
    raise ValueError(f"Недопустимое число {value}")


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                          parse_constant=bad_number)
    except (ValueError, RecursionError) as err:
        raise ValueError(f"{path.name}. {err}") from err


def fields(obj, names, context):
    require(isinstance(obj, dict), f"{context}. Ожидается объект JSON")
    expected = names.split() if isinstance(names, str) else names
    mismatch = set(obj).symmetric_difference(expected)
    require(not mismatch, f"{context}. Проверь поля {', '.join(sorted(mismatch))}")
    return obj


def text(s, where, limit=80):
    require(isinstance(s, str) and 0 < len(s) <= limit and s == s.strip() and
            s.isprintable() and all(unicodedata.category(c)[0] != "C" for c in s),
            f"{where}. Ожидается непустая надпись до {limit} знаков без внешних пробелов")
    require(not s.startswith(("=", "@")) and not re.match(r"[+\-].*[=()|]", s),
            f"{where}. Формула в текстовом поле недопустима")
    return s


def token(value, pattern, where):
    require(isinstance(value, str) and re.fullmatch(pattern, value),
            f"{where}. Проверь обозначение {value!r}")
    return value


def scalar(value, where, lo=0, hi=100000):
    require(type(value) in (float, int) and lo <= value <= hi and isfinite(value),
            f"{where}. Требуется число от {lo} до {hi}")
    return value


def integer(value, where, lo=1, hi=9999):
    require(type(value) is int and lo <= value <= hi,
            f"{where}. Требуется целое число от {lo} до {hi}")
    return value


def array(value, where, lo, hi=None):
    hi = hi if hi is not None else lo
    require(isinstance(value, list) and lo <= len(value) <= hi,
            f"{where}. Длина списка должна быть в пределах {lo}…{hi}")
    return value


def interval(value, where, lo=0, hi=100000):
    a, b = array(value, where, 2)
    scalar(a, where, lo, hi)
    scalar(b, where, a, hi)
    return a, b


def tolerance(value, where, lo=0.001, hi=100000):
    nominal, dev = array(value, where, 2)
    scalar(nominal, where, lo, hi)
    scalar(dev, where, 0, hi)
    require(nominal-dev >= lo and nominal+dev <= hi, f"{where}. Проверь предельные размеры")
    return nominal-dev, nominal+dev


def number(x):
    """No hidden loss of precision in dimensions for the drawing profile."""
    if abs(x) < 1e-10:
        return "0"
    require(abs(round(x, 4)-x) < 1e-9, f"Для печати уточни точность величины {x}")
    return f"{x:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def dimension(value):
    n, t = value
    return number(n) + ("±"+number(t) if t else "")


def table(file, header):
    with file.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        require(next(reader, None)==list(header), f"{file.name}. Ожидаются графы {list(header)}")
        for row in reader:
            if not row:
                continue
            require(len(row)==len(header), f"{file.name}, строка {reader.line_num}. Число граф")
            yield reader.line_num, row


def write_csv(path, header, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer=csv.writer(out, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            require(len(row)==len(header), f"{path.name}. Проверь число полей")
            writer.writerow(row)


def write_json(path, value):
    with path.open("x", encoding="utf-8") as out:
        json.dump(value, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fingerprints(files):
    return {name:digest(path) for name, path in files.items()}


@contextmanager
def publish(destination, files, baseline):
    """Never use a stale set of inputs or mix output with an older run."""
    def available():
        require(not destination.exists() and not destination.is_symlink(),
                f"Укажи новый каталог вместо {destination}")
    available()
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        folder=Path(tmp)/"result"
        folder.mkdir()
        yield folder
        require(fingerprints(files)==baseline, "Исходники изменились во время проверки")
        available()
        folder.rename(destination)


def markdown_cell(value):
    s=str(value).replace("\\","\\\\").replace("|","\\|").replace(chr(96),"\\`")
    return s.replace("<","&lt;").replace(">","&gt;").replace("\n"," ")


def mdrow(*values):
    return "| "+" | ".join(markdown_cell(value) for value in values)+" |"
