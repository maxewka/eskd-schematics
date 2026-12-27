"""Опись корней KiCad, штампов и соседних файлов. Только чтение, вывод JSON."""
import argparse
from collections import Counter, defaultdict, deque
import json
from pathlib import Path, PurePosixPath
import stat
import sys

from inventory import children, parse, property_pair


SCH, PCB, PRO = ".kicad_sch", ".kicad_pcb", ".kicad_pro"
TABLES = {".csv", ".tsv", ".ods", ".xls", ".xlsx", ".xlsm"}
SKIP = {".git", ".hg", ".svn", ".venv", "__pycache__", "node_modules"}


def kind(path):
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    if stat.S_ISREG(info.st_mode):
        return "file"
    return "link" if stat.S_ISLNK(info.st_mode) else "special"


def index(base, issues):
    """Only indexed regular files are opened. Sheetfile never becomes an OS path."""
    files, dirs = {}, {PurePosixPath(".")}
    todo = [base]
    while todo:
        folder = todo.pop()
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name)
        except OSError:
            issues.append(dict(code="unreadable", file=folder.relative_to(base).as_posix()))
            continue
        for path in entries:
            if path.name in SKIP:
                continue
            name = path.relative_to(base).as_posix()
            try:
                mode = kind(path)
            except OSError:
                mode = "unreadable"
            if mode == "dir":
                dirs.add(PurePosixPath(name))
                todo.append(path)
            elif mode != "file":
                issues.append(dict(code=mode, file=name))
            elif path.suffix.casefold() in TABLES | {SCH, PCB, PRO}:
                files[name] = path
    return files, dirs


def target(parent, ref, dirs):
    if not ref or ref.startswith(("/", "~")) or any(c in ref for c in ":\\$%\0"):
        raise ValueError("external")
    folder = PurePosixPath(parent).parent
    *parts, filename = ref.split("/")
    for part in parts:
        if part == "..":
            if not folder.parts:
                raise ValueError("external")
            folder = folder.parent
        else:
            folder /= part
            if folder not in dirs:  # Includes missing/../ and symlink/../
                raise ValueError("missing")
    if not filename.casefold().endswith(SCH):
        raise ValueError("unsupported")
    return (folder / filename).as_posix()


class CheckedInput:
    """Guard inventory.parse against silently dropped unmatched quotes, in the same read."""
    def __init__(self, path):
        self.path = path

    def read_text(self, encoding):
        text = self.path.read_text(encoding=encoding)
        if text.replace("\\\\", "").replace('\\"', "").count('"') % 2:
            raise ValueError("unbalanced quotes")
        return text


def scalar(node, key):
    rows = children(node, key)
    if not rows:
        return ""
    if len(rows) != 1 or len(rows[0]) != 2 or not isinstance(rows[0][1], str):
        raise ValueError("ambiguous field")
    return rows[0][1]


def stamp(doc):
    blocks = children(doc, "title_block")
    if len(blocks) > 1:
        raise ValueError("ambiguous title block")
    block = blocks[0] if blocks else []
    fields = {key: scalar(block, key) for key in ("title", "rev", "date")}
    comments = children(block, "comment")
    if any(len(c) != 3 or not all(isinstance(s, str) for s in c[1:]) for c in comments):
        raise ValueError("invalid title comment")
    fields["comments"] = [c[1:] for c in comments]
    return fields


def links(name, doc, files, dirs, issues):
    seen = set()
    for number, sheet in enumerate(children(doc, "sheet"), 1):
        where = dict(file=name, sheet=number)
        try:
            uid = scalar(sheet, "uuid")
            pairs = map(property_pair, children(sheet, "property"))
            ref, = (value for key, value in pairs if key.casefold() == "sheetfile")
        except ValueError:
            issues.append(dict(code="invalid_sheet", **where))
            continue
        if not uid or uid in seen:
            issues.append(dict(code="instance_uuid", **where))
        seen.add(uid)
        try:
            child = target(name, ref, dirs)
        except ValueError as exc:
            issues.append(dict(code=str(exc), **where))
            continue
        if child not in files:
            issues.append(dict(code="missing", target=child, **where))
            continue
        yield dict(file=child, uuid=uid)


