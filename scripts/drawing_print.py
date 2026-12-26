"""Общий выбор, экспорт и контроль чертёжного шрифта для печатных листов."""
from hashlib import sha256
from pathlib import Path
from warnings import warn

from circuit import Circuit
from fontpaths import drawing_font, osifont_paths


def centred_span(font, text, height):
    """Ширина поля вокруг середины набора с учётом свеса наклонных букв."""
    left, _, right, _ = font.bounds(text, height)
    advance = sum(font.glyph[ch][0] for ch in text) * height / font.cap
    return max(advance-2*left, 2*right-advance)


def text_size(font, text, width, heights=(3.5, 2.5)):
    if not text.strip() or any(ord(c) < 32 for c in text) or '  ' in text:
        raise ValueError(f"Проверь пробелы, управляющие символы или пустое поле {text!r}")
    for h in heights:
        if centred_span(font, text, h) <= width:
            return h
    raise ValueError(f"Не помещается в {width} мм поле {text!r}")


class PrintCircuit(Circuit):
    """Тот же профиль SVG с подбором высоты реквизитов по шрифту печати."""

    def __init__(self, fmt, font):
        super().__init__(fmt)
        self.font = font

    def fit(self, text, available, normal):
        # Frame fields must fit the selected print face.
        heights = (5, 3.5, 2.5) if normal >= 5 else (3.5, 2.5)
        return text_size(self.font, text, available, heights)


def print_settings(font_path=None, draft_osifont=False):
    """Установленная OSIFont нужна только в явно выбранном черновом режиме."""
    from ensure_gost import DIGEST
    from fontTools.ttLib import TTFont, TTLibError
    from gostcheck import verify_metrics
    from printfont import describe

    if draft_osifont:
        if font_path is not None:
            raise ValueError("Укажи либо --font, либо --draft-osifont")
        path = next((p for p in osifont_paths() if p.is_file()), None)
        if path is None:
            raise ValueError("Для черновика требуется osifont-italic.ttf")
    else:
        path = Path(drawing_font(font_path))
    checksum = sha256(path.read_bytes()).hexdigest()
    try:
        info = describe(path)
        with TTFont(path) as face:
            if "fvar" in face or ("OS/2" in face and face["OS/2"].fsType & 0x302):
                raise ValueError("Требуется статический TTF с разрешённым встраиванием")
            cap = face["glyf"][face.getBestCmap()[ord("Н")]]
            if not info["postscript"] or not cap.numberOfContours or cap.yMax <= cap.yMin:
                raise ValueError("Шрифт без имени PostScript или контура Н")
            info["cap_ratio"] = (cap.yMax-cap.yMin)/face["head"].unitsPerEm
    except (TTLibError, KeyError, ZeroDivisionError, AttributeError) as exc:
        raise ValueError("Требуется контурный TTF с кириллицей") from exc
    if not draft_osifont:
        verify_metrics(info)
    settings = dict(print_font=info, print_font_sha256=checksum, draft_osifont=draft_osifont)
    if draft_osifont:
        settings["print_font_warning"] = "OSIFont предназначен только для черновика."
    elif checksum != DIGEST:
        settings["print_font_warning"] = (
            f'Проектный шрифт {info["postscript"]}. До выпуска вручную проверь '
            'начертание и размерный ряд по ГОСТ 2.304-81.')
    if "print_font_warning" in settings:
        warn(settings["print_font_warning"], UserWarning)
    return path, settings


def print_arguments(cli, *, svg=True):
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--font", type=Path, dest="font_path", help="Проектный чертёжный TTF вместо GOST")
    mode.add_argument("--draft-osifont", action="store_true", help="Только черновик с OSIFont")
    if svg:
        cli.add_argument("--print-svg", action="store_true", help="Оставить рядом с исходником печатный SVG")


def render_sheet(source, destination, font_path, keep_svg):
    """Проверить все символы при экспорте и при необходимости сохранить печатный SVG."""
    from printfont import render

    artwork = render(source, destination, font_path)
    if not keep_svg:
        artwork.unlink()
    elif artwork != source.with_name(source.stem+"-print.svg"):
        artwork.rename(source.with_name(source.stem+"-print.svg"))


def check_print(doc, font_path, settings):
    """Проверка конечного документа после объединения листов и установки метаданных."""
    from gostcheck import heights, height_notes
    from printfont import check_face

    if sha256(font_path.read_bytes()).hexdigest() != settings["print_font_sha256"]:
        raise ValueError("Шрифт изменился во время сборки")
    face = settings["print_font"]
    check_face(doc, face["postscript"])
    for page in doc:
        records = heights(page, face["cap_ratio"])
        if not records:
            raise ValueError(f"Лист {page.number+1}. Отсутствует печатный текст")
        for warning in height_notes(records):
            raise ValueError(f"Лист {page.number+1}. {warning}")
