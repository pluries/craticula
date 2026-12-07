from __future__ import annotations

import json
import random
from pathlib import Path
import unittest
from typing import Any

from craticula.errors import CompileError
from craticula.jsonio import write_json
from craticula.mongo import builder as mongo
from craticula.mongo.ejson import encode_ejson
from craticula.mongo.regex import escape_regex
from craticula.search import builder as search
from craticula.search.escape import escape_search_regex, escape_wildcard
from craticula.search.json import encode_search, format_for
from craticula.schema import parse_schema

from .helpers import make_schema

FIELDS: dict[str, Any] = {
    "id": {"type": "int64", "physical": {"sql": {"column": "id"}, "mongo": {"path": "_k"}, "search": {"field": "id"}}},
    "name": {
        "type": "string",
        "groupable": True,
        "aggregatable": ["count"],
        "physical": {"sql": {"column": "name"}, "mongo": {"path": "n"}, "search": {"field": "name", "keywordSubField": "name.keyword", "normalizedSubField": "name.norm"}},
    },
    "code": {"type": "string", "text": {"caseSensitivity": "sensitive"}, "physical": {"sql": {"column": "code"}, "search": {"field": "code", "keywordSubField": "code.keyword"}}},
    "age": {"type": "int64", "aggregatable": ["sum", "min", "max", "avg", "count"], "physical": {"sql": {"column": "age"}}},
    "price": {"type": "decimal", "physical": {"sql": {"column": "price"}}},
    "born": {"type": "date", "physical": {"sql": {"column": "born"}}},
    "seen": {"type": "datetime", "physical": {"sql": {"column": "seen"}}},
    "active": {"type": "boolean", "physical": {"sql": {"column": "active"}}},
    "bare": {"type": "string", "physical": {"sql": {"column": "bare"}}},
}


def schema() -> Any:
    return parse_schema({"mode": "strict", "source": "t", "stableKey": "id", "fields": FIELDS})


def cmp(name: str, op: str, **extra: Any) -> dict[str, Any]:
    return {"type": "comparison", "field": name, "op": op, **extra}


def text(value: str) -> dict[str, Any]:
    return {"type": "string", "value": value}


def num(value: int) -> dict[str, Any]:
    return {"type": "int64", "value": value}


NONE = {"mode": "none"}


def m(filter_node: dict[str, Any] | None = None, **extra: Any) -> Any:
    return mongo.build(mongo.MongoRequest(schema=schema(), filter=filter_node, page=extra.pop("page", NONE), **extra))


def s(filter_node: dict[str, Any] | None = None, **extra: Any) -> Any:
    return search.build(search.SearchRequest(schema=schema(), filter=filter_node, page=extra.pop("page", NONE), **extra))


def kind_of(action: Any) -> str:
    try:
        action()
    except CompileError as error:
        return error.kind
    return ""


class EscapeAndEncodeTests(unittest.TestCase):
    def test_MDB_11_OSE_12_SEM_7_escapes(self) -> None:
        self.assertEqual("a\\.b\\*c\\ é1", escape_regex("a.b*c é1"))
        self.assertEqual("a\\.b\\(\\)é", escape_search_regex("a.b()é"))
        self.assertEqual("a\\*b\\?c\\\\", escape_wildcard("a*b?c\\"))

    def test_US1_AS2_values_are_wrapped_or_kept_as_data(self) -> None:
        fields = schema().fields
        self.assertEqual({"$numberDecimal": "1.50"}, encode_ejson({"type": "decimal", "value": "1.50"}, fields["price"], "price"))
        self.assertEqual({"$date": "2026-01-02T03:04:05Z"}, encode_ejson({"type": "datetime", "value": "2026-01-02T03:04:05Z"}, fields["seen"], "seen"))
        self.assertEqual(9007199254740993, encode_ejson({"type": "int64", "value": "9007199254740993"}, fields["age"], "age"))
        self.assertIsNone(encode_ejson({"type": "null"}, fields["age"], "age"))
        self.assertEqual("InvalidRequest", kind_of(lambda: encode_ejson(text("x"), fields["age"], "age")))
        self.assertEqual("2026-01-02T03:04:05.000Z", encode_search({"type": "datetime", "value": "2026-01-02T03:04:05Z"}, fields["seen"], "seen"))
        self.assertEqual("1.50", write_json(encode_search({"type": "decimal", "value": "1.50"}, fields["price"], "price")))
        self.assertEqual(5, encode_search(num(5), fields["age"], "age"))
        self.assertIsNone(encode_search({"type": "null"}, fields["age"], "age"))
        for bad in ("007", "1.", "-007.5"):
            self.assertEqual("InvalidRequest", kind_of(lambda b=bad: encode_search({"type": "decimal", "value": b}, fields["price"], "price")))
        self.assertEqual("InvalidRequest", kind_of(lambda: encode_search(text("x"), fields["age"], "age")))
        self.assertEqual(("strict_date", "strict_date_optional_time", None), (format_for("date"), format_for("datetime"), format_for("int64")))


