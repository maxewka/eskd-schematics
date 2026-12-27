"""Общий выпуск однолистовых Э1 и Э2 с редактируемым оригиналом Circuit."""
from pathlib import Path
from tempfile import TemporaryDirectory

from drawing_print import check_print, print_settings
from pe3pdf import Lettering


class DiagramOutput:
    def __init__(self, svg, pdf, font, draft_osifont, print_svg):
        if svg.suffix.lower() != ".svg" or (pdf and pdf.suffix.lower() != ".pdf"):
            raise ValueError("Ожидаются расширения .svg и .pdf")
        self.svg, self.pdf = svg, pdf
        self.print_svg = svg.with_name(svg.stem+"-print.svg") if print_svg else None
        for path in (svg, pdf, self.print_svg):
            if path is None:
                continue
            if path.exists() or path.is_symlink():
                raise FileExistsError(path)
            if not path.parent.is_dir():
                raise FileNotFoundError(path.parent)
        self.path, self.settings = print_settings(font, draft_osifont)
        self.font = Lettering(self.path)

    def verify(self, pdf, fmt, version, labels):
        import pymupdf as fitz
        from pdfcheck import inspect, check_frame, read_version

        with fitz.open(pdf) as doc:
            if len(doc) != 1:
                raise ValueError("Требуется один лист")
            check_print(doc, self.path, self.settings)
            page = doc[0]
            issues = inspect(page, fmt)[2]
            # PDF checker identifies the common drawing title block by E3.
            issues += check_frame(page, "E3", electronic=version is not None)
            if read_version(page, "E3") != (version or ""):
                issues.append("версия ДЭ")
            text = page.get_text()
            issues.extend(f"нет надписи {label!r}" for label in labels if label not in text)
            if issues:
                raise ValueError("Проверь PDF. " + " / ".join(issues))

    def publish(self, sheet, version, labels):
        from printfont import _prepare, render

        with TemporaryDirectory() as work:
            svg = Path(work)/"sheet.svg"
            sheet.write(svg)
            results = [(self.svg, svg)]
            if self.pdf:
                pdf = svg.with_suffix(".pdf")
                artwork = render(svg, pdf, self.path)
                self.verify(pdf, sheet.fmt, version, labels)
                results.append((self.pdf, pdf))
            elif self.print_svg:
                artwork = Path(work)/"sheet-print.svg"
                _prepare(svg, artwork, self.path)
            if self.print_svg:
                results.append((self.print_svg, artwork))
            for destination, source in results:
                with destination.open("xb") as stream:
                    stream.write(source.read_bytes())
