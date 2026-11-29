#!/usr/bin/env python3
"""Pack smoke for the TypeScript package (feature 017, #4061): builds the package, packs it, checks the file list and the manifest,
installs the tarball into an empty project, imports it, compiles a fixture request, and runs the conformance runner against the
installed driver. Python standard library, Node 22+ and npm; no registry is written and no network is needed (the package has no
dependency). Exit 0 clean, 1 a defect (printed), 2 an environment error."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TS = ROOT / "typescript"
ALLOWED = re.compile(r"^(package\.json|README\.md|LICENSE|dist/src/.+\.(js|d\.ts))$")
FIXTURE = ROOT / "spec" / "fixtures" / "sort-paging" / "001-single-key-string-asc-nulls-last-default"
LIFECYCLE = ("preinstall", "install", "postinstall", "prepare", "prepack", "postpack", "prepublish", "prepublishOnly", "publish", "postpublish")

CHECK = """import * as api from "craticula";
import { readFileSync } from "node:fs";
const dir = process.argv[2];
const read = (name) => JSON.parse(readFileSync(`${dir}/${name}`, "utf8"));
for (const name of ["compile", "compileToJson", "BACKEND_NAMES", "parseSchema", "parseRequest", "writeCsv", "writeCsvToBuffer", "CompileError", "SPEC_VERSION"]) {
  if (!(name in api)) throw new Error(`missing export ${name}`);
}
const artifact = JSON.parse(api.compileToJson("postgres", read("schema.json"), read("agGridRequest.json")));
const expected = read("expected/postgres.artifact.json");
if (artifact.sql !== expected.sql) throw new Error("the installed package compiled a different SQL than the fixture expects");
console.log(`import ok, spec ${api.SPEC_VERSION}`);
"""


def run(command, cwd, **kwargs):
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, **kwargs)


def manifest_defects() -> list[str]:
    manifest = json.loads((TS / "package.json").read_text(encoding="utf-8"))
    defects = []
    if manifest.get("dependencies") or manifest.get("private"):
        defects.append("the manifest has a runtime dependency or is private")
    defects += [f"lifecycle script {hook}" for hook in LIFECYCLE if hook in manifest.get("scripts", {})]
    return defects


def installed_defects(tarball: Path, consumer: Path) -> list[str]:
    """Installs the tarball into an empty project, imports it and grades the installed driver with the runner."""
    consumer.mkdir()
    (consumer / "package.json").write_text('{"name":"consumer","private":true,"type":"module"}\n', encoding="utf-8")
    install = run(["npm", "install", str(tarball), "--ignore-scripts", "--no-audit", "--no-fund"], consumer)
    if install.returncode != 0:
        return ["the tarball does not install: " + install.stderr.strip()[:300]]
    (consumer / "check.mjs").write_text(CHECK, encoding="utf-8")
    check = run(["node", "check.mjs", str(FIXTURE)], consumer)
    if check.returncode != 0:
        return ["the import check failed: " + check.stderr.strip()[:400]]
    print(check.stdout.strip())
    driver = consumer / "node_modules" / "craticula" / "dist" / "src" / "driver.js"
    grade = run([sys.executable, str(ROOT / "conformance" / "run.py"), "--driver", f"node {driver}"], ROOT)
    if grade.returncode != 0 or "RESULT: PASS" not in grade.stdout:
        return ["the runner failed on the installed driver:\n" + grade.stdout[-800:] + grade.stderr[-400:]]
    print("runner on the installed driver: PASS")
    return []


def main() -> int:
    for tool in ("node", "npm"):
        if shutil.which(tool) is None:
            print(f"pack_smoke_ts: {tool} is required on PATH", file=sys.stderr)
            return 2
    build = run(["npm", "run", "build:package"], TS)
    if build.returncode != 0:
        print(build.stdout + build.stderr, file=sys.stderr)
        return 2
    defects = manifest_defects()
    with tempfile.TemporaryDirectory(prefix="craticula-pack-smoke-") as tmp:
        work = Path(tmp)
        pack = run(["npm", "pack", "--json", "--ignore-scripts", "--pack-destination", str(work)], TS)
        if pack.returncode != 0:
            print(pack.stderr, file=sys.stderr)
            return 2
        info = json.loads(pack.stdout)[0]
        defects += [f"file not allowed in the tarball: {f['path']}" for f in info["files"] if not ALLOWED.match(f["path"])]
        defects += installed_defects(work / info["filename"], work / "consumer")
    for defect in defects:
        print("DEFECT:", defect, file=sys.stderr)
    if not defects:
        print("pack smoke (TypeScript): OK")
    return 1 if defects else 0


if __name__ == "__main__":
    sys.exit(main())
