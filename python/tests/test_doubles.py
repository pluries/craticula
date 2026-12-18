from __future__ import annotations

import json
import unittest

from craticula.jsonio import JsonFloat, format_double, write_json
from craticula.protocol import Answer, answer_for

from .helpers import field, request


class DoubleTextTests(unittest.TestCase):
    def test_US1_AS2_a_double_is_written_as_dotnet_writes_it(self) -> None:
        cases = [
            (1e21, "1E+21"),
            (-0.0, "-0"),
            (0.0, "0"),
            (9007199254740993.0, "9007199254740992"),
            (1e16, "10000000000000000"),
            (1e17, "1E+17"),
            (1.5e-7, "1.5E-07"),
            (9223372036854775807.0, "9.223372036854776E+18"),
            (100.0, "100"),
            (0.5, "0.5"),
            (1e-4, "0.0001"),
            (1e-5, "1E-05"),
            (-2.5, "-2.5"),
            (123456.789, "123456.789"),
            (5e-324, "5E-324"),
        ]
        for value, text in cases:
            with self.subTest(value=value):
                self.assertEqual(text, format_double(value))

    def test_a_non_finite_double_is_refused(self) -> None:
        for value in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                format_double(value)

    def test_the_writer_keeps_integers_booleans_strings_and_read_floats(self) -> None:
        value = {"a": [1, True, None, "é\n"], "b": JsonFloat("1.50"), "c": 2.0, "d": (3,)}
        self.assertEqual('{"a":[1,true,null,"é\\n"],"b":1.50,"c":2,"d":[3]}', write_json(value))
        with self.assertRaises(TypeError):
            write_json({"a": object()})

    def test_US1_AS2_a_double_parameter_reaches_the_artifact_text_the_way_the_runner_compares_it(self) -> None:
        schema = {"mode": "strict", "source": "t", "stableKey": "id", "fields": {"id": field("int64", column="id"), "ratio": field("double", column="ratio")}}
        model = {"ratio": {"filterType": "number", "type": "equals", "filter": "1e21"}}
        line = json.dumps({"id": "d", "backend": "postgres", "schema": schema, "agGridRequest": request(filterModel=model)})
        outcome = answer_for(line)
        assert isinstance(outcome, Answer)
        self.assertIn('"params":[1E+21,100,0]', outcome.line)


if __name__ == "__main__":
    unittest.main()
