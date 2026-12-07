from __future__ import annotations

import json
import unittest

from craticula.jsonio import JsonError, read_json
from craticula.protocol import SPEC_VERSION, Answer, Unanswerable, answer_for, hello_line

SCHEMA = {
    "mode": "strict",
    "source": "employees",
    "stableKey": "id",
    "fields": {
        "id": {"type": "int64", "physical": {"sql": {"column": "id"}}},
        "lastName": {"type": "string", "groupable": True, "physical": {"sql": {"column": "last_name"}}},
    },
}


def request(**overrides: object) -> str:
    base: dict[str, object] = {
        "id": "case-1",
        "backend": "postgres",
        "schema": SCHEMA,
        "agGridRequest": {"startRow": 0, "endRow": 100, "sortModel": [{"colId": "lastName", "sort": "asc"}]},
    }
    base.update(overrides)
    return json.dumps(base)


def answered(line: str) -> dict[str, object]:
    outcome = answer_for(line)
    assert isinstance(outcome, Answer), outcome
    parsed = json.loads(outcome.line)
    assert isinstance(parsed, dict)
    return parsed


class HelloTests(unittest.TestCase):
    def test_US2_AS1_the_hello_names_the_implementation_the_spec_version_and_one_backend(self) -> None:
        hello = json.loads(hello_line())["hello"]
        self.assertEqual({"impl": "python", "specVersion": SPEC_VERSION, "backends": ["postgres"], "capabilities": ["rejection"]}, hello)

    def test_US2_AS1_the_hello_is_one_compact_line(self) -> None:
        self.assertNotIn("\n", hello_line())
        self.assertNotIn(": ", hello_line())


class AnswerTests(unittest.TestCase):
    def test_US2_AS2_a_supported_request_gets_an_artifact_with_the_same_id_on_one_line(self) -> None:
        outcome = answer_for(request())
        assert isinstance(outcome, Answer)
        self.assertNotIn("\n", outcome.line)
        reply = json.loads(outcome.line)
        self.assertEqual("case-1", reply["id"])
        self.assertEqual("postgres", reply["artifact"]["dialect"])
        self.assertIn("ORDER BY", reply["artifact"]["sql"])
        self.assertEqual([100, 0], reply["artifact"]["params"])

    def test_US2_AS2_the_artifact_members_come_in_the_runners_order(self) -> None:
        outcome = answer_for(request())
        assert isinstance(outcome, Answer)
        self.assertEqual(["id", "artifact"], list(json.loads(outcome.line)))
        self.assertEqual(["dialect", "sql", "params"], list(json.loads(outcome.line)["artifact"]))

    def test_US2_AS3_an_unsupported_request_gets_an_error_and_the_session_continues(self) -> None:
        cases: list[tuple[str, str]] = [
            (request(backend="mssql"), "Unsupported"),
            (request(kind="writer"), "Unsupported"),
            (request(agGridRequest={"startRow": 0, "endRow": 10, "filterModel": {"lastName": {"filterType": "text", "type": "equals", "filter": "x"}}}), "Unsupported"),
            (request(agGridRequest={"startRow": 0, "endRow": 10, "rowGroupCols": [{"id": "lastName"}]}), "Unsupported"),
            (request(agGridRequest={"startRow": 0, "endRow": 10, "pivotMode": True}), "InvalidRequest"),
        ]
        for line, expected in cases:
            with self.subTest(line=line[:80]):
                reply = answered(line)
                self.assertEqual("case-1", reply["id"])
                self.assertEqual(expected, reply["error"]["kind"])  # type: ignore[index]
                self.assertNotIn("artifact", reply)

    def test_US3_AS1_a_rejection_request_is_accepted_or_answered_with_its_stage_and_reason(self) -> None:
        accepted = answered(request(kind="rejection"))
        self.assertEqual({"accepted": True}, accepted["artifact"])
        refused = answered(request(kind="rejection", agGridRequest={"filterModel": {"ghost": {"filterType": "text", "type": "equals", "filter": "x"}}}))
        self.assertEqual({"rejectedAt": "allowlist", "reason": "unknown-field"}, {key: refused["error"][key] for key in ("rejectedAt", "reason")})  # type: ignore[index]

    def test_US2_AS4_a_hostile_sort_column_is_refused_and_never_reaches_the_sql(self) -> None:
        hostile = 'x"; DROP TABLE t; --'
        reply = answered(request(agGridRequest={"startRow": 0, "endRow": 10, "sortModel": [{"colId": hostile, "sort": "asc"}]}))
        self.assertEqual("UnknownField", reply["error"]["kind"])  # type: ignore[index]
        self.assertNotIn("artifact", reply)

    def test_US2_AS4_a_hostile_identifier_in_the_schema_is_quoted_not_spliced(self) -> None:
        schema = json.loads(json.dumps(SCHEMA))
        schema["fields"]["lastName"]["physical"]["sql"]["column"] = 'a"b'
        reply = answered(request(schema=schema))
        self.assertIn('"a""b"', reply["artifact"]["sql"])  # type: ignore[index]

    def test_US2_AS4_an_identifier_with_a_nul_character_is_refused(self) -> None:
        schema = json.loads(json.dumps(SCHEMA))
        schema["fields"]["lastName"]["physical"]["sql"]["column"] = "a\u0000b"
        self.assertEqual("InvalidSchema", answered(request(schema=schema))["error"]["kind"])  # type: ignore[index]

    def test_a_request_the_compiler_cannot_read_gets_an_invalid_request_answer(self) -> None:
        for window in ({"startRow": -1, "endRow": 10}, {"startRow": 5, "endRow": 5}, {"startRow": "0", "endRow": 10}, {"startRow": True, "endRow": 10}):
            with self.subTest(window=window):
                self.assertEqual("InvalidRequest", answered(request(agGridRequest=window))["error"]["kind"])  # type: ignore[index]

    def test_a_page_above_the_limit_is_refused_and_the_default_page_applies_without_a_window(self) -> None:
        self.assertEqual("LimitExceeded", answered(request(agGridRequest={"startRow": 0, "endRow": 1001}))["error"]["kind"])  # type: ignore[index]
        self.assertEqual([100, 0], answered(request(agGridRequest={}))["artifact"]["params"])  # type: ignore[index]


