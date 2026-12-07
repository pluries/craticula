from __future__ import annotations

import random
import unittest
from typing import Any

from craticula.errors import CompileError
from craticula.sql import DIALECTS
from craticula.sql.builder import Artifact, BuildRequest, SetValuesBuildRequest, build, build_count, build_set_values
from craticula.sql.dialect import Dialect
from craticula.sql.escape import escape_pattern, escape_pattern_with_bracket
from craticula.sql.params import ParameterBag
from craticula.sql.semantics import blank_is_null_or_empty, case_sensitivity, is_null_inclusive, ordering_case_sensitivity
from craticula.sql.values import encode_value, normalize_instant

from .helpers import field, make_schema

PG = DIALECTS["postgres"]
SCHEMA = make_schema()


def cmp(name: str, op: str, **extra: Any) -> dict[str, Any]:
    return {"type": "comparison", "field": name, "op": op, **extra}


def text(value: str) -> dict[str, Any]:
    return {"type": "string", "value": value}


def page(filter_node: dict[str, Any] | None = None, dialect: Dialect = PG, **extra: Any) -> Artifact:
    return build(BuildRequest(schema=SCHEMA, filter=filter_node, page={"mode": "none"}, **extra), dialect)


def refusal(action: Any) -> str:
    try:
        action()
    except CompileError as error:
        return error.kind
    return ""


class EscapeAndSemanticsTests(unittest.TestCase):
    def test_US2_AS2_pattern_characters_are_escaped(self) -> None:
        self.assertEqual("a\\%b\\_c\\\\d", escape_pattern("a%b_c\\d", "\\"))
        self.assertEqual("\\[x]", escape_pattern_with_bracket("[x]", "\\"))
        self.assertEqual("\\[a", escape_pattern_with_bracket("[a", "\\"))

    def test_the_case_rules_follow_the_field(self) -> None:
        name = SCHEMA.fields["name"]
        number = SCHEMA.fields["age"]
        self.assertEqual(("insensitive", "collation"), tuple(vars(case_sensitivity(name, "eq")).values()))
        self.assertEqual(("insensitive", "patternMatch"), tuple(vars(case_sensitivity(name, "contains")).values()))
        self.assertEqual(("insensitive", "none"), tuple(vars(case_sensitivity(name, "blank")).values()))
        self.assertEqual(("notApplicable", "none"), tuple(vars(case_sensitivity(number, "eq")).values()))
        exact = make_schema({"id": field("int64"), "s": field("string", text={"caseSensitivity": "sensitive"})}).fields["s"]
        self.assertEqual("sensitive", case_sensitivity(exact, "eq").mode)
        self.assertEqual("notApplicable", ordering_case_sensitivity(name, True))
        self.assertEqual("notApplicable", ordering_case_sensitivity(name, False, True))
        self.assertEqual("insensitive", ordering_case_sensitivity(name, False))
        self.assertTrue(is_null_inclusive("notIn"))
        self.assertFalse(is_null_inclusive("eq"))
        self.assertTrue(blank_is_null_or_empty("string"))
        self.assertFalse(blank_is_null_or_empty("int64"))


