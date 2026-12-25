"""Standard OSIFont locations shared by diagnostics and renderers."""
import os
from pathlib import Path


def windows_fonts():
    """Only absolute font directories, never a relative path under the project."""
    root = os.environ.get("WINDIR") or "C:/Windows"
    if Path(root).is_absolute():
        yield Path(root) / "Fonts"
    local = os.environ.get("LOCALAPPDATA")
    if local and Path(local).is_absolute():
        yield Path(local) / "Microsoft/Windows/Fonts"


def osifont_paths(*, italic=True):
    filename = "osifont-italic.ttf" if italic else "osifont.ttf"
    folders = (
        Path("/usr/share/fonts/truetype/osifont"),
        Path("/usr/share/freecad/Mod/TechDraw/Resources/fonts"),
        Path.home() / ".local/share/fonts",
        *windows_fonts(),
        Path.home() / "Library/Fonts",
        Path("/Library/Fonts"),
    )
    return tuple(folder / filename for folder in folders if folder.is_absolute())


def drawing_font(explicit=None):
    """CLI default for printed KD. Never silently replace a broken local setting."""
    if explicit is not None:
        return explicit
    setting = os.environ.get("ESKD_GOST_FONT")
    path = Path(setting).expanduser() if setting else Path.home()/".config/eskd-schematics/GOST.ttf"
    if not setting and not path.exists() and not path.is_symlink():
        return None  # legacy renderer for unconfigured draft/test environments
    if not path.is_absolute() or not path.is_file():
        raise ValueError(f"Проверь путь к чертёжному шрифту ГОСТ {path}")
    return path