class UnanswerableTests(unittest.TestCase):
    def test_US2_AS5_a_line_without_a_readable_id_cannot_be_answered(self) -> None:
        for line in ["not json", "[]", "{}", '{"id": 5}', "NaN", '{"n": 1e999, "id": "late"}', '{"n": 1, "n": 2}']:
            with self.subTest(line=line):
                self.assertIsInstance(answer_for(line), Unanswerable)


class RefusedLineTests(unittest.TestCase):
    def test_US2_AS5_a_line_the_strict_reader_refuses_is_answered_with_an_error_when_it_opens_with_a_readable_id(self) -> None:
        deep = "[" * 5000
        lines = [
            '{"id": "dup", "agGridRequest": {"sortModel": [], "sortModel": []}}',
            '{"id":"big","n":1e999}',
            '{ "id" : "spaced" , "n": NaN}',
            '{"id": "deep", "n": ' + deep + "}",
            '{"id": "digits", "n": ' + "9" * 5000 + "}",
        ]
        for line in lines:
            with self.subTest(line=line[:40]):
                reply = answered(line)
                self.assertEqual("InvalidRequest", reply["error"]["kind"])  # type: ignore[index]
                self.assertIn(reply["id"], {"dup", "big", "spaced", "deep", "digits"})

    def test_a_refused_line_with_an_escaped_id_echoes_the_decoded_id(self) -> None:
        self.assertEqual("a\"b", answered('{"id": "a\\"b", "n": NaN}')["id"])

    def test_a_refused_line_whose_id_literal_is_broken_cannot_be_answered(self) -> None:
        for line in ['{"id": "abc', '{"id": "tab\tinside", "n": NaN}', '{"id" "x", "n": NaN}', '{"idx": "x", "n": NaN}', '{"id": 5, "n": NaN}', '  [{"id": "x"}] NaN']:
            with self.subTest(line=line):
                self.assertIsInstance(answer_for(line), Unanswerable)

    def test_a_lone_surrogate_is_answered_as_an_escape_and_never_crashes_the_encoder(self) -> None:
        reply = answered(request(agGridRequest={"startRow": 0, "endRow": 10, "sortModel": [{"colId": "\ud800", "sort": "asc"}]}))
        self.assertEqual("UnknownField", reply["error"]["kind"])  # type: ignore[index]
        outcome = answer_for(request(agGridRequest={"startRow": 0, "endRow": 10, "sortModel": [{"colId": "\ud800", "sort": "asc"}]}))
        assert isinstance(outcome, Answer)
        self.assertIn(b"\\ud800", outcome.line.encode("utf-8", errors="backslashreplace"))


class JsonReaderTests(unittest.TestCase):
    def test_the_reader_keeps_key_order_and_integer_digits(self) -> None:
        value = read_json('{"b": 1, "10": 2, "2": 9007199254740993}')
        assert isinstance(value, dict)
        self.assertEqual(["b", "10", "2"], list(value))
        self.assertEqual(9007199254740993, value["2"])

    def test_the_reader_refuses_a_duplicate_key_a_constant_and_a_document_that_is_too_deep_or_too_long(self) -> None:
        for text in ['{"a":1,"a":2}', "Infinity", "[" * 100000, '"' + "x" * 4_194_305 + '"', "1e999"]:
            with self.subTest(text=text[:20]):
                with self.assertRaises(JsonError):
                    read_json(text)

    def test_non_ascii_text_survives_a_round_trip(self) -> None:
        schema = json.loads(json.dumps(SCHEMA))
        schema["fields"]["lastName"]["physical"]["sql"]["column"] = "nom_é_日本"
        outcome = answer_for(request(schema=schema))
        assert isinstance(outcome, Answer)
        self.assertIn("nom_é_日本", outcome.line)


if __name__ == "__main__":
    unittest.main()
