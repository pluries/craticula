from __future__ import annotations

import base64
import csv
import io
import json
import unittest
from pathlib import Path
from typing import Any

from craticula.errors import CompileError
from craticula.export.csv import write_csv, write_csv_to_buffer
from craticula.export.format import canonical_decimal, format_cell
from craticula.export.options import CsvColumn, CsvOptions, CsvWriterError, check_columns, resolve_options
from craticula.export.pattern import DateParts, format_date_pattern, parse_date_pattern
from craticula.protocol import Answer, answer_for
from craticula.schema import FieldFormat

from .helpers import Sequence
from .paths import FIXTURES

OPTIONS = resolve_options("csv")


def col(col_id: str, kind: str = "string", header: str | None = None, **fmt: str) -> CsvColumn:
    return CsvColumn(col_id, header or col_id, kind, FieldFormat(**fmt) if fmt else None)


def written(rows: list[dict[str, Any]], columns: list[CsvColumn], options: CsvOptions = OPTIONS) -> str:
    return write_csv_to_buffer(rows, columns, options).decode("utf-8")


def refusal(action: Any) -> str:
    try:
        action()
    except CompileError as error:
        return error.kind
    except CsvWriterError:
        return "CsvWriterError"
    return ""


def writer_cases() -> list[Path]:
    return sorted(path for path in FIXTURES.glob("*/*") if (path / "rowStream.json").is_file() and any((path / "expected").glob("export.*")))


class WriterFixtureTests(unittest.TestCase):
    def test_US1_AS2_every_writer_fixture_is_written_byte_for_byte_and_twice_the_same(self) -> None:
        cases = writer_cases()
        self.assertEqual(13, len(cases))
        for case in cases:
            request = {
                "id": "w",
                "kind": "writer",
                "schema": json.loads((case / "schema.json").read_text(encoding="utf-8")),
                "agGridRequest": json.loads((case / "agGridRequest.json").read_text(encoding="utf-8")),
                "rowStream": json.loads((case / "rowStream.json").read_text(encoding="utf-8")),
            }
            config = case / "writerConfig.json"
            if config.is_file():
                request["writerConfig"] = json.loads(config.read_text(encoding="utf-8"))
            expected = next((case / "expected").glob("export.*")).read_bytes()
            outcomes = [answer_for(json.dumps(request)) for _ in range(2)]
            with self.subTest(case=f"{case.parent.name}/{case.name}"):
                for outcome in outcomes:
                    assert isinstance(outcome, Answer)
                    self.assertEqual(expected, base64.b64decode(json.loads(outcome.line)["bytes"]))


SCHEMA = {
    "mode": "strict",
    "source": "t",
    "stableKey": "id",
    "fields": {
        "id": {"type": "int64", "physical": {"sql": {"column": "id"}}},
        "name": {"type": "string", "label": "Name", "physical": {"sql": {"column": "name"}}},
        "ratio": {"type": "double", "physical": {"sql": {"column": "ratio"}}},
        "on": {"type": "boolean", "physical": {"sql": {"column": "on"}}},
        "price": {"type": "decimal", "physical": {"sql": {"column": "price"}}},
    },
}


def writer_line(rows: Any = None, request: Any = None, config: Any = None, **extra: Any) -> str:
    body: dict[str, Any] = {"id": "w", "kind": "writer", "schema": SCHEMA, "agGridRequest": {"exportFormat": "csv"} if request is None else request}
    body["rowStream"] = {"rows": rows if rows is not None else []} if "stream" not in extra else extra["stream"]
    if config is not None:
        body["writerConfig"] = config
    return json.dumps(body)


def writer_reply(line: str) -> dict[str, Any]:
    outcome = answer_for(line)
    assert isinstance(outcome, Answer)
    return dict(json.loads(outcome.line))


