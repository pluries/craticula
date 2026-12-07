from __future__ import annotations

import json
import unittest
from pathlib import Path

from craticula.protocol import Answer, answer_for, hello_line

from .paths import FIXTURES


def artifact_cases(backend: str) -> list[Path]:
    return sorted(path for path in FIXTURES.glob("*/*") if (path / "expected" / f"{backend}.artifact.json").is_file())


def compiled_line(case: Path, backend: str) -> str:
    request = json.loads((case / "agGridRequest.json").read_text(encoding="utf-8"))
    schema = json.loads((case / "schema.json").read_text(encoding="utf-8"))
    outcome = answer_for(json.dumps({"id": case.name, "backend": backend, "schema": schema, "agGridRequest": request}))
    assert isinstance(outcome, Answer)
    return outcome.line


class DocumentFixtureTests(unittest.TestCase):
    def test_US1_AS1_US2_AS1_every_mongo_and_search_artifact_is_produced_with_its_key_order(self) -> None:
        counts = {"mongo": 232, "search": 231}
        for backend, count in counts.items():
            cases = artifact_cases(backend)
            self.assertEqual(count, len(cases), backend)
            for case in cases:
                expected = json.loads((case / "expected" / f"{backend}.artifact.json").read_text(encoding="utf-8"))
                reply = json.loads(compiled_line(case, backend))
                with self.subTest(backend=backend, case=f"{case.parent.name}/{case.name}"):
                    self.assertIn("artifact", reply)
                    # json.dumps keeps member order, so this compares the order too, as the runner does for MongoDB ($sort key order is semantic)
                    ordered = backend == "mongo"
                    self.assertEqual(json.dumps(expected, sort_keys=not ordered), json.dumps(reply["artifact"], sort_keys=not ordered))

    def test_US2_AS4_the_hello_declares_mongo_and_search_after_the_sql_dialects(self) -> None:
        self.assertEqual(["mongo", "search"], json.loads(hello_line())["hello"]["backends"][-2:])


if __name__ == "__main__":
    unittest.main()
