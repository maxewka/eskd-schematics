"""Check an explicit document plan against delivered files, per variant and revision."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path


def load(path, delivery):
    names = ['Изделие','Исполнение','Вид','Обозначение','Версия']
    if delivery:
        names += ['Файл']
    data = {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader,None) != names:
            raise ValueError(f'{path.name} — нужны графы {names}')
        for i,row in enumerate(reader,2):
            if len(row) != len(names) or not all(v.strip()==v and v for v in row):
                raise ValueError(f'{path.name} — строка {i}')
            key = tuple(row[:4])
            if key in data:
                raise ValueError(f'{path.name} — повтор {key}')
            data[key] = row[4:]
    return data


def check(plan, actual):
    expected, given = load(plan,False), load(actual,True)
    if not expected:
        raise ValueError('Пустой план. Сначала установи состав по ТЗ.')
    root = actual.resolve().parent
    issues, hashes, used, versions = [], {}, {}, {}
    for key in sorted(expected.keys() | given.keys()):
        label = ' / '.join(key)
        if key not in given:
            issues.append('Отсутствует '+label)
            continue
        version, filename = given[key]
        if key not in expected:
            issues.append('Вне плана '+label)
        elif version != expected[key][0]:
            issues.append(f'{label} — ожидается версия {expected[key][0]}, получена {version}')
        path = (root/filename).resolve()
        if Path(filename).is_absolute() or not path.is_relative_to(root):
            raise ValueError('Нужен относительный путь внутри комплекта')
        if not path.is_file() or not path.stat().st_size:
            issues.append('Нет непустого файла '+filename)
            continue
        digest = sha256(path.read_bytes()).hexdigest()
        hashes[filename] = digest
        identity = (key[2],key[3],version)
        if used.setdefault(path,identity) != identity:
            issues.append('Один файл имеет разные реквизиты '+filename)
        if versions.setdefault(identity,digest) != digest:
            issues.append('Разные байты одного обозначения и версии '+label)
    return dict(basis='ТЗ и ведомость, ГОСТ Р 2.102-2023 п. 5.10. Содержание и подписи не проверены.',
                expected=len(expected), delivered=len(given), issues=issues, sha256=hashes)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('plan',type=Path)
    cli.add_argument('delivery',type=Path)
    args = cli.parse_args()
    try:
        result = check(args.plan,args.delivery)
    except (OSError,ValueError,csv.Error) as e:
        cli.error(str(e))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(int(bool(result['issues'])))
