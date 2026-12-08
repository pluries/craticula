"""Feature 024 (#4263): the PyPI package files, the decision record, the VERSIONING row and the maker's checklist.
Static checks only: the real build and install is the pack smoke (`scripts/pack_smoke_py.py`, which needs the package index); nothing is published and no registry is written."""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / "python"
PRIVATE = "private folder (docs/) is not in the public mirror"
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

    def test_024_US1_AS4_there_is_no_runtime_dependency_and_no_private_marker(self):
        project = PROJECT["project"]
        self.assertEqual([], project["dependencies"])
        self.assertNotIn("Private :: Do Not Upload", project["classifiers"])
        self.assertIn("pluries/craticula", project["urls"]["Repository"])

    def test_024_FR_004_the_release_tools_are_hash_pinned_and_the_backend_is_the_locked_one(self):
        text = (PY / "requirements-release.txt").read_text(encoding="utf-8")
        pins = re.findall(r"(?m)^([A-Za-z0-9_.-]+)==(\d+(?:\.\d+)+) \\$", text)
        self.assertEqual({"build", "packaging", "pyproject_hooks", "setuptools"}, {name for name, _ in pins})
        self.assertGreaterEqual(len(re.findall(r"--hash=sha256:[0-9a-f]{64}", text)), len(pins))
        backend = dict(pins)["setuptools"]
        self.assertEqual([f"setuptools=={backend}"], PROJECT["build-system"]["requires"])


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
