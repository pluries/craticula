"""Feature 017 (#4061): the npm package, its allow-list, the decision record, the README row and the maker's checklist.
Line checks and one real `npm pack --dry-run`; nothing is published and no registry is written."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TS = ROOT / "typescript"
PRIVATE = "private folder (docs/) is not in the public mirror"

ALLOWED = re.compile(r"^(package\.json|README\.md|LICENSE|dist/src/.+\.(js|d\.ts))$")


class TarballTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("npm") and (TS / "node_modules" / ".bin" / "tsc").exists(),
                         "npm or the installed TypeScript compiler is missing (run `npm ci` in typescript/; the pack smoke in the public CI covers this)")
    def test_017_US1_AS2_the_tarball_holds_only_the_compiled_library_declarations_readme_license_and_manifest(self):
        build = subprocess.run(["npm", "run", "build:package"], cwd=TS, capture_output=True, text=True, check=False)
        self.assertEqual(0, build.returncode, build.stdout + build.stderr)
        pack = subprocess.run(["npm", "pack", "--dry-run", "--json", "--ignore-scripts"], cwd=TS, capture_output=True, text=True, check=False)
        self.assertEqual(0, pack.returncode, pack.stderr)
        files = [entry["path"] for entry in json.loads(pack.stdout)[0]["files"]]
        self.assertIn("dist/src/index.js", files)
        self.assertIn("dist/src/index.d.ts", files)
        self.assertIn("dist/src/driver.js", files)
        self.assertEqual([], [f for f in files if not ALLOWED.match(f)])
        self.assertEqual([], [f for f in files if f.endswith(".map") or "/test/" in f or "fixtures" in f])


class DecisionTests(unittest.TestCase):
    ADR = ROOT / "docs" / "adr" / "0017-first-typescript-package-on-npm.md"

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_017_US2_AS1_the_adr_records_the_name_the_registry_check_and_the_approval(self):
        text = self.ADR.read_text(encoding="utf-8")
        self.assertIn("`craticula`", text)
        self.assertRegex(text, r"2026-11-28")
        self.assertIn("cannot be taken back", text)
        self.assertRegex(text, r"Status: Accepted")
        self.assertEqual("craticula", json.loads((TS / "package.json").read_text(encoding="utf-8"))["name"])


class DocumentTests(unittest.TestCase):
    def test_017_US3_AS2_versioning_has_a_typescript_row_with_the_spec_version_and_states_the_rule(self):
        # D-010: the row lives in VERSIONING.md, not in README.md, whose overview page has five approved translations.
        versioning = (ROOT / "VERSIONING.md").read_text(encoding="utf-8")
        row = [line for line in versioning.splitlines() if line.startswith("|") and "craticula" in line and "Node" in line]
        self.assertTrue(row, "no TypeScript row in VERSIONING.md")
        self.assertIn(Path(ROOT / "spec" / "VERSION").read_text(encoding="utf-8").strip(), row[0])
        self.assertIn("typescript-v", versioning)

    @unittest.skipUnless((ROOT / "docs").is_dir(), PRIVATE)
    def test_017_US4_AS1_the_checklist_lists_the_maker_steps_the_spent_version_rule_and_the_rerun_rule(self):
        text = (ROOT / "docs" / "compliance" / "release-npm-craticula.md").read_text(encoding="utf-8").lower()
        for needle in ("two-factor", "trusted publisher", "environment", "npm-publish", "provenance", "spent", "deprecate", "next patch", "run it again", "clean machine"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
