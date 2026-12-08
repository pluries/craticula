"""Feature 024 (#4263): the PyPI package files, the decision record, the VERSIONING row and the maker's checklist.
Static checks only: the real build and install is the pack smoke (`scripts/pack_smoke_py.py`, which needs the package index); nothing is published and no registry is written."""
import gzip
import importlib.util
import io
import re
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / "python"
PRIVATE = "private folder (docs/) is not in the public mirror"
_SPEC = importlib.util.spec_from_file_location("pack_smoke_py", ROOT / "scripts" / "pack_smoke_py.py")
assert _SPEC is not None and _SPEC.loader is not None
SMOKE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SMOKE)
PROJECT = tomllib.loads((PY / "pyproject.toml").read_text(encoding="utf-8"))


class PackageFileTests(unittest.TestCase):
    def test_024_US1_AS2_the_manifest_keeps_tests_the_launcher_and_the_locks_out_of_the_source_distribution(self):
        manifest = (PY / "MANIFEST.in").read_text(encoding="utf-8")
        for line in ("prune tests", "exclude driver.py requirements-dev.txt requirements-release.txt"):
            self.assertIn(line, manifest)

    def test_024_US1_AS2_the_license_the_typing_marker_and_the_readme_are_in_the_package_folder(self):
        self.assertEqual((ROOT / "LICENSE").read_text(encoding="utf-8"), (PY / "LICENSE").read_text(encoding="utf-8"))
        self.assertTrue((PY / "src" / "craticula" / "py.typed").is_file())
        self.assertEqual("README.md", PROJECT["project"]["readme"])
        self.assertEqual(["LICENSE"], PROJECT["project"]["license-files"])

    def test_024_US1_AS4_the_only_runtime_dependency_is_tzdata_on_windows_and_no_private_marker(self):
        project = PROJECT["project"]
        self.assertEqual(['tzdata>=2024.1; sys_platform == "win32"'], project["dependencies"])
        self.assertNotIn("Private :: Do Not Upload", project["classifiers"])
        self.assertIn("pluries/craticula", project["urls"]["Repository"])

    def test_024_FR_004_the_release_tools_are_hash_pinned_and_the_backend_is_the_locked_one(self):
        text = (PY / "requirements-release.txt").read_text(encoding="utf-8")
        pins = re.findall(r"(?m)^([A-Za-z0-9_.-]+)==(\d+(?:\.\d+)+) \\$", text)
        self.assertEqual({"build", "packaging", "pyproject_hooks", "setuptools"}, {name for name, _ in pins})
        self.assertGreaterEqual(len(re.findall(r"--hash=sha256:[0-9a-f]{64}", text)), len(pins))
        backend = dict(pins)["setuptools"]
        self.assertEqual([f"setuptools=={backend}"], PROJECT["build-system"]["requires"])


