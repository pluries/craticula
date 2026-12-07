from __future__ import annotations

import unittest
from datetime import datetime, timezone
from typing import Any

from craticula.agrid.filter_node import read_filter_node, read_typed_value, zone_shaped
from craticula.agrid.filters import merge_filters
from craticula.agrid.request import ParseOptions
from craticula.ir import FilterNodeIr

from .helpers import MALFORMED, UNCOERCIBLE, UNKNOWN_OPERATOR, make_schema, pair_of, parse

NOW = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc)
OPTIONS = ParseOptions(now=lambda: NOW)


def node(model: dict[str, Any], **extra: Any) -> FilterNodeIr:
    result = parse({"filterModel": model, **extra}, options=OPTIONS).ir.get("filter")
    assert result is not None
    return dict(result)


def refused(model: dict[str, Any], **extra: Any) -> tuple[str | None, str | None]:
    return pair_of(lambda: parse({"filterModel": model, **extra}, options=OPTIONS))


def text(op: str, **extra: Any) -> dict[str, Any]:
    return {"filterType": "text", "type": op, **extra}


class TextAndNumberTests(unittest.TestCase):
    def test_US2_AS3_the_text_operators(self) -> None:
        mapping = {"equals": "eq", "notEqual": "neq", "contains": "contains", "notContains": "notContains", "startsWith": "startsWith", "endsWith": "endsWith"}
        for wire, op in mapping.items():
            with self.subTest(op=wire):
                self.assertEqual({"type": "comparison", "field": "name", "op": op, "value": {"type": "string", "value": "x"}}, node({"name": text(wire, filter="x")}))
        self.assertEqual({"type": "comparison", "field": "name", "op": "blank"}, node({"name": text("blank")}))
        self.assertEqual({"type": "comparison", "field": "name", "op": "notBlank"}, node({"name": text("notBlank")}))

    def test_text_refusals(self) -> None:
        self.assertEqual(UNKNOWN_OPERATOR, refused({"name": text("matches", filter="x")}))
        self.assertEqual(MALFORMED, refused({"name": text("equals")}))
        self.assertEqual(MALFORMED, refused({"name": text("equals", filter=5)}))
        self.assertEqual(MALFORMED, refused({"name": {"filterType": "text"}}))
        self.assertEqual(MALFORMED, refused({"name": {"type": "equals"}}))
        self.assertEqual(MALFORMED, refused({"name": 3}))
        self.assertEqual(UNKNOWN_OPERATOR, refused({"name": {"filterType": "color", "type": "equals"}}))

    def test_US2_AS3_the_number_operators_keep_the_text_of_the_number(self) -> None:
        mapping = {"equals": "eq", "notEqual": "neq", "lessThan": "lt", "lessThanOrEqual": "lte", "greaterThan": "gt", "greaterThanOrEqual": "gte"}
        for wire, op in mapping.items():
            with self.subTest(op=wire):
                self.assertEqual(op, node({"age": {"filterType": "number", "type": wire, "filter": 5}})["op"])
        self.assertEqual("1.5", node({"price": {"filterType": "number", "type": "equals", "filter": 1.5}})["value"]["value"])
        self.assertEqual("5", node({"age": {"filterType": "number", "type": "equals", "filter": 5}})["value"]["value"])
        self.assertEqual("9007199254740993", node({"age": {"filterType": "number", "type": "equals", "filter": 9007199254740993}})["value"]["value"])
        self.assertEqual("7", node({"age": {"filterType": "number", "type": "equals", "filter": "7"}})["value"]["value"])
        self.assertEqual("blank", node({"age": {"filterType": "number", "type": "blank"}})["op"])

    def test_number_refusals(self) -> None:
        self.assertEqual(UNKNOWN_OPERATOR, refused({"age": {"filterType": "number", "type": "inRange", "filter": 1, "filterTo": 2}}))
        self.assertEqual(UNKNOWN_OPERATOR, refused({"age": {"filterType": "number", "type": "about", "filter": 1}}))
        self.assertEqual(MALFORMED, refused({"age": {"filterType": "number", "type": "equals", "filter": True}}))
        self.assertEqual(MALFORMED, refused({"age": {"filterType": "number", "type": "equals"}}))

    def test_the_number_text_of_a_float_is_the_text_as_written(self) -> None:
        import json

        from craticula.agrid.request import parse_request
        from craticula.jsonio import read_json

        raw = '{"startRow":0,"endRow":10,"filterModel":{"price":{"filterType":"number","type":"equals","filter":1.50}}}'
        ir = parse_request(read_json(raw), make_schema()).ir
        self.assertEqual("1.50", ir["filter"]["value"]["value"])
        self.assertEqual(json.loads(raw)["filterModel"]["price"]["filter"], 1.5)