class MongoTests(unittest.TestCase):
    def test_MDB_the_filter_operators(self) -> None:
        cases: dict[str, tuple[dict[str, Any], Any]] = {
            "eq": (cmp("age", "eq", value=num(1)), {"age": {"$eq": 1}}),
            "neq": (cmp("age", "neq", value=num(1)), {"$or": [{"age": {"$ne": 1}}, {"age": None}]}),
            "mapped": (cmp("id", "gt", value=num(1)), {"_k": {"$gt": 1}}),
            "blank-text": (cmp("name", "blank"), {"n": {"$in": [None, ""]}}),
            "notblank-number": (cmp("age", "notBlank"), {"age": {"$ne": None}}),
            "blank-number": (cmp("age", "blank"), {"age": None}),
            "true": (cmp("active", "true"), {"active": {"$eq": True}}),
            "in": (cmp("age", "in", values=[num(1), num(2)]), {"age": {"$in": [1, 2]}}),
            "in-empty": (cmp("age", "in", values=[]), {"age": {"$in": []}}),
            "notin": (cmp("age", "notIn", values=[num(1)]), {"$or": [{"age": {"$nin": [1]}}, {"age": None}]}),
            "range": (
                cmp("age", "inRange", **{"from": num(1), "to": num(5), "fromInclusive": True, "toInclusive": False}),
                {"age": {"$gte": 1, "$lt": 5}},
            ),
            "contains": (cmp("code", "contains", value=text("a.b")), {"code": {"$regex": "a\\.b"}}),
            "startswith-ci": (cmp("name", "startsWith", value=text("a")), {"n": {"$regex": "^a", "$options": "i"}}),
            "notcontains": (cmp("code", "notContains", value=text("a")), {"$or": [{"code": {"$not": {"$regex": "a"}}}, {"code": None}]}),
            "endswith": (cmp("code", "endsWith", value=text("a")), {"code": {"$regex": "a$"}}),
        }
        for label, (node, expected) in cases.items():
            with self.subTest(label):
                self.assertEqual(expected, m(node).pipeline[0]["$match"])

    def test_MDB_not_and_or_and_the_collation_wrapper(self) -> None:
        tree = {"type": "not", "node": {"type": "or", "nodes": [cmp("name", "eq", value=text("a")), cmp("age", "eq", value=num(1))]}}
        query = m(tree)
        self.assertEqual({"locale": "en", "strength": 2}, query.collation)
        match = query.pipeline[0]["$match"]
        self.assertEqual({"$or": [{"$nor": [{"$or": [{"n": {"$eq": "a"}}, {"age": {"$eq": 1}}]}]}, {"n": None}, {"age": None}]}, match)
        self.assertIsNone(m(cmp("age", "eq", value=num(1))).collation)
        self.assertEqual({"pipeline": query.pipeline, "collation": query.collation}, mongo.to_artifact(query))

    def test_MDB_9_an_exact_text_comparison_alongside_a_collated_one_uses_expr(self) -> None:
        tree = {"type": "and", "nodes": [cmp("name", "eq", value=text("a")), cmp("code", "eq", value=text("B")), cmp("code", "in", values=[text("x")]), cmp("code", "inRange", **{"from": text("a"), "to": text("z"), "fromInclusive": True, "toInclusive": True})]}
        match = m(tree).pipeline[0]["$match"]["$and"]
        self.assertEqual({"$expr": {"$eq": ["$code", {"$literal": "B"}]}}, match[1])
        self.assertEqual({"$expr": {"$in": ["$code", [{"$literal": "x"}]]}}, match[2])
        self.assertIn("$expr", match[3])
        negated = m({"type": "and", "nodes": [cmp("name", "eq", value=text("a")), cmp("code", "notIn", values=[text("x")])]}).pipeline[0]["$match"]["$and"][1]
        self.assertEqual({"$expr": {"$not": [{"$in": ["$code", [{"$literal": "x"}]]}]}}, negated["$or"][0])

    def test_MDB_sort_page_projection_and_time_limit(self) -> None:
        query = mongo.build(
            mongo.MongoRequest(
                schema=schema(),
                sort=[{"field": "age", "direction": "desc", "nullsPosition": "first"}],
                page={"mode": "range", "startRow": 10, "endRow": 30},
                projection=["id", "name"],
                max_query_time_ms=500,
            )
        )
        stages = query.pipeline
        self.assertEqual(["$addFields", "$sort", "$unset", "$skip", "$limit", "$project"], [next(iter(stage)) for stage in stages])
        self.assertEqual({"__ageNullBucket": -1, "age": -1, "__idNullBucket": 1, "_k": 1}, stages[1]["$sort"])
        self.assertEqual({"id": "$_k", "name": "$n", "_id": 0}, stages[5]["$project"])
        self.assertEqual(500, mongo.to_artifact(query)["maxTimeMS"])
        unpaged = mongo.build(mongo.MongoRequest(schema=schema(), page=NONE, max_query_time_ms=500))
        self.assertIsNone(unpaged.max_time_ms)
        self.assertEqual("InvalidRequest", kind_of(lambda: m(max_query_time_ms=0)))
        self.assertEqual("InvalidRequest", kind_of(lambda: m(projection=[])))
        self.assertEqual("InvalidRequest", kind_of(lambda: m(projection=["id"], group={"groupCols": ["name"], "groupKeys": []})))

    def test_MDB_10_integer_like_names_keep_their_order_in_the_sort_document(self) -> None:
        fields = {"10": {"type": "int64", "physical": {"sql": {"column": "a"}}}, "2": {"type": "int64", "physical": {"sql": {"column": "b"}}}}
        numeric = parse_schema({"mode": "strict", "source": "t", "stableKey": "10", "fields": fields})
        query = mongo.build(
            mongo.MongoRequest(schema=numeric, sort=[{"field": "2", "direction": "asc", "nullsPosition": "last"}, {"field": "10", "direction": "asc", "nullsPosition": "last"}], page=NONE)
        )
        self.assertEqual(["__2NullBucket", "2", "__10NullBucket", "10"], list(query.pipeline[1]["$sort"]))

    def test_MDB_10_a_case_insensitive_text_stable_key_gets_the_exact_tiebreaker(self) -> None:
        fields = {"k": {"type": "string", "physical": {"sql": {"column": "k"}}}, "a": {"type": "int64", "physical": {"sql": {"column": "a"}}}}
        text_key = parse_schema({"mode": "strict", "source": "t", "stableKey": "k", "fields": fields})
        sort = [{"field": "k", "direction": "asc", "nullsPosition": "last"}, {"field": "a", "direction": "asc", "nullsPosition": "last"}]
        query = mongo.build(mongo.MongoRequest(schema=text_key, sort=sort, page=NONE))
        self.assertIn("__kExactKey", query.pipeline[0]["$addFields"])
        self.assertEqual({"$toHashedIndexKey": "$k"}, query.pipeline[0]["$addFields"]["__kExactKey"])

    def test_US3_grouped_levels_count_and_set_values(self) -> None:
        aggs = [{"field": "age", "func": "sum"}, {"field": "age", "func": "count", "alias": "n"}]
        top = m(group={"groupCols": ["name", "id"], "groupKeys": []}, aggregations=aggs)
        group = top.pipeline[0]["$group"]
        self.assertEqual({"_id": "$n", "age_sum": {"$sum": "$age"}, "n": {"$sum": {"$cond": [{"$eq": ["$age", None]}, 0, 1]}}}, group)
        self.assertIsNone(top.collation)
        leaf = m(group={"groupCols": ["name"], "groupKeys": [text("a")]})
        self.assertEqual("$project", next(iter(leaf.pipeline[-1])))
        counted = mongo.build_count(mongo.MongoRequest(schema=schema(), filter=cmp("age", "gt", value=num(1)), page={"mode": "range", "startRow": 0, "endRow": 5}, max_query_time_ms=7))
        self.assertEqual([{"$match": {"age": {"$gt": 1}}}, {"$count": "count"}], counted.pipeline)
        self.assertEqual(7, counted.max_time_ms)
        values = mongo.build_set_values(mongo.MongoSetValuesRequest(schema(), "name", cmp("age", "blank"), 25, 9))
        self.assertEqual(["$match", "$group", "$addFields", "$sort", "$unset", "$limit"], [next(iter(stage)) for stage in values.pipeline])
        self.assertEqual(9, values.max_time_ms)
        self.assertEqual("InvalidRequest", kind_of(lambda: mongo.build_set_values(mongo.MongoSetValuesRequest(schema(), "name", None, 0))))
        self.assertEqual("InvalidRequest", kind_of(lambda: mongo.build_set_values(mongo.MongoSetValuesRequest(schema(), "name", None, 5, -1))))

    def test_MDB_a_grouped_sort_and_the_collisions_are_refused(self) -> None:
        group = {"groupCols": ["name"], "groupKeys": []}
        sort = [{"field": "age", "direction": "asc", "nullsPosition": "last"}]
        self.assertEqual("InvalidRequest", kind_of(lambda: m(group=group, sort=sort)))
        two = [{"field": "age", "func": "sum"}, {"field": "age", "func": "min"}]
        self.assertEqual("InvalidRequest", kind_of(lambda: m(group=group, aggregations=two, sort=sort)))
        dup = [{"field": "age", "func": "sum", "alias": "x"}, {"field": "id", "func": "sum", "alias": "x"}]
        self.assertEqual("InvalidRequest", kind_of(lambda: m(group=group, aggregations=dup)))
        by_aggregate = m(group=group, aggregations=[{"field": "age", "func": "sum", "alias": "total"}], sort=[{"field": "total", "direction": "desc", "nullsPosition": "first"}])
        self.assertIn("$sort", [next(iter(stage)) for stage in by_aggregate.pipeline])

    def test_MDB_the_builder_refuses_what_the_stages_should_have_stopped(self) -> None:
        for node in (cmp("ghost", "eq", value=text("a")), cmp("age", "eq"), cmp("age", "in"), cmp("age", "inRange", **{"from": num(1)}), cmp("age", "contains", value=text("a")), cmp("name", "contains", value=num(1)), cmp("age", "bogus"), cmp("age", "eq", value=text("a"))):
            with self.subTest(node=str(node)[:50]):
                self.assertEqual("InvalidRequest", kind_of(lambda n=node: m(n)))


