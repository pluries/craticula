#!/usr/bin/env python3
"""Pins the Python skeleton's repository-level facts (feature 018): the ADR, the approved-stack record and Dependabot.
The ADR and the stack record live under docs/, which the public mirror strips, so those tests skip when docs/ is absent.
Run: python3 scripts/test_python_skeleton.py (also run by Craticula.Conformance.Tests/PythonSkeletonTests.cs).
Scenario map (cst-feature coverage reads these ids): US1-AS4 US1-AS5 (feature 018).
The package, the lock file, the driver and the fixtures are proven by python/tests; the CI job by test_workflows.py.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADR = next(iter(sorted((ROOT / "docs" / "adr").glob("*python-port*.md"))), None) if (ROOT / "docs" / "adr").is_dir() else None
STACK = ROOT / "docs" / "compliance" / "tech-stack.approved.md"
PRIVATE = "docs/ is private and stripped from the public mirror"


class DependabotTests(unittest.TestCase):
    def test_US1_AS5_dependabot_has_a_pip_entry_for_python_with_the_14_day_cooldown(self):
        text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        match = re.search(r"(?m)^ {2}- package-ecosystem: pip\n((?: {4}.*\n|\n)+)", text)
        self.assertIsNotNone(match, "no pip ecosystem in dependabot.yml")
        block = match.group(1)
        self.assertRegex(block, r"(?m)^    directory: /python$")
        self.assertRegex(block, r"(?m)^    cooldown:\n      default-days: 14$")


    def test_US1_AS5_the_directory_holds_a_txt_requirements_file_with_hashes_which_is_what_dependabot_reads(self):
        # Dependabot's pip updater reads *.txt and *.in requirement files only, and not [dependency-groups] of pyproject.toml (review finding, D-011).
        lock = ROOT / "python" / "requirements-dev.txt"
        self.assertTrue(lock.is_file())
        self.assertIn("--hash=sha256:", lock.read_text(encoding="utf-8"))
        self.assertEqual([], sorted((ROOT / "python").glob("requirements*.lock")))


@unittest.skipUnless(ADR is not None and STACK.exists(), PRIVATE)
class DecisionRecordTests(unittest.TestCase):
    def test_US1_AS4_the_adr_is_accepted_public_and_records_each_decision_with_its_reason(self):
        text = ADR.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^Status: Accepted\b")
        self.assertRegex(text, r"(?m)^Classification: Public\b")
        for needle in ("python/", "python-v", "3.11", "setuptools", "unittest", "mypy --strict", "--require-hashes", "zero runtime dependencies"):
            self.assertIn(needle, text)
        self.assertGreaterEqual(len(re.findall(r"(?i)\bbecause\b|\breason\b", text)), 3)
        self.assertNotIn("docs/", text)

    def test_US1_AS5_the_approved_stack_lists_the_python_port_toolchain(self):
        text = STACK.read_text(encoding="utf-8")
        for needle in ("mypy", "coverage", "setuptools", "PyPI"):
            self.assertIn(needle, text)


    def test_020_the_approved_stack_lists_the_development_only_schema_checker(self):
        text = STACK.read_text(encoding="utf-8")
        for needle in ("jsonschema", "rpds-py", "referencing", "attrs"):
            self.assertIn(needle, text)


class ThreatModelTests(unittest.TestCase):
    MODEL = ROOT / "docs" / "architecture" / "threat-model.md"

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_020_the_threat_model_has_the_python_request_parser_rows(self):
        rows = [line for line in self.MODEL.read_text(encoding="utf-8").splitlines() if "spec 020" in line and line.startswith(("| T11 ", "| D8 ", "| I8 "))]
        text = " ".join(rows).lower()
        for needle in ("tampering", "denial of service", "information disclosure", "allowlist", "nesting", "stack"):
            self.assertIn(needle, text)
        self.assertEqual(3, len(rows))

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_021_the_threat_model_has_the_python_sql_compiler_rows(self):
        rows = [line for line in self.MODEL.read_text(encoding="utf-8").splitlines() if "spec 021" in line and line.startswith(("| T12 ", "| D9 ", "| I9 "))]
        text = " ".join(rows).lower()
        for needle in ("tampering", "denial of service", "information disclosure", "bound parameter", "quote_identifier", "sec-2"):
            self.assertIn(needle, text)
        self.assertEqual(3, len(rows))

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_022_the_threat_model_has_the_python_document_engine_rows(self):
        rows = [line for line in self.MODEL.read_text(encoding="utf-8").splitlines() if "spec 022" in line and line.startswith(("| T13 ", "| D10 ", "| I10 "))]
        text = " ".join(rows).lower()
        for needle in ("tampering", "denial of service", "information disclosure", "script", "sec-2", "maxtimems"):
            self.assertIn(needle, text)
        self.assertEqual(3, len(rows))

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_023_the_threat_model_has_the_python_csv_writer_rows(self):
        rows = [line for line in self.MODEL.read_text(encoding="utf-8").splitlines() if "spec 023" in line and line.startswith(("| T14 ", "| D11 ", "| I11 "))]
        text = " ".join(rows).lower()
        for needle in ("tampering", "denial of service", "information disclosure", "formula", "sink", "abort"):
            self.assertIn(needle, text)
        self.assertEqual(3, len(rows))


if __name__ == "__main__":
    unittest.main()
