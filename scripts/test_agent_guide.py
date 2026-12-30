"""Check the model-facing instructions without installing CAD or PDF tools."""
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import handbook
import norms


ROOT = handbook.ROOT
SKILL = (ROOT / 'SKILL.md').read_text(encoding='utf-8')


class AgentGuideTests(unittest.TestCase):
    def test_version_matches_entry_points_and_change_log(self):
        title=re.search(r'^# ЕСКД · Электроника · (\S+)$', SKILL, re.M)
        self.assertIsNotNone(title)
        version=title[1]
        self.assertRegex(version,r'^\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$')
        readme=(ROOT/'README.md').read_text(encoding='utf-8')
        changes=(ROOT/'CHANGELOG.md').read_text(encoding='utf-8')
        self.assertIn(f'Версия навыка — **{version}**',readme)
        self.assertEqual(re.search(r'^## (\S+)',changes,re.M)[1],version)
        if '-' not in version:
            self.assertIn(f'/releases/tag/v{version})',readme)

    def test_routes_bijective_and_in_order(self):
        routes = SKILL.split(handbook.MAP_START)[1].split(handbook.MAP_END)[0]
        body = SKILL.split(handbook.START)[1].split(handbook.END)[0]
        headings = re.findall(r'^## (\d\d .+)$', body, re.M)
        links = re.findall(r'\[([^]\n]+)\]\(#([^)]+)\)', routes)
        self.assertTrue(headings)
        self.assertEqual(headings, [title for title, _ in links])
        self.assertEqual(len(headings), len({slug for _, slug in links}))
        for label, slug in links:
            self.assertEqual(slug, re.sub(r'[^\w -]', '', label.lower()).replace(' ', '-'))

    def test_protect_user_edited_instructions(self):
        tagged = 'Before\n' + SKILL.replace(handbook.START, 'Keep this\n'+handbook.START) + 'After\n'
        self.assertEqual(handbook.sync(tagged), tagged)
        damaged = re.sub(r'^## 01 .+$', '## Stale', tagged, count=1, flags=re.M)
        self.assertNotEqual(damaged, tagged)
        self.assertEqual(handbook.sync(damaged), tagged)

    def test_reject_damaged_boundaries(self):
        markers = (handbook.MAP_START, handbook.MAP_END, handbook.START, handbook.END)
        for marker in markers:
            for replacement in ('', marker + marker):
                with self.subTest(marker=marker, replacement=replacement):
                    with self.assertRaises(ValueError):
                        handbook.sync(SKILL.replace(marker, replacement))
        for i in range(len(markers)-1):
            order = list(markers)
            order[i], order[i+1] = order[i+1], order[i]
            with self.assertRaises(ValueError):
                handbook.sync('\n'.join(order))

    def test_guide_references(self):
        # Inline paths and anchors are checked across the tree by test_reference.
        for key in re.findall(r'\]\[([^]\n]+)\]', SKILL):
            self.assertEqual(len(re.findall(r'^\['+re.escape(key)+r'\]: \S+', SKILL, re.M)), 1, key)

    def test_merge_ambiguity_and_local_links(self):
        with tempfile.TemporaryDirectory() as work, patch.object(handbook, 'REF', Path(work)):
            f = Path(work) / 'test.md'
            def read(body, links):
                f.write_text('## Topic\n'+body, encoding='utf-8')
                return handbook.section('test', 'Topic', links)
            refs = {}
            merged = read('[A](#anchor) [B](../examples/file) [C](chapter.md) [D][d]\n'
                          '### Anchor\nKeep\n## Other\nOmit\n[d]: https://example.org/a', refs)
            self.assertIn('(references/test.md#anchor)', merged)
            self.assertIn('(examples/file)', merged)
            self.assertIn('(references/chapter.md)', merged)
            self.assertIn('#### Anchor\nKeep', merged)
            self.assertNotIn('Omit', merged)
            self.assertEqual(refs, {'d':'https://example.org/a'})
            for body in ('[D][d]\n## Other\n[d]: https://example.org/b',
                         '[A][missing]', 'first\n## Topic\nsecond', '  \n## Other\nElse'):
                with self.subTest(body=body):
                    with self.assertRaises(ValueError):
                        read(body, refs)

    def test_exact_clause_lookup_for_every_card(self):
        _, cards = norms.database()
        for row in cards.values():
            source, clause = row["standard"], row["clause"]
            if clause.startswith(('табл.','поз.','прил.')):
                prefix = clause.replace('.', '. ', 1)
            else:
                prefix = 'п. ' + clause
            # A request for an entire table includes all of its numbered
            # rows. A parent position includes its lettered subpositions.
            exact = re.escape(clause)
            if clause.startswith("табл.") and ',' not in clause:
                exact += r'(?:, п\.\d+(?:\.\d+)*[а-я]?)?'
            elif clause.startswith(('табл.', 'поз.', 'прил.')) and clause[-1].isdigit():
                exact += '[а-я]?'
            for reference in (clause, prefix, f'{source}, {prefix}', f'{prefix} {source}', f'{source} {clause}'):
                with self.subTest(reference=reference):
                    results = norms.find(cards, reference)
                    expected = [item for item in cards.values() if re.fullmatch(exact, item["clause"]) and
                                (source not in reference or item["standard"] == source)]
                    self.assertIn(row, results)
                    self.assertEqual(results, expected)

    def test_lookup_distinguishes_references_and_mentions(self):
        _, cards = norms.database()
        def ids(query):
            return [r['id'] for r in norms.find(cards, query)]
        self.assertEqual(ids('ГОСТ 2.702–2011, п. 5.3.26.'), ['E-Multi'])
        self.assertEqual(ids('пункт 5.3.25 ГОСТ 2.702-2011'), ['E-Port'])
        self.assertEqual(ids('п.5.7.7'), ['P-Group'])
        self.assertEqual(ids('ГОСТ 2.721‑74, таблица 6б'),
                         ['E-Ground', 'U-Earth', 'U-Quiet', 'U-PE', 'U-Chassis', 'U-Equal'])
        self.assertFalse(ids('ГОСТ Р 2.702-2011, п. 5.3.26'))
        self.assertFalse(ids('ГОСТ 2.702-2010, п. 5.3.26'))
        self.assertFalse(ids('ГОСТ 2.701-2008, п. 5.3.26'))
        self.assertFalse(ids(''))
        self.assertEqual(ids('толщина связей')[0], 'S-Width')
        self.assertEqual(ids('E-Multi'), ['E-Multi'])
        self.assertEqual(ids('земля')[0], 'E-Ground')

    def test_lists_preserve_request_order_and_multiple_rules(self):
        _, cards = norms.database()
        def ids(q):
            return [r['id'] for r in norms.find(cards, q)]
        expected = ['E-Adjust','E-Choice','E-Sum','E-Inset','E-Block','E-Inner','E-Reuse','E-Mount']
        self.assertEqual(ids('ГОСТ 2.702-2011, пп. 5.3.27–5.3.30'),expected)
        self.assertEqual(ids('п. п. 5.3.27–29 и 5.3.30 ГОСТ 2.702–2011.'),expected)
        self.assertEqual(ids('пункты 5.3.30, 5.3.27, 5.3.30 ГОСТ 2.702-2011'),
                         ['E-Mount','E-Adjust','E-Choice'])
        self.assertEqual(ids('ГОСТ 2.701-2008, пп. 5.5.3, 5.5.4'),['S-Link','S-Break'])
        self.assertEqual(ids('ГОСТ 2.701-2008, п. 5.3.3'), ['S-Sheets'])
        self.assertEqual(ids('ГОСТ 2.702-2011, п. 5.3.3'), ['E-State'])
        self.assertFalse(ids('ГОСТ Р 2.702-2011, пп. 5.3.27–30'))

    def test_list_cli_never_silently_truncates(self):
        def call(q,*args):
            return subprocess.run([sys.executable,'-B',norms.__file__,q,'--json',*args],
                                  text=True,capture_output=True)
        q = 'ГОСТ 2.702-2011, пп. 5.3.27–5.3.30'
        full = call(q)
        self.assertEqual((full.returncode,len(json.loads(full.stdout)),full.stderr),(0,8,''))
        limited = call(q,'--limit','3')
        self.assertEqual((limited.returncode,len(json.loads(limited.stdout))),(1,3))
        self.assertIn('3 из 8',limited.stderr)
        partial = call(q+', 5.3.31')
        self.assertEqual((partial.returncode,len(json.loads(partial.stdout))),(1,8))
        self.assertIn('5.3.31',partial.stderr)

    def test_list_rejects_bad_bounds_and_mixed_documents(self):
        _,cards = norms.database()
        for expr in ('5.3.30–27','5.3.28–5.4.3','5.3.26–5.3.999999','5.3.1–101',
                     '5.3.28–','5.3.24, п. 5.3.28','5.3.28, ГОСТ 2.701-2008, п. 5.5.1'):
            with self.subTest(expr=expr),self.assertRaises(ValueError):
                norms.find(cards,'ГОСТ 2.702-2011, пп. '+expr)

    def test_tables_keep_columns(self):
        width = None
        for line_num, line in enumerate(SKILL.splitlines(), start=1):
            if not line.startswith('|'):
                width = None
                continue
            actual = len(re.findall(r'(?<!\\)\|', line))
            if width is None:
                width = actual
            self.assertEqual(actual, width, f'SKILL.md:{line_num}')

    def test_tool_recipes_stay_separate(self):
        # The entry point can verify standards and font identity without
        # prescribing document builders or report generation to every task.
        tools = set(re.findall(r'\bscripts/([\w.-]+\.py)\b', SKILL))
        self.assertFalse(tools - {'standardwatch.py', 'norms.py', 'ensure_gost.py'})
        self.assertIn('## Сначала определи результат', SKILL.split(handbook.MAP_START)[0])

    def test_direct_task_routes_are_short_and_resolve(self):
        self.assertIn('(references/start.md)', '\n'.join(SKILL.splitlines()[:15]))
        guide = ROOT/'references/start.md'
        text = guide.read_text(encoding="utf-8")
        self.assertLess(len(text.encode("utf-8")), 8000)
        paths = set(re.findall(r'\]\(([-a-z0-9]+\.md)\)',text))
        for task in ('stagecheck','projectpick','projectaudit','issue','boardreview',
                     'pcb-drawing','symbols','pcba','electromount','installation',
                     'e4','wire-ends','loom-limits','smt-fit','tht','normatlas'):
            self.assertIn(task+'.md', paths)
        for path in paths:
            self.assertTrue((guide.parent/path).is_file(),path)

    def test_scoped_reading_includes_delivery_and_recovery(self):
        lead, body = SKILL.split(handbook.START)
        self.assertEqual(SKILL.count('## Перед выдачей'), 1)
        # A narrowly scoped audit must not require loading the entire reference.
        self.assertLess(len(lead.encode('utf-8')), 24_000)
        for key in ('После сокращения истории', '## Перед выдачей', 'сколько из скольких',
                    'references/projectpick.md', 'references/multisheet.md#сверка-зон-э3-и-пэ3'):
            self.assertIn(key, lead)
        self.assertLess(lead.index(handbook.MAP_END), lead.index('## Перед выдачей'))
        self.assertIn('## 01 Документ и редакция', body)
        self.assertIn('## 14 Основания по видам КД', body)
        parts = body.split('## 06 Перечень элементов')[1].split('## 07 ')[0]
        self.assertIn('references/pe3-print.md#сверка-по-цепям', parts)

    def test_short_read_still_includes_delivery_checklist(self):
        lead = SKILL.split(handbook.START)[0]
        limit = int(re.search(r'-TotalCount (\d+)', lead).group(1))
        self.assertLessEqual(len(lead.splitlines()), limit)
        self.assertIn("sed -n '1,/^## 01 /p' SKILL.md", lead)
        self.assertEqual(len(re.findall('^## 01 ', SKILL, re.M)), 1)


if __name__ == '__main__':
    unittest.main()
