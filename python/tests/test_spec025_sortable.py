from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from craticula import compile_request
from craticula.errors import CompileError

from .helpers import field

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "spec" / "fixtures"


def schema(mode: str, cost_sortable: object = False) -> dict[str, Any]:
    flags: dict[str, Any] = {} if cost_sortable is None else {"sortable": cost_sortable}
    return {
        "mode": mode,
        "source": "t",
        "stableKey": "id",
        "fields": {
            "id": field("int64", column="id"),
            "name": field("string", column="name", groupable=True),
            "cost": field("decimal", column="cost", **flags),
        },
    }


def request(sort: list[dict[str, str]], leaf: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {
        "startRow": 0, "endRow": 10, "rowGroupCols": [], "valueCols": [], "pivotCols": [],
        "pivotMode": False, "groupKeys": [], "filterModel": None, "sortModel": sort,
    }
    if leaf:
        body["rowGroupCols"] = [{"id": "name", "displayName": "Name", "field": "name"}]
        body["groupKeys"] = [{"type": "string", "value": "x"}]
    return body


COST_ASC = [{"colId": "cost", "sort": "asc"}]


class SortableFlagTests(unittest.TestCase):
    def test_US1_AS1_a_sort_on_a_not_sortable_field_is_refused_in_strict_mode(self) -> None:
        """US1-AS1."""
        with self.assertRaises(CompileError) as caught:
            compile_request(schema("strict"), request(COST_ASC))
        self.assertEqual("allowlist", caught.exception.rejected_at)
        self.assertEqual("unknown-field", caught.exception.reason)

    def test_US1_AS1_the_flag_holds_at_a_drill_down_leaf_too(self) -> None:
        """US1-AS1, the grouped request fixture adversarial/030 pins."""
        with self.assertRaises(CompileError) as caught:
            compile_request(schema("strict"), request(COST_ASC, leaf=True))
        self.assertEqual(("allowlist", "unknown-field"), (caught.exception.rejected_at, caught.exception.reason))

    def test_US1_AS2_lenient_mode_drops_the_sort_item_and_keeps_the_rest(self) -> None:
        """US1-AS2."""
        for leaf in (False, True):
            sql = compile_request(schema("lenient"), request(COST_ASC + [{"colId": "name", "sort": "desc"}], leaf=leaf)).sql
            self.assertNotIn('"cost"', sql.split("ORDER BY")[1])
            self.assertIn('"name"', sql.split("ORDER BY")[1])

    def test_US1_AS3_a_field_with_sortable_absent_or_true_still_sorts(self) -> None:
        """US1-AS3."""
        for sortable in (None, True):
            sql = compile_request(schema("strict", sortable), request(COST_ASC)).sql
            self.assertIn('ORDER BY "cost" ASC', sql)

    def test_FR_003_the_appended_stable_key_tiebreaker_is_not_subject_to_the_flag(self) -> None:
        """SEM-6's minted tiebreaker is not a request sort item."""
        flat = schema("strict")
        flat["fields"]["id"] = field("int64", column="id", sortable=False)
        sql = compile_request(flat, request([{"colId": "name", "sort": "asc"}])).sql
        self.assertIn('NULLS LAST, "id" ASC NULLS LAST LIMIT', sql)


class DatePatternScopeTests(unittest.TestCase):
    def test_US2_AS1_the_fixture_pins_an_unprefixed_formula_looking_date_cell(self) -> None:
        """US2-AS1."""
        folder = FIXTURES / "page-export" / "027-csv-writer-date-pattern-literal-not-hardened"
        declared = json.loads((folder / "schema.json").read_text(encoding="utf-8"))
        csv = (folder / "expected" / "export.csv").read_bytes().decode("utf-8-sig").split("\n")
        self.assertEqual("\\=dd", declared["fields"]["orderDate"]["format"]["datePattern"])
        self.assertTrue(csv[1].startswith("1001;=05;"), csv[1])
        self.assertNotIn("'=", "\n".join(csv))

    def test_US2_AS2_semantics_md_states_both_rules(self) -> None:
        """US2-AS2."""
        text = (REPO / "spec" / "semantics.md").read_text(encoding="utf-8")
        self.assertIn("*A sort colId is held to `sortable` (SC-2).*", text)
        self.assertIn("a `date` or `datetime` cell is rendered", text)
        self.assertIn("`/026` and `/027`", text)


if __name__ == "__main__":
    unittest.main()
