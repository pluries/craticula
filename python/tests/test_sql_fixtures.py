from __future__ import annotations

import json
import unittest
from pathlib import Path

from craticula.protocol import Answer, answer_for, hello_line

from .paths import FIXTURES

DIALECTS = ("postgres", "mssql", "mysql", "oracle", "sqlite")


def artifact_cases(dialect: str) -> list[Path]:
    return sorted(path for path in FIXTURES.glob("*/*") if (path / "expected" / f"{dialect}.artifact.json").is_file())


def compiled(case: Path, dialect: str) -> dict[str, object]:
    request = json.loads((case / "agGridRequest.json").read_text(encoding="utf-8"))
    schema = json.loads((case / "schema.json").read_text(encoding="utf-8"))
    outcome = answer_for(json.dumps({"id": case.name, "backend": dialect, "schema": schema, "agGridRequest": request}))
    assert isinstance(outcome, Answer)
    reply = json.loads(outcome.line)
    assert "artifact" in reply, (case.name, reply)
    return dict(reply["artifact"])


class SqlFixtureTests(unittest.TestCase):
    def test_US1_AS1_US2_AS1_every_artifact_of_every_sql_dialect_is_produced_text_for_text(self) -> None:
        counts = {"postgres": 246, "mssql": 61, "mysql": 57, "oracle": 55, "sqlite": 57}
        for dialect in DIALECTS:
            cases = artifact_cases(dialect)
            self.assertEqual(counts[dialect], len(cases), dialect)
            for case in cases:
                expected = json.loads((case / "expected" / f"{dialect}.artifact.json").read_text(encoding="utf-8"))
                with self.subTest(dialect=dialect, case=f"{case.parent.name}/{case.name}"):
                    self.assertEqual(expected, compiled(case, dialect))

    def test_US2_AS4_the_hello_declares_the_five_dialects_first_in_the_c_sharp_order(self) -> None:
        self.assertEqual([*DIALECTS, "mongo", "search"], json.loads(hello_line())["hello"]["backends"])

    def test_FR_006_a_changed_direction_changes_the_sql(self) -> None:
        case = next(path for path in artifact_cases("postgres") if path.parent.name == "sort-paging")
        request = json.loads((case / "agGridRequest.json").read_text(encoding="utf-8"))
        schema = json.loads((case / "schema.json").read_text(encoding="utf-8"))
        sort = request["sortModel"]
        self.assertTrue(sort, case.name)
        flipped = json.loads(json.dumps(request))
        flipped["sortModel"][0]["sort"] = "desc" if sort[0]["sort"] == "asc" else "asc"
        lines = [json.dumps({"id": "x", "backend": "postgres", "schema": schema, "agGridRequest": body}) for body in (request, flipped)]
        outcomes = [answer_for(line) for line in lines]
        sql = [json.loads(outcome.line)["artifact"]["sql"] for outcome in outcomes if isinstance(outcome, Answer)]
        self.assertEqual(2, len(sql))
        self.assertNotEqual(sql[0], sql[1])


if __name__ == "__main__":
    unittest.main()