class ValueTests(unittest.TestCase):
    def test_US1_AS2_instants_are_normalised_to_utc_text(self) -> None:
        cases = [
            ("2026-01-02T03:04:05Z", False, "none", "2026-01-02T03:04:05Z"),
            ("2026-01-02T03:04:05+02:00", False, "none", "2026-01-02T01:04:05Z"),
            ("2026-01-02T03:04:05.1200000Z", False, "none", "2026-01-02T03:04:05.12Z"),
            ("2026-01-02T03:04:05Z", True, "none", "2026-01-02T03:04:05.000Z"),
            ("2026-01-02T03:04:05.1234Z", True, "floor", "2026-01-02T03:04:05.123Z"),
            ("2026-01-02T03:04:05.1234Z", True, "ceiling", "2026-01-02T03:04:05.124Z"),
            ("2026-01-02T03:04:05.99999999Z", False, "none", "2026-01-02T03:04:06Z"),
            ("0001-01-01T00:00:00Z", False, "none", "0001-01-01T00:00:00Z"),
        ]
        for value, fixed, rounding, expected in cases:
            with self.subTest(value=value, fixed=fixed, rounding=rounding):
                self.assertEqual(expected, normalize_instant(value, fixed, rounding))  # type: ignore[arg-type]

    def test_an_instant_that_cannot_be_written_is_refused(self) -> None:
        self.assertEqual("InvalidRequest", refusal(lambda: normalize_instant("not a date", False, "none")))
        self.assertEqual("InvalidRequest", refusal(lambda: normalize_instant("9999-12-31T23:59:59.9996Z", True, "ceiling")))
        self.assertEqual("InvalidRequest", refusal(lambda: normalize_instant("0001-01-01T00:00:00+05:00", False, "none")))

    def test_US1_AS2_values_keep_their_digits_and_types(self) -> None:
        number = SCHEMA.fields["age"]
        self.assertEqual(9007199254740993, encode_value({"type": "int64", "value": "9007199254740993"}, number, False))
        self.assertEqual(5, encode_value({"type": "int64", "value": 5}, number, False))
        self.assertIsNone(encode_value({"type": "null"}, number, False))
        self.assertEqual("19.99", encode_value({"type": "decimal", "value": "19.99"}, SCHEMA.fields["price"], False))
        score = SCHEMA.fields["score"]
        self.assertEqual(100, encode_value({"type": "double", "value": 100.0}, score, False))
        self.assertEqual(1.5, encode_value({"type": "double", "value": 1.5}, score, False))
        self.assertEqual("InvalidRequest", refusal(lambda: encode_value({"type": "string", "value": "x"}, number, False)))


class DialectTests(unittest.TestCase):
    def test_FR_003_every_dialect_doubles_its_quote_character_and_refuses_nul(self) -> None:
        expected = {"postgres": '"a""b"', "mssql": "[a]]b]", "mysql": "`a``b`", "oracle": '"a""b"', "sqlite": '"a""b"'}
        raw = {"postgres": 'a"b', "mssql": "a]b", "mysql": "a`b", "oracle": 'a"b', "sqlite": 'a"b'}
        for name, dialect in DIALECTS.items():
            self.assertEqual(expected[name], dialect.quote_identifier(raw[name]))
            self.assertEqual("InvalidSchema", refusal(lambda d=dialect: d.quote_identifier("a\u0000b")))

    def test_US2_AS2_placeholders_and_parameter_order(self) -> None:
        placeholders = {"postgres": ("$1", "$2"), "mssql": ("@p1", "@p2"), "mysql": ("?", "?"), "oracle": (":p1", ":p2"), "sqlite": ("?", "?")}
        for dialect in DIALECTS.values():
            first, second = placeholders[dialect.name]
            bag = ParameterBag(dialect)
            self.assertEqual((first, second), (bag.bind("a"), bag.bind("b")))
            self.assertEqual(["a", "b"], bag.values)

    def test_US2_AS3_oracle_refuses_an_empty_bound_value_everywhere(self) -> None:
        oracle = DIALECTS["oracle"]
        for node in (cmp("name", "eq", value=text("")), cmp("name", "contains", value=text("")), cmp("name", "in", values=[text("a"), text("")])):
            self.assertEqual("InvalidRequest", refusal(lambda n=node: page(n, oracle)))
        self.assertEqual('("name" IS NULL)'.replace("(", "").replace(")", ""), page(cmp("name", "blank"), oracle).sql.split(" WHERE ")[1].split(" ORDER")[0])

    def test_sqlite_matches_case_sensitive_text_with_glob_and_escapes_its_wildcards(self) -> None:
        exact = make_schema({"id": field("int64"), "s": field("string", text={"caseSensitivity": "sensitive"})})
        sqlite = DIALECTS["sqlite"]
        artifact = build(BuildRequest(schema=exact, filter=cmp("s", "contains", value=text("a*b?[c")), page={"mode": "none"}), sqlite)
        self.assertIn('GLOB', artifact.sql)
        self.assertEqual(["a[*]b[?][[]c"], artifact.params)
        folded = page(cmp("name", "startsWith", value=text("a_b")), sqlite)
        self.assertIn("LIKE ? || '%' ESCAPE '\\'", folded.sql)
        self.assertEqual(["a\\_b"], folded.params)

    def test_mssql_escapes_the_bracket_and_buckets_nulls_in_the_sort_key(self) -> None:
        mssql = DIALECTS["mssql"]
        self.assertEqual(["\\[a\\%"], page(cmp("name", "contains", value=text("[a%")), mssql).params)
        key = mssql.sort_key("[s]", "desc", "first", "sensitive")
        self.assertEqual("CASE WHEN [s] COLLATE Latin1_General_CS_AS IS NULL THEN 1 ELSE 0 END DESC, [s] COLLATE Latin1_General_CS_AS DESC", key)

    def test_the_row_limits_of_each_dialect(self) -> None:
        expected = {"postgres": "LIMIT $1", "mssql": "OFFSET 0 ROWS FETCH NEXT @p1 ROWS ONLY", "mysql": "LIMIT ?", "oracle": "FETCH FIRST :p1 ROWS ONLY", "sqlite": "LIMIT ?"}
        for name, dialect in DIALECTS.items():
            self.assertEqual(expected[name], dialect.row_limit(5, ParameterBag(dialect)))


