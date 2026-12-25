"""Prepare the pinned drawing face in a per-user cache without changing OS settings."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen

URL = ("https://github.com/Metrolog/Font.GOST2.304-81/releases/download/"
       "v0.7.6/GOST2.304-81TypeA-Slanted.ttf")
SIZE = 124160
DIGEST = "e83689021a988a15736a70799aa166345499de548664079c58435d54d7cd973e"


def valid(data):
    return len(data) == SIZE and sha256(data).hexdigest() == DIGEST


def verify(path):
    if not path.is_file() or path.stat().st_size != SIZE or not valid(path.read_bytes()):
        raise ValueError(f"{path} не совпадает с GOST Type A Slanted 0.7.6. Файл сохранён без изменений")
    return path


def ensure(offline=False):
    setting = os.environ.get("ESKD_GOST_FONT")
    if setting:
        target = Path(setting).expanduser()
        if not target.is_absolute():
            raise ValueError("ESKD_GOST_FONT должен содержать абсолютный путь")
        return verify(target)
    target = Path.home()/".config/eskd-schematics/GOST.ttf"
    if target.exists() or target.is_symlink():
        return verify(target)
    if offline:
        raise FileNotFoundError(f"Нет проверенного шрифта в {target}")
    with urlopen(URL, timeout=30) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Требуется HTTPS")
        data = response.read(SIZE+1)
    if not valid(data):
        raise ValueError("Получен другой файл. Проверка размера или SHA-256 не пройдена")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Publish only a complete file. Never overwrite another installation.
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp)/"font.ttf"
        staged.write_bytes(data)
        try:
            os.link(staged, target)
        except FileExistsError:
            pass
    return verify(target)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Проверить или загрузить GOST 2.304-81 Type A Slanted 0.7.6")
    cli.add_argument("--offline", action="store_true", help="Только локальная проверка")
    try:
        print(ensure(cli.parse_args().offline))
    except (OSError, ValueError) as err:
        cli.error(f"{err}. Для автономной работы задай ESKD_GOST_FONT. Источник {URL}")