class WriterRequestTests(unittest.TestCase):
    def test_US1_AS1_a_writer_request_is_answered_with_the_bytes_in_base64(self) -> None:
        rows = [{"id": 1, "name": "=x", "ratio": 2.5, "on": True, "price": "9.90"}, {"id": 2, "name": None, "ratio": 3, "on": False, "price": None}]
        reply = writer_reply(writer_line(rows, config={"bom": False}))
        text = base64.b64decode(reply["bytes"]).decode("utf-8")
        self.assertEqual("id,Name,ratio,on,price\r\n1,'=x,2.5,true,9.90\r\n2,,3,false,\r\n", text)

    def test_the_refusals_of_a_writer_request(self) -> None:
        cases: list[tuple[str, str]] = [
            (writer_line(request={"startRow": 0, "endRow": 5}), "InvalidRequest"),
            (writer_line(stream={"nope": []}), "InvalidRequest"),
            (writer_line(config=[]), "InvalidRequest"),
            (writer_line(config={"hardenFormulaInjection": False}), "InvalidRequest"),
            (writer_line(config={"delimiter": ";;"}), "CsvWriterError"),
            (writer_line([{"id": "1"}]), "CsvWriterError"),
            (writer_line([{"id": 1.5}]), "CsvWriterError"),
            (writer_line([{"ratio": "x"}]), "CsvWriterError"),
            (writer_line([{"ratio": True}]), "CsvWriterError"),
            (writer_line([{"name": 5}]), "CsvWriterError"),
            (writer_line([{"on": 1}]), "CsvWriterError"),
            (writer_line([{"price": 5}]), "CsvWriterError"),
        ]
        for line, kind in cases:
            with self.subTest(kind=kind, line=line[-60:]):
                self.assertEqual(kind, writer_reply(line)["error"]["kind"])
        self.assertEqual(b"", base64.b64decode(writer_reply(writer_line(request={"exportFormat": "csv", "exportScope": "all"}, config={"bom": False, "headerRow": False}))["bytes"]))

    def test_a_row_that_is_not_an_object_is_refused(self) -> None:
        bad_streams: list[list[Any]] = [[5], [None], ["x"], [[]]]
        for rows in bad_streams:
            with self.subTest(rows=str(rows)):
                self.assertEqual("InvalidRequest", writer_reply(writer_line(rows))["error"]["kind"])

    def test_a_json_negative_zero_in_a_double_column_keeps_its_sign_and_stays_zero_in_an_int64_column(self) -> None:
        line = writer_line(request={"exportFormat": "csv", "exportColumns": [{"colId": "id"}, {"colId": "ratio"}]}, config={"bom": False, "headerRow": False})
        body = json.loads(line)
        body["rowStream"] = {"rows": [{"id": 0, "ratio": 0}]}
        text = json.dumps(body).replace('"id": 0, "ratio": 0', '"id": -0, "ratio": -0')
        self.assertEqual("0,-0\r\n", base64.b64decode(writer_reply(text)["bytes"]).decode("utf-8"))
        positive = json.dumps(body)
        self.assertEqual("0,0\r\n", base64.b64decode(writer_reply(positive)["bytes"]).decode("utf-8"))

    def test_a_writer_config_of_null_is_refused_and_an_absent_one_is_the_defaults(self) -> None:
        body = json.loads(writer_line())
        body["writerConfig"] = None
        self.assertEqual("InvalidRequest", writer_reply(json.dumps(body))["error"]["kind"])
        del body["writerConfig"]
        self.assertIn("bytes", writer_reply(json.dumps(body)))