class SearchTests(unittest.TestCase):
    def test_OSE_the_filter_operators(self) -> None:
        cases: dict[str, tuple[dict[str, Any], Any]] = {
            "eq-text": (cmp("name", "eq", value=text("a")), {"term": {"name.keyword": {"value": "a", "case_insensitive": True}}}),
            "eq-exact": (cmp("code", "eq", value=text("a")), {"term": {"code.keyword": {"value": "a"}}}),
            "eq-number": (cmp("age", "eq", value=num(1)), {"term": {"age": 1}}),
            "eq-null": (cmp("age", "eq", value={"type": "null"}), {"bool": {"must_not": {"exists": {"field": "age"}}}}),
            "neq": (cmp("age", "neq", value=num(1)), {"bool": {"should": [{"bool": {"must_not": {"term": {"age": 1}}}}, {"bool": {"must_not": {"exists": {"field": "age"}}}}], "minimum_should_match": 1}}),
            "range": (cmp("age", "gt", value=num(1)), {"range": {"age": {"gt": 1}}}),
            "range-date": (cmp("born", "lt", value={"type": "date", "value": "2026-01-02"}), {"range": {"born": {"lt": "2026-01-02", "format": "strict_date"}}}),
            "inrange-ci": (cmp("name", "inRange", **{"from": text("a"), "to": text("b"), "fromInclusive": True, "toInclusive": False}), {"range": {"name.norm": {"gte": "a", "lt": "b"}}}),
            "contains": (cmp("name", "contains", value=text("a*b")), {"wildcard": {"name.keyword": {"value": "*a\\*b*", "case_insensitive": True}}}),
            "startswith": (cmp("code", "startsWith", value=text("a")), {"wildcard": {"code.keyword": {"value": "a*"}}}),
            "endswith": (cmp("code", "endsWith", value=text("a")), {"wildcard": {"code.keyword": {"value": "*a"}}}),
            "in-ci": (cmp("name", "in", values=[text("a")]), {"bool": {"should": [{"term": {"name.keyword": {"value": "a", "case_insensitive": True}}}], "minimum_should_match": 1}}),
            "in-number": (cmp("age", "in", values=[num(1), num(2)]), {"terms": {"age": [1, 2]}}),
            "in-exact": (cmp("code", "in", values=[text("a")]), {"terms": {"code.keyword": ["a"]}}),
            "in-empty": (cmp("age", "in", values=[]), {"match_none": {}}),
            "notin-empty": (cmp("age", "notIn", values=[]), {"match_all": {}}),
            "blank-text": (cmp("name", "blank"), {"bool": {"should": [{"bool": {"must_not": {"exists": {"field": "name"}}}}, {"term": {"name.keyword": {"value": ""}}}], "minimum_should_match": 1}}),
            "blank-number": (cmp("age", "blank"), {"bool": {"must_not": {"exists": {"field": "age"}}}}),
            "notblank": (cmp("age", "notBlank"), {"bool": {"must_not": {"bool": {"must_not": {"exists": {"field": "age"}}}}}}),
            "true": (cmp("active", "true"), {"term": {"active": True}}),
        }
        for label, (node, expected) in cases.items():
            with self.subTest(label):
                self.assertEqual(expected, s(node)["query"])

    def test_OSE_not_and_or_trees(self) -> None:
        tree = {"type": "not", "node": {"type": "and", "nodes": [cmp("age", "eq", value=num(1)), cmp("id", "eq", value=num(2))]}}
        query = s(tree)["query"]["bool"]["should"]
        self.assertEqual(3, len(query))
        self.assertEqual({"bool": {"must": [{"term": {"age": 1}}]}}, s({"type": "and", "nodes": [cmp("age", "eq", value=num(1))]})["query"])

    def test_OSE_sort_page_match_all_and_the_time_limit(self) -> None:
        body = search.build(search.SearchRequest(schema=schema(), sort=[{"field": "name", "direction": "desc", "nullsPosition": "first"}], page={"mode": "range", "startRow": 10, "endRow": 30}, max_query_time_ms=500))
        self.assertEqual({"match_all": {}}, body["query"])
        self.assertEqual({"name.norm": {"order": "desc", "missing": "_first"}}, body["sort"][0])
        self.assertEqual((10, 20, 500), (body["from"], body["size"], body["timeoutMs"]))
        self.assertEqual("500ms", search.to_artifact(body)["timeout"])
        self.assertEqual(["query", "sort", "from", "size", "timeout"], list(search.to_artifact(body)))
        self.assertNotIn("timeoutMs", s())
        self.assertEqual("InvalidRequest", kind_of(lambda: s(max_query_time_ms=0)))

    def test_OSE_6_a_case_insensitive_sort_needs_the_normalised_sub_field(self) -> None:
        bare = [{"field": "bare", "direction": "asc", "nullsPosition": "last"}]
        self.assertEqual("InvalidRequest", kind_of(lambda: s(sort=bare)))
        self.assertEqual("InvalidRequest", kind_of(lambda: s(cmp("bare", "gt", value=text("a")))))

    def test_OSE_grouped_levels_count_and_set_values(self) -> None:
        aggs = [{"field": "age", "func": "sum"}, {"field": "age", "func": "count", "alias": "n"}]
        level = search.build(search.SearchRequest(schema=schema(), group={"groupCols": ["name"], "groupKeys": []}, aggregations=aggs, page={"mode": "range", "startRow": 0, "endRow": 50}))
        self.assertEqual(0, level["size"])
        composite = level["aggs"]["name"]["composite"]
        self.assertEqual({"terms": {"field": "name.keyword", "missing_bucket": True}}, composite["sources"][0]["name"])
        self.assertEqual({"age_sum": {"sum": {"field": "age"}}, "n": {"value_count": {"field": "age"}}}, level["aggs"]["name"]["aggs"])
        counted = search.build_count(search.SearchRequest(schema=schema(), group={"groupCols": ["name"], "groupKeys": []}, filter=cmp("age", "gt", value=num(1)), max_query_time_ms=3))
        self.assertEqual({"bucket_count": {"cardinality": {"field": "name.keyword"}}, "missing_group_values": {"missing": {"field": "name.keyword"}}}, counted["aggs"])
        self.assertEqual((0, 3), (counted["size"], counted["timeoutMs"]))
        flat = search.build_count(search.SearchRequest(schema=schema(), page=NONE))
        self.assertEqual({"query": {"match_all": {}}, "size": 0}, flat)
        prefix = cmp("name", "startsWith", value=text("a.b"))
        values = search.build_set_values(search.SearchSetValuesRequest(schema(), "name", {"type": "and", "nodes": [prefix, cmp("age", "gt", value=num(1))]}, "a.b", 10, 4))
        self.assertEqual({"field": "name.keyword", "size": 10, "include": "a\\.b.*", "order": {"_key": "asc"}}, values["aggs"]["name"]["terms"])
        self.assertEqual({"bool": {"filter": [{"range": {"age": {"gt": 1}}}]}}, values["query"])
        self.assertEqual(4, values["timeoutMs"])
        plain = search.build_set_values(search.SearchSetValuesRequest(schema(), "name", None, None, 10))
        self.assertNotIn("query", plain)
        negated = {"type": "not", "node": {"type": "or", "nodes": [prefix, cmp("age", "eq", value=num(1))]}}
        self.assertIn("query", search.build_set_values(search.SearchSetValuesRequest(schema(), "name", negated, "a.b", 10)))
        only = search.build_set_values(search.SearchSetValuesRequest(schema(), "name", {"type": "not", "node": prefix}, "a.b", 10))
        self.assertNotIn("query", only)

    def test_OSE_refusals(self) -> None:
        group = {"groupCols": ["name"], "groupKeys": []}
        window = {"mode": "range", "startRow": 0, "endRow": 5}
        sort = [{"field": "age", "direction": "asc", "nullsPosition": "last"}]
        total = [{"field": "age", "func": "sum", "alias": "total"}]
        cases: list[Any] = [
            lambda: search.build(search.SearchRequest(schema=schema(), group=group, page=NONE)),
            lambda: search.build(search.SearchRequest(schema=schema(), group=group, page={"mode": "range", "startRow": 5, "endRow": 9})),
            lambda: search.build(search.SearchRequest(schema=schema(), group=group, page=window, sort=sort)),
            lambda: search.build(search.SearchRequest(schema=schema(), group=group, page=window, aggregations=total, sort=[{"field": "total", "direction": "asc", "nullsPosition": "last"}])),
            lambda: search.build(search.SearchRequest(schema=schema(), group=group, page=window, aggregations=[{"field": "age", "func": "sum"}, {"field": "id", "func": "sum", "alias": "age_sum"}])),
            lambda: s(cmp("age", "contains", value=text("a"))),
            lambda: s(cmp("name", "contains", value=num(1))),
            lambda: s(cmp("ghost", "eq", value=text("a"))),
            lambda: s(cmp("age", "eq")),
            lambda: s(cmp("age", "bogus")),
            lambda: s(cmp("age", "in")),
            lambda: s(cmp("age", "inRange", **{"from": num(1)})),
            lambda: search.build_set_values(search.SearchSetValuesRequest(schema(), "age", None, None, 5)),
            lambda: search.build_set_values(search.SearchSetValuesRequest(schema(), "name", None, "zz", 5)),
            lambda: search.build_set_values(search.SearchSetValuesRequest(schema(), "name", None, None, 0)),
        ]
        for index, action in enumerate(cases):
            with self.subTest(case=index):
                self.assertEqual("InvalidRequest", kind_of(action))

    def test_OSE_an_analyzed_field_renders_a_match_and_a_sensitive_analyzed_one_is_refused(self) -> None:
        def analyzed(sensitive: bool) -> Any:
            body: dict[str, Any] = {"type": "string", "text": {"searchMode": "analyzed", **({"caseSensitivity": "sensitive"} if sensitive else {})}, "physical": {"search": {"field": "body", "keywordSubField": "body.keyword"}}}
            return parse_schema({"mode": "strict", "source": "t", "stableKey": "id", "fields": {"id": {"type": "int64", "physical": {"search": {"field": "id"}}}, "body": body}})

        query = search.build(search.SearchRequest(schema=analyzed(False), filter=cmp("body", "contains", value=text("hello")), page=NONE))["query"]
        self.assertEqual({"match": {"body": {"query": "hello", "operator": "and"}}}, query)
        self.assertEqual("InvalidRequest", kind_of(lambda: search.build(search.SearchRequest(schema=analyzed(True), filter=cmp("body", "contains", value=text("hello")), page=NONE))))