class CombinedTests(unittest.TestCase):
    def test_conditions_condition1_and_the_operator(self) -> None:
        a, b = text("equals", filter="a"), text("contains", filter="b")
        self.assertEqual("and", node({"name": {"filterType": "text", "operator": "AND", "conditions": [a, b]}})["type"])
        self.assertEqual("or", node({"name": {"filterType": "text", "operator": "OR", "condition1": a, "condition2": b}})["type"])
        self.assertEqual("eq", node({"name": {"filterType": "text", "operator": "OR", "conditions": [a]}})["op"])

    def test_combined_refusals(self) -> None:
        a = text("equals", filter="a")
        for entry in (
            {"filterType": "text", "operator": "AND", "conditions": "x"},
            {"filterType": "text", "operator": "AND", "conditions": []},
            {"filterType": "text", "operator": "AND", "conditions": None},
            {"filterType": "text", "operator": "AND", "condition1": a},
            {"filterType": "text", "operator": "XOR", "condition1": a, "condition2": a},
            {"filterType": "text", "conditions": [a, a]},
            {"filterType": "text", "operator": "AND", "condition1": None, "condition2": a},
        ):
            with self.subTest(entry=str(entry)[:60]):
                self.assertEqual(MALFORMED, refused({"name": entry}))

    def test_a_multi_filter_ands_its_models_and_skips_null_ones(self) -> None:
        a = text("equals", filter="a")
        self.assertEqual("and", node({"name": {"filterType": "multi", "filterModels": [a, None, text("contains", filter="b")]}})["type"])
        self.assertEqual("eq", node({"name": {"filterType": "multi", "filterModels": [None, a]}})["op"])
        self.assertIsNone(parse({"filterModel": {"name": {"filterType": "multi", "filterModels": [None]}}}).ir.get("filter"))
        self.assertEqual(MALFORMED, refused({"name": {"filterType": "multi"}}))
        self.assertEqual(MALFORMED, refused({"name": {"filterType": "multi", "filterModels": [3]}}))

    def test_the_columns_of_a_model_are_anded_in_the_order_of_the_model(self) -> None:
        tree = node({"age": {"filterType": "number", "type": "equals", "filter": 1}, "name": text("blank"), "id": {"filterType": "number", "type": "blank"}})
        self.assertEqual(["age", "name", "id"], [child["field"] for child in tree["nodes"]])

    def test_the_filter_model_shape(self) -> None:
        self.assertEqual(MALFORMED, pair_of(lambda: parse({"filterModel": []})))
        self.assertIsNone(parse({"filterModel": {}}).ir.get("filter"))
        self.assertIsNone(parse({"filterModel": None}).ir.get("filter"))