class OptionsTests(unittest.TestCase):
    def test_a_null_setting_is_refused_not_read_as_the_default(self) -> None:
        for name in ("delimiter", "bom", "headerRow", "decimalSeparator", "hardenFormulaInjection"):
            with self.subTest(name=name):
                self.assertEqual("CsvWriterError", refusal(lambda n=name: resolve_options("csv", {n: None})))

    def test_a_lone_surrogate_delimiter_is_one_code_unit_and_never_an_encoding_error(self) -> None:
        options = resolve_options("csv", {"delimiter": "\ud800", "bom": False, "headerRow": False})
        data = write_csv_to_buffer([{"a": "x", "b": "y"}], [col("a"), col("b")], options)
        self.assertEqual("x\ufffdy\r\n".encode("utf-8"), data)

    def test_a_blank_date_pattern_is_refused_before_the_first_byte(self) -> None:
        for pattern in ("  ", "   "):
            with self.subTest(pattern=repr(pattern)):
                self.assertEqual("CsvWriterError", refusal(lambda p=pattern: parse_date_pattern(p)))

    def test_a_very_long_int64_digit_string_is_a_column_refusal_not_a_value_error(self) -> None:
        self.assertEqual("CsvWriterError", refusal(lambda: format_cell("1" * 5000, col("a", "int64"), OPTIONS)))
    def test_EXP_4_the_presets_and_the_overrides(self) -> None:
        self.assertEqual((",", True, True, ".", True), tuple(vars(resolve_options("csv")).values()))
        self.assertEqual("\t", resolve_options("tsv").delimiter)
        custom = resolve_options("csv", {"delimiter": ";", "bom": False, "headerRow": False, "decimalSeparator": ","})
        self.assertEqual((";", False, False, ","), (custom.delimiter, custom.bom, custom.header_row, custom.decimal_separator))
        self.assertFalse(resolve_options("csv", {"hardenFormulaInjection": False}).harden_formula_injection)

    def test_the_writers_own_settings_are_refused_before_the_first_byte(self) -> None:
        bad: list[dict[str, Any]] = [
            {"nope": 1},
            {"delimiter": ""},
            {"delimiter": ";;"},
            {"delimiter": 5},
            {"delimiter": "\U0001f600"},
            {"delimiter": '"'},
            {"delimiter": "\n"},
            {"decimalSeparator": ","},
            {"decimalSeparator": "\r"},
            {"bom": "yes"},
            {"headerRow": 1},
            {"hardenFormulaInjection": "no"},
        ]
        for config in bad:
            with self.subTest(config=str(config)):
                self.assertEqual("CsvWriterError", refusal(lambda c=config: resolve_options("csv", c)))
        chunks: list[bytes] = []
        self.assertEqual("CsvWriterError", refusal(lambda: write_csv([], [], OPTIONS, chunks.append)))
        self.assertEqual([], chunks)
        by_hand = CsvOptions(delimiter=",", bom=True, header_row=True, decimal_separator=",")
        self.assertEqual("CsvWriterError", refusal(lambda: write_csv([], [col("a")], by_hand, chunks.append)))
        self.assertEqual([], chunks)

    def test_EXP_5_a_columns_own_format_is_held_to_the_same_rules(self) -> None:
        for column in (col("a", "double", decimal_separator=","), col("a", "double", decimal_separator="\n"), col("a", "double", decimal_separator="ab"), col("a", "date", date_pattern="q")):
            with self.subTest(column=str(column)[:60]):
                options = resolve_options("csv", {"delimiter": ","}) if column.format and column.format.decimal_separator == "," else OPTIONS
                self.assertEqual("CsvWriterError", refusal(lambda c=column, o=options: check_columns(o, [c], parse_date_pattern)))


class PatternTests(unittest.TestCase):
    PARTS = DateParts(2026, 3, 7, 4, 5, 6, "1200000")

    def test_EXP_5_the_supported_tokens(self) -> None:
        cases = {
            "yyyy-MM-dd": "2026-03-07",
            "yy/M/d": "26/3/7",
            "HH:mm:ss": "04:05:06",
            "H:m:s": "4:5:6",
            "fff": "120",
            "FFFFFFF": "12",
            "ss.FFF": "06.12",
            "yyyy'T'MM": "2026T03",
            "d\\d": "7d",
            "'x y'": "x y",
        }
        for pattern, expected in cases.items():
            with self.subTest(pattern):
                self.assertEqual(expected, format_date_pattern(parse_date_pattern(pattern), self.PARTS))
        self.assertEqual("06", format_date_pattern(parse_date_pattern("ss.FFF"), DateParts(2026, 1, 1, 0, 0, 6, "000")))

    def test_a_pattern_no_formatter_can_apply_is_refused(self) -> None:
        for pattern in ("", "d", "yyyyy", "dddd", "MMM", "tt", "fffffffff", "'open", "'a\\b'", "z", "yyyy-QQ"):
            with self.subTest(pattern=pattern):
                self.assertEqual("CsvWriterError", refusal(lambda p=pattern: parse_date_pattern(p)))