class TarListerTests(unittest.TestCase):
    """`tar_entries` lists a source distribution by reading headers only (nothing is extracted); it is held to what the standard library writes."""

    def listed(self, build, fmt=tarfile.PAX_FORMAT):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.tar.gz"
            raw = io.BytesIO()
            with tarfile.TarFile(fileobj=raw, mode="w", format=fmt) as archive:
                build(archive)
            path.write_bytes(gzip.compress(raw.getvalue()))
            return SMOKE.tar_entries(path)

    @staticmethod
    def add(archive, name, data=b"x", kind=tarfile.REGTYPE, link=""):
        info = tarfile.TarInfo(name)
        info.type, info.linkname = kind, link
        info.size = len(data) if kind == tarfile.REGTYPE else 0
        archive.addfile(info, io.BytesIO(data) if kind == tarfile.REGTYPE else None)

    def test_024_US1_AS2_files_directories_links_and_devices_are_told_apart(self):
        def build(archive):
            self.add(archive, "pkg-1/", kind=tarfile.DIRTYPE)
            self.add(archive, "pkg-1/PKG-INFO", b"Name: x\n" * 100)
            self.add(archive, "pkg-1/link", kind=tarfile.SYMTYPE, link="../etc")
            self.add(archive, "pkg-1/hard", kind=tarfile.LNKTYPE, link="pkg-1/PKG-INFO")
            self.add(archive, "pkg-1/dev", kind=tarfile.CHRTYPE)
        self.assertEqual(
            [("pkg-1/", "dir"), ("pkg-1/PKG-INFO", "file"), ("pkg-1/link", "link"), ("pkg-1/hard", "link"), ("pkg-1/dev", "device")],
            self.listed(build),
        )

    def test_024_US1_AS2_long_and_non_ascii_names_come_back_whole_in_every_format(self):
        name = "pkg-1/src/" + "d" * 120 + "/módulo.py"

        def build(archive):
            self.add(archive, name)
            self.add(archive, "pkg-1/after.py")
        for fmt in (tarfile.PAX_FORMAT, tarfile.GNU_FORMAT):
            with self.subTest(fmt=fmt):
                self.assertEqual([(name, "file"), ("pkg-1/after.py", "file")], self.listed(build, fmt))

    def test_024_US1_AS2_an_empty_archive_and_a_file_larger_than_a_block_are_read_to_the_end(self):
        self.assertEqual([], self.listed(lambda archive: None))
        entries = self.listed(lambda archive: (self.add(archive, "a", b"z" * 5000), self.add(archive, "b")))
        self.assertEqual([("a", "file"), ("b", "file")], entries)


class DecisionTests(unittest.TestCase):
    ADR = ROOT / "docs" / "adr" / "0019-first-python-package-on-pypi.md"

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_024_US2_AS1_the_adr_records_the_name_the_registry_check_and_the_approval(self):
        text = self.ADR.read_text(encoding="utf-8")
        self.assertIn("`craticula`", text)
        self.assertRegex(text, r"2026-12-08")
        self.assertIn("cannot be taken back", text)
        self.assertRegex(text, r"Status: Accepted")
        self.assertEqual("craticula", PROJECT["project"]["name"])


class DocumentTests(unittest.TestCase):
    def test_024_US3_AS2_versioning_has_a_python_row_with_the_spec_version_and_states_the_rule(self):
        versioning = (ROOT / "VERSIONING.md").read_text(encoding="utf-8")
        row = [line for line in versioning.splitlines() if line.startswith("|") and "PyPI" in line and "Python" in line and "craticula" in line]
        self.assertTrue(row, "no Python row in VERSIONING.md")
        self.assertIn(Path(ROOT / "spec" / "VERSION").read_text(encoding="utf-8").strip(), row[0])
        self.assertIn(PROJECT["project"]["version"], row[0])
        self.assertIn("python-v", versioning)

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_024_US4_AS1_the_checklist_lists_the_maker_steps_the_spent_version_rule_and_the_rerun_rule(self):
        text = (ROOT / "docs" / "compliance" / "release-pypi-craticula.md").read_text(encoding="utf-8").lower()
        for needle in ("two-factor", "pending trusted publisher", "environment", "pypi-publish", "attestation", "spent", "yank", "next patch", "run it again", "clean machine"):
            self.assertIn(needle, text)


class ThreatModelTests(unittest.TestCase):
    MODEL = ROOT / "docs" / "architecture" / "threat-model.md"

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_024_FR_012_the_threat_model_has_the_pypi_release_rows(self):
        rows = [line for line in self.MODEL.read_text(encoding="utf-8").splitlines() if "spec 024" in line and line.startswith(("| S3 ", "| T15 ", "| E3 "))]
        self.assertEqual(3, len(rows))
        text = " ".join(rows).lower()
        for needle in ("spoofing", "tampering", "elevation of privilege", "trusted-publisher", "attestation", "allow-list", "id-token", "pypi-publish.yml"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
