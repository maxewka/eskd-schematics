#!/usr/bin/env python3
"""Read-only local dependency checks. No project, online lookup or installation."""
import argparse
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from fontpaths import osifont_paths


REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"
MIN_PYTHON = (3, 10)
FONT = "OSIFont Italic"
LABELS = {
    "ok": "доступно", "missing": "не найдено", "outdated": "нужно обновить",
    "unverified": "не подтверждено", "unsupported": "не поддерживается",
    "error": "проверка не удалась",
}


def _version_numbers(v):
    numbers = tuple(map(int, v.split(".")))
    return numbers + (0,) * max(0, 4 - len(numbers))


def _packages():
    rows = []
    for line in REQUIREMENTS.read_text(encoding="utf-8-sig").splitlines():
        spec = line.partition("#")[0].strip()
        if not spec:
            continue
        match = re.fullmatch(r"([a-zA-Z0-9._-]+)\s*>=\s*(\d+(?:\.\d+){0,3})", spec)
        if not match:
            raise ValueError("Неизвестный формат требования в requirements.txt")
        name, minimum = match.groups()
        version = None
        try:
            raw = metadata.version(name) or ""
            # Never include local build tags or arbitrary metadata in the output.
            match = re.fullmatch(r"(\d+(?:\.\d+){0,3})(?:\.post\d+)?(?:\+[\w.-]+)?", raw)
            if match:
                version = match[1]
                status = "ok" if _version_numbers(version) >= _version_numbers(minimum) else "outdated"
            else:
                status = "unverified"
        except metadata.PackageNotFoundError:
            status = "missing"
        except (OSError, ValueError, TypeError):
            status = "error"
        rows.append(dict(name=name, minimum=minimum, version=version, status=status))
    if not rows:
        raise ValueError("Пустой список требований в requirements.txt")
    return rows