class FormatTests(unittest.TestCase):
    def test_EXP_5_cells_are_invariant_text_by_declared_type(self) -> None:
        cases: list[tuple[CsvColumn, Any, str]] = [
            (col("a"), "hello", "hello"),
            (col("a", "int64"), 9007199254740993, "9007199254740993"),
            (col("a", "int64"), "-12", "-12"),
            (col("a", "double"), 1.5, "1.5"),
            (col("a", "double"), 100, "100"),
            (col("a", "double"), 1e21, "1E+21"),
            (col("a", "double", decimal_separator=","), 1.5, "1,5"),
            (col("a", "boolean"), True, "true"),
            (col("a", "decimal"), "0012.50", "12.50"),
            (col("a", "decimal"), "-0.00", "0.00"),
            (col("a", "decimal", decimal_separator=","), "1.25", "1,25"),
            (col("a", "date"), "2026-01-31", "2026-01-31"),
            (col("a", "date", date_pattern="dd/MM/yyyy"), "2026-01-31", "31/01/2026"),
            (col("a", "datetime"), "2026-01-02T03:04:05Z", "2026-01-02T03:04:05+00:00"),
            (col("a", "datetime"), "2026-01-02T03:04:05.1200000+02:00", "2026-01-02T03:04:05.12+02:00"),
            (col("a", "datetime", date_pattern="yyyy-MM-dd HH:mm"), "2026-01-02T03:04:05Z", "2026-01-02 03:04"),
            (col("a", "int64"), None, ""),
        ]
        for column, value, expected in cases:
            with self.subTest(type=column.type, value=str(value)):
                self.assertEqual(expected, format_cell(value, column, OPTIONS).text)
        self.assertEqual("1,5", format_cell(1.5, col("a", "double"), resolve_options("tsv", {"decimalSeparator": ","})).text)

    def test_a_cell_of_the_wrong_kind_is_refused_with_the_column_named(self) -> None:
        wrong: list[tuple[CsvColumn, Any]] = [
            (col("a"), 5),
            (col("a", "int64"), 1.5),
            (col("a", "int64"), True),
            (col("a", "int64"), 2**63),
            (col("a", "int64"), "12x"),
            (col("a", "double"), "1.5"),
            (col("a", "double"), True),
            (col("a", "double"), float("inf")),
            (col("a", "double"), 10**400),
            (col("a", "boolean"), 1),
            (col("a", "decimal"), 1.5),
            (col("a", "decimal"), "1.5x"),
            (col("a", "decimal"), "٣"),
            (col("a", "date"), 5),
            (col("a", "date"), "2026-02-30"),
            (col("a", "date"), "26-01-01"),
            (col("a", "datetime"), "2026-01-02"),
            (col("a", "datetime"), "2026-01-02T03:04:05.12345678Z"),
        ]
        for column, value in wrong:
            with self.subTest(type=column.type, value=str(value)[:30]):
                self.assertEqual("CsvWriterError", refusal(lambda c=column, v=value: format_cell(v, c, OPTIONS)))

    def test_canonical_decimal(self) -> None:
        self.assertEqual("1.50", canonical_decimal("001.50"))
        self.assertEqual("0", canonical_decimal("-000"))
        self.assertIsNone(canonical_decimal(""))
        self.assertIsNone(canonical_decimal("1."))
        self.assertIsNone(canonical_decimal(".5"))


