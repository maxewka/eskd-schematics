"""Non-rendering regressions. selfcheck additionally verifies the real drawings and archive."""
from html.parser import HTMLParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile,ZipInfo

import workshop as w
import workshop_book as book
import workshop_index as index
import workshop_integrity as check
import workshop_profile as profile


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls=[]
        self.ids=[]
        self.tags=[]
        self.active=[]

    def handle_starttag(self,tag,attrs):
        self.tags.append(tag)
        for key,value in attrs:
            if key=="id":
                self.ids.append(value)
            if key in ("src","href"):
                self.urls.append(value)
            if key.startswith("on"):
                self.active.append(key)


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.out=self.root/"test.zip"
        self.payload={k:k.encode() for k in check.ALL}

    def test_book_order_and_formats(self):
        items=list(book.cards())
        self.assertEqual(len(items),20)
        self.assertEqual(len(book.bookmarks(items)),24)
        self.assertEqual({i["path"] for i in items},{p for p in check.BASE if p.endswith(".pdf")})
        self.assertEqual([p for v in items for p in range(v["first"],v["last"]+1)],list(range(2,42)))
        self.assertEqual(sum(v["pages"] for v in items if v["fmt"]=="A3"),9)
        self.assertTrue(all(b["y"]-a["y"]>8 for a,b in zip(items,items[1:])))
        self.assertLess(items[-1]["y"],280)

    def test_local_links_cover_all_files_without_script(self):
        parser=Links()
        parser.feed(index.render().decode())
        self.assertFalse({"script","form","base","iframe","embed","object","link"}&set(parser.tags))
        self.assertFalse(parser.active)
        self.assertEqual(len(parser.ids),len(set(parser.ids)))
        self.assertEqual(parser.tags.count("article"),20)
        self.assertEqual(parser.tags.count("img"),20)
        self.assertEqual({url.split("#")[0] for url in parser.urls if not url.startswith("#")},check.ALL-{"index.html"})
        self.assertEqual({url[1:] for url in parser.urls if url.startswith("#")},set(parser.ids))
        self.assertEqual([url for url in parser.urls if "#page=" in url],
                         ["book.pdf#page="+str(v["first"]) for v in book.cards()])

    def test_dependencies_are_closed(self):
        jobs=list(profile.jobs(self.root))
        self.assertEqual([x[2].name for x in jobs][-1],"shortage")
        self.assertEqual({x[2].name for x in jobs},set(profile.DOCS))
        self.assertEqual(len(jobs),14)
        self.assertEqual(len(profile.approved()),35)
        self.assertEqual(len(check.ALL),177)
        self.assertEqual(sum(map(len,profile.ORIGINS.values())),170)
        for k,edges in profile.ORIGINS.items():
            self.assertTrue(set(edges.values())<=check.BASE,k)
        self.assertIn("documents/instruction/IM.pdf",profile.ORIGINS["ved"].values())
        self.assertNotIn("cuts.csv",profile.DOCS["shortage"])

    def test_reject_modified_reference_source(self):
        with patch.object(profile,"digest",return_value="f"*64),self.assertRaisesRegex(ValueError,"Изменены учебные"):
            profile.approved()

    def test_reject_modified_bundle_source(self):
        with self.assertRaisesRegex(ValueError,"Исходники отличаются"):
            check.evidence(self.payload)

    def test_strict_numeric_and_unique_keys(self):
        for text in (b'{"ok":1,"ok":2}',b'{"actual":NaN}',b'{"actual":Infinity}'):
            with self.subTest(text=text),self.assertRaises(ValueError):
                check.obj(text)

    def test_no_claimed_measurement_in_blank_csv(self):
        fields=["A"+str(i) for i in range(9)]+["Показание","Ошибка","Узел","Кабель","Средство","Запись"]
        row=["x"]*9+[""]*6
        actual=[row[:] for _ in range(119)]
        actual[65][9]="0"
        self.payload["documents/instruction/protocol.csv"]=("\n".join(",".join(r) for r in [fields]+actual)).encode()
        with self.assertRaisesRegex(ValueError,"незаполненный бланк"):
            check.verify_blanks(self.payload,{})

    def test_reject_replacement_index_after_rehash(self):
        self.payload["manifest.json"]=json.dumps(check.inventory(self.payload,{},{})).encode()
        with self.assertRaisesRegex(ValueError,"Подмена указателя"):
            w.validate(self.payload)

    def test_reject_mismatch_before_opening_pdf(self):
        self.payload["manifest.json"]=json.dumps(check.inventory(self.payload,{},{})).encode()
        self.payload["book.pdf"]=b"bad"
        with self.assertRaisesRegex(ValueError,"book.pdf"):
            w.validate(self.payload)

    def test_archive_roundtrip_and_repeatable_pack(self):
        check.save_archive(self.out,self.payload)
        self.assertEqual(check.read(self.out),self.payload)
        other=self.root/"other.zip"
        check.save_archive(other,dict(reversed(list(self.payload.items()))))
        self.assertEqual(other.read_bytes(),self.out.read_bytes())
        with self.assertRaises(FileExistsError):
            check.save_archive(self.out,self.payload)
        self.assertEqual(other.read_bytes(),self.out.read_bytes())

    def test_reject_partial_or_extra_members(self):
        self.payload.pop("book.pdf")
        with self.assertRaises(ValueError):
            check.save_archive(self.out,self.payload)
        self.assertFalse(self.out.exists())
        self.payload["../extra"]=b"x"
        with ZipFile(self.out,"w") as archive:
            for path,data in self.payload.items():
                archive.writestr(check.PREFIX+path,data)
        with self.assertRaisesRegex(ValueError,"пути"):
            check.read(self.out)
        self.assertFalse((self.root/"extra").exists())

    def test_reject_embedded_link_and_size_limit(self):
        with ZipFile(self.out,"w") as archive:
            for name,data in self.payload.items():
                info=ZipInfo(check.PREFIX+name)
                info.create_system=3
                if name=="index.html":
                    info.external_attr=0o120777<<16
                archive.writestr(info,data)
        with self.assertRaisesRegex(ValueError,"типы"):
            check.read(self.out)
        self.out.unlink()
        check.save_archive(self.out,self.payload)
        with patch.object(check,"MAX_ITEM",1),self.assertRaisesRegex(ValueError,"размеры"):
            check.read(self.out)

    def test_refuse_extra_directory_and_inplace_pack(self):
        (self.root/"spare").mkdir()
        with self.assertRaisesRegex(ValueError,"Посторонняя папка"):
            check.read(self.root)
        with self.assertRaisesRegex(ValueError,"вне"):
            w.pack(self.root,self.out)

    def test_no_draft_font(self):
        with self.assertRaisesRegex(ValueError,"черновой"):
            list(check.fonts({"report":[dict(print_font_sha256="any",draft_osifont=True)]}))

    def test_reject_extra_project_file_in_staging(self):
        folder=self.root/next(iter(profile.DOCS))
        folder.mkdir()
        (folder/"extra.txt").write_text("extra",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"комплект файлов"):
            check.collect(self.root)


if __name__=="__main__":
    unittest.main()
