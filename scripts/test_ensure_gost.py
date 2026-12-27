from hashlib import sha256
from contextlib import redirect_stderr
from io import BytesIO, StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import ensure_gost as g


class PrepareFont(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.dest = home/".config/eskd-schematics/GOST.ttf"
        for ctx in (patch.dict(os.environ, ESKD_GOST_FONT=""),
                    patch.object(Path, "home", return_value=home),
                    patch.object(g, "SIZE", 4),
                    patch.object(g, "DIGEST", sha256(b"test").hexdigest())):
            ctx.start()
            self.addCleanup(ctx.stop)
        net = patch.object(g, "urlopen")
        self.request = net.start()
        self.addCleanup(net.stop)

    def serve(self, data):
        response = BytesIO(data)
        response.geturl = lambda: g.URL
        self.request.return_value = response

    def test_once(self):
        self.serve(b"test")
        self.assertEqual(g.ensure(), self.dest)
        self.assertEqual(g.ensure(), self.dest)
        self.assertEqual(g.ensure(True), self.dest)
        self.request.assert_called_once_with(g.URL, timeout=30)

    def test_corruption(self):
        for bad in (b"tes", b"test!", b"html"):
            self.serve(bad)
            with self.assertRaises(ValueError):
                g.ensure()
            self.assertFalse(self.dest.exists())

    def test_preserve(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(b"mine")
        with self.assertRaises(ValueError):
            g.ensure()
        self.assertEqual(self.dest.read_bytes(), b"mine")
        self.request.assert_not_called()

    def test_offline(self):
        with self.assertRaises(FileNotFoundError):
            g.ensure(True)
        self.request.assert_not_called()

    def test_selfcheck_missing_font_stops_before_output_or_network(self):
        import selfcheck
        out = Path.home()/"Проверка"
        with patch.object(selfcheck.subprocess, "run") as child:
            for font in (None, Path.home()/"absent.ttf"):
                with self.assertRaises(FileNotFoundError if font is None else ValueError):
                    selfcheck.run(out, font=font)
                self.assertFalse(out.exists())
            child.assert_not_called()
        self.request.assert_not_called()

    def test_selfcheck_errors_only_refer_to_a_current_log(self):
        import selfcheck
        out = Path.home()/"Проверка"
        log = out/"commands.log"

        def fail_after_start(*args):
            out.mkdir()
            log.write_text("test", encoding="utf-8")
            raise ValueError("Печать")

        def failure():
            with redirect_stderr(StringIO()) as err:
                self.assertEqual(selfcheck.main([str(out)]), 1)
            return err.getvalue()

        early = failure()
        self.assertIn("ensure_gost.py", early)
        self.assertNotIn("commands.log", early)
        with patch.object(selfcheck, "run", side_effect=fail_after_start):
            self.assertIn(str(log), failure())
        self.assertNotIn("commands.log", failure())
        self.assertEqual(log.read_text(encoding="utf-8"), "test")
        self.request.assert_not_called()

    def test_explicit(self):
        file = Path.home()/"local.ttf"
        file.write_bytes(b"test")
        os.environ["ESKD_GOST_FONT"] = str(file)
        self.assertEqual(g.ensure(), file)
        self.request.assert_not_called()
