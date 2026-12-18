from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from craticula.protocol import Answer, answer_for

from .paths import FIXTURES, REPO

SORT_PAGING = FIXTURES / "sort-paging"


def cases() -> list[Path]:
    return sorted(path for path in SORT_PAGING.iterdir() if (path / "expected" / "postgres.artifact.json").is_file())


def request_line(case: Path, **changes: object) -> str:
    request = json.loads((case / "agGridRequest.json").read_text(encoding="utf-8"))
    request.update(changes)
    return json.dumps({"id": case.name, "backend": "postgres", "schema": json.loads((case / "schema.json").read_text(encoding="utf-8")), "agGridRequest": request})


def artifact_of(line: str) -> dict[str, object]:
    outcome = answer_for(line)
    assert isinstance(outcome, Answer), outcome
    reply = json.loads(outcome.line)
    assert "artifact" in reply, reply
    artifact: dict[str, object] = reply["artifact"]
    return artifact


class FixtureTests(unittest.TestCase):
    def test_US3_AS3_there_are_seventeen_sort_paging_cases_with_a_postgres_artifact(self) -> None:
        self.assertEqual(17, len(cases()))

    def test_US3_AS3_every_artifact_equals_the_expected_one_text_for_text(self) -> None:
        for case in cases():
            with self.subTest(case=case.name):
                expected = json.loads((case / "expected" / "postgres.artifact.json").read_text(encoding="utf-8"))
                actual = artifact_of(request_line(case))
                self.assertEqual(expected["sql"], actual["sql"])
                self.assertEqual(expected["params"], actual["params"])
                self.assertEqual([type(p) for p in expected["params"]], [type(p) for p in actual["params"]])  # type: ignore[attr-defined]

    def test_US3_AS4_a_different_sort_direction_changes_the_artifact_where_expected(self) -> None:
        case = SORT_PAGING / "001-single-key-string-asc-nulls-last-default"
        original = json.loads((case / "agGridRequest.json").read_text(encoding="utf-8"))
        flipped = [dict(entry, sort="desc") for entry in original["sortModel"]]
        before, after = artifact_of(request_line(case)), artifact_of(request_line(case, sortModel=flipped))
        self.assertNotEqual(before["sql"], after["sql"])
        self.assertIn("DESC NULLS FIRST", str(after["sql"]))
        self.assertIn("ASC NULLS LAST", str(before["sql"]))

    def test_US3_AS2_the_driver_never_reads_the_fixture_folder(self) -> None:
        source = "\n".join(path.read_text(encoding="utf-8") for path in (REPO / "python" / "src" / "craticula").glob("*.py"))
        for needle in ("pathlib", "open(", "read_text", "os.path", "glob", "fixtures/"):
            self.assertNotIn(needle, source)

    def test_US3_AS1_the_unchanged_runner_passes_the_family_for_postgres(self) -> None:
        result = subprocess.run(
            [sys.executable, str(REPO / "conformance" / "run.py"), "--driver", f'"{sys.executable}" "{REPO / "python" / "driver.py"}"', "--only", "sort-paging/*#postgres"],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"postgres\s+17\s+0\s+0")

    def test_US3_AS5_a_case_for_a_backend_outside_the_declared_ones_gets_an_error_not_a_pass(self) -> None:
        other = next(path for path in sorted(FIXTURES.iterdir()) if path.name == "operators")
        case = next(path for path in sorted(other.iterdir()) if (path / "expected" / "postgres.artifact.json").is_file())
        outcome = answer_for(request_line(case).replace('"backend": "postgres"', '"backend": "cassandra"', 1))
        assert isinstance(outcome, Answer)
        self.assertIn("error", json.loads(outcome.line))


if __name__ == "__main__":
    unittest.main()
