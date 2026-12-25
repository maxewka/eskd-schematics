from hashlib import sha256
from io import BytesIO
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

    def test_explicit(self):
        file = Path.home()/"local.ttf"
        file.write_bytes(b"test")
        os.environ["ESKD_GOST_FONT"] = str(file)
        self.assertEqual(g.ensure(), file)
        self.request.assert_not_called()