class BuilderTests(unittest.TestCase):
    def test_US1_AS4_count_mode_has_no_sort_and_no_page(self) -> None:
        flat = build_count(BuildRequest(schema=SCHEMA, filter=cmp("age", "gt", value={"type": "int64", "value": 3})), PG)
        self.assertEqual('SELECT COUNT(*) FROM "t" WHERE "age" > $1', flat.sql)
        grouped = build_count(BuildRequest(schema=SCHEMA, group={"groupCols": ["name"], "groupKeys": []}), PG)
        self.assertEqual('SELECT COUNT(*) FROM (SELECT "name" FROM "t" GROUP BY "name") craticula_count', grouped.sql)
        leaf = build_count(BuildRequest(schema=SCHEMA, group={"groupCols": ["name"], "groupKeys": [text("a")]}), PG)
        self.assertEqual('SELECT COUNT(*) FROM "t" WHERE "name" = $1', leaf.sql)

    def test_US1_AS5_set_values_cap_distinct_and_order(self) -> None:
        pg = build_set_values(SetValuesBuildRequest(SCHEMA, "name", None, 25), PG)
        self.assertEqual('SELECT DISTINCT "name" FROM "t" ORDER BY "name" ASC NULLS LAST LIMIT $1', pg.sql)
        self.assertEqual([25], pg.params)
        ms = build_set_values(SetValuesBuildRequest(SCHEMA, "name", cmp("age", "blank"), 5), DIALECTS["mssql"])
        self.assertIn('GROUP BY [name]', ms.sql)
        self.assertNotIn("DISTINCT", ms.sql)
        self.assertEqual("InvalidRequest", refusal(lambda: build_set_values(SetValuesBuildRequest(SCHEMA, "name", None, 0), PG)))

    def test_US3_AS1_US3_AS2_grouped_levels_and_aggregates(self) -> None:
        aggs = [{"field": "age", "func": "sum"}, {"field": "age", "func": "max", "alias": "oldest"}, {"field": "age", "func": "avg"}]
        top = page(group={"groupCols": ["name", "born"], "groupKeys": []}, aggregations=aggs)
        self.assertEqual(
            'SELECT "name" AS "name", COALESCE(SUM("age"), 0) AS "age_sum", MAX("age") AS "oldest", AVG("age") AS "age_avg" FROM "t" GROUP BY "name" ORDER BY "name" ASC NULLS LAST',
            top.sql,
        )
        second = page(group={"groupCols": ["name", "born"], "groupKeys": [text("a")]}, aggregations=aggs)
        self.assertIn('WHERE "name" = $1 GROUP BY "born"', second.sql)
        leaf = page(group={"groupCols": ["name"], "groupKeys": [text("a")]})
        self.assertTrue(leaf.sql.startswith('SELECT "id", "name"'))
        self.assertNotIn("GROUP BY", leaf.sql)

    def test_US3_AS3_a_null_group_key_is_matched_null_safe(self) -> None:
        artifact = page(group={"groupCols": ["name", "born"], "groupKeys": [{"type": "null"}]})
        self.assertIn('"name" IS NULL', artifact.sql)
        self.assertEqual([], artifact.params)

    def test_US3_AS4_a_grouped_sort_names_the_group_column_or_an_aggregate(self) -> None:
        group = {"groupCols": ["name"], "groupKeys": []}
        aggs = [{"field": "age", "func": "sum", "alias": "total"}]
        by_aggregate = page(group=group, aggregations=aggs, sort=[{"field": "total", "direction": "desc", "nullsPosition": "first"}])
        self.assertIn('ORDER BY COALESCE(SUM("age"), 0) DESC NULLS FIRST, "name" ASC NULLS LAST', by_aggregate.sql)

    def test_US3_AS5_a_grouped_sort_on_anything_else_is_refused_as_an_unknown_field(self) -> None:
        group = {"groupCols": ["name"], "groupKeys": []}
        other = [{"field": "age", "direction": "asc", "nullsPosition": "last"}]
        self.assertEqual("UnknownField", refusal(lambda: page(group=group, sort=other)))

    def test_a_grouped_sort_that_names_two_targets_is_ambiguous(self) -> None:
        group = {"groupCols": ["name"], "groupKeys": []}
        two = [{"field": "age", "func": "sum"}, {"field": "age", "func": "min"}]
        sort = [{"field": "age", "direction": "asc", "nullsPosition": "last"}]
        self.assertEqual("InvalidRequest", refusal(lambda: page(group=group, aggregations=two, sort=sort)))
        same = [{"field": "age", "func": "sum", "alias": "name_x"}, {"field": "id", "func": "sum", "alias": "name"}]
        self.assertEqual("InvalidRequest", refusal(lambda: page(group={"groupCols": ["name"], "groupKeys": []}, aggregations=same)))

    def test_the_filter_tree_operators(self) -> None:
        cases: dict[str, tuple[dict[str, Any], str]] = {
            "not": (
                {"type": "not", "node": {"type": "and", "nodes": [cmp("name", "eq", value=text("a")), cmp("age", "gt", value={"type": "int64", "value": 1})]}},
                'WHERE (NOT (("name" COLLATE craticula_ci = $1 AND "age" > $2)) OR "name" IS NULL OR "age" IS NULL)',
            ),
            "or": ({"type": "or", "nodes": [cmp("name", "blank"), cmp("age", "notBlank")]}, 'WHERE (("name" IS NULL OR "name" = \'\') OR NOT ("age" IS NULL))'),
            "in-empty": (cmp("name", "in", values=[]), "WHERE 1 = 0"),
            "notin-empty": (cmp("name", "notIn", values=[]), "WHERE 1 = 1"),
            "range": (
                cmp("age", "inRange", **{"from": {"type": "int64", "value": 1}, "to": {"type": "int64", "value": 5}, "fromInclusive": True, "toInclusive": False}),
                'WHERE ("age" >= $1 AND "age" < $2)',
            ),
            "true": (cmp("active", "true"), 'WHERE "active" = $1'),
            "null-eq": (cmp("age", "eq", value={"type": "null"}), 'WHERE "age" IS NULL'),
            "neq": (cmp("age", "neq", value={"type": "int64", "value": 1}), 'WHERE ("age" <> $1 OR "age" IS NULL)'),
            "notin": (cmp("age", "notIn", values=[{"type": "int64", "value": 1}]), 'WHERE ("age" <> ALL($1) OR "age" IS NULL)'),
            "notcontains": (cmp("name", "notContains", value=text("a")), "NOT ILIKE '%' || $1 || '%' ESCAPE '\\' OR \"name\" IS NULL)"),
        }
        for label, (node, fragment) in cases.items():
            with self.subTest(label):
                self.assertIn(fragment, page(node).sql)

    def test_the_builder_refuses_what_the_stages_should_have_stopped(self) -> None:
        refused = [
            cmp("ghost", "eq", value=text("a")),
            cmp("age", "eq"),
            cmp("age", "in"),
            cmp("age", "inRange", **{"from": {"type": "int64", "value": 1}}),
            cmp("age", "contains", value=text("a")),
            cmp("name", "contains", value={"type": "int64", "value": 1}),
            cmp("name", "contains"),
            cmp("age", "bogus"),
            cmp("age", "eq", value=text("a")),
        ]
        for node in refused:
            with self.subTest(node=str(node)[:60]):
                self.assertEqual("InvalidRequest", refusal(lambda n=node: page(n)))
        qualified = make_schema({"id": field("int64"), "q": {"type": "string", "physical": {"sql": {"qualifiedColumn": "t.q"}}}})
        self.assertEqual("Unsupported", refusal(lambda: build(BuildRequest(schema=qualified, projection=["q"], page={"mode": "none"}), PG)))
        self.assertEqual("InvalidRequest", refusal(lambda: page(projection=[])))
        self.assertEqual("InvalidRequest", refusal(lambda: page(projection=["id"], group={"groupCols": ["name"], "groupKeys": []})))

    def test_SEM_6_a_tiebreaker_on_a_text_column_the_sort_already_orders_by_folds_nothing(self) -> None:
        schema = make_schema({"s": field("string", column="s"), "n": field("int64", column="n")}, stableKey="s")
        artifact = build(BuildRequest(schema=schema, sort=[{"field": "n", "direction": "asc", "nullsPosition": "last"}, {"field": "s", "direction": "asc", "nullsPosition": "last"}], page={"mode": "none"}), PG)
        self.assertEqual('SELECT * FROM "t" ORDER BY "n" ASC NULLS LAST, "s" COLLATE craticula_ci ASC NULLS LAST', artifact.sql)