def _probe(names, args, work):
    # Avoid executables in the working directory via relative PATH entries.
    search = os.pathsep.join(p for p in os.get_exec_path() if Path(p).is_absolute())
    for name in names:
        if not name or (os.path.dirname(name) and not Path(name).is_absolute()):
            continue
        exe = shutil.which(name, path=search)
        if not exe or not Path(exe).is_absolute() or Path(exe).suffix.lower() in (".cmd", ".bat"):
            continue
        env = dict(os.environ, XDG_CACHE_HOME=str(work / "cache"),
                   KICAD_CONFIG_HOME=str(work / "kicad"), INKSCAPE_PROFILE_DIR=str(work / "inkscape"))
        try:
            result = subprocess.run([exe, *args], cwd=work, shell=False, env=env, timeout=15,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            return "error", ""
        if result.returncode:
            return "error", ""
        return "ok", result.stdout.strip()
    return "missing", ""


def _tool(name, status, detail, version=None):
    return dict(name=name, version=version, status=status, detail=detail)


def _command(name, names, args, pattern, work):
    status, output = _probe(names, args, work)
    if status != "ok":
        return _tool(name, status, "Проверь доступность команды и права запуска.")
    match = re.search(pattern, output, re.MULTILINE)
    if not match:
        return _tool(name, "unverified", "Не удалось определить версию.")
    version = match[1]
    if name == "KiCad CLI" and not re.fullmatch(r"(9|10)\.\d+\.\d+", version):
        return _tool(name, "unsupported", "Для проверки платы нужен стабильный KiCad 9 или 10.", version)
    detail = "Команда вывела версию."
    if name == "LibreOffice" and "LibreOfficeDev" in output:
        detail = "Обнаружена сборка для разработчиков. Проверь печать на целевой версии."
    return _tool(name, "ok", detail, version)


def _font_paths():
    return osifont_paths()


def _inspect_font(path):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return _tool(FONT, "unverified", "Для чтения TrueType установи fontTools.")
    try:
        with TTFont(path) as face:
            names = face["name"]
            family = names.getDebugName(16) or names.getDebugName(1) or ""
            style = names.getDebugName(17) or names.getDebugName(2) or ""
            if family.lower() != "osifont" or style.lower() != "italic":
                return _tool(FONT, "unsupported", "Имя семейства или начертание не совпадает.")
            if "glyf" not in face or "fvar" in face:
                return _tool(FONT, "unsupported", "Нужны обычные контуры TrueType.")
            if "OS/2" in face and face["OS/2"].fsType & 0x302:
                return _tool(FONT, "unsupported", "Шрифт ограничивает встраивание поднабора.")
            cmap, glyphs = face.getBestCmap() or {}, face["glyf"]
            for ch in "ЭПНзЗ3":
                glyph = cmap.get(ord(ch))
                if not glyph or glyph == ".notdef" or not glyphs[glyph].numberOfContours:
                    return _tool(FONT, "unsupported", "Нет контура для символа " + ch + ".")
            version = re.search(r"\b(\d+(?:\.\d+)+)\b", names.getDebugName(5) or "")
            return _tool(FONT, "ok", "Подтверждены семейство, курсив и контуры ЭПНзЗ3.",
                         version[1] if version else None)
    except Exception:
        # A corrupt font must not suppress the other independent diagnostics.
        return _tool(FONT, "error", "Не удалось прочитать таблицы шрифта.")


def _font(work):
    path = next((p for p in _font_paths() if p.is_absolute() and p.is_file()), None)
    status, text = _probe(["fc-match"], ["--format=%{family}\\n%{style}\\n%{file}", "osifont:style=Italic"], work)
    lines = text.splitlines()
    matched = (status == "ok" and len(lines) == 3 and "osifont" in lines[0].lower().split(",")
               and "italic" in lines[1].lower().split(",") and Path(lines[2]).is_absolute())
    if not path:
        if matched and Path(lines[2]).is_file():
            result = _inspect_font(Path(lines[2]))
            if result["status"] == "ok":
                result.update(status="unverified", detail="Fontconfig нашёл шрифт вне путей ПЭ3. Укажи --font при печати.")
            return result
        return _tool(FONT, "missing", "Нужен файл osifont-italic.ttf. Замена семейства не учитывается.")
    result = _inspect_font(path)
    if result["status"] == "ok" and status == "ok" and not matched:
        result.update(status="unverified", detail="TTF найден, но Fontconfig не подтверждает выбор OSIFont Italic.")
    return result


def inspect_environment():
    """Return sanitized versions and evidence for the current interpreter and local tools."""
    packages = _packages()
    with tempfile.TemporaryDirectory(prefix="eskd-doctor-") as directory:
        work = Path(directory).resolve()
        tools = [
            _command("KiCad CLI", [os.environ.get("KICAD_CLI", "kicad-cli")], ["version"],
                     r"^(\d+\.\d+\.\d+)$", work),
            _command("Inkscape", ["inkscape"], ["--version"],
                     r"^Inkscape\s+(\d+(?:\.\d+)+)\b", work),
            _command("LibreOffice", ["soffice", "libreoffice"],
                     ["-env:UserInstallation=" + (work / "office").as_uri(), "--headless", "--version"],
                     r"^LibreOffice(?:Dev)?\s+(\d+(?:\.\d+)+)\b", work),
            _font(work),
        ]
    limits = [
        "Проверяются версии пакетов по метаданным. Работу команд с проектом и встраивание шрифта проверь через selfcheck.py.",
        "Для базовых команд достаточно Python 3.10+. Полный набор нужен только для всех режимов вместе.",
    ]
    if sys.version_info[:2] < MIN_PYTHON:
        limits.append("Текущая версия Python ниже требуемой 3.10.")
    return dict(python=".".join(map(str, sys.version_info[:3])), packages=packages, tools=tools, limitations=limits)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Локальная диагностика инструментов ЕСКД")
    parser.add_argument("--json", nargs="?", const="-", metavar="FILE", help="JSON на экран или в новый файл")
    parser.add_argument("--strict", action="store_true", help="Код 1 при неполном наборе зависимостей")
    args = parser.parse_args(argv)
    try:
        report = inspect_environment()
        if args.json is not None:
            data = json.dumps(report, ensure_ascii=False, indent=2)
            if args.json == "-":
                print(data)
            else:
                with Path(args.json).open("x", encoding="utf-8") as stream:
                    stream.write(data + "\n")
        else:
            print("Python", report["python"])
            for row in report["packages"] + report["tools"]:
                info = row.get("detail") or ("Нужно " + row["minimum"] + " и выше.")
                print(row["name"], row["version"] or "—", "·", LABELS[row["status"]], "·", info)
            for message in report["limitations"]:
                print(message)
        if args.strict and (_version_numbers(report["python"])[:2] < MIN_PYTHON or
                            any(row["status"] != "ok" for row in report["packages"] + report["tools"])):
            return 1
        return 0
    except (OSError, ValueError) as exc:
        print(f"Ошибка диагностики. {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