class WriterTests(unittest.TestCase):
    def test_US1_AS3_defaults_have_a_bom_a_header_and_crlf_and_quote_what_needs_it(self) -> None:
        text = written([{"a": "x,y", "b": 'say "hi"'}, {"a": "line\nbreak", "b": "plain"}], [col("a", header="A"), col("b")])
        self.assertEqual('﻿A,b\r\n"x,y","say ""hi"""\r\n"line\nbreak",plain\r\n', text)

    def test_EXP_4_the_delimiter_decides_what_is_quoted(self) -> None:
        semicolon = resolve_options("csv", {"delimiter": ";", "bom": False})
        self.assertEqual("a;b\r\nx,y;\"p;q\"\r\n", written([{"a": "x,y", "b": "p;q"}], [col("a"), col("b")], semicolon))
        tsv = resolve_options("tsv", {"bom": False, "headerRow": False})
        self.assertEqual('"a\tb"\tc\r\n', written([{"a": "a\tb", "b": "c"}], [col("a"), col("b")], tsv))

    def test_EXP_6_a_formula_character_gets_a_prefix_on_text_and_headers_but_a_number_stays_a_number(self) -> None:
        row = {"t": "=SUM(A1)", "n": -5, "d": "-0.5", "x": "@cmd", "y": "-1+1", "z": "\tTab", "w": "\rCr", "p": "plain"}
        columns = [
            CsvColumn("t", "=Total", "string"),
            col("n", "int64"),
            col("d", "decimal"),
            col("x"),
            col("y"),
            col("z"),
            col("w"),
            col("p"),
        ]
        text = written([row], columns).lstrip("\ufeff")
        self.assertTrue(text.startswith("'=Total,n,d,x,y,z,w,p\r\n"))
        self.assertIn("'=SUM(A1),-5,-0.5,'@cmd,'-1+1,'\tTab,\"'\rCr\",plain\r\n", text)
        off = resolve_options("csv", {"hardenFormulaInjection": False, "bom": False})
        self.assertEqual("t\r\n=1\r\n", written([{"t": "=1"}], [col("t")], off))

    def test_EXP_1_header_row_and_bom_are_optional(self) -> None:
        text = write_csv_to_buffer([{"a": "x"}], [col("a")], resolve_options("csv", {"bom": False, "headerRow": False}))
        self.assertEqual(b"x\r\n", text)

    def test_a_lone_surrogate_becomes_the_replacement_character_not_an_error(self) -> None:
        data = write_csv_to_buffer([{"a": "x\ud800y"}], [col("a")], resolve_options("csv", {"bom": False, "headerRow": False}))
        self.assertEqual("x�y\r\n".encode("utf-8"), data)

    def test_US4_AS1_rows_stream_as_they_arrive_and_are_counted(self) -> None:
        pulled: list[int] = []
        events: list[str] = []

        def rows() -> Any:
            for index in range(3):
                pulled.append(index)
                events.append(f"pull{index}")
                yield {"a": str(index)}

        count = write_csv(rows(), [col("a")], resolve_options("csv", {"bom": False}), lambda chunk: events.append("write" + chunk.decode().strip()))
        self.assertEqual(3, count)
        # a row is written before the next one is pulled: nothing is collected first
        self.assertEqual(["writea", "pull0", "write0", "pull1", "write1", "pull2", "write2"], events)

    def test_US4_AS2_an_abort_stops_the_export_with_its_reason_and_writes_nothing_more(self) -> None:
        state = {"stop": False}
        chunks: list[bytes] = []

        def rows() -> Any:
            for index in range(10):
                if index == 3:
                    state["stop"] = True
                yield {"a": str(index)}

        def abort() -> BaseException | None:
            return TimeoutError("cancelled") if state["stop"] else None

        with self.assertRaises(TimeoutError):
            write_csv(rows(), [col("a")], resolve_options("csv", {"bom": False}), chunks.append, abort)
        self.assertEqual(b"a\r\n0\r\n1\r\n2\r\n", b"".join(chunks))

    def test_US4_AS3_an_abort_before_the_first_row_writes_nothing_and_one_after_the_last_changes_nothing(self) -> None:
        chunks: list[bytes] = []
        with self.assertRaises(RuntimeError):
            write_csv([{"a": "x"}], [col("a")], OPTIONS, chunks.append, lambda: RuntimeError("early"))
        self.assertEqual([], chunks)
        late = {"after": False}

        def rows() -> Any:
            yield {"a": "x"}
            late["after"] = True

        count = write_csv(rows(), [col("a")], OPTIONS, chunks.append, lambda: TimeoutError("late") if late["after"] else None)
        self.assertEqual(1, count)

    def test_US2_AS4_SC_003_three_hundred_generated_rows_read_back_with_an_rfc_4180_reader_for_three_delimiters(self) -> None:
        rng = Sequence(20260308)
        alphabet = ['a', 'Z', '0', ',', ';', '\t', '"', '\r', '\n', ' ', "'", 'é', '=', '+', '-', '@']
        for delimiter in (",", ";", "\t"):
            options = resolve_options("csv", {"delimiter": delimiter, "bom": False})
            rows = [{"a": "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12))), "b": "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 8)))} for _ in range(100)]
            data = write_csv_to_buffer(rows, [col("a"), col("b")], options).decode("utf-8")
            parsed = list(csv.reader(io.StringIO(data, newline=""), delimiter=delimiter))
            self.assertEqual(101, len(parsed), repr(delimiter))
            for row, record in zip(rows, parsed[1:]):
                for key, value in zip(("a", "b"), record):
                    original = row[key]
                    hardened = "'" + original if original[:1] in ("=", "+", "-", "@", "\t", "\r") else original
                    self.assertEqual(hardened, value)


if __name__ == "__main__":
    unittest.main()