class HostileInputTests(unittest.TestCase):
    OPERATOR_SHAPED = ["$where", "{\"$ne\": null}", "$function", "x\"; db.dropDatabase()", "script", "(a+)+$", "__proto__", "\u0000", "{{7*7}}"]

    def test_US1_AS2_SC_003_a_request_value_is_never_a_key_or_an_operator(self) -> None:
        rng = random.Random(20260308)
        ops = ["eq", "neq", "gt", "lt", "contains", "notContains", "startsWith", "endsWith"]
        for _ in range(150):
            value = rng.choice(self.OPERATOR_SHAPED) + str(rng.random())
            node = cmp("name", rng.choice(ops), value=text(value))
            for body in (m(node).pipeline, s(node)):
                text_form = json.dumps(body)
                keys = _all_keys(body)
                self.assertNotIn(value, keys)
                self.assertIn(value.rsplit(".", 1)[-1], text_form)  # the digits of the random tail: a pattern value is escaped, never dropped or promoted to a key
            self.assertFalse([key for key in _all_keys(m(node).pipeline) if key.startswith("$") and key not in _KNOWN_MONGO])

    def test_the_builders_hold_no_server_side_script_operators(self) -> None:
        forbidden = ("$where", "$function", "$accumulator", "$out", "$merge", "script_score", "scripted_metric", "script_fields", '"script"')
        for module in (mongo, search):
            source = Path(module.__file__ or "").read_text(encoding="utf-8")
            for name in forbidden:
                self.assertNotIn(name, source, f"{module.__name__} mentions {name}")


_KNOWN_MONGO = {"$match", "$group", "$sort", "$skip", "$limit", "$project", "$addFields", "$unset", "$count", "$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin", "$or", "$and", "$nor", "$not", "$regex", "$options", "$expr", "$literal", "$cond", "$sum", "$min", "$max", "$avg", "$toHashedIndexKey", "$numberDecimal", "$date"}


def _all_keys(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            found.append(key)
            found.extend(_all_keys(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_all_keys(item))
    return found


if __name__ == "__main__":
    unittest.main()
