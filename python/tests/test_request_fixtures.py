from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from craticula.agrid.request import parse_request, parse_set_values
from craticula.harness import harness_of
from craticula.jsonio import read_json
from craticula.protocol import Answer, answer_for
from craticula.schema import parse_schema

from .paths import FIXTURES, REPO

SPEC = REPO / "spec"


def folders() -> list[Path]:
    return sorted(path for category in FIXTURES.iterdir() if category.is_dir() and category.name != "schemas" for path in category.iterdir() if path.is_dir())


def accepted_cases() -> list[Path]:
    return [path for path in folders() if (path / "agGridRequest.json").is_file() and not (path / "expected" / "rejection.json").is_file()]


def rejection_cases() -> list[Path]:
    return [path for path in folders() if (path / "expected" / "rejection.json").is_file()]


def load(path: Path) -> Any:
    return read_json(path.read_text(encoding="utf-8"))


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SPEC / name).read_text(encoding="utf-8")))


class SchemaFixtureTests(unittest.TestCase):
    def test_US1_AS1_every_schema_of_the_tree_is_accepted_and_valid_under_the_json_schema(self) -> None:
        check = validator("grid-schema.schema.json")
        paths = [path / "schema.json" for path in folders() if (path / "schema.json").is_file()]
        self.assertGreaterEqual(len(paths), 284)
        problems: list[str] = []
        for path in paths:
            try:
                parse_schema(load(path))
                for error in check.iter_errors(json.loads(path.read_text(encoding="utf-8"))):
                    problems.append(f"{path.parent.name}: {error.message[:80]}")
            except Exception as error:  # the test names every failing fixture
                problems.append(f"{path.parent.name}: {error}")
        self.assertEqual([], problems)


class RequestFixtureTests(unittest.TestCase):
    def test_US2_AS1_US2_AS2_every_request_parses_and_its_ir_validates_against_the_json_schema(self) -> None:
        check = validator("ir.schema.json")
        cases = accepted_cases()
        self.assertGreaterEqual(len(cases), 251)
        problems: list[str] = []
        for case in cases:
            try:
                schema = parse_schema(load(case / "schema.json"))
                request = load(case / "agGridRequest.json")
                options = harness_of(request).options
                if isinstance(request, dict) and request.get("setValuesRequest") is not None:
                    parse_set_values(request, schema, options)
                    continue
                ir = parse_request(request, schema, options).ir
                for error in check.iter_errors(ir):
                    problems.append(f"{case.parent.name}/{case.name}: {error.message[:80]}")
            except Exception as error:
                problems.append(f"{case.parent.name}/{case.name}: {error}")
        self.assertEqual([], problems)

    def test_US2_AS6_parsing_twice_gives_equal_irs(self) -> None:
        for case in accepted_cases()[:60]:
            request = load(case / "agGridRequest.json")
            if isinstance(request, dict) and request.get("setValuesRequest") is not None:
                continue
            schema = parse_schema(load(case / "schema.json"))
            options = harness_of(request).options
            with self.subTest(case=case.name):
                self.assertEqual(parse_request(request, schema, options).ir, parse_request(request, schema, options).ir)


class RejectionFixtureTests(unittest.TestCase):
    def test_US3_AS2_there_are_35_rejection_fixtures_and_each_gets_its_stage_and_reason(self) -> None:
        cases = rejection_cases()
        self.assertEqual(35, len(cases))
        for case in cases:
            expected = json.loads((case / "expected" / "rejection.json").read_text(encoding="utf-8"))
            line = json.dumps({"id": "x", "kind": "rejection", "schema": json.loads((case / "schema.json").read_text(encoding="utf-8"))})
            line = line[:-1] + ', "agGridRequest": ' + (case / "agGridRequest.json").read_text(encoding="utf-8").replace("\n", " ") + "}"
            with self.subTest(case=case.name):
                outcome = answer_for(line)
                assert isinstance(outcome, Answer)
                error = json.loads(outcome.line).get("error", {})
                self.assertEqual((expected["rejectedAt"], expected["reason"]), (error.get("rejectedAt"), error.get("reason")))

    def test_US3_AS2_the_unchanged_runner_passes_the_35_rejection_cases(self) -> None:
        result = subprocess.run(
            [sys.executable, str(REPO / "conformance" / "run.py"), "--driver", f'"{sys.executable}" "{REPO / "python" / "driver.py"}"', "--only", "*#rejection"],
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"rejection\s+35\s+0\s+0")


if __name__ == "__main__":
    unittest.main()
