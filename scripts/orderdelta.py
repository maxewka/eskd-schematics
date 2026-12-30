"""Compare the two BOMs recorded in local audits, independently of the schematic."""
from collections import defaultdict
import re

import compare_xml
import partfields
import projectaudit


def read(report, audit):
    """Expand a recorded group without treating its quantity as per-position."""
    meta, table = audit.get('bom'), audit.get('bom_rows', {})
    sources = {k:v for k,v in report['sources'].items() if k.startswith('bom/')}
    if meta is None and not table and not sources:
        return None
    if (not isinstance(meta, dict) or not isinstance(table, dict)
            or not isinstance(meta.get('file'), str) or not isinstance(meta.get('sha256'), str)
            or not re.fullmatch('[0-9a-f]{64}', meta['sha256'])
            or sources != {'bom/' + meta['file']:meta['sha256']}):
        raise ValueError('Расходится источник BOM в аудите и описи выпуска')
    cols = meta.get('columns')
    if (not isinstance(cols, list) or not all(isinstance(k, str) for k in cols) or 'reference' not in cols
            or len(cols) != len(set(cols)) or set(cols) - projectaudit.ALIASES.keys()
            or any(type(meta.get(k)) is not bool for k in ('fitted','comment_mpn'))):
        raise ValueError('Неоднозначные графы или вид ведомости BOM')
    fields = sorted(set(cols) - {'reference'})
    lines = defaultdict(list)
    for ref, row in table.items():
        if (not re.fullmatch(r'[A-Za-z_]+[0-9]+', ref) or not isinstance(row, dict)
                or any(type(row.get(k)) is not int or row[k] < 1 for k in ('line','group_size'))
                or any(not isinstance(row.get(k), str) for k in fields if k != 'quantity')
                or 'quantity' in fields and (type(row.get('quantity')) is not int or row['quantity'] < 0)
                or 'dnp' in fields and row.get('dnp') not in ('yes','no','?')):
            raise ValueError(f'{ref}. Проверь запись заказа в Audit/audit.json')
        lines[row['line']].append(ref)
    for line, refs in lines.items():
        row = table[refs[0]]
        if row['group_size'] != len(refs) or any(row != table[r] for r in refs):
            raise ValueError(f'В строке BOM {line} расходятся состав или общие поля')
    per_ref = projectaudit.named_values(table)
    values, gaps = {}, []
    for ref, row in table.items():
        data = {field:row[field] for field in fields}
        if 'quantity' in fields:
            if row['quantity'] == row['group_size']:
                data['quantity'] = 1
            elif row['quantity'] != 0 or row.get('dnp') != 'yes':
                data['quantity'] = None
                gaps.append(f"{ref}. Сверь количество по строке BOM {row['line']}")
        if ref in per_ref:
            if len(per_ref[ref]) == 1:
                data['value'] = per_ref[ref][0]
            else:
                data['value'] = None
                gaps.append(f"{ref}. Неоднозначное значение в строке BOM {row['line']}")
        values[ref] = data
    return dict(meta=meta, values=values, gaps=gaps, lines={r:p['line'] for r,p in table.items()})


def compare(before, after):
    """Keep row provenance. Order-only changes do not assert rewiring or fitting."""
    result = dict(status='absent', added=[], missing=[], fields={}, gaps=[])
    if before is None or after is None:
        if before is not after:
            result['status'] = 'added' if before is None else 'removed'
        return result
    old, new = before['meta'], after['meta']
    result['same_file'] = old['sha256'] == new['sha256']
    gaps = result['gaps']
    for label, item in (('До', before),('После', after)):
        gaps.extend(label + ' · ' + msg for msg in item['gaps'])
    for key in ('fitted','comment_mpn'):
        if old[key] != new[key]:
            gaps.append(f'Различается способ чтения BOM ({key}). Сверь одинаковое исполнение')
    cols = set(old['columns']) & set(new['columns']) - {'reference'}
    missing = set(old['columns']) ^ set(new['columns'])
    result['unchecked_columns'] = sorted(missing)
    if missing:
        gaps.append('Графы есть только в одной BOM · ' + ', '.join(sorted(missing)))
    if not cols:
        gaps.append('У ведомостей нет общих граф с данными, кроме позиций')
    def comparable(order):
        return {r:{k:row[k] for k in sorted(cols)} for r,row in order['values'].items()}
    diff = compare_xml.part_review(comparable(before), comparable(after))
    for key, group in diff['fields'].items():
        for item in group['examples']:
            ref = item['ref']
            item.update(before_line=before['lines'][ref],after_line=after['lines'][ref])
            if key in partfields.FIELDS and re.fullmatch(r'[RCL][0-9]+', ref):
                item['relation'] = partfields.relation(
                    partfields.single_spec(ref,key,item['before']), partfields.single_spec(ref,key,item['after']))
    result.update(diff)
    result['status'] = 'unchecked' if gaps else 'changed' if any(diff.values()) else 'same'
    return result