class HostileInputTests(unittest.TestCase):
    MARKER = "zq9x7marker"

    def test_US1_AS2_SC_003_no_request_value_or_hostile_name_reaches_the_text_of_any_dialect(self) -> None:
        rng = random.Random(20260307)
        operators = ["eq", "neq", "gt", "gte", "lt", "lte", "contains", "notContains", "startsWith", "endsWith"]
        for dialect in DIALECTS.values():
            for index in range(120):
                value = f"{self.MARKER}{index}'; DROP TABLE t; --{rng.random()}"
                op = rng.choice(operators)
                node = cmp("name", op, value=text(value))
                if rng.random() < 0.3:
                    node = {"type": "not", "node": node}
                artifact = page(node, dialect)
                self.assertNotIn(self.MARKER, artifact.sql, (dialect.name, op))
                self.assertTrue(any(self.MARKER in str(param) for param in artifact.params), (dialect.name, op))

    def test_FR_003_a_hostile_column_name_from_the_schema_is_quoted_not_spliced(self) -> None:
        schema = make_schema({"id": field("int64", column='i"d; DROP TABLE x'), "name": field("string", column="n]a`me")})
        for dialect in DIALECTS.values():
            sql = build(BuildRequest(schema=schema, page={"mode": "none"}), dialect).sql
            self.assertIn(dialect.quote_identifier('i"d; DROP TABLE x'), sql, dialect.name)
            self.assertNotIn(' DROP TABLE x ', sql.replace(dialect.quote_identifier('i"d; DROP TABLE x'), ""), dialect.name)


if __name__ == "__main__":
    unittest.main()
