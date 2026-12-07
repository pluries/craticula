from __future__ import annotations

import io
import json
import unittest
from typing import Any

from craticula.driver import run
from craticula.limits import Limits
from craticula.protocol import Answer, answer_for
from craticula.stages import check_request, prepare_row

from .helpers import MALFORMED, UNCOERCIBLE, field, pair_of, request

FIELDS = {
    "id": field("int64", column="id"),
    "name": field("string", column="name"),
    "seen": field("datetime", column="seen"),
}


def schema_of(mode: str = "strict") -> dict[str, Any]:
    return {"mode": mode, "source": "t", "stableKey": "id", "fields": FIELDS}


def refusal(extra: dict[str, Any], mode: str = "strict") -> tuple[str | None, str | None]:
    return pair_of(lambda: check_request(schema_of(mode), request(**extra)))


class ReviewFindingsTests(unittest.TestCase):
    def test_US2_AS3_a_number_longer_than_python_converts_is_out_of_range_not_a_crash(self) -> None:
        model = {"id": {"filterType": "number", "type": "equals", "filter": "1" * 4301}}
        self.assertEqual(UNCOERCIBLE, refusal({"filterModel": model}))

    def test_US2_AS3_the_native_models_are_bounded_like_the_custom_filter(self) -> None:
        text = {"name": {"filterType": "text", "type": "equals", "filter": "x" * 8193}}
        self.assertEqual(MALFORMED, refusal({"filterModel": text}))
        self.assertEqual(MALFORMED, refusal({"filterModel": {"": {"filterType": "text", "type": "blank"}}}, "lenient"))
        self.assertEqual(MALFORMED, refusal({"filterModel": {"n" * 257: {"filterType": "text", "type": "blank"}}}))
        self.assertEqual(MALFORMED, refusal({"sortModel": [{"colId": "n" * 257, "sort": "asc"}]}))
        self.assertEqual((None, None), refusal({"filterModel": {"name": {"filterType": "text", "type": "equals", "filter": "x" * 8192}}}))

    def test_US1_AS3_a_lenient_schema_strips_an_undeclared_sort_column_from_the_ir(self) -> None:
        prepared = prepare_row(schema_of("lenient"), request(sortModel=[{"colId": "nope", "sort": "asc"}, {"colId": "name", "sort": "desc"}]))
        self.assertEqual(["name"], [item["field"] for item in prepared.ir["sort"]])
        only_unknown = prepare_row(schema_of("lenient"), request(sortModel=[{"colId": "nope", "sort": "asc"}]))
        self.assertNotIn("sort", only_unknown.ir)

    def test_US1_AS3_a_set_values_request_is_held_to_the_sort_allowlist(self) -> None:
        body = {"setValuesRequest": {"colId": "name", "filterModel": {}}, "sortModel": [{"colId": "zz", "sort": "asc"}]}
        self.assertEqual(("allowlist", "unknown-field"), pair_of(lambda: check_request(schema_of(), body)))

    def test_US2_AS1_a_boundary_datetime_is_accepted(self) -> None:
        for edge in ("9999-12-31", "0001-01-01"):
            model = {"seen": {"filterType": "date", "type": "lessThan", "dateFrom": edge}}
            self.assertEqual((None, None), refusal({"filterModel": model}), edge)
        zoned = {"filterModel": {"seen": {"filterType": "date", "type": "lessThan", "dateFrom": "9999-12-31"}}, "requestContext": {"zone": "Europe/Paris"}}
        self.assertEqual((None, None), refusal(zoned))

    def test_the_compile_path_reads_the_request_context(self) -> None:
        def answer(context: dict[str, Any]) -> dict[str, Any]:
            outcome = answer_for(json.dumps({"id": "a", "backend": "postgres", "schema": schema_of(), "agGridRequest": request(startRow=None, endRow=None, requestContext=context)}))
            assert isinstance(outcome, Answer)
            return dict(json.loads(outcome.line))

        self.assertEqual("SELECT COUNT(*) FROM \"t\"", answer({"compileMode": "count"})["artifact"]["sql"])
        self.assertEqual("InvalidRequest", answer({"compileMode": "bogus"})["error"]["kind"])
        self.assertEqual([7, 0], answer({"defaultPageSize": 7})["artifact"]["params"])

    def test_FR_008_limits_cannot_be_switched_off_by_construction(self) -> None:
        for bad in (float("inf"), 0, -1, True, "5"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                Limits(max_page_size=bad)  # type: ignore[arg-type]
        self.assertIsNone(Limits(max_query_time_ms=None).max_query_time_ms)

    def test_FR_011_an_endless_line_is_cut_and_answered_not_held_whole(self) -> None:
        long_line = b'{"id":"a","kind":"compile","pad":"' + b"x" * (17 * 1024 * 1024) + b'"}\n'
        short = json.dumps({"id": "b", "backend": "cassandra", "schema": schema_of(), "agGridRequest": request()}).encode() + b"\n"
        out = io.BytesIO()
        self.assertEqual(0, run(io.BytesIO(long_line + short), out, io.StringIO()))
        answers = [json.loads(line) for line in out.getvalue().splitlines()[1:]]
        self.assertEqual(["a", "b"], [item["id"] for item in answers])
        self.assertEqual("InvalidRequest", answers[0]["error"]["kind"])
        self.assertEqual("Unsupported", answers[1]["error"]["kind"])




if __name__ == "__main__":
    unittest.main()
