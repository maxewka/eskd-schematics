"""Synthetic ink boxes in PDF points, with the origin at top left."""
from types import SimpleNamespace
import unittest

from sheetnotes import inspect


def box(x, y):
    return tuple(mm*72/25.4 for mm in (x-1, y-1, x+1, y+1))


def label(text, x=110, y=80, glyphs=()):
    return SimpleNamespace(text=text, rect=box(x, y), glyphs=glyphs)


def first(width=210, height=297):
    names = ("Разраб.", "Пров.", "Т. контр.", "", "Н. контр.", "Утв.")
    return [label(text, width-181.5, height-32.5+5*i) for i, text in enumerate(names)]


class InkReview(unittest.TestCase):
    def test_role_grid_and_free_row(self):
        labels = first()
        labels[3].text = "Соглас."
        labels.extend([label("Иванов", 45, 264.5), label("Лист 10", 54, 242)])
        self.assertEqual(list(inspect(labels, 210, 297, 1, 3)), [])
        labels[0].text = labels[5].text = "Пров."
        roles = list(inspect(labels, 210, 297, 1, 3))
        self.assertEqual([code for code, _ in roles], ["stamp_role"]*2)
        self.assertIn("Разраб.", roles[0][1])
        self.assertIn("Утв.", roles[1][1])

    def test_anchors_and_abbreviations(self):
        labels = first(420, 297)
        for item, name in zip(labels, ("Разр.", "Проверил", "Т.К.", "", "Норм. контр.", "Утв")):
            item.text = name
        self.assertEqual(list(inspect(labels, 420, 297, 1, 1)), [])
        labels[4].text = "Н."
        labels.append(label("контр.", 242, 284.5))
        self.assertEqual(list(inspect(labels, 420, 297, 1, 1)), [])
        labels[0].text, labels[1].text = labels[1].text, labels[0].text
        self.assertEqual(len(list(inspect(labels, 420, 297, 1, 1))), 2)

    def test_skip_continuation_stamp_but_keep_working_area(self):
        labels = [label("Лист 9", 200, 287), label("см. л. 12", 165, 273)]
        issues = list(inspect(labels, 210, 297, 2, 3))
        self.assertEqual([code for code, _ in issues], ["sheet_link"])
        self.assertIn("12", issues[0][1])

    def test_single_sheet_reference(self):
        for text in ("Фильтр на листе 9", "см. лист 0", "к листу № 8", "с л.7",
                     "ЛИСТ 12, зона А3", "Продолжение на л.\u00a0№ 05."):
            with self.subTest(text=text):
                notes = list(inspect([label(text)], 210, 297, 2, 3))
                self.assertEqual([code for code, _ in notes], ["sheet_link"])
        for text in ("лист 1", "к листу 03", "л.2", "перечень на листе 5 ПЭ3",
                     "ГОСТ 2.701-2008, лист 10", "см. АБВГ.123456.005Э3, лист 10",
                     "лист 7 паспорта", "согласно листу 9 другой схемы",
                     "на листах 7–8", "лист 12,5 мм", "Лист 15 х 20", "Лист 9 мм",
                     "лист 9.2", "Лист 7А", "Лист 7–9", "Ёмкость 2 л. 20 шт."):
            with self.subTest(text=text):
                self.assertEqual(list(inspect([label(text)], 210, 297, 2, 3)), [])

    def test_explicit_position_and_destination(self):
        refs = {"DD1": {"sheets":["1","3"]}, "R1": {"sheets":["2"]}}
        for text, expected in (("Поз. DD1 (лист 3)", []), ("поз.R1* на л. 2", []),
                               ("см. позицию R9", ["position_link"]),
                               ("поз. DD1 на листе 2", ["position_sheet"]),
                               ("поз. R1 на листе 8", ["sheet_link"]),
                               ("ПЭ3, поз. Z1", []), ("поз. XS9:2", []),
                               ("поз. DD9.2", []), ("R9", []), ("зона А5", [])):
            with self.subTest(text=text):
                notes = inspect([label(text)], 210, 297, 2, 3, references=refs)
                self.assertEqual([code for code, _ in notes], expected)
        self.assertEqual(list(inspect([label("поз. R9")], 210, 297, 2, 3)), [])

    def test_graph_26_orientation(self):
        upright = label("ПРИМЕР Э3", 55, 12, [box(40,12), box(70,12)])
        rotated = label("ПРИМЕР Э3", 55, 12, upright.glyphs[::-1])
        for width, height in ((210,297), (420,297)):
            notes = list(inspect([upright], width, height, 2, 3))
            self.assertEqual([code for code, _ in notes], ["turn26"])
            self.assertEqual(list(inspect([rotated], width, height, 2, 3)), [])
        self.assertEqual(list(inspect([upright], 297, 420, 2, 3)), [])


if __name__ == "__main__":
    unittest.main()
