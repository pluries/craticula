from __future__ import annotations

import unittest
from typing import Any

from craticula.agrid.request import ParseOptions, parse_request, parse_set_values
from craticula.errors import CompileError
from craticula.schema import FieldFormat

from .helpers import MALFORMED, UNKNOWN_OPERATOR, field, make_schema, pair_of, parse

NAME_COL = {"id": "name", "field": "name"}


def refused(extra: dict[str, Any], options: ParseOptions | None = None) -> tuple[str | None, str | None]:
    return pair_of(lambda: parse(extra, options=options))


class RequestShapeTests(unittest.TestCase):
    def test_a_row_request_must_be_an_object_without_the_other_envelopes(self) -> None:
        schema = make_schema()
        self.assertEqual(MALFORMED, pair_of(lambda: parse_request([], schema)))
        self.assertEqual(MALFORMED, refused({"setValuesRequest": {"colId": "name", "filterModel": {}}}))
        self.assertEqual(MALFORMED, refused({"pivotMode": True}))
        self.assertEqual(MALFORMED, refused({"pivotCols": [{"id": "x"}]}))
        self.assertIsNone(parse({"pivotMode": False, "pivotCols": []}).export)

    def test_US2_AS5_the_page(self) -> None:
        self.assertEqual({"mode": "range", "startRow": 20, "endRow": 40}, parse({"startRow": 20, "endRow": 40}).ir["page"])
        self.assertEqual({"mode": "range", "startRow": 0, "endRow": 100}, parse({"startRow": None, "endRow": None}).ir["page"])
        self.assertEqual({"mode": "range", "startRow": 0, "endRow": 25}, parse({"startRow": None, "endRow": None}, options=ParseOptions(default_page_size=25)).ir["page"])
        self.assertEqual({"mode": "none"}, parse({"startRow": None, "endRow": None, "ignorePageLimit": True}, options=ParseOptions(allow_unbounded_rows=True)).ir["page"])
        self.assertEqual(MALFORMED, refused({"startRow": 0, "endRow": None}))
        self.assertEqual(MALFORMED, refused({"startRow": None, "endRow": 10}))
        for window in ((-1, 5), (5, 5), (5, 4), ("0", 5), (0, 1.5), (True, 5), (0, 2**31)):
            with self.subTest(window=window):
                self.assertEqual(MALFORMED, refused({"startRow": window[0], "endRow": window[1]}))
        self.assertEqual(MALFORMED, refused({"ignorePageLimit": "yes"}))
        with self.assertRaises(CompileError):
            parse({"ignorePageLimit": True})
        with self.assertRaises(ValueError):
            parse({"startRow": None, "endRow": None}, options=ParseOptions(default_page_size=0))
        with self.assertRaises(ValueError):
            parse({"startRow": None, "endRow": None}, options=ParseOptions(default_page_size=True))

    def test_the_request_context_zone_and_clock_belong_to_the_request_or_the_host(self) -> None:
        self.assertEqual(MALFORMED, refused({"requestContext": "x"}))
        self.assertEqual(MALFORMED, refused({"requestContext": {"zone": 3}}))
        self.assertEqual({"mode": "range", "startRow": 0, "endRow": 100}, parse({"requestContext": None}).ir["page"])
        self.assertEqual(MALFORMED, pair_of(lambda: parse({"filterModel": {"born": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-01"}}}, options=ParseOptions(default_zone="Mars/Phobos"))))


class SortTests(unittest.TestCase):
    def test_sort_items_carry_the_default_null_position(self) -> None:
        sort = parse({"sortModel": [{"colId": "name", "sort": "asc"}, {"colId": "age", "sort": "desc"}]}).ir["sort"]
        self.assertEqual([("name", "asc", "last"), ("age", "desc", "first")], [(item["field"], item["direction"], item["nullsPosition"]) for item in sort])
        self.assertNotIn("sort", parse({"sortModel": []}).ir)

    def test_sort_refusals(self) -> None:
        for model in ("x", [3], [{"sort": "asc"}], [{"colId": "", "sort": "asc"}], [{"colId": "name", "sort": "up"}], [{"colId": "name"}]):
            with self.subTest(model=str(model)):
                self.assertEqual(MALFORMED, refused({"sortModel": model}))

    def test_US2_AS5_the_auto_group_column_resolves_to_the_group_column_of_the_level_on_show(self) -> None:
        groups = {"rowGroupCols": [{"id": "name", "field": "name"}, {"id": "born", "field": "born"}]}
        top = parse({**groups, "sortModel": [{"colId": "ag-Grid-AutoColumn", "sort": "asc"}]}).ir["sort"]
        self.assertEqual(["name"], [item["field"] for item in top])
        second = parse({**groups, "groupKeys": [{"type": "string", "value": "a"}], "sortModel": [{"colId": "ag-Grid-AutoColumn", "sort": "desc"}]}).ir["sort"]
        self.assertEqual(["born"], [item["field"] for item in second])
        leaf = parse({**groups, "groupKeys": [{"type": "string", "value": "a"}, {"type": "date", "value": "2026-01-01"}], "sortModel": [{"colId": "ag-Grid-AutoColumn", "sort": "asc"}]}).ir
        self.assertNotIn("sort", leaf)
        named = parse({**groups, "sortModel": [{"colId": "ag-Grid-AutoColumn-born", "sort": "asc"}, {"colId": "born", "sort": "desc"}]}).ir["sort"]
        self.assertEqual(["born"], [item["field"] for item in named])
        unknown = parse({**groups, "sortModel": [{"colId": "ag-Grid-AutoColumn-ghost", "sort": "asc"}]}).ir["sort"]
        self.assertEqual("ag-Grid-AutoColumn-ghost", unknown[0]["field"])
        flat = parse({"sortModel": [{"colId": "ag-Grid-AutoColumn", "sort": "asc"}]}).ir["sort"]
        self.assertEqual("ag-Grid-AutoColumn", flat[0]["field"])

    def test_the_coupled_source_columns_after_an_auto_column_are_one_key(self) -> None:
        groups = {"rowGroupCols": [{"id": "name", "field": "name"}, {"id": "born", "field": "born"}]}
        sort = parse({**groups, "sortModel": [{"colId": "ag-Grid-AutoColumn", "sort": "asc"}, {"colId": "name", "sort": "desc"}, {"colId": "age", "sort": "asc"}, {"colId": "ag-Grid-AutoColumn", "sort": "desc"}]}).ir["sort"]
        self.assertEqual(["name", "age"], [item["field"] for item in sort])


class GroupTests(unittest.TestCase):
    def test_US2_AS5_groups_keys_and_aggregations(self) -> None:
        ir = parse(
            {
                "rowGroupCols": [NAME_COL, {"id": "born", "field": "born"}],
                "groupKeys": [{"type": "string", "value": "a"}],
                "valueCols": [{"id": "age", "field": "age", "aggFunc": "sum"}, {"id": "oldest", "field": "age", "aggFunc": "max"}, {"id": "age", "aggFunc": "min"}],
            }
        ).ir
        self.assertEqual({"groupCols": ["name", "born"], "groupKeys": [{"type": "string", "value": "a"}]}, ir["group"])
        self.assertEqual([{"field": "age", "func": "sum"}, {"field": "age", "func": "max", "alias": "oldest"}, {"field": "age", "func": "min"}], ir["aggregations"])

    def test_group_refusals(self) -> None:
        cases: list[tuple[dict[str, Any], tuple[str, str]]] = [
            ({"rowGroupCols": "x"}, MALFORMED),
            ({"rowGroupCols": [3]}, MALFORMED),
            ({"rowGroupCols": [{"field": "name"}]}, MALFORMED),
            ({"rowGroupCols": [{"id": ""}]}, MALFORMED),
            ({"rowGroupCols": [{"id": "x", "field": "f" * 257}]}, MALFORMED),
            ({"rowGroupCols": [{"id": f"c{i}"} for i in range(65)]}, MALFORMED),
            ({"groupKeys": [{"type": "string", "value": "a"}]}, MALFORMED),
            ({"rowGroupCols": [NAME_COL], "groupKeys": [{"type": "string", "value": "a"}, {"type": "string", "value": "b"}]}, MALFORMED),
            ({"rowGroupCols": [NAME_COL], "groupKeys": "x"}, MALFORMED),
            ({"rowGroupCols": [NAME_COL], "groupKeys": [{"type": "string", "value": "a"}] * 65}, MALFORMED),
            ({"rowGroupCols": [NAME_COL], "groupKeys": [5]}, MALFORMED),
            ({"valueCols": [{"id": "age"}]}, MALFORMED),
            ({"valueCols": [{"id": "age", "aggFunc": "median"}]}, UNKNOWN_OPERATOR),
            ({"valueCols": [{"id": "9x", "field": "age", "aggFunc": "sum"}]}, MALFORMED),
            ({"valueCols": [{"id": "a" * 65, "field": "age", "aggFunc": "sum"}]}, MALFORMED),
            ({"valueCols": [{"id": "age", "aggFunc": "sum"}, {"id": "age", "aggFunc": "sum"}]}, ("requestParsing", "duplicate-output-name")),
            ({"valueCols": [{"id": "age", "aggFunc": "sum"}, {"id": "total", "field": "age", "aggFunc": "sum"}, {"id": "age_sum", "field": "age", "aggFunc": "min"}, {"id": "age_sum", "field": "id", "aggFunc": "min"}]}, ("requestParsing", "duplicate-output-name")),
        ]
        for extra, expected in cases:
            with self.subTest(case=str(extra)[:70]):
                self.assertEqual(expected, refused(extra))

    def test_an_export_discards_group_state_and_skips_the_checks_of_a_grouped_query(self) -> None:
        ir = parse({"exportFormat": "csv", "rowGroupCols": [NAME_COL], "groupKeys": [{"type": "string", "value": "a"}] * 3, "valueCols": [{"id": "age", "aggFunc": "sum"}, {"id": "age", "aggFunc": "sum"}, {"id": "9x", "field": "age", "aggFunc": "sum"}]}).ir
        self.assertNotIn("group", ir)
        self.assertNotIn("aggregations", ir)


class ExportTests(unittest.TestCase):
    def test_US2_AS5_the_default_projection_is_the_exportable_fields_in_schema_order_with_labels_and_formats(self) -> None:
        schema = make_schema(
            {
                "id": field("int64", column="id"),
                "name": field("string", column="name", label="Name"),
                "price": field("decimal", column="price", format={"decimalSeparator": ","}),
                "secret": field("string", column="s", exportable=False),
            }
        )
        export = parse({"exportFormat": "csv"}, schema).export
        assert export is not None
        self.assertEqual(("csv", "all", ["id", "name", "price"]), (export.format, export.scope, export.columns))
        self.assertEqual(["id", "Name", "price"], [spec.header for spec in export.column_specs])
        self.assertEqual(FieldFormat(decimal_separator=","), export.column_specs[2].format)
        self.assertEqual({"mode": "none"}, parse({"exportFormat": "tsv", "exportScope": "all"}, schema).ir["page"])
        self.assertEqual({"mode": "range", "startRow": 0, "endRow": 100}, parse({"exportFormat": "csv", "exportScope": "page"}, schema).ir["page"])

    def test_the_wires_own_columns_headers_and_order(self) -> None:
        export = parse({"exportFormat": "csv", "exportColumns": [{"colId": "age", "header": "Years"}, {"colId": "name"}]}).export
        assert export is not None
        self.assertEqual((["age", "name"], ["Years", "name"]), (export.columns, [spec.header for spec in export.column_specs]))

    def test_export_refusals(self) -> None:
        cases: list[dict[str, Any]] = [
            {"exportScope": "all"},
            {"exportColumns": [{"colId": "name"}]},
            {"exportFormat": "xlsx"},
            {"exportFormat": "csv", "exportScope": "some"},
            {"exportFormat": "csv", "exportColumns": "x"},
            {"exportFormat": "csv", "exportColumns": []},
            {"exportFormat": "csv", "exportColumns": [3]},
            {"exportFormat": "csv", "exportColumns": [{"header": "x"}]},
            {"exportFormat": "csv", "exportColumns": [{"colId": "ghost"}]},
            {"exportFormat": "csv", "exportColumns": [{"colId": "secret"}]},
            {"exportFormat": "csv", "exportColumns": [{"colId": "name"}, {"colId": "name"}]},
        ]
        for extra in cases:
            with self.subTest(case=str(extra)):
                self.assertEqual(MALFORMED, refused(extra))
        none_exportable = make_schema({"id": field("int64", exportable=False)})
        self.assertEqual(MALFORMED, pair_of(lambda: parse({"exportFormat": "csv"}, none_exportable)))


class SetValuesTests(unittest.TestCase):
    def envelope(self, **extra: Any) -> dict[str, Any]:
        return {"setValuesRequest": {"colId": "name", "filterModel": {}, **extra}}

    def test_US2_AS5_the_envelope(self) -> None:
        parsed = parse_set_values(self.envelope(searchPrefix="ab", limit=20), make_schema())
        self.assertEqual(("name", "ab", 20), (parsed.set_values.col_id, parsed.set_values.search_prefix, parsed.set_values.limit))
        bare = parse_set_values(self.envelope(), make_schema())
        self.assertEqual((None, None, None, None), (bare.set_values.search_prefix, bare.set_values.limit, bare.native_filter, bare.custom_filters))
        filtered = parse_set_values(self.envelope(filterModel={"age": {"filterType": "number", "type": "equals", "filter": 1}}, customFilters={"type": "comparison", "field": "id", "op": "blank"}), make_schema())
        self.assertEqual(("comparison", "comparison"), (filtered.native_filter["type"], filtered.custom_filters["type"]))  # type: ignore[index]

    def test_set_values_refusals(self) -> None:
        schema = make_schema()
        cases: list[Any] = [
            [],
            {},
            {"setValuesRequest": 3},
            {"setValuesRequest": {"filterModel": {}}},
            {"setValuesRequest": {"colId": "", "filterModel": {}}},
            {"setValuesRequest": {"colId": "n" * 257, "filterModel": {}}},
            {"setValuesRequest": {"colId": "name"}},
            self.envelope(searchPrefix=""),
            self.envelope(searchPrefix=5),
            self.envelope(searchPrefix="x" * 8193),
            self.envelope(limit=0),
            self.envelope(limit="ten"),
        ]
        for value in cases:
            with self.subTest(value=str(value)[:60]):
                self.assertEqual(MALFORMED, pair_of(lambda v=value: parse_set_values(v, schema)))


if __name__ == "__main__":
    unittest.main()
