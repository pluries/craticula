from __future__ import annotations

import copy
import io
import json
import unittest

from craticula.compiler import compile_request
from craticula.driver import run
from craticula.errors import CompileError
from craticula.schema import parse_schema

INT32_MAX = 2**31 - 1
FIELD = {"type": "string", "physical": {"sql": {"column": "c"}}}
SCHEMA: dict[str, object] = {
    "mode": "strict",
    "source": "t",
    "stableKey": "id",
    "fields": {
        "id": {"type": "int64", "aggregatable": ["count"], "physical": {"sql": {"column": "id"}}},
        "name": {"type": "string", "physical": {"sql": {"column": "full_name"}}},
        "hidden": {"type": "string", "exportable": False, "sortable": False, "physical": {"sql": {"column": "hidden"}}},
        "code": {"type": "string", "text": {"caseSensitivity": "sensitive"}, "physical": {"sql": {"column": "code"}}},
    },
}


def schema_with(**changes: object) -> dict[str, object]:
    schema = copy.deepcopy(SCHEMA)
    schema.update(changes)
    return schema


def kind_of(schema: object, request: object) -> str:
    try:
        compile_request(schema, request)
    except CompileError as error:
        return error.kind
    return "accepted"


class SchemaTests(unittest.TestCase):
    def test_US1_AS2_a_schema_that_cannot_be_read_is_refused_with_the_right_kind(self) -> None:
        bad_fields = copy.deepcopy(SCHEMA)
        bad_fields["fields"] = {"id": "not an object"}
        no_type = copy.deepcopy(SCHEMA)
        no_type["fields"]["id"] = {"type": "money", "physical": {"sql": {"column": "id"}}}  # type: ignore[index]
        no_sql = copy.deepcopy(SCHEMA)
        no_sql["fields"]["id"] = {"type": "int64"}  # type: ignore[index]
        expression = copy.deepcopy(SCHEMA)
        expression["fields"]["id"] = {"type": "int64", "physical": {"sql": {"expression": "1+1"}}}  # type: ignore[index]
        empty_column = copy.deepcopy(SCHEMA)
        empty_column["fields"]["id"] = {"type": "int64", "physical": {"sql": {"column": ""}}}  # type: ignore[index]
        cases: list[tuple[object, str]] = [
            ("not an object", "InvalidSchema"),
            (schema_with(source=""), "InvalidSchema"),
            (schema_with(stableKey="missing"), "InvalidSchema"),
            (schema_with(fields=[]), "InvalidSchema"),
            (bad_fields, "InvalidSchema"),
            (no_type, "InvalidSchema"),
            (empty_column, "InvalidSchema"),
            (expression, "Unsupported"),
        ]
        for schema, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(expected, kind_of(schema, {}))
        # A field with no SQL mapping is read as a column of its own name (SQL-1), quoted.
        self.assertIn('ORDER BY "id"', compile_request(no_sql, {}).sql)

    def test_a_valid_schema_keeps_field_order_and_flags(self) -> None:
        parsed = parse_schema(SCHEMA)
        self.assertEqual(["id", "name", "hidden", "code"], list(parsed.fields))
        self.assertFalse(parsed.fields["hidden"].exportable)
        self.assertTrue(parsed.fields["code"].case_sensitive)
        self.assertFalse(parsed.fields["name"].case_sensitive)


