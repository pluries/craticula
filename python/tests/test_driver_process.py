from __future__ import annotations

import json
import subprocess
import sys
import unittest

from .paths import PYTHON_DIR

DRIVER = str(PYTHON_DIR / "driver.py")
SCHEMA = {"mode": "strict", "source": "t", "stableKey": "id", "fields": {"id": {"type": "int64", "physical": {"sql": {"column": "id"}}}}}


def run_driver(stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([sys.executable, DRIVER], input=stdin, capture_output=True, check=False, timeout=60)


def line(request_id: str, **extra: object) -> bytes:
    body: dict[str, object] = {"id": request_id, "backend": "postgres", "schema": SCHEMA, "agGridRequest": {"startRow": 0, "endRow": 10}}
    body.update(extra)
    return json.dumps(body, ensure_ascii=False).encode("utf-8") + b"\n"


class DriverProcessTests(unittest.TestCase):
    def test_US2_AS5_the_driver_prints_the_hello_then_one_line_per_request_and_exits_zero_when_stdin_closes(self) -> None:
        result = run_driver(line("a") + b"\n" + line("b"))
        self.assertEqual(0, result.returncode, result.stderr)
        lines = result.stdout.split(b"\n")
        self.assertEqual(b"", lines[-1])
        self.assertEqual(["hello", "id", "id"], [next(iter(json.loads(entry))) for entry in lines[:-1]])
        self.assertEqual(["a", "b"], [json.loads(entry)["id"] for entry in lines[1:-1]])

    def test_US2_AS5_a_line_without_an_id_stops_the_driver_with_a_reason_on_stderr(self) -> None:
        result = run_driver(line("a") + b'{"no": "id"}\n' + line("never"))
        self.assertEqual(1, result.returncode)
        self.assertIn(b"cannot be answered", result.stderr)
        self.assertNotIn(b'"never"', result.stdout)

    def test_US2_AS6_stdout_holds_protocol_lines_only_and_ends_lines_with_a_newline_not_a_carriage_return(self) -> None:
        result = run_driver(line("a").replace(b"\n", b"\r\n"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn(b"\r", result.stdout)
        for entry in result.stdout.split(b"\n")[:-1]:
            json.loads(entry)
        self.assertEqual(b"", result.stderr)

    def test_a_request_line_larger_than_a_pipe_buffer_is_read_whole(self) -> None:
        padding = "x" * 300_000
        result = run_driver(line("big", pad=padding))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("big", json.loads(result.stdout.split(b"\n")[1])["id"])

    def test_non_ascii_text_in_a_request_is_read_and_written_as_utf8(self) -> None:
        result = run_driver(line("é日本😀"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("é日本😀", json.loads(result.stdout.split(b"\n")[1].decode("utf-8"))["id"])

    def test_a_lone_surrogate_escape_is_answered_and_the_session_goes_on(self) -> None:
        bad = b'{"id":"s","backend":"postgres","schema":' + json.dumps(SCHEMA).encode() + b',"agGridRequest":{"sortModel":[{"colId":"\\ud800","sort":"asc"}]}}\n'
        result = run_driver(bad + line("after"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(["s", "after"], [json.loads(entry)["id"] for entry in result.stdout.split(b"\n")[1:-1]])
        self.assertIn(b"\\ud800", result.stdout)

    def test_a_line_that_is_not_utf8_stops_the_driver_with_a_reason(self) -> None:
        result = run_driver(b'{"id": "\xff"}\n')
        self.assertEqual(1, result.returncode)
        self.assertIn(b"not valid UTF-8", result.stderr)

    def test_a_python_below_the_minimum_gets_a_clear_message_and_a_non_zero_exit(self) -> None:
        source = (PYTHON_DIR / "driver.py").read_text(encoding="utf-8")
        probe = "import sys\nsys.version_info = (3, 10, 0)\n" + source.replace("__file__", repr(DRIVER))
        result = subprocess.run([sys.executable, "-c", probe], capture_output=True, check=False, timeout=60)
        self.assertEqual(2, result.returncode)
        self.assertIn(b"needs Python 3.11 or newer", result.stderr)
        self.assertEqual(b"", result.stdout)


if __name__ == "__main__":
    unittest.main()
