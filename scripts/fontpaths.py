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
