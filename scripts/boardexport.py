"""Generate KiCad 9/10 review inputs from a temporary copy of a trusted local project."""
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile

import sexpdata

from pastecheck import _commands as _gerber_commands
from rulecheck import LEVELS, inspect_report


def _plain(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError(f"Ссылка в пути проекта или вывода {part}")
    return path.resolve()


def _local(root, directory, ref):
    name = ref.replace("\\", "/")
    if name.startswith("${KIPRJMOD}/"):
        directory, name = root, name[len("${KIPRJMOD}/"):]
    if "$" in name or PureWindowsPath(name).anchor or ":" in name:
        raise ValueError(f"Внешняя или переменная ссылка на файл {ref}")
    # A relative path leaving the tree, even if it points back to the original
    # directory by name, will no longer refer to our temporary copy.
    depth = len(directory.relative_to(root).parts)
    for part in Path(name).parts:
        depth += -1 if part == ".." else 1
        if depth < 0:
            raise ValueError(f"Ссылка выходит за границы проекта {ref}")
    path = _plain(directory / name)
    if root not in path.parents:
        raise ValueError(f"Ссылка выходит за границы проекта {ref}")
    return path


def _read(path, tag):
    try:
        roots = sexpdata.parse(path.read_text(encoding="utf-8-sig"), nil=None, true=None)
        if len(roots) == 1 and str(roots[0][0]) == tag:
            return roots[0]
    except Exception as exc:
        raise ValueError(f"Ошибка чтения {path.name}") from exc
    raise ValueError(f"Ожидался файл {tag} в {path.name}")


def _nodes(parent, tag):
    return [x for x in parent if isinstance(x, list) and x and str(x[0]) == tag]


def _project(path):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError(f"В {path.name} повторяются поля проекта")
        return data

    doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(doc, dict):
        raise ValueError(f"Ошибка структуры {path.name}")
    return doc


def _digest(path):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _Inputs:
    """Track only reviewed files, missing optional settings and local library membership."""
    def __init__(self, root, dest):
        self.root, self.dest = root, dest
        self.files = {}
        self.absent = set()
        self.libraries = {}

    def optional(self, path):
        if _plain(path).exists():
            return True
        self.absent.add(path)
        return False

    def footprints(self, directory):
        if directory not in self.libraries:
            self.libraries[directory] = sorted(directory.glob("*.kicad_mod"))
        return self.libraries[directory]

    def copy(self, path):
        path = _plain(path)
        key = path.relative_to(self.root).as_posix()
        if not path.is_file():
            raise ValueError(f"Файл проекта не найден {key}")
        target = self.dest / key
        if key not in self.files:
            target.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
            self.files[key] = _digest(target)
        return target

    def verify(self):
        for key, digest in self.files.items():
            src = _plain(self.root / key)
            if not src.is_file() or _digest(src) != digest:
                raise ValueError(f"Входной файл изменился во время экспорта. Проверь {key}")
        for path in self.absent:
            if _plain(path).exists():
                raise ValueError(f"Во время экспорта появился файл {path.name}")
        for path, members in self.libraries.items():
            if not _plain(path).is_dir() or sorted(path.glob("*.kicad_mod")) != members:
                raise ValueError(f"Изменился состав библиотеки {path.name}")
        return dict(sorted(self.files.items()))


def _stage(doc, inputs):
    """Copy the selected board/sheets and only local project support files."""
    root, dest, copy = inputs.root, inputs.dest, inputs.copy

    for suffix in (".kicad_pro", ".kicad_dru"):
        support = _plain(doc.with_suffix(suffix))
        if inputs.optional(support):
            staged = copy(support)
            if suffix == ".kicad_pro":
                config = _project(staged)
                for section in ("schematic", "pcbnew"):
                    options = config.get(section, {})
                    if not isinstance(options, dict):
                        raise ValueError(f"Проверь раздел {section} в {support.name}")
                    layout = options.get("page_layout_descr_file")
                    if layout:
                        if not isinstance(layout, str) or not layout.endswith(".kicad_wks"):
                            raise ValueError(f"Проверь шаблон рамки в {support.name}")
                        copy(_local(root, root, layout))
    for name in ("fp-lib-table", "sym-lib-table"):
        table = _plain(root / name)
        if not inputs.optional(table):
            continue
        tree = _read(copy(table), name.replace("-", "_"))
        for lib in _nodes(tree, "lib"):
            uri = _nodes(lib, "uri")
            types = _nodes(lib, "type")
            if (len(uri) != 1 or len(uri[0]) != 2 or not isinstance(uri[0][1], str)
                    or len(types) != 1 or types[0][1:] != ["KiCad"]):
                raise ValueError(f"Неподдерживаемая библиотека в {name}")
            ref = uri[0][1]
            if re.fullmatch(r"\$\{KICAD(?:9|10)_(?:SYMBOL|FOOTPRINT)_DIR\}/[^/\\\\]+", ref):
                continue  # Standard libraries must be installed locally.
            path = _local(root, root, ref)
            if path.suffix == ".pretty" and path.is_dir():
                (dest / path.relative_to(root)).mkdir(parents=True, exist_ok=True)
                for f in inputs.footprints(path):
                    copy(f)
            elif path.suffix == ".kicad_sym":
                copy(path)
            else:
                raise ValueError(f"Проверь локальную библиотеку {ref}")
    if doc.suffix == ".kicad_pcb":
        return copy(doc), None
    # A shared file may have multiple physical sheet instances. Count each
    # occurrence, traversing each document once and rejecting cycles.
    queue, edges, counts = [(doc, False)], {}, {}
    while queue:
        path, done = queue.pop()
        if path in counts:
            continue
        if done:
            counts[path] = 1 + sum(counts[child] for child in edges[path])
            continue
        if path in edges:
            raise ValueError(f"Циклическая ссылка в иерархии {path.name}")
        edges[path] = []
        queue.append((path, True))
        tree = _read(copy(path), "kicad_sch")
        for sheet in _nodes(tree, "sheet"):
            files = [p[2] for p in _nodes(sheet, "property") if len(p) > 2
                     and str(p[1]).replace(" ", "").lower() == "sheetfile"]
            if len(files) != 1 or not isinstance(files[0], str) or not files[0].endswith(".kicad_sch"):
                raise ValueError(f"Не определён подлист схемы {path.name}")
            child = _local(root, path.parent, files[0])
            edges[path].append(child)
            queue.append((child, False))
    return dest / doc.name, counts[doc]


def _enable(project, kind, limits, ignored):
    data = _project(project)
    branch = ("board", "design_settings") if kind == "drc" else ("erc",)
    rules = data
    for key in (*branch, "rule_severities"):
        rules = rules.setdefault(key, {})
        if not isinstance(rules, dict):
            raise ValueError(f"Проверь уровни правил {project.name}")
    # Compact .kicad_pro files can inherit disabled defaults. KiCad 10 lists
    # those effective rules in the baseline report even when no key is stored.
    active = {k for k, level in rules.items() if level == "ignore"}
    for check in ignored or []:
        key = check["key"]
        if key not in rules:
            active.add(key)
        elif key not in active:
            limits.append(f"{kind.upper()} · {key} отключено вопреки настройке проекта. Уровень сохранён.")
    for key in sorted(active):
        rules[key] = "warning"
    if active:
        project.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
    if ignored is None:
        limits.append(f"{kind.upper()} без списка отключённых правил. Доступны только явные ignore в проекте.")


def _run(exe, work, *args, help_text=False):
    try:
        run = subprocess.run([exe, *map(str, args)], cwd=work, shell=False,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=300, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as exc:
        raise ValueError("KiCad превысил 300 с на одну команду") from exc
    if run.returncode != 0 and not (help_text and run.returncode == 1):
        raise ValueError(f"Ошибка KiCad ({run.returncode}). {run.stdout[-800:]}")
    return run.stdout.strip()


def _paste_output(src, attr):
    """Check the file role and termination, including legitimately empty layers."""
    if not src.is_file() or src.is_symlink():
        return False
    layers = []
    ended = False
    for extended, command in _gerber_commands(src.read_text(encoding="utf-8-sig")):
        if ended:
            return False
        if extended and command.partition(",")[0] == "TF.FileFunction":
            layers.append(command)
        if not extended and command == "M02":
            ended = True
    return ended and layers == ["TF.FileFunction,Paste," + attr]


def export(board, schematic, dest, *, diagnostic=False):
    """Produce reports and paste X2 in a new directory. Never run KiCad on the originals."""
    pcb, dest = _plain(board), _plain(dest)
    sch = _plain(schematic) if schematic is not None else None
    if pcb.suffix != ".kicad_pcb" or not pcb.is_file():
        raise ValueError("Укажи плату .kicad_pcb")
    if sch and (sch.suffix != ".kicad_sch" or not sch.is_file()):
        raise ValueError("Укажи схему .kicad_sch")
    if dest.exists():
        raise ValueError(f"Нужен новый каталог {dest}")
    exe = shutil.which(os.environ.get("KICAD_CLI", "kicad-cli"))
    if not exe or Path(exe).suffix.lower() in (".cmd", ".bat"):
        raise ValueError("Укажи исполняемый файл KiCad CLI в KICAD_CLI")
    exe = str(Path(exe).absolute())
    limits = []
    parity = sch is not None and sch == pcb.with_suffix(".kicad_sch")
    if not parity:
        limits.append("Нет сверки платы со схемой. Нужна явная одноимённая схема в каталоге платы.")
    names = dict(drc=None, erc=None, diagnostic_drc=None, diagnostic_erc=None)
    with tempfile.TemporaryDirectory(prefix="board-review-") as tmp:
        work = Path(tmp)
        version = _run(exe, work, "version")
        if not re.fullmatch(r"(?:9|10)\.\d+\.\d+", version):
            raise ValueError(f"Ожидается стабильная версия KiCad CLI 9 или 10, получено {version[:60]}")
        help_text = _run(exe, work, "pcb", "drc", "--help", help_text=True)
        drc = ["pcb", "drc", "--all-track-errors"]
        if "--refill-zones" in help_text:
            drc.append("--refill-zones")
        else:
            limits.append("Нет --refill-zones. Подтверди актуальность заполнения зон.")
        if parity:
            drc.append("--schematic-parity")
        board_inputs = _Inputs(pcb.parent, work / "pcb")
        sch_inputs = _Inputs(sch.parent, work / "sch") if sch and not parity else None
        board_copy, _ = _stage(pcb, board_inputs)
        sch_copy, expected = _stage(sch, sch_inputs or board_inputs) if sch else (None, None)
        projects = {s.with_suffix(".kicad_pro") for s in (board_copy, sch_copy)
                    if s and s.with_suffix(".kicad_pro").is_file()}
        baseline = {}

        def check(kind, source, cmd, more=False):
            project = source.with_suffix(".kicad_pro")
            if not more and project not in projects:
                limits.append(f"{kind.upper()} без {project.name}. Сверь значения по умолчанию с правилами изделия.")
            if more:
                if project not in projects:
                    limits.append(f"{kind.upper()} без диагностики. Нет {project.name}.")
                    return
                _enable(project, kind, limits, baseline[kind]["ignored_checks"])
            key = ("diagnostic_" if more else "") + kind
            name = key.replace("_", "-") + ".json"
            target = work / name
            _run(exe, source.parent, *cmd, "--format", "json", "--severity-all", "-o", target, source)
            report = inspect_report(target)
            if (report["source"] != source.name or report["kind"] != kind
                    or report["kicad_version"] != version):
                raise ValueError("Отчёт не соответствует запущенной проверке")
            if report["included_severities"] is not None and set(report["included_severities"]) != set(LEVELS):
                raise ValueError(f"{kind.upper()} вернул неполный набор уровней при --severity-all")
            if kind == "erc" and report["summary"]["sheets"] != expected:
                raise ValueError(f"В иерархии листов {expected}, в ERC {report['summary']['sheets']}. Проверь подлисты")
            if not more:
                baseline[kind] = report
            elif report["ignored_checks"]:
                keys = ", ".join(r["key"] for r in report["ignored_checks"])
                limits.append(f"{kind.upper()} сохраняет отключённые правила после диагностики — {keys}.")
            names[key] = name

        check("drc", board_copy, drc)
        if sch_copy:
            check("erc", sch_copy, ["sch", "erc"])
        plots = work / "plots"
        _run(exe, board_copy.parent, "pcb", "export", "gerbers", "--no-protel-ext", "--layers",
             "F.Paste,B.Paste", "-o", str(plots) + os.sep, board_copy)
        paste = []
        for side, attr in (("F", "Top"), ("B", "Bot")):
            name = f"{side}_Paste.gbr"
            src = plots / f"{board_copy.stem}-{name}"
            if not _paste_output(src, attr):
                raise ValueError(f"Не подтверждён Gerber X2 {name}")
            src.rename(work / name)
            paste.append(name)

        if diagnostic:
            check("drc", board_copy, drc, more=True)
            if sch_copy:
                check("erc", sch_copy, ["sch", "erc"], more=True)

        input_sha256 = dict(pcb=board_inputs.verify(), sch=sch_inputs.verify() if sch_inputs else {})

        # Publish only verified outputs. An existing output directory is never reused.
        dest.mkdir(parents=True, exist_ok=False)
        for name in [x for x in names.values() if x] + paste:
            with (work / name).open("rb") as inp, (dest / name).open("xb") as out:
                shutil.copyfileobj(inp, out)
    return dict({key: dest / name if name else None for key, name in names.items()},
                paste=[dest / name for name in paste], version=version, limitations=limits,
                parity=parity, refill="--refill-zones" in drc, input_sha256=input_sha256)
