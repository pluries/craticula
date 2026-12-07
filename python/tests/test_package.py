from __future__ import annotations

import re
import sys
import tomllib
import unittest
from importlib import metadata

from craticula import SPEC_VERSION

from .paths import PYTHON_DIR, REPO

def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_lock(text: str) -> dict[str, tuple[str, list[str]]]:
    """The pins of a hash-pinned requirements file: name -> (version, [sha256]). A line that is not a pin, a hash or a comment fails the parse."""
    pins: dict[str, tuple[str, list[str]]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip().rstrip("\\").strip()
        if line == "" or line.startswith("#"):
            continue
        if line.startswith("--hash=sha256:"):
            pins[current][1].append(line.removeprefix("--hash=sha256:"))
            continue
        name, separator, version = line.partition("==")
        if separator == "" or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise AssertionError(f"not a pin: {raw!r}")
        current = name
        pins[current] = (version, [])
    return pins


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

    def test_US1_AS6_the_lock_pins_every_package_exactly_with_hashes_and_holds_the_dev_group(self) -> None:
        pins = parse_lock((PYTHON_DIR / "requirements-dev.txt").read_text(encoding="utf-8"))
        self.assertTrue(pins, "the lock file holds no pin")
        for name, (version, hashes) in pins.items():
            with self.subTest(package=name):
                self.assertRegex(version, r"^\d+(\.\d+)+$")
                self.assertTrue(hashes, "a pin without a hash")
                for digest in hashes:
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")
        for pin in PYPROJECT["dependency-groups"]["dev"]:
            name, version = pin.split("==")
            self.assertEqual(version, pins[name][0])

    @unittest.skipUnless(sys.prefix != sys.base_prefix, "needs the virtual environment the locked tools are installed in")
    def test_US1_AS6_the_lock_covers_exactly_what_is_installed_in_the_environment(self) -> None:
        pins = {normalise(name) for name in parse_lock((PYTHON_DIR / "requirements-dev.txt").read_text(encoding="utf-8"))}
        installed = {normalise(dist.metadata["Name"]) for dist in metadata.distributions()} - {"pip", "setuptools", "wheel", "craticula-python-skeleton"}
        self.assertEqual(installed, pins)

    def test_US3_AS5_the_readme_says_the_driver_is_a_skeleton_covering_one_family(self) -> None:
        readme = (PYTHON_DIR / "README.md").read_text(encoding="utf-8")
        for needle in ("skeleton", "sort-paging", "PostgreSQL", "not published"):
            self.assertIn(needle, readme)

    def test_US2_AS1_the_spec_version_equals_spec_version_file(self) -> None:
        self.assertEqual((REPO / "spec" / "VERSION").read_text(encoding="utf-8").strip(), SPEC_VERSION)


if __name__ == "__main__":
    unittest.main()
