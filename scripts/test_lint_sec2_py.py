#!/usr/bin/env python3
"""Pins the SEC-2 lint for the Python SQL builders (scripts/lint-sec2-py.py), feature 021 US4, with synthetic Python trees.

Each folder under scripts/lint-sec2-py-fixtures/ is one tiny tree linted with --root. Run: python3 scripts/test_lint_sec2_py.py
(also run by Craticula.Conformance.Tests on every `dotnet test`, through the repository's Python suite).
Scenario map (cst-feature coverage reads these ids): US4-AS1 US4-AS2 US4-AS3 US4-AS4.
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPT = HERE / "lint-sec2-py.py"
FIXTURES = HERE / "lint-sec2-py-fixtures"
NO_ALLOWLIST = FIXTURES / "no-allowlist.txt"


def lint(case: str | None = None, *paths: str, allowlist: Path | None = NO_ALLOWLIST) -> subprocess.CompletedProcess:
    command = [sys.executable, str(SCRIPT)]
    if case is not None:
        # fixtures end in .py.fixture, so the SonarQube analysis of the repository does not read their deliberate defects as code
        command += ["--root", str(FIXTURES / case)]
        paths = paths or tuple(sorted(file.relative_to(FIXTURES / case).as_posix() for file in (FIXTURES / case).rglob("*.py.fixture")))
    if allowlist is not None:
        command += ["--allowlist", str(allowlist)]
    return subprocess.run([*command, *paths], capture_output=True, text=True, encoding="utf-8", timeout=60)


def findings(result: subprocess.CompletedProcess) -> list[str]:
    return [line for line in result.stdout.splitlines() if ": SEC-2: " in line]


class RealCode(unittest.TestCase):
    def test_US4_AS1_the_python_query_builders_are_clean_and_the_pass_line_counts_files(self):
        result = lint(allowlist=None)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"PASS: SEC-2 lint \(Python\), \d+ files")


class NegativeFixtures(unittest.TestCase):
    def test_US4_AS1_a_builder_that_quotes_binds_and_uses_constants_is_clean(self):
        self.assertEqual(0, lint("clean").returncode, lint("clean").stdout)

    def test_US4_AS2_a_request_value_interpolated_into_the_text_is_a_finding_with_file_line_and_expression(self):
        result = lint("value-interpolated")
        self.assertEqual(1, result.returncode)
        self.assertEqual(
            ["python/src/craticula/sql/builder.py.fixture:3: SEC-2: value - interpolated into query text and not a placeholder, a quoted identifier or a constant"],
            findings(result),
        )

    def test_US4_AS2_a_name_concatenated_from_a_variable_is_a_finding(self):
        result = lint("name-concatenated")
        self.assertEqual(1, result.returncode)
        self.assertTrue(all(": SEC-2: name - concatenated" in finding for finding in findings(result)), result.stdout)
        self.assertEqual(1, len(findings(result)))

    def test_US4_AS2_percent_formatting_and_str_format_are_findings(self):
        for case, word in (("percent-format", "%-formatting"), ("format-call", "str.format")):
            with self.subTest(case=case):
                result = lint(case)
                self.assertEqual(1, result.returncode)
                self.assertIn(word, result.stdout)

    def test_US4_AS2_an_unquoted_identifier_in_an_f_string_is_a_finding(self):
        result = lint("unquoted-identifier")
        self.assertEqual(1, result.returncode)
        self.assertIn("field.sql.text", result.stdout)

    def test_US4_AS2_an_output_name_the_client_chose_is_never_safe(self):
        result = lint("unquoted-output-name")
        self.assertEqual(1, result.returncode)
        self.assertIn("output_name(aggregation)", result.stdout)

    def test_US4_AS2_an_escaped_value_is_still_a_finding_because_escaping_is_not_binding(self):
        result = lint("escaped-value")
        self.assertEqual(1, result.returncode)
        self.assertIn("escape_value(value)", result.stdout)

    def test_US4_AS2_a_call_the_scanner_cannot_see_is_a_finding(self):
        result = lint("member-call")
        self.assertEqual(1, result.returncode)
        self.assertIn("request.sort.upper()", result.stdout)

    def test_US4_AS2_a_join_of_a_parameter_and_an_augmented_assignment_are_findings(self):
        for case in ("join-of-unsafe", "plus-equals"):
            with self.subTest(case=case):
                self.assertEqual(1, lint(case).returncode)

    def test_an_error_message_with_a_value_is_not_query_text(self):
        self.assertEqual(0, lint("message-exempt").returncode)


class ReviewedGaps(unittest.TestCase):
    """The shapes the review of feature 021 showed a first version of the lint let through."""

    def test_a_helper_that_is_vouched_for_must_receive_a_safe_argument(self):
        result = lint("launder-helper-argument", allowlist=FIXTURES / "launder-helper-argument.allowlist.txt")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("value", result.stdout)

    def test_a_vouched_name_is_trusted_only_as_a_parameter_not_as_a_local(self):
        result = lint("trusted-name-reassigned", allowlist=FIXTURES / "trusted-name-reassigned.allowlist.txt")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("column", result.stdout)

    def test_the_sql_text_of_an_artifact_and_every_text_append_are_checked_whatever_their_shape(self):
        for case in ("plus-equals-subscript", "join-into-artifact", "percent-on-template-name"):
            with self.subTest(case=case):
                self.assertEqual(1, lint(case).returncode, lint(case).stdout)

    def test_smaller_gaps_are_closed(self):
        for case in ("upper-case-local", "walrus", "format-spec", "yielded", "keyword-arguments"):
            with self.subTest(case=case):
                self.assertEqual(1, lint(case).returncode, lint(case).stdout)

    def test_a_name_assigned_from_itself_ends_in_a_finding_not_a_crash(self):
        result = lint("self-reference")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class DocumentRules(unittest.TestCase):
    """The rules for a document builder (MongoDB, search): a value is a member value, never a key, a spread or a script (feature 022, US4)."""

    def test_US4_AS2_a_request_value_used_as_a_document_key_is_a_finding(self):
        for case in ("doc-key-from-value", "doc-subscript-key", "doc-local-name-from-value"):
            with self.subTest(case=case):
                result = lint(case)
                self.assertEqual(1, result.returncode, result.stdout)
                self.assertIn("document key", result.stdout)

    def test_US4_AS2_a_request_object_spread_into_a_document_is_a_finding(self):
        result = lint("doc-spread-request")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("spread", result.stdout)

    def test_US4_AS2_a_server_side_script_operator_is_a_finding_in_both_builders(self):
        for case in ("doc-script-operator", "doc-search-script"):
            with self.subTest(case=case):
                result = lint(case)
                self.assertEqual(1, result.returncode, result.stdout)
                self.assertIn("script, write or cross-collection operator", result.stdout)

    def test_a_document_builder_with_constant_keys_and_a_loop_over_constants_is_clean(self):
        self.assertEqual(0, lint("doc-clean").returncode, lint("doc-clean").stdout)

    def test_every_python_way_of_writing_a_key_is_a_sink(self):
        for case in ("doc-dict-comprehension", "doc-dict-call", "doc-dict-fromkeys", "doc-update", "doc-setdefault", "doc-merge-operator", "doc-merge-expression", "doc-annotated-subscript"):
            with self.subTest(case=case):
                result = lint(case)
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)

    def test_a_script_operator_built_by_concatenation_and_a_cross_collection_stage_are_findings(self):
        for case in ("doc-operator-concatenated", "doc-lookup-stage"):
            with self.subTest(case=case):
                result = lint(case)
                self.assertEqual(1, result.returncode, result.stdout)
                self.assertIn("cross-collection operator", result.stdout)

    def test_a_scoped_entry_for_a_local_name_needs_the_name_to_walk_names_not_to_read_a_runtime_object(self):
        result = lint("doc-scoped-local-rebound", allowlist=FIXTURES / "doc-scoped-local-rebound.allowlist.txt")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("name", result.stdout)

    def test_a_scoped_entry_does_not_vouch_for_the_same_text_in_another_function(self):
        result = lint("doc-scope-elsewhere", allowlist=FIXTURES / "doc-scope-elsewhere.allowlist.txt")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("request.field", result.stdout)

    def test_a_vouched_parameter_of_a_function_nothing_calls_is_refused(self):
        result = lint("doc-uncalled-parameter", allowlist=FIXTURES / "doc-uncalled-parameter.allowlist.txt")
        self.assertEqual(1, result.returncode, result.stdout)

    def test_a_type_annotation_union_is_not_a_document_merge(self):
        self.assertEqual(0, lint("doc-annotation-union").returncode, lint("doc-annotation-union").stdout)

    def test_a_dict_literal_is_not_a_safe_hole_in_query_text(self):
        result = lint("dict-hole")
        self.assertEqual(1, result.returncode, result.stdout)

    def test_a_vouched_for_key_parameter_still_needs_a_safe_argument_at_the_call(self):
        result = lint("doc-trusted-helper-argument", allowlist=FIXTURES / "doc-trusted-helper-argument.allowlist.txt")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("vouched-for parameter", result.stdout)

    def test_a_gate_makes_a_named_function_the_one_place_a_name_meets_the_schema(self):
        self.assertEqual(1, lint("doc-gate").returncode)
        self.assertEqual(0, lint("doc-gate", allowlist=FIXTURES / "doc-gate.allowlist.txt").returncode)


class Allowlist(unittest.TestCase):
    def test_US4_AS3_a_stale_allowlist_entry_fails_the_run(self):
        result = lint("stale-entry", allowlist=FIXTURES / "stale-entry.allowlist.txt")
        self.assertEqual(1, result.returncode)
        self.assertIn("stale allowlist entry", result.stdout)

    def test_a_malformed_allowlist_is_an_environment_error(self):
        result = lint("clean", allowlist=FIXTURES / "malformed-allowlist.txt")
        self.assertEqual(2, result.returncode)

    def test_a_scope_path_that_does_not_exist_fails_closed(self):
        result = lint(None, "no/such/folder", allowlist=NO_ALLOWLIST)
        self.assertEqual(2, result.returncode)

    def test_a_trusted_expression_is_accepted_once_and_must_be_used(self):
        allow = FIXTURES / "unquoted-identifier.allowlist.tmp"
        allow.write_text("trust python/src/craticula/sql/builder.py.fixture | field.sql.text | a test entry\n", encoding="utf-8")
        try:
            self.assertEqual(0, lint("unquoted-identifier", allowlist=allow).returncode)
        finally:
            allow.unlink()


class Wiring(unittest.TestCase):
    def test_US4_AS4_the_public_ci_runs_the_lint_and_the_runner_for_every_declared_dialect(self):
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8") if (ROOT / ".github" / "workflows" / "ci.yml").is_file() else ""
        if not ci:
            self.skipTest("no workflow file in this tree")
        self.assertIn("python3 scripts/lint-sec2-py.py", ci)
        for dialect in ("postgres", "mssql", "mysql", "oracle", "sqlite"):
            self.assertIn(f'--driver "python3 python/driver.py" --only "*#{dialect}"', ci)


if __name__ == "__main__":
    unittest.main()