class SetAndDateTests(unittest.TestCase):
    def test_set_filters(self) -> None:
        self.assertEqual({"type": "comparison", "field": "name", "op": "in", "values": [{"type": "string", "value": "a"}, {"type": "string", "value": "b"}]}, node({"name": {"filterType": "set", "values": ["a", "b"]}}))
        self.assertEqual("true", node({"active": {"filterType": "set", "values": ["true"]}})["op"])
        self.assertEqual("in", node({"active": {"filterType": "set", "values": ["true", "false"]}})["op"])
        self.assertEqual("in", node({"name": {"filterType": "set", "values": ["true"]}})["op"])
        self.assertEqual({"type": "string", "value": "2026-01-01T00:00:00Z"}, node({"seen": {"filterType": "set", "values": ["2026-01-01T00:00:00Z"]}})["values"][0])
        self.assertEqual({"type": "date", "value": "2026-01-02"}, node({"born": {"filterType": "set", "values": ["2026-01-02"]}})["values"][0])
        for entry in ({"filterType": "set"}, {"filterType": "set", "values": None}, {"filterType": "set", "values": "a"}, {"filterType": "set", "values": [1]}):
            with self.subTest(entry=str(entry)):
                self.assertEqual(MALFORMED, refused({"name": entry}))
        self.assertEqual(UNCOERCIBLE, refused({"born": {"filterType": "set", "values": ["nonsense"]}}))

    def test_US2_AS4_date_conditions_resolve_in_the_zone_the_request_names(self) -> None:
        self.assertEqual({"type": "date", "value": "2026-01-02"}, node({"born": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-02 00:00:00"}})["value"])
        self.assertEqual({"type": "datetime", "value": "2026-01-02T05:00:00Z", "zone": "America/New_York"}, node({"seen": {"filterType": "date", "type": "greaterThan", "dateFrom": "2026-01-02 00:00:00"}}, requestContext={"zone": "America/New_York"})["value"])
        self.assertEqual("2026-01-02T00:00:00Z", node({"seen": {"filterType": "date", "type": "lessThan", "dateFrom": "2026-01-02"}})["value"]["value"])
        self.assertEqual({"type": "string", "value": "2026-01-02"}, node({"name": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-02"}})["value"])
        self.assertEqual("blank", node({"born": {"filterType": "date", "type": "blank"}})["op"])

    def test_date_refusals(self) -> None:
        self.assertEqual(MALFORMED, refused({"born": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-02 10:00:00"}}))
        self.assertEqual(UNCOERCIBLE, refused({"born": {"filterType": "date", "type": "equals", "dateFrom": "02/01/2026"}}))
        self.assertEqual(MALFORMED, refused({"born": {"filterType": "date", "type": "equals"}}))
        self.assertEqual(UNKNOWN_OPERATOR, refused({"born": {"filterType": "date", "type": "inRange", "dateFrom": "2026-01-01"}}))
        self.assertEqual(UNKNOWN_OPERATOR, refused({"born": {"filterType": "date", "type": "someday"}}))
        self.assertEqual(MALFORMED, refused({"born": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-02"}}, requestContext={"zone": "Mars/Phobos"}))
        self.assertEqual(MALFORMED, refused({"born": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-02"}}, requestContext={"zone": 5}))
        self.assertEqual(MALFORMED, refused({"born": {"filterType": "date", "type": "equals", "dateFrom": "2026-01-02"}}, requestContext=[1]))

    def test_presets_become_half_open_ranges_and_need_a_date_field(self) -> None:
        range_node = node({"born": {"filterType": "date", "type": "lastMonth"}})
        self.assertEqual(("inRange", {"type": "date", "value": "2026-02-01"}, {"type": "date", "value": "2026-03-01"}, True, False), (range_node["op"], range_node["from"], range_node["to"], range_node["fromInclusive"], range_node["toInclusive"]))
        moment = node({"seen": {"filterType": "date", "type": "today"}}, requestContext={"zone": "Asia/Tokyo"})
        self.assertEqual(("2026-03-14T15:00:00Z", "2026-03-15T15:00:00Z"), (moment["from"]["value"], moment["to"]["value"]))
        self.assertEqual(MALFORMED, refused({"name": {"filterType": "date", "type": "today"}}))


class CustomFilterTests(unittest.TestCase):
    def test_every_typed_value_and_operator_of_the_closed_set(self) -> None:
        values: list[dict[str, Any]] = [
            {"type": "string", "value": "x"},
            {"type": "int64", "value": 5},
            {"type": "int64", "value": 9007199254740993},
            {"type": "decimal", "value": "19.99"},
            {"type": "double", "value": 1.5},
            {"type": "boolean", "value": True},
            {"type": "date", "value": "2026-01-02"},
            {"type": "datetime", "value": "2026-01-02T03:04:05Z", "zone": "Europe/Paris"},
            {"type": "null"},
        ]
        for value in values:
            with self.subTest(type=value["type"]):
                node_value = read_filter_node({"type": "comparison", "field": "f", "op": "eq", "value": value})
                self.assertEqual(value["type"], node_value["value"]["type"])
        for op in ("blank", "notBlank", "true", "false"):
            self.assertEqual(op, read_filter_node({"type": "comparison", "field": "f", "op": op})["op"])
        for op in ("eq", "neq", "gt", "gte", "lt", "lte", "contains", "notContains", "startsWith", "endsWith"):
            self.assertEqual(op, read_filter_node({"type": "comparison", "field": "f", "op": op, "value": {"type": "string", "value": "x"}})["op"])
        for op in ("in", "notIn"):
            self.assertEqual(2, len(read_filter_node({"type": "comparison", "field": "f", "op": op, "values": [{"type": "null"}, {"type": "boolean", "value": False}]})["values"]))
        in_range = read_filter_node({"type": "comparison", "field": "f", "op": "inRange", "from": {"type": "int64", "value": 1}, "to": {"type": "int64", "value": 2}, "fromInclusive": True, "toInclusive": False})
        self.assertEqual((True, False), (in_range["fromInclusive"], in_range["toInclusive"]))
        tree = read_filter_node({"type": "and", "nodes": [{"type": "not", "node": {"type": "comparison", "field": "f", "op": "blank"}}, {"type": "or", "nodes": [{"type": "comparison", "field": "g", "op": "true"}]}]})
        self.assertEqual(["not", "or"], [child["type"] for child in tree["nodes"]])

    def test_big_int64_values_keep_their_digits_and_a_double_is_a_float(self) -> None:
        self.assertEqual("9007199254740993", read_typed_value({"type": "int64", "value": 9007199254740993}, "v")["value"])
        self.assertEqual(5, read_typed_value({"type": "int64", "value": 5}, "v")["value"])
        self.assertEqual(1.5, read_typed_value({"type": "double", "value": 1.5}, "v")["value"])
        self.assertEqual(3.0, read_typed_value({"type": "double", "value": 3}, "v")["value"])

    def test_every_shape_the_schema_refuses_is_refused(self) -> None:
        comparison = {"type": "comparison", "field": "f", "op": "blank"}
        bad_values: list[Any] = [
            [],
            {"type": "string"},
            {"type": "string", "value": "x", "extra": 1},
            {"type": "string", "value": "x" * 8193},
            {"type": "int64", "value": 1.5},
            {"type": "int64", "value": True},
            {"type": "int64", "value": 2**63},
            {"type": "int64", "value": "5"},
            {"type": "decimal", "value": "1e5"},
            {"type": "decimal", "value": 5},
            {"type": "decimal", "value": "1" * 129},
            {"type": "double", "value": "1.5"},
            {"type": "boolean", "value": "true"},
            {"type": "date", "value": "2026-1-2"},
            {"type": "date", "value": 5},
            {"type": "datetime", "value": "2026-01-02", "zone": "UTC"},
            {"type": "datetime", "value": "2026-01-02T03:04:05Z"},
            {"type": "datetime", "value": "2026-01-02T03:04:05Z", "zone": "Not A Zone"},
            {"type": "datetime", "value": "2026-01-02T03:04:05Z", "zone": "Z" * 65},
            {"type": "null", "value": 1},
            {"type": "money", "value": 1},
        ]
        for value in bad_values:
            with self.subTest(value=str(value)[:50]):
                self.assertEqual(MALFORMED, pair_of(lambda v=value: read_typed_value(v, "v")))
        bad_nodes: list[Any] = [
            3,
            {"type": "xor"},
            {"type": "and", "nodes": []},
            {"type": "and", "nodes": "x"},
            {"type": "and", "nodes": [{"type": "comparison", "field": "f", "op": "blank"}], "extra": 1},
            {"type": "not", "node": 3},
            {"type": "comparison", "field": "f"},
            {"type": "comparison", "field": "", "op": "blank"},
            {"type": "comparison", "field": "f" * 257, "op": "blank"},
            {"type": "comparison", "field": "f", "op": "matches"},
            {**comparison, "extra": 1},
            {"type": "comparison", "field": "f", "op": "eq"},
            {"type": "comparison", "field": "f", "op": "in", "values": "x"},
            {"type": "comparison", "field": "f", "op": "inRange", "from": {"type": "null"}, "to": {"type": "null"}},
        ]
        for value in bad_nodes:
            with self.subTest(node=str(value)[:60]):
                self.assertEqual(MALFORMED, pair_of(lambda v=value: read_filter_node(v)))

    def test_zone_shapes_and_merging(self) -> None:
        for good in ("UTC", "Europe/Paris", "Etc/GMT+5", "America/Port-au-Prince"):
            self.assertTrue(zone_shaped(good))
        for bad in ("", "/", "A//B", "A B", "a.b", "é"):
            self.assertFalse(zone_shaped(bad))
        left, right = {"type": "comparison", "field": "a", "op": "blank"}, {"type": "comparison", "field": "b", "op": "blank"}
        self.assertIsNone(merge_filters(None, None))
        self.assertEqual(left, merge_filters(left, None))
        self.assertEqual(right, merge_filters(None, right))
        self.assertEqual({"type": "and", "nodes": [left, right]}, merge_filters(left, right))


if __name__ == "__main__":
    unittest.main()
