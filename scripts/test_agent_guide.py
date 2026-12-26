"""Check the model-facing instructions without installing CAD or PDF tools."""
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import handbook


ROOT = handbook.ROOT
SKILL = (ROOT / 'SKILL.md').read_text(encoding='utf-8')


class AgentGuideTests(unittest.TestCase):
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
        for file in ('README.md', 'SKILL.md', 'TOOLS.md', 'examples/agent-cases.md'):
            source = ROOT / file
            text = source.read_text(encoding='utf-8')
            for link in re.findall(r'\]\(([^)]+)\)', text):
                if link.startswith(('https:', 'http:')):
                    continue
                path, _, anchor = link.partition('#')
                target = (source.parent / path).resolve() if path else source
                self.assertTrue(target.is_relative_to(ROOT) and target.exists(), (file, link))
                if anchor:
                    titles = re.findall(r'^#+ (.+)$', target.read_text(encoding='utf-8'), re.M)
                    anchors = {re.sub(r'[^\w -]', '', t.lower()).replace(' ', '-') for t in titles}
                    self.assertIn(anchor, anchors, (file, link))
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
        self.assertIn('## Перед выдачей', SKILL.split(handbook.END)[1])
        self.assertIn('## Сначала определи результат', SKILL.split(handbook.MAP_START)[0])


if __name__ == '__main__':
    unittest.main()
