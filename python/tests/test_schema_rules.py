from __future__ import annotations

import copy
import unittest

from craticula.errors import CompileError
from craticula.limits import DEFAULT_LIMITS, create_limits
from craticula.schema import check_columns, parse_schema

from .helpers import field, make_schema, pair_of

BASE: dict[str, object] = {"mode": "strict", "source": "t", "stableKey": "id", "fields": {"id": field("int64")}}


def with_change(**top: object) -> dict[str, object]:
    schema = copy.deepcopy(BASE)
    schema.update(top)
    return schema


def with_field(**extra: object) -> dict[str, object]:
    return with_change(fields={"id": field("int64"), "f": {"type": "string", **extra}})


class SchemaRuleTests(unittest.TestCase):
    def refused(self, value: object) -> str:
        with self.assertRaises(CompileError) as caught:
            parse_schema(value)
        self.assertEqual("InvalidSchema", caught.exception.kind)
        return caught.exception.message

    def test_US1_AS2_a_schema_with_a_named_problem_is_refused(self) -> None:
        cases: list[tuple[object, str]] = [
            ([], "must be a JSON object"),
            (with_change(extra=1), "unknown member 'extra'"),
            (with_change(mode="loose"), "mode must be"),
            (with_change(source=""), "source must be a non-empty string"),
            (with_change(stableKey=5), "stableKey must be"),
            (with_change(stableKey="missing"), "not a declared field"),
            (with_change(fields={}), "at least one field"),
            (with_change(fields=[]), "at least one field"),
            (with_change(fields={"id": 3}), "must be an object"),
            (with_change(fields={"id": {"physical": {}}}), "no declared type"),
            (with_change(fields={"id": {"type": "money"}}), "no declared type"),
            (with_field(unknown=1), "unknown member 'unknown'"),
            (with_field(filterable="yes"), "filterable must be true or false"),
            (with_field(aggregatable=["sum", "sum"]), "distinct functions"),
            (with_field(aggregatable=["median"]), "distinct functions"),
            (with_field(aggregatable="sum"), "distinct functions"),
            (with_field(aggregatable=[{"a": 1}]), "distinct functions"),
            (with_field(text=3), "text must be an object"),
            (with_field(text={"extra": 1}), "unknown member"),
            (with_field(text={"caseSensitivity": "maybe"}), "caseSensitivity"),
            (with_field(text={"searchMode": "fuzzy"}), "searchMode"),
            (with_field(format=3), "format must be an object"),
            (with_field(format={"decimalSeparator": ",."}), "at most 1 characters"),
            (with_field(format={"extra": 1}), "unknown member"),
            (with_field(label=""), "label must be a non-empty string"),
            (with_field(physical=3), "physical must be an object"),
            (with_field(physical={"oracle": {}}), "unknown member 'oracle'"),
            (with_field(physical={"sql": 3}), "physical.sql must be an object"),
            (with_field(physical={"sql": {}}), "exactly one of"),
            (with_field(physical={"sql": {"column": "a", "expression": "b"}}), "exactly one of"),
            (with_field(physical={"sql": {"column": ""}}), "non-empty string"),
            (with_field(physical={"mongo": 3}), "mongo must be an object"),
            (with_field(physical={"mongo": {"path": "a", "x": 1}}), "unknown member"),
            (with_field(physical={"search": 3}), "search must be an object"),
            (with_field(physical={"search": {"field": ""}}), "non-empty string"),
            (with_field(physical={"search": {"field": "f", "other": 1}}), "unknown member"),
            (with_change(staticFilter={"type": "nope"}), "staticFilter is not a valid filter node"),
            (with_change(staticFilter=None), "staticFilter is not a valid filter node"),
        ]
        for value, fragment in cases:
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, self.refused(value))

    def test_a_full_field_is_read_with_every_member(self) -> None:
        parsed = parse_schema(
            with_change(
                fields={
                    "id": field("int64"),
                    "f": {
                        "type": "string",
                        "filterable": False,
                        "sortable": False,
                        "groupable": True,
                        "aggregatable": ["count"],
                        "exportable": False,
                        "label": "Name",
                        "text": {"caseSensitivity": "sensitive", "searchMode": "analyzed"},
                        "format": {"datePattern": "dd/MM/yyyy", "decimalSeparator": ","},
                        "physical": {
                            "sql": {"qualifiedColumn": "t.f"},
                            "mongo": {"path": "f"},
                            "search": {"field": "f", "keywordSubField": "f.kw", "normalizedSubField": "f.n"},
                        },
                    },
                },
                staticFilter={"type": "comparison", "field": "id", "op": "blank"},
            )
        )
        f = parsed.fields["f"]
        self.assertEqual(("string", False, False, True, ("count",), False, True, "analyzed", "Name"), (f.type, f.filterable, f.sortable, f.groupable, f.aggregatable, f.exportable, f.case_sensitive, f.search_mode, f.label))
        assert f.format is not None and f.search is not None and f.sql is not None
        self.assertEqual(("dd/MM/yyyy", ","), (f.format.date_pattern, f.format.decimal_separator))
        self.assertEqual(("f", "f.kw", "f.n", "f"), (f.search.field, f.search.keyword_sub_field, f.search.normalized_sub_field, f.mongo_path))
        self.assertEqual(("qualifiedColumn", "t.f"), (f.sql.kind, f.sql.text))
        with self.assertRaises(CompileError) as caught:
            _ = f.column
        self.assertEqual("Unsupported", caught.exception.kind)
        self.assertIsNotNone(parsed.static_filter)

    def test_a_field_with_no_sql_mapping_has_no_plain_column(self) -> None:
        parsed = parse_schema(with_change(fields={"id": {"type": "int64"}}))
        with self.assertRaises(CompileError) as caught:
            _ = parsed.fields["id"].column
        self.assertEqual("InvalidSchema", caught.exception.kind)

    def test_US1_AS5_prototype_like_names_are_plain_names(self) -> None:
        names = ["__class__", "__proto__", "constructor", "toString", "keys", "__dict__"]
        parsed = parse_schema(with_change(fields={"id": field("int64"), **{name: field("string") for name in names}}))
        self.assertEqual(["id", *names], list(parsed.fields))
        schema = make_schema()
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(("allowlist", "unknown-field"), pair_of(lambda n=name: check_columns(schema, [n], "filter")))

    def test_US1_AS6_integer_like_colids_keep_their_declared_order(self) -> None:
        parsed = parse_schema(with_change(stableKey="name", fields={"name": field("string"), "10": field("int64"), "2": field("int64"), "b": field("string")}))
        self.assertEqual(["name", "10", "2", "b"], list(parsed.fields))