class RequestTests(unittest.TestCase):
    def test_a_request_that_is_not_an_object_is_refused(self) -> None:
        self.assertEqual("InvalidRequest", kind_of(SCHEMA, []))

    def test_sort_model_shapes_are_checked(self) -> None:
        for sort_model in ("x", [3], [{"colId": 1, "sort": "asc"}], [{"colId": "name", "sort": "up"}]):
            with self.subTest(sort_model=str(sort_model)):
                self.assertEqual("InvalidRequest", kind_of(SCHEMA, {"sortModel": sort_model}))

    def test_a_field_that_is_not_sortable_is_refused(self) -> None:
        self.assertEqual("UnknownField", kind_of(SCHEMA, {"sortModel": [{"colId": "hidden", "sort": "asc"}]}))

    def test_the_window_members_are_32_bit_integers_as_in_the_csharp_reader(self) -> None:
        accepted: list[tuple[object, object]] = [(0, 10), (5, 15), (INT32_MAX - 10, INT32_MAX)]
        for start, end in accepted:
            self.assertEqual("accepted", kind_of(SCHEMA, {"startRow": start, "endRow": end}), (start, end))
        refused: list[tuple[object, object]] = [(0.0, 10.0), (1.0, 1e1), (0.5, 10), (None, 10), (0, None), (INT32_MAX + 1, INT32_MAX + 11), (-1, 5), (0, "10"), (False, 10), (0, 1.5), (5, 5)]
        for start, end in refused:
            self.assertEqual("InvalidRequest", kind_of(SCHEMA, {"startRow": start, "endRow": end}), (start, end))

    def test_US1_AS6_the_static_filter_is_injected_and_a_missing_one_is_an_invalid_schema(self) -> None:
        schema = schema_with(staticFilter={"type": "comparison", "field": "id", "op": "eq", "value": {"type": "int64", "value": 7}})
        artifact = compile_request(schema, {})
        self.assertIn('WHERE "id" = $1', artifact.sql)
        self.assertEqual(7, artifact.params[0])
        self.assertEqual("InvalidSchema", kind_of(schema_with(staticFilter=None), {}))

    def test_ignore_page_limit_is_refused_and_false_is_ignored(self) -> None:
        self.assertEqual("InvalidRequest", kind_of(SCHEMA, {"startRow": 0, "endRow": 10, "ignorePageLimit": True}))
        self.assertEqual("accepted", kind_of(SCHEMA, {"startRow": 0, "endRow": 10, "ignorePageLimit": False}))

    def test_the_export_members_need_a_known_format_and_a_sensible_scope_and_columns(self) -> None:
        cases: list[tuple[dict[str, object], str]] = [
            ({"exportScope": "all"}, "InvalidRequest"),
            ({"exportColumns": [{"colId": "id"}]}, "InvalidRequest"),
            ({"exportFormat": "xlsx", "exportScope": "all"}, "InvalidRequest"),
            ({"exportFormat": 7, "exportScope": "all"}, "InvalidRequest"),
            ({"exportFormat": "csv", "exportScope": "all", "exportColumns": []}, "InvalidRequest"),
            ({"exportFormat": "csv", "exportScope": "all", "startRow": "x", "endRow": 10}, "InvalidRequest"),
            ({"exportFormat": "csv", "exportScope": "all", "startRow": 0}, "InvalidRequest"),
            ({"exportFormat": "csv"}, "accepted"),
        ]
        for request, expected in cases:
            with self.subTest(request=str(request)):
                self.assertEqual(expected, kind_of(SCHEMA, request))
        self.assertNotIn("LIMIT", compile_request(SCHEMA, {"exportFormat": "csv"}).sql)

    def test_the_members_the_parser_refuses_and_the_ones_it_compiles(self) -> None:
        cases: list[tuple[str, object, str]] = [
            ("customFilters", {"a": 1}, "InvalidRequest"),
            ("customFilters", {"type": "comparison", "field": "id", "op": "blank"}, "accepted"),
            ("valueCols", [{"id": "id", "aggFunc": "count"}], "accepted"),
            ("valueCols", [{"id": "x"}], "InvalidRequest"),
            ("pivotCols", [{"id": "x"}], "InvalidRequest"),
            ("pivotMode", True, "InvalidRequest"),
            ("groupKeys", [{"type": "string", "value": "a"}], "InvalidRequest"),
            ("setValuesRequest", {"colId": "name"}, "InvalidRequest"),
            ("requestContext", {"now": "x"}, "accepted"),
            ("requestContext", 5, "InvalidRequest"),
        ]
        for member, value, expected in cases:
            with self.subTest(member=member, expected=expected):
                self.assertEqual(expected, kind_of(SCHEMA, {member: value}))
        self.assertEqual("accepted", kind_of(SCHEMA, {"filterModel": {}, "rowGroupCols": [], "customFilters": None}))

    def test_export_requests(self) -> None:
        sql = compile_request(SCHEMA, {"exportFormat": "csv", "exportScope": "all"}).sql
        self.assertTrue(sql.startswith('SELECT "id", "full_name" AS "name", "code" FROM "t" ORDER BY'), sql)
        self.assertNotIn("LIMIT", sql)
        paged = compile_request(SCHEMA, {"exportFormat": "tsv", "exportScope": "page", "startRow": 10, "endRow": 20})
        self.assertIn("LIMIT $1 OFFSET $2", paged.sql)
        self.assertEqual([10, 10], paged.params)
        custom = compile_request(SCHEMA, {"exportFormat": "csv", "exportScope": "all", "exportColumns": [{"colId": "name", "header": "Name"}, {"colId": "id"}]})
        self.assertTrue(custom.sql.startswith('SELECT "full_name" AS "name", "id" FROM "t" ORDER BY'), custom.sql)
        self.assertEqual("InvalidRequest", kind_of(SCHEMA, {"exportFormat": "csv", "exportScope": "some"}))

    def test_a_schema_with_no_exportable_field_cannot_export(self) -> None:
        schema = copy.deepcopy(SCHEMA)
        for field in schema["fields"].values():  # type: ignore[attr-defined]
            field["exportable"] = False
        self.assertEqual("InvalidRequest", kind_of(schema, {"exportFormat": "csv", "exportScope": "all"}))

    def test_the_stable_key_tiebreaker_follows_the_sort(self) -> None:
        sql = compile_request(SCHEMA, {"sortModel": [{"colId": "name", "sort": "desc"}, {"colId": "name", "sort": "asc"}]}).sql
        self.assertEqual(1, sql.count('"full_name"'))
        self.assertIn('ORDER BY "full_name" COLLATE craticula_ci DESC NULLS FIRST, "id" ASC NULLS LAST', sql)
        sensitive = compile_request(SCHEMA, {"sortModel": [{"colId": "code", "sort": "asc"}]}).sql
        self.assertNotIn("COLLATE", sensitive)


class DriverLoopTests(unittest.TestCase):
    def run_loop(self, payload: bytes) -> tuple[int, bytes, str]:
        out, err = io.BytesIO(), io.StringIO()
        code = run(io.BytesIO(payload), out, err)
        return code, out.getvalue(), err.getvalue()

    def test_US2_AS5_the_loop_prints_the_hello_answers_each_line_and_returns_zero(self) -> None:
        request = json.dumps({"id": "a", "backend": "postgres", "schema": SCHEMA, "agGridRequest": {}}).encode("utf-8")
        code, out, err = self.run_loop(request + b"\r\n\r\n" + request + b"\n")
        self.assertEqual((0, ""), (code, err))
        self.assertEqual(3, len(out.splitlines()))

    def test_US2_AS5_a_line_without_an_id_returns_one_and_names_the_line(self) -> None:
        code, out, err = self.run_loop(b'{"x": 1}\n')
        self.assertEqual(1, code)
        self.assertIn("request line 1 cannot be answered", err)
        self.assertEqual(1, len(out.splitlines()))

    def test_a_line_that_is_not_utf8_returns_one(self) -> None:
        code, _, err = self.run_loop(b'{"id": "\xff"}\n')
        self.assertEqual(1, code)
        self.assertIn("not valid UTF-8", err)


if __name__ == "__main__":
    unittest.main()
