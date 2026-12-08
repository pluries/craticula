from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from craticula.errors import CompileError
from craticula.schema import GridSchema, check_columns, parse_schema

from .helpers import field

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "spec" / "fixtures"


def schema_with(mode: str, sortable: object = False) -> GridSchema:
    flags = {} if sortable is None else {"sortable": sortable}
    return parse_schema(
        {"mode": mode, "source": "t", "stableKey": "id", "fields": {"id": field("int64"), "cost": {"type": "decimal", **flags}}}
    )


class SortableFlagTests(unittest.TestCase):
    def test_US1_AS1_a_sort_on_a_not_sortable_field_is_refused_in_strict_mode(self) -> None:
        """US1-AS1."""
        with self.assertRaises(CompileError) as caught:
            check_columns(schema_with("strict"), ["cost"], "sort")
        self.assertEqual("allowlist", caught.exception.rejected_at)
        self.assertEqual("unknown-field", caught.exception.reason)

    def test_US1_AS2_lenient_mode_drops_the_sort_item_and_keeps_the_rest(self) -> None:
        """US1-AS2."""
        self.assertEqual(["id"], check_columns(schema_with("lenient"), ["id", "cost"], "sort"))

    def test_US1_AS3_a_field_with_sortable_absent_or_true_is_kept(self) -> None:
        """US1-AS3."""
        for sortable in (None, True):
            self.assertEqual(["cost"], check_columns(schema_with("strict", sortable), ["cost"], "sort"))

    def test_US1_AS1_the_shared_fixture_declares_the_field_not_sortable_and_names_the_reason(self) -> None:
        """US1-AS1."""
        folder = FIXTURES / "adversarial" / "029-sortable-false-in-sort-model"
        schema = json.loads((folder / "schema.json").read_text(encoding="utf-8"))
        request = json.loads((folder / "agGridRequest.json").read_text(encoding="utf-8"))
        expected = json.loads((folder / "expected" / "rejection.json").read_text(encoding="utf-8"))
        self.assertIs(False, schema["fields"]["costBasis"]["sortable"])
        self.assertEqual([{"colId": "costBasis", "sort": "asc"}], request["sortModel"])
        self.assertEqual(("allowlist", "unknown-field"), (expected["rejectedAt"], expected["reason"]))

    def test_US1_AS3_the_flag_changes_nothing_on_an_unrelated_copy_of_the_schema(self) -> None:
        """US1-AS3."""
        schema = copy.deepcopy({"mode": "strict", "source": "t", "stableKey": "id", "fields": {"id": field("int64")}})
        self.assertEqual(["id"], check_columns(parse_schema(schema), ["id"], "sort"))


class DatePatternScopeTests(unittest.TestCase):
    def test_US2_AS1_the_fixture_pins_an_unprefixed_formula_looking_date_cell(self) -> None:
        """US2-AS1."""
        folder = FIXTURES / "page-export" / "027-csv-writer-date-pattern-literal-not-hardened"
        schema = json.loads((folder / "schema.json").read_text(encoding="utf-8"))
        csv = (folder / "expected" / "export.csv").read_bytes().decode("utf-8-sig").split("\n")
        self.assertEqual("\\=dd", schema["fields"]["orderDate"]["format"]["datePattern"])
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