class AllowlistTests(unittest.TestCase):
    def test_US1_AS3_strict_refuses_and_lenient_strips(self) -> None:
        strict = make_schema()
        self.assertEqual(("allowlist", "unknown-field"), pair_of(lambda: check_columns(strict, ["ghost"], "filter")))
        lenient = parse_schema({**{"mode": "lenient", "source": "t", "stableKey": "id"}, "fields": {"id": field("int64"), "name": field("string")}})
        self.assertEqual(["name"], check_columns(lenient, ["ghost", "name"], "filter"))

    def test_US1_AS4_filterable_false_is_refused_for_filters_set_values_and_group_keys_but_not_for_sorting_by_flag(self) -> None:
        schema = make_schema()
        for use in ("filter", "setValues", "groupKey"):
            with self.subTest(use=use):
                self.assertEqual(("allowlist", "field-not-filterable"), pair_of(lambda u=use: check_columns(schema, ["secret"], u)))
        self.assertEqual(("allowlist", "unknown-field"), pair_of(lambda: check_columns(schema, ["secret"], "sort")))
        self.assertEqual(["id", "name"], check_columns(schema, ["id", "name"], "sort"))
        self.assertEqual(["secret"], check_columns(schema, ["secret"], "group"))


class LimitTests(unittest.TestCase):
    def test_the_defaults_are_the_spec_values(self) -> None:
        self.assertEqual((8, 64, 1000, 1000, 10000, 1000, None), (DEFAULT_LIMITS.max_depth, DEFAULT_LIMITS.max_leaves, DEFAULT_LIMITS.max_in_values, DEFAULT_LIMITS.max_page_size, DEFAULT_LIMITS.max_set_values_results, DEFAULT_LIMITS.default_set_values_results, DEFAULT_LIMITS.max_query_time_ms))

    def test_US3_AS4_a_host_may_change_a_limit_and_nothing_may_switch_one_off(self) -> None:
        self.assertEqual(3, create_limits({"maxDepth": 3}).max_depth)
        self.assertEqual(5000, create_limits({"maxQueryTimeMs": 5000}).max_query_time_ms)
        for bad in (0, -1, 1.5, "8", None, True, 2**60):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                create_limits({"maxDepth": bad})
        with self.assertRaises(ValueError):
            create_limits({"maxDepths": 3})
        self.assertEqual(DEFAULT_LIMITS, create_limits())


if __name__ == "__main__":
    unittest.main()
