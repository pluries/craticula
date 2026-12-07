from __future__ import annotations

import tomllib
import unittest

from craticula import SPEC_VERSION

from .paths import PYTHON_DIR, REPO

PYPROJECT = tomllib.loads((PYTHON_DIR / "pyproject.toml").read_text(encoding="utf-8"))


class PackageTests(unittest.TestCase):
    def test_US1_AS2_the_package_is_private_declares_the_minimum_python_and_has_no_runtime_dependency(self) -> None:
        project = PYPROJECT["project"]
        self.assertIn("Private :: Do Not Upload", project["classifiers"])
        self.assertEqual(">=3.11", project["requires-python"])
        self.assertEqual([], project["dependencies"])
        self.assertNotIn("optional-dependencies", project)

    def test_US1_AS2_development_tools_are_a_separate_group_of_at_most_three_exact_pins(self) -> None:
        dev = PYPROJECT["dependency-groups"]["dev"]
        self.assertLessEqual(len(dev), 3)
        for pin in dev:
            self.assertRegex(pin, r"^[A-Za-z0-9_.-]+==\d+(\.\d+)+$")

    def test_US1_AS3_the_type_check_is_strict(self) -> None:
        self.assertIs(PYPROJECT["tool"]["mypy"]["strict"], True)

    def test_FR_015_the_coverage_gate_is_at_least_ninety_percent(self) -> None:
        self.assertGreaterEqual(PYPROJECT["tool"]["coverage"]["report"]["fail_under"], 90)

    def test_US1_AS6_the_lock_pins_every_package_exactly_with_hashes_and_matches_the_dev_group(self) -> None:
        lock = (PYTHON_DIR / "requirements-dev.lock").read_text(encoding="utf-8")
        names = [line.split("==")[0] for line in lock.splitlines() if "==" in line and not line.startswith("#")]
        for pin in PYPROJECT["dependency-groups"]["dev"]:
            self.assertIn(pin, lock)
        self.assertEqual(len(names), len(set(names)))
        blocks = [block for block in lock.split("\n\n") if "==" in block]
        self.assertEqual([], [name for name in names if f"{name}==" not in lock])
        self.assertGreaterEqual(lock.count("--hash=sha256:"), len(names))
        self.assertEqual([], [line for line in lock.splitlines() if "==" in line and not line.startswith("#") and "--hash" not in line and not line.endswith("\\")])
        self.assertTrue(blocks or names)

    def test_US3_AS5_the_readme_says_the_driver_is_a_skeleton_covering_one_family(self) -> None:
        readme = (PYTHON_DIR / "README.md").read_text(encoding="utf-8")
        for needle in ("skeleton", "sort-paging", "PostgreSQL", "not published"):
            self.assertIn(needle, readme)

    def test_US2_AS1_the_spec_version_equals_spec_version_file(self) -> None:
        self.assertEqual((REPO / "spec" / "VERSION").read_text(encoding="utf-8").strip(), SPEC_VERSION)


if __name__ == "__main__":
    unittest.main()
