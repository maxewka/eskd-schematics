"""Сборка, упаковка и независимая проверка учебного комплекта по монтажу и кабелям."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from drawing_print import print_settings
from shopdata import digest, publish, require
import workshop_book as book
from workshop_index import render, GUIDE
from workshop_integrity import ALL, collect, evidence, inventory, obj, read, save_archive, sha
from workshop_profile import run


def validate(files):
    require(files.keys()==ALL,"Проверь состав альбома")
    saved=obj(files["manifest.json"])
    require(isinstance(saved,dict) and isinstance(saved.get("sha256"),dict),"Нет контрольных сумм")
    known=saved["sha256"]
    require(known.keys()==ALL-{"manifest.json"},"Проверь список файлов в manifest.json")
    for path in sorted(known):
        require(known[path]==sha(files[path]),"Изменён файл "+path)
    require(files["index.html"]==render() and files["README.txt"]==GUIDE,"Подмена указателя или памятки")
    proof=evidence(files)
    pages=book.check(files)
    require(saved==inventory(files,proof,pages),"Состав, контрольные суммы или сведения об альбоме расходятся")
    return saved


def assemble(inputs,font,settings):
    proof=evidence(inputs)
    require(proof["font_sha256"]==digest(font),"Собери оглавление тем же шрифтом, что и листы")
    files=dict(inputs)
    files["book.pdf"]=book.produce(files,font,settings)
    files["index.html"]=render()
    files["README.txt"]=GUIDE
    require(files.keys()==ALL-{"manifest.json"},"Проверь файлы после сборки")
    pages=book.check(files)
    result=inventory(files,proof,pages)
    files["manifest.json"]=(json.dumps(result,ensure_ascii=False,indent=2)+"\n").encode()
    return files


def build(dest,source=None,font_path=None):
    """The prebuilt path is the output of this version of selfcheck, not project data."""
    font,settings=print_settings(font_path)
    require(not dest.exists() and not dest.is_symlink(),"Выбери новый каталог для учебного комплекта")
    if source:
        require(source.is_dir() and not source.is_symlink(),"Нет каталога самопроверки")
    with TemporaryDirectory() as work:
        base=Path(work)
        if source:
            other=None
            if not (source/"shortage").exists():
                run(base,font,shortage_only=True)
                other=base
            inputs=collect(source,other)
        else:
            run(base,font)
            inputs=collect(base)
        files=assemble(inputs,font,settings)
    with publish(dest,{}, {}) as out:
        for name,value in files.items():
            f=out/name
            f.parent.mkdir(exist_ok=True,parents=True)
            f.write_bytes(value)
        result=validate(read(out))
    return result


def pack(root,dest):
    require(root.is_dir() and root.resolve() not in dest.resolve().parents and dest.suffix.lower()==".zip",
            "Для упаковки требуются каталог комплекта и отдельный новый ZIP вне этого каталога")
    files=read(root)
    report=validate(files)
    dest.parent.mkdir(parents=True,exist_ok=True)
    save_archive(dest,files)
    try:
        # Verify exact bytes after decompression, including the manifest.
        require(read(dest)==files,"Распакованные файлы разошлись с проверенным комплектом")
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("target",type=Path,help="Новый каталог при сборке, готовый комплект или ZIP при проверке")
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--collect",type=Path,help="Взять результаты самопроверки этой версии")
    mode.add_argument("--verify",action="store_true",help="Проверить структуру, хеши, ссылки и все листы")
    mode.add_argument("--pack",type=Path,metavar="ZIP",help="Проверить и записать новый ZIP вне исходного каталога")
    cli.add_argument("--font",type=Path,help="Тот же чертёжный TTF, с которым собраны примеры")
    args=cli.parse_args()
    try:
        require(not args.font or not (args.verify or args.pack),"Шрифт нужен только при сборке")
        if args.verify:
            result=validate(read(args.target))
        elif args.pack:
            result=pack(args.target,args.pack)
        else:
            result=build(args.target,args.collect,args.font)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,RuntimeError,OverflowError,
            BadZipFile,subprocess.SubprocessError) as err:
        print("Проверь учебный комплект. "+str(err),file=sys.stderr)
        return 2
    p,v=result["pages"],result["evidence"]
    print(f'Альбом · {p["links"]} документов · {p["total"]} стр. · {v["input_links"]} связей · '
          f'{len(v["missing"])} документов в ВЭ не предъявлены')
    return 0


if __name__=="__main__":
    raise SystemExit(main())
