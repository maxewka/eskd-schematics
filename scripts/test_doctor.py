"""Synthetic dependencies, executables and fonts. No CAD invocation or installation."""
from contextlib import redirect_stdout, redirect_stderr
from importlib import metadata
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import doctor
import fontpaths


class FontLocations(unittest.TestCase):
    def test_windows_per_user_and_system_fonts(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve() / "Путь с пробелами"
            with patch.dict("os.environ", {"LOCALAPPDATA": str(folder), "WINDIR": str(folder / "Windows")}):
                self.assertIn(folder / "Microsoft/Windows/Fonts/osifont-italic.ttf", doctor._font_paths())
                self.assertIn(folder / "Windows/Fonts/osifont.ttf", fontpaths.osifont_paths(italic=False))

    def test_windows_relative_locations_ignored(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": ".", "WINDIR": "relative"}):
            self.assertEqual(list(fontpaths.windows_fonts()), [])
            self.assertTrue(all(path.is_absolute() for path in doctor._font_paths()))


class DoctorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.font = self.work / "font.ttf"
        self.font.write_bytes(b"synthetic")
        self.spec = self.work / "requirements.txt"
        self.spec.write_text("# list\nExample>=3.10\nOther>=1.2.0\n", encoding="utf-8")
        self.probes = []
        self.font_ok = doctor._tool(doctor.FONT, "ok", "TTF", "0.1")

    def fake_probe(self, names, args, work):
        self.probes.append((names, args, work))
        if "version" in args:
            return "ok", "10.0.4"
        if "--headless" in args:
            return "ok", "LibreOffice 24.9.4.1 test"
        if names[0] == "fc-match" and args[-1].startswith("GOST"):
            return "ok", f"GOST 2.304-81,ГОСТ 2.304-81\nItalic,Наклонный\n{self.font}"
        if names[0] == "fc-match":
            return "ok", f"osifont\nItalic\n{self.font}"
        return "ok", "Inkscape 1.4 (test)"

    def report(self):
        with patch.object(doctor, "REQUIREMENTS", self.spec), patch.object(doctor, "_probe", self.fake_probe), \
                patch.object(doctor, "_font_paths", return_value=[self.font]), \
                patch.object(doctor, "_inspect_font", return_value=self.font_ok), \
                patch.object(doctor.ensure_gost, "ensure", return_value=self.font), \
                patch.object(doctor.ensure_gost, "verify", return_value=self.font), \
                patch.object(metadata, "version", return_value="3.10.0+local"):
            return doctor.inspect_environment()

    def cli(self, report, *args):
        buf = io.StringIO()
        with patch.object(doctor, "inspect_environment", return_value=report), \
                redirect_stdout(buf), redirect_stderr(io.StringIO()):
            return doctor.main(list(map(str, args))), buf.getvalue()

    def test_sanitized_report_and_temporary_profile(self):
        config = self.work / "mock tool"
        with patch.dict("os.environ", {"KICAD_CLI": str(config)}):
            report = self.report()
        self.assertEqual(self.probes[0][0], [str(config)])
        self.assertEqual(self.probes[2][1][0], "-env:UserInstallation=" + (self.probes[2][2] / "office").as_uri())
        self.assertFalse(any(cwd.exists() for _, _, cwd in self.probes))
        self.assertEqual([x["version"] for x in report["tools"]], ["10.0.4", "1.4", "24.9.4.1", "0.7.6", "0.7.6", "0.1"])
        self.assertNotIn(str(self.work), str(report))
        self.assertNotIn("local", str(report))
        self.assertTrue(all(x["status"] == "ok" for x in report["tools"] + report["packages"]))

    def test_package_minimum_and_missing(self):
        with patch.object(doctor, "REQUIREMENTS", self.spec):
            with patch.object(metadata, "version", side_effect=["3.9", "1.2"]):
                self.assertEqual([v["status"] for v in doctor._packages()], ["outdated", "ok"])
            with patch.object(metadata, "version", side_effect=["3.10rc1", metadata.PackageNotFoundError()]):
                rows = doctor._packages()
                self.assertEqual([v["status"] for v in rows], ["unverified", "missing"])
                self.assertIsNone(rows[0]["version"])

    def test_unknown_requirements_do_not_pass(self):
        for value in ("# empty", "Example~=4.0"):
            self.spec.write_text(value, encoding="utf-8")
            with patch.object(doctor, "REQUIREMENTS", self.spec), self.assertRaises(ValueError):
                doctor._packages()

    def test_refuse_relative_executable_or_batch(self):
        with patch("doctor.shutil.which", return_value=str(self.work / "fake.cmd")), \
                patch("doctor.subprocess.run") as run:
            self.assertEqual(doctor._probe(["cli"], [], self.work), ("missing", ""))
            self.assertEqual(doctor._probe(["./cli"], [], self.work), ("missing", ""))
            run.assert_not_called()

    def test_failed_probe_does_not_leak_output(self):
        cases = [subprocess.TimeoutExpired("mock", 15),
                 subprocess.CompletedProcess("mock", 1, str(self.work)),
                 OSError("test")]
        with patch("doctor.shutil.which", return_value=str(self.work / "tool")):
            for exc in cases:
                with self.subTest(case=exc), patch("doctor.subprocess.run", side_effect=[exc]) as run:
                    self.assertEqual(doctor._probe(["mock"], ["version"], self.work), ("error", ""))
                    self.assertFalse(run.call_args.kwargs["shell"])
                    self.assertEqual(run.call_args.kwargs["cwd"], self.work)
                    self.assertEqual(run.call_args.kwargs["timeout"], 15)

    def test_linux_kicad_home_error_sanitized(self):
        private_home = str(self.work / "Личные данные")
        message = "Error: Environment variable HOME is empty. Unable to continue."
        report = self.report()
        for line in (message, "16:18:08: " + message.replace(". Unable", ".  Unable") + " "):
            output = f"{private_home}\n{line}\nprivate log\n"
            with self.subTest(line=line), patch("doctor.sys.platform", "linux"), \
                    patch.dict("os.environ", {"HOME": private_home}), \
                    patch("doctor.shutil.which", return_value=str(self.work / "custom-cli")), \
                    patch("doctor.subprocess.run", return_value=subprocess.CompletedProcess(
                        "mock", 255, output)) as run:
                row = doctor._command("KiCad CLI", ["custom-cli"], ["version"], "", self.work)
                self.assertEqual(run.call_args.kwargs["env"]["HOME"], private_home)
                self.assertEqual(row["status"], "error")
                self.assertIsNone(row["version"])
                report["tools"][0] = row
                for args in (("--strict",), ("--strict", "--json")):
                    code, text = self.cli(report, *args)
                    self.assertEqual(code, 1)
                    self.assertIn("HOME", text)
                    self.assertIn("ASCII", text)
                    for sensitive in (str(self.work), "Личные данные", "private log", "Environment variable"):
                        self.assertNotIn(sensitive, text)

    def test_home_hint_requires_exact_linux_kicad_failure(self):
        message = "Error: Environment variable HOME is empty. Unable to continue."
        for platform, name, output in (("win32", "KiCad CLI", message),
                                       ("darwin", "KiCad CLI", message),
                                       ("linux", "Inkscape", message),
                                       ("linux", "KiCad CLI", "Error: Environment variable HOME is empty."),
                                       ("linux", "KiCad CLI", message.replace("HOME", "PATH"))):
            with self.subTest(platform=platform, name=name, output=output), \
                    patch("doctor.sys.platform", platform), \
                    patch("doctor.shutil.which", return_value=str(self.work / "tool")), \
                    patch("doctor.subprocess.run", return_value=subprocess.CompletedProcess("mock", 1, output)):
                row = doctor._command(name, ["tool"], ["version"], "", self.work)
                self.assertEqual(row["status"], "error")
                self.assertNotIn("HOME", row["detail"])
                self.assertNotIn("ASCII", row["detail"])

    def test_unsupported_version_or_strange_output(self):
        for text, expected in (("8.0.0", "unsupported"), ("9.0.3-rc", "unverified"),
                               (str(self.work / "tool"), "unverified")):
            with patch.object(doctor, "_probe", return_value=("ok", text)), \
                    patch.object(doctor, "_font_paths", return_value=[]), \
                    patch.object(doctor, "_packages", return_value=[]):
                report = doctor.inspect_environment()
                self.assertEqual(report["tools"][0]["status"], expected)
                self.assertNotIn(str(self.work), str(report))

    def test_fallback_font_is_not_osifont(self):
        with patch.object(doctor, "_probe", return_value=("ok", f"Other\nItalic\n{self.font}")), \
                patch.object(doctor, "_font_paths", return_value=[]):
            self.assertEqual(doctor._font(self.work)["status"], "missing")

    def test_gost_offline_and_sanitized(self):
        for error, expected in ((FileNotFoundError, "missing"), (ValueError, "unsupported"),
                                (RuntimeError, "error"), (OSError, "error")):
            with patch.object(doctor.ensure_gost, "ensure", side_effect=error(str(self.font))) as call:
                result = doctor._gost()
                call.assert_called_once_with(offline=True)
                self.assertEqual(result["status"], expected)
                self.assertNotIn(str(self.font), str(result))
        with patch.dict("os.environ", {"ESKD_GOST_FONT": str(self.font)}), \
                patch.object(doctor.ensure_gost, "urlopen") as fetch:
            self.assertEqual(doctor._gost()["status"], "unsupported")
            fetch.assert_not_called()

    def test_system_font_alias_is_not_proof(self):
        for status, value, want in (("missing", "", "unverified"),
                                    ("ok", "GOST", "unverified"),
                                    ("ok", f"Other\nItalic\n{self.font}", "missing"),
                                    ("ok", f"ГОСТ 2.304-81\nНаклонный\n{self.font}", "unsupported")):
            with patch.object(doctor, "_probe", return_value=(status, value)):
                result = doctor._system_gost(self.work)
                self.assertEqual(result["status"], want)
                self.assertNotIn(str(self.work), str(result))

    def test_family_hyphen_is_not_parsed_as_a_point_size(self):
        with patch.object(doctor, "_probe", self.fake_probe), patch.object(doctor.ensure_gost, "verify"):
            self.assertEqual(doctor._system_gost(self.work)["status"], "ok")
        self.assertEqual(self.probes[-1][1][-1], r"GOST 2.304\-81:style=Italic")

    def test_draft_and_fontconfig_independent_of_pdf(self):
        report = self.report()
        for row in report["tools"]:
            if row["name"] in {doctor.FONT, doctor.SYSTEM}:
                row["status"] = "missing"
        self.assertEqual(self.cli(report, "--strict")[0], 0)
        self.assertEqual(self.cli(report, "--require-system-font")[0], 1)
        for row in report["tools"]:
            if row["name"] == doctor.GOST:
                row["status"] = "missing"
        self.assertEqual(self.cli(report, "--strict")[0], 1)

    def test_font_outside_default_paths(self):
        with patch.object(doctor, "_probe", self.fake_probe), \
                patch.object(doctor, "_font_paths", return_value=[]), \
                patch.object(doctor, "_inspect_font", return_value=self.font_ok):
            self.assertEqual(doctor._font(self.work)["status"], "unverified")

    def test_font_table_and_glyph(self):
        try:
            from fontTools import ttLib
        except ImportError:
            self.skipTest("Нет fontTools")
        names = MagicMock()
        names.getDebugName.side_effect = lambda n: {1: "OSIFont", 2: "Italic"}.get(n)
        face = MagicMock()
        fields = {"name": names, "glyf": MagicMock()}
        face.__getitem__.side_effect = fields.__getitem__
        face.__contains__.side_effect = fields.__contains__
        face.getBestCmap.return_value = {ord(c): c for c in "ЭПНзЗ3"}
        with patch.object(ttLib, "TTFont") as constructor:
            constructor.return_value.__enter__.return_value = face
            self.assertEqual(doctor._inspect_font(self.font)["status"], "ok")
            del face.getBestCmap.return_value[ord("з")]
            self.assertEqual(doctor._inspect_font(self.font)["status"], "unsupported")
            constructor.side_effect = KeyError("test")
            self.assertEqual(doctor._inspect_font(self.font)["status"], "error")

    def test_strict_for_missing_tool_or_old_interpreter(self):
        report = self.report()
        report["python"] = "3.10.0"
        self.assertEqual(self.cli(report, "--strict")[0], 0)
        report["python"] = "3.9.18"
        self.assertEqual(self.cli(report, "--strict")[0], 1)
        report["python"] = "3.12.0"
        report["tools"][0]["status"] = "missing"
        self.assertEqual(self.cli(report)[0], 0)
        self.assertEqual(self.cli(report, "--strict")[0], 1)

    def test_json_stdout_and_no_overwrite(self):
        report = self.report()
        code, stdout = self.cli(report, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), report)
        dest = self.work / "new.json"
        self.assertEqual(self.cli(report, "--json", dest)[0], 0)
        self.assertEqual(json.loads(dest.read_bytes()), report)
        self.assertEqual(self.cli({}, "--json", dest)[0], 2)
        self.assertEqual(json.loads(dest.read_bytes()), report)


if __name__ == "__main__":
    unittest.main()
