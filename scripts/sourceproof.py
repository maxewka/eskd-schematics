"""Recheck a KiCad draft against the explicitly chosen workspace, offline.

Only digests from the original audit, fixed names and validated relative names
are used. No discovery outside that directory and no links in manifest paths.
"""
import json
import ntpath
from pathlib import Path, PurePosixPath, PureWindowsPath
import re

import inventory
import projectpick
from ensure_gost import ensure
from issuecad import AUTO_PROFILES as AUTO, digest, SYMBOL_LIBRARY_SUFFIXES
from projectpick import kind


INPUTS = {"board", "bom", "grounds", "contacts", "title", "stamp", "mapping", "pe3", "frame"}
SIDE = {"board_kicad_pro": ".kicad_pro", "board_kicad_dru": ".kicad_dru"}
TEMPLATES = {"eskd-e3.kicad_wks", "eskd-e3-electronic.kicad_wks"}


def _revision(path):
    """Detect ordinary editor saves and file replacements during verification."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


class SourceWatch:
    """Keep local paths out of the report. This does not lock the working tree."""
    def __init__(self):
        self.observed = []

    def confirm(self, outcome):
        # Report every change in a single save, including several child files.
        eligible = [entry for entry in self.observed if entry[0]["ok"]]
        for result, key, path, original in eligible:
            if _revision(path) == original:
                continue
            if original is None:
                result["added"].append(key)
            else:
                result["changed"].append(key)
                result["matched"] -= 1
                if key.startswith("sch/"):
                    result["hierarchy"] = False
            result["bindings"].append(f"{key} · вход изменился во время проверки")
            result["ok"] = outcome["ok"] = False


def _reserved(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    if hasattr(PureWindowsPath, "is_reserved"):
        return PureWindowsPath(part).is_reserved()
    # PureWindowsPath.is_reserved is scheduled to disappear on POSIX too.
    return bool(re.fullmatch(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])",
                             part.partition(".")[0].rstrip(" "), re.IGNORECASE))


def _local(base, name, *, directory=False):
    """Reject ambiguous separators, drive letters, special files and reparse points."""
    if (not isinstance(name, str) or "\\" in name or ":" in name or "\x00" in name
            or PureWindowsPath(name).anchor or any(
                p in ("", ".", "..") or p.endswith((" ", ".")) or _reserved(p)
                for p in name.split("/"))):
        raise ValueError(f"Недопустимый путь в ведомости · {name!r}")
    path = base
    pieces = name.split("/")
    for i, part in enumerate(pieces):
        path = path / part
        try:
            actual = kind(path)
        except FileNotFoundError:
            return base / name
        if actual != ("file" if not directory and i == len(pieces)-1 else "dir"):
            raise ValueError(f"Ссылка или неподходящий тип файла · {name}")
    return path


def _explicit(path):
    path = Path(path).expanduser().absolute()
    if kind(path) != "file":
        raise ValueError(f"Выбери обычный файл без ссылки · {path.name}")
    return path.resolve(strict=True)


class _Folders:
    """Look up only directories referenced by a path. Never scan the project tree."""
    def __init__(self, base):
        self.base = base
        self.seen = {PurePosixPath("."): True}

    def __contains__(self, path):
        if path not in self.seen:
            self.seen[path] = _local(self.base, path.as_posix(), directory=True).is_dir()
        return self.seen[path]


def _records(files, locations, baseline):
    allowed = {"sch", "lib", "pro", "frame"}
    if not baseline:
        allowed |= INPUTS | set(SIDE) | {"font", "template"}
    if (not isinstance(files, dict) or not files or not isinstance(locations, dict)
            or locations.keys() - files.keys()):
        raise ValueError("Неполная ведомость исходников")
    single = {}
    for key, stamp in files.items():
        role, _, name = key.partition("/")
        if (role not in allowed or not name or not isinstance(stamp, str)
                or not re.fullmatch("[0-9a-f]{64}", stamp)):
            raise ValueError(f"Неверная запись об источнике · {key}")
        if role not in {"sch", "lib"}:
            if "/" in name or "\\" in name or role in single:
                raise ValueError(f"Неоднозначная роль источника · {key}")
            single[role] = name
        if key in locations and role not in INPUTS | set(SIDE):
            raise ValueError(f"Недопустимая подстановка пути · {key}")
    return single


def _hierarchy(root, paths, sheets):
    """Rebind each Sheetfile without using its string as a filesystem path.

    All files here already match their recorded digests. A moved project can
    contain those very bytes and still use an old copy outside the new tree.
    """
    files = {k[4:]:p for k,p in paths.items() if k.startswith("sch/")}
    dirs = _Folders(root.parent)
    issues, links = [], {}
    root_id = ""
    for name,path in files.items():
        doc = inventory.parse(path)
        if name == root.name:
            root_id = inventory.field(doc, "uuid")
        links[name] = {row["uuid"]:row["file"] for row in
                       projectpick.links(name, doc, files, dirs, issues)}
    problems = [f"sch/{r['file']} · Sheetfile {r['sheet']} · {r['code']}" for r in issues]
    if problems:
        return problems
    if not root_id:
        return ["У корневого листа нет UUID"]
    # Compare one edge per recorded parent and child. Do not unfold an
    # arbitrary graph or follow paths from a report beyond its recorded set.
    reachable, pending = set(), [root.name]
    while pending:
        name = pending.pop()
        if name not in reachable:
            reachable.add(name)
            pending.extend(links[name].values())
    if reachable != set(files):
        problems.append("Ведомость файлов расходится с деревом Sheetfile")
    if sheets is not None:
        observed = {row["path"]:row["file"] for row in sheets}
        expected = {"/"+root_id:root.name}
        for path,name in observed.items():
            for uid,child in links.get(name,{}).items():
                expected[path+"/"+uid] = child
        if expected != observed or len(observed) != len(sheets):
            problems.append("Расходятся пути экземпляров листов и привязка файлов")
    return problems


def _declared(base, raw):
    """Confine a library or worksheet reference to the selected directory."""
    project = "$"+"{KIPRJMOD}/"
    if not isinstance(raw,str) or not raw:
        return None
    if raw.startswith(project):
        raw = raw[len(project):]
    if any(c in raw for c in "$%"):
        return None
    path = Path(raw)
    if path.is_absolute():
        if not path.is_relative_to(base):
            return None
        raw = path.relative_to(base).as_posix()
    elif PureWindowsPath(raw).anchor:
        return None
    # A missing or linked intermediary must not disappear under normalization.
    cursor = PurePosixPath(".")
    dirs = _Folders(base)
    for part in PurePosixPath(raw).parts:
        if part == "..":
            if not cursor.parts or cursor not in dirs:
                return None
            cursor = cursor.parent
        else:
            cursor /= part
    return _local(base, cursor.as_posix())


def _dependencies(root, paths, verified, override, result):
    """Re-read *verified* local tables. A new dependency must not go unnoticed."""
    base = root.parent
    table = "lib/sym-lib-table"
    project = "pro/"+root.with_suffix(".kicad_pro").name
    declared = set()
    if table in verified:
        doc = inventory.parse(paths[table], "sym_lib_table")
        for i,node in enumerate(inventory.children(doc,"lib"),1):
            raw = inventory.field(node,"uri")
            if not raw or Path(raw).suffix.casefold() not in SYMBOL_LIBRARY_SUFFIXES:
                result["bindings"].append(f"sym-lib-table · библиотека {i} неподдерживаемого типа")
                continue
            lib = _declared(base,raw)
            if lib is None:
                result["bindings"].append(f"sym-lib-table · библиотека {i} вне локальной сверки")
                continue
            key = "lib/"+lib.relative_to(base).as_posix()
            declared.add(key)
            if key not in paths:
                result["added" if lib.is_file() else "missing"].append(key)
        if any(k.startswith("lib/") and k!=table and k not in declared for k in paths):
            result["bindings"].append("Библиотека из ведомости не связана с sym-lib-table")
    if project in verified and not override:
        cfg = json.loads(paths[project].read_text(encoding="utf-8-sig"))
        raw = cfg.get("schematic",{}).get("page_layout_descr_file")
        if raw:
            frame = _declared(base,raw)
            saved = [p for k,p in paths.items() if k.startswith("frame/")]
            if frame is None:
                # Only a path deliberately supplied by the operator may bind
                # an external frame. Do not read any path obtained from JSON.
                if not (saved and saved[0] and Path(raw) == saved[0]):
                    result["bindings"].append("Бланк проекта вне локальной сверки")
            elif not saved:
                result["added" if frame.is_file() else "missing"].append("frame/"+frame.name)
            elif saved[0] != frame:
                result["bindings"].append("Путь к бланку не совпадает с настройкой проекта")


def _check(root, files, locations, supplied, font=None, *, baseline=False, sheets=None, override=False,
           profile_overrides=None, watch=None):
    root = _explicit(root)
    base = root.parent
    if root.suffix.lower() != ".kicad_sch" or "sch/"+root.name not in files:
        raise ValueError("Сверь имя корневого файла KiCad")
    single = _records(files, locations, baseline)
    if supplied.keys() - single.keys():
        raise ValueError("Выбран входной файл, который не использовался при выпуске")
    paths = {}
    added = []
    absent = {}
    def extra(key, path):
        if path.is_file():
            added.append(key)
        else:
            absent[key] = path
    for key in sorted(files):
        role, _, name = key.partition("/")
        if role == "font":
            try:
                # The operator's font or verified per-user cache can be a symlink.
                # No part of this path is taken from the draft.
                paths[key] = _explicit(Path(font).expanduser().resolve(strict=True)) if font else ensure(offline=True)
            except FileNotFoundError:
                paths[key] = None
        elif role == "template":
            if name not in TEMPLATES:
                raise ValueError("Неизвестный шаблон навыка")
            paths[key] = _local(Path(__file__).resolve().parents[1]/"assets", name)
        elif role in {"sch", "lib", "pro"}:
            paths[key] = _local(base, name)
        elif role in SIDE:
            continue
        else:
            rel = locations.get(key)
            if rel is not None and (not isinstance(rel, str) or rel.split("/")[-1] != name):
                raise ValueError(f"Имя не соответствует пути · {key}")
            # Never guess an external path from its basename, including older manifests.
            paths[key] = _local(base, rel) if rel is not None else None
            if role in supplied:
                chosen = _explicit(supplied[role])
                if chosen.name != name:
                    raise ValueError(f"Для роли {role} ожидалось имя {name}")
                if paths[key] is not None and paths[key] != chosen:
                    raise ValueError(f"Подмена локального пути недопустима · {key}")
                paths[key] = chosen
    if "board" in single:
        board = paths["board/"+single["board"]]
        for role, ext in SIDE.items():
            filename = Path(single["board"]).with_suffix(ext).name
            if role in single:
                if single[role] != filename:
                    raise ValueError("Настройки относятся к другой плате")
                paths[role+"/"+filename] = _local(board.parent, filename) if board else None
            elif board:
                extra(role+"/"+filename, _local(board.parent, filename))
    elif SIDE.keys() & single.keys():
        raise ValueError("В ведомости есть настройки без платы")

    candidates = {"lib": "sym-lib-table", "pro": root.with_suffix(".kicad_pro").name}
    if not baseline:
        if profile_overrides is not None:
            if (not isinstance(profile_overrides, list)
                    or any(not isinstance(r,str) or r not in AUTO or r not in single
                           for r in profile_overrides)
                    or len(set(profile_overrides)) != len(profile_overrides)):
                raise ValueError("Неверный список явно заданных профилей")
        for role, name in AUTO.items():
            if role in (profile_overrides or []):
                continue
            if role not in single:
                candidates[role] = name
                continue
            # Early manifests stored only the resolved target, e.g. a/foo.csv.
            # Looking up that file alone misses a re-pointed automatic profile.
            if profile_overrides is None and (role in supplied or single[role] != name):
                continue
            auto = _local(base, name)
            if single[role] != name or paths[role+"/"+name] != auto:
                raise ValueError(f"Сверь привязку {name} у корневой схемы и явный выбор --{role}")
    for role, name in candidates.items():
        key = role+"/"+name
        if role not in single and key not in files:
            extra(key, _local(base, name))

    result = dict(expected=len(files), matched=0, changed=[], missing=[], need_input=[], added=added,
                  bindings=[], hierarchy=False)
    verified = set()
    if watch is not None:
        watch.observed.extend((result,k,p,None) for k,p in absent.items())
    for key, path in paths.items():
        if watch is not None and path is not None:
            watch.observed.append((result,key,path,_revision(path)))
        if path is None:
            result["need_input"].append(key)
        elif not path.is_file():
            result["missing"].append(key)
        elif digest(path) != files[key]:
            result["changed"].append(key)
        else:
            result["matched"] += 1
            verified.add(key)
    if all(key in verified for key in files if key.startswith("sch/")):
        problems = _hierarchy(root, paths, sheets)
        result["bindings"].extend(problems)
        result["hierarchy"] = not problems
    _dependencies(root, paths, verified, override, result)
    result["ok"] = (result["matched"] == result["expected"] and result["hierarchy"]
                    and not result["bindings"] and not result["missing"] and not result["added"])
    return result


def compare(folder, report, root, *, inputs=(), font=None, baseline=None, watch=None):
    """Use only with verifyissue.manifest(). A match does not establish approval."""
    import verifyissue
    watch = watch or SourceWatch()
    inputs_by_role = {}
    for item in inputs:
        role, sep, path = item.partition("=")
        if role not in INPUTS | {"base_frame"} or not sep or not path or role in inputs_by_role:
            raise ValueError("Задай --input один раз для каждой роли, например --input bom=order.csv")
        inputs_by_role[role] = path
    old_frame = inputs_by_role.pop("base_frame", None)
    audit = verifyissue.checked_json(folder, report, "Audit/audit.json")
    if Path(root).name != audit["sheets"][0]["file"]:
        raise ValueError("Выбран другой корневой лист")
    if report.get("schema")==2:
        roles = {key.partition("/")[0] for key in report["sources"]}
        required = {"font"}
        if report.get("fixed_frame"):
            required.update(("title","template"))
        if report.get("frame_override"):
            required.add("frame")
        if not required <= roles:
            raise ValueError("Нет обязательных исходников · "+", ".join(sorted(required-roles)))
    for role in ("board", "bom"):
        item = audit.get(role)
        if item and (not item.get("sha256") or
                     report["sources"].get(role+"/"+item["file"]) != item["sha256"]):
            raise ValueError(f"Нет согласованной привязки {role} к источнику")
    main = _check(root, report["sources"], report.get("source_locations", {}), inputs_by_role, font,
                  sheets=audit["sheets"],override=report.get("frame_override", False),
                  profile_overrides=report.get("profile_overrides"),watch=watch)
    outcome = {"current": main, "ok": main["ok"]}
    old = verifyissue.checked_json(folder, report, "CAD.json").get("comparison")
    if old is not None:
        if not old.get("base_files"):
            raise ValueError("Нет ведомости исходников эталона")
        if baseline is None:
            outcome.update(ok=False, baseline={"ok": False, "need_input": ["--baseline"]})
        else:
            if not old.get("base_root"):
                raise ValueError("В старом комплекте не зафиксирован корневой лист эталона. Повтори сборку")
            if Path(baseline).samefile(root) or old["base_root"] != Path(baseline).name:
                raise ValueError("Проверь, что эталон и корень рабочей копии выбраны верно")
            outcome["baseline"] = _check(baseline, old["base_files"], old.get("base_locations", {}),
                                         {"frame": old_frame} if old_frame else {}, baseline=True,watch=watch)
            outcome["ok"] &= outcome["baseline"]["ok"]
    if (baseline and old is None) or (old_frame and not baseline):
        raise ValueError("Сверь наличие --baseline при проверке и при выпуске")
    watch.confirm(outcome)
    return outcome