def candidates(sheets, issues):
    """Process each edge once, including repeats. Cycles can be disjoint from all roots."""
    incoming = Counter(e["file"] for doc in sheets.values() if doc for e in doc["links"])
    ready = deque(name for name in sheets if not incoming[name])
    origins = defaultdict(set)
    roots = []
    while ready:
        name = ready.popleft()
        doc = sheets[name]
        if not doc:
            continue
        bases = origins[name]
        if not bases:
            roots.append(name)
            bases.add(PurePosixPath(name).parent)
        for edge in doc["links"]:
            child = edge["file"]
            allowed = {base for base in bases if PurePosixPath(child).is_relative_to(base)}
            if allowed != bases:
                issues.append(dict(code="outside_root", file=name, target=child))
            origins[child].update(allowed)
            incoming[child] -= 1
            if not incoming[child]:
                ready.append(child)
    blocked = sorted(name for name, count in incoming.items() if count)
    if blocked:
        issues.append(dict(code="cycle_or_downstream", files=blocked))
    return sorted(roots)


def scan(directory):
    base = Path(directory).absolute()
    if any(kind(p) != "dir" for p in [*reversed(base.parents), base]):
        raise ValueError("Требуется обычный каталог без символических ссылок")
    sheets, boards, projects, tables = {}, {}, [], []
    issues, review = [], []
    files, dirs = index(base, issues)
    uuids = defaultdict(list)
    for name, path in sorted(files.items()):
        ext = path.suffix.casefold()
        if ext == PRO:
            projects.append(name)
        elif ext in TABLES:
            tables.append(name)
        else:
            items = sheets if ext == SCH else boards
            try:
                doc = parse(CheckedInput(path), ext[1:])
                entry = stamp(doc)
                if ext == SCH:
                    uid = scalar(doc, "uuid")
                    entry.update(uuid=uid, links=list(links(name, doc, files, dirs, issues)))
                    if uid:
                        uuids[uid].append(name)
                    else:
                        review.append(dict(code="missing_uuid", file=name))
                items[name] = entry
            except (OSError, ValueError, RecursionError):
                items[name] = None
                issues.append(dict(code="unreadable", file=name))
    roots = candidates(sheets, issues)
    if not roots:
        issues.append(dict(code="no_roots"))
    for paths in uuids.values():
        if len(paths) > 1:
            review.append(dict(code="same_uuid", files=paths))
    stems = defaultdict(list)
    for root in roots:
        stems[PurePosixPath(root).with_suffix("")].append(root)
    for name in roots + list(boards):
        entry = sheets.get(name) or boards.get(name)
        if not entry:
            continue
        rev = entry["rev"].strip()
        if not rev or "$" in rev:
            review.append(dict(code="check_revision", file=name))
        elif name in boards:
            for root in stems.get(PurePosixPath(name).with_suffix(""), []):
                other = sheets[root]["rev"].strip()
                if other and "$" not in other and other != rev:
                    review.append(dict(code="namesake_revision_differs", files=[root, name]))
    # A live root may still reference an autosave or an archived child.
    for name in [*sheets, *boards]:
        path = PurePosixPath(name.casefold())
        if path.name.startswith(("_autosave-", "~")) or any(
                d in {"backup", "backups", "архив"} or d.endswith("-backups") for d in path.parts[:-1]):
            review.append(dict(code="possible_backup", file=name))
    for name in projects:
        if PurePosixPath(name).with_suffix("") not in stems:
            review.append(dict(code="no_matching_root", file=name))
    return dict(roots=roots, incomplete=bool(issues), issues=issues, review=review,
                sheets=sheets, projects=projects, boards=boards, tables=tables)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    try:
        result = scan(parser.parse_args(argv).directory)
    except (OSError, ValueError) as exc:
        print(f"Опись KiCad · {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["incomplete"] or len(result["roots"]) != 1 or bool(result["review"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
