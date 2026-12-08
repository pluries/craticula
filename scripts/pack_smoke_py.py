#!/usr/bin/env python3
"""Pack smoke for the Python package (feature 024): builds the source distribution and the wheel from a copy of `python/`, checks both file lists and
the metadata, installs the wheel into an empty environment without a network, imports it, compiles a fixture request, and runs the conformance runner
against the installed `craticula-driver`. Python 3.11+ standard library; the build tools come from `python/requirements-release.txt` (hash-pinned) into a
throwaway environment, so the first step needs the package index. No registry is written. Exit 0 clean, 1 a defect (printed), 2 an environment error."""
import email
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / "python"
FIXTURE = ROOT / "spec" / "fixtures" / "sort-paging" / "001-single-key-string-asc-nulls-last-default"

MODULE = r"craticula/(?!tests/)(?:[a-z_]+/)*[a-z_]+\.py"
WHEEL_ALLOWED = re.compile(rf"^({MODULE}|craticula/py\.typed|craticula-[0-9.]+\.dist-info/(METADATA|WHEEL|RECORD|entry_points\.txt|top_level\.txt|licenses/LICENSE))$")
SDIST_ALLOWED = re.compile(
    rf"^craticula-[0-9.]+/(PKG-INFO|pyproject\.toml|README\.md|LICENSE|MANIFEST\.in|setup\.cfg|src/{MODULE}|src/craticula/py\.typed"
    r"|src/craticula\.egg-info/(PKG-INFO|SOURCES\.txt|dependency_links\.txt|entry_points\.txt|top_level\.txt))$"
)

CHECK = """import json, sys
import craticula
from pathlib import Path
fixture = Path(sys.argv[1])
for name in ("compile_request", "compile_mongo", "compile_search", "parse_schema", "parse_request", "write_csv", "CompileError", "SPEC_VERSION", "__version__"):
    if not hasattr(craticula, name):
        raise SystemExit(f"missing export {name}")
read = lambda name: craticula_read((fixture / name).read_text(encoding="utf-8"))
from craticula.jsonio import read_json as craticula_read
artifact = craticula.compile_request(read("schema.json"), read("agGridRequest.json"))
expected = json.loads((fixture / "expected" / "postgres.artifact.json").read_text(encoding="utf-8"))
if artifact.sql != expected["sql"]:
    raise SystemExit("the installed package compiled a different SQL than the fixture expects")
print(f"import ok, spec {craticula.SPEC_VERSION}, version {craticula.__version__}")
"""


def run(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def venv_script(venv: Path, name: str) -> Path:
    return venv / ("Scripts/" + name + ".exe" if sys.platform == "win32" else "bin/" + name)


def make_venv(path: Path) -> Path | None:
    created = run([sys.executable, "-m", "venv", str(path)])
    return venv_python(path) if created.returncode == 0 else None


def list_defects(wheel: Path, sdist: Path) -> list[str]:
    with zipfile.ZipFile(wheel) as archive:
        wheel_files = archive.namelist()
    with tarfile.open(sdist) as archive:
        members = archive.getmembers()
        sdist_files = [member.name for member in members if member.isfile()]
        links = [member.name for member in members if member.issym() or member.islnk() or member.isdev()]
    defects = [f"link or device entry in the source distribution: {name}" for name in links]
    defects += [f"file not allowed in the wheel: {name}" for name in wheel_files if not WHEEL_ALLOWED.match(name)]
    defects += [f"file not allowed in the source distribution: {name}" for name in sdist_files if not SDIST_ALLOWED.match(name)]
    for name in ("craticula/__init__.py", "craticula/driver.py", "craticula/py.typed"):
        if name not in wheel_files:
            defects.append(f"the wheel has no {name}")
    if any("/tests/" in name or name.startswith("tests/") or "fixtures" in name or re.fullmatch(r"craticula-[0-9.]+/driver\.py", name) for name in wheel_files + sdist_files):
        defects.append("a test, a fixture or the repository launcher is in a distribution")
    return defects


def metadata_defects(wheel: Path) -> list[str]:
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        metadata = email.message_from_bytes(archive.read(name))
    project = tomllib.loads((PY / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    defects = []
    if metadata["Name"] != "craticula" or metadata["Version"] != project["version"]:
        defects.append(f"the wheel says {metadata['Name']} {metadata['Version']}, pyproject says craticula {project['version']}")
    if metadata.get_all("Requires-Dist"):
        defects.append("the wheel has a runtime dependency: " + ", ".join(metadata.get_all("Requires-Dist") or []))
    if metadata["Requires-Python"] != ">=3.11":
        defects.append(f"Requires-Python is {metadata['Requires-Python']}")
    if "Private :: Do Not Upload" in (metadata.get_all("Classifier") or []):
        defects.append("the wheel is still classified private")
    return defects


def installed_defects(wheel: Path, consumer: Path) -> list[str]:
    python = make_venv(consumer)
    if python is None:
        return ["could not create the consumer environment"]
    install = run([str(python), "-m", "pip", "install", "--no-index", "--no-deps", "--disable-pip-version-check", str(wheel)])
    if install.returncode != 0:
        return ["the wheel does not install: " + (install.stderr or install.stdout).strip()[-300:]]
    check = run([str(python), "-I", "-c", CHECK, str(FIXTURE)])
    if check.returncode != 0:
        return ["the import check failed: " + (check.stderr or check.stdout).strip()[-400:]]
    print(check.stdout.strip())
    driver = venv_script(consumer, "craticula-driver")
    if not driver.exists():
        return ["the console script craticula-driver was not installed"]
    grade = run([sys.executable, str(ROOT / "conformance" / "run.py"), "--driver", str(driver)], ROOT)
    if grade.returncode != 0 or "RESULT: PASS" not in grade.stdout:
        return ["the runner failed on the installed driver:\n" + grade.stdout[-800:] + grade.stderr[-400:]]
    print("runner on the installed driver: PASS")
    return []


def check_distributions(directory: Path) -> int:
    """`--dist DIR`: the same file-list and metadata checks on the distributions a build wrote, so the files that get published are the ones that were inspected."""
    wheels, sdists = sorted(directory.glob("*.whl")), sorted(directory.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1 or len(list(directory.iterdir())) != 2:
        print(f"pack_smoke_py: expected exactly one wheel and one source distribution in {directory}", file=sys.stderr)
        return 2
    defects = list_defects(wheels[0], sdists[0]) + metadata_defects(wheels[0])
    for defect in defects:
        print("DEFECT:", defect, file=sys.stderr)
    if not defects:
        print(f"distributions in {directory}: OK ({wheels[0].name}, {sdists[0].name})")
    return 1 if defects else 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--dist":
        return check_distributions(Path(sys.argv[2]))
    if sys.version_info < (3, 11):
        print("pack_smoke_py: Python 3.11 or newer is required", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="craticula-pack-smoke-py-") as tmp:
        work = Path(tmp)
        tools = work / "tools"
        tools_python = make_venv(tools)
        if tools_python is None:
            print("pack_smoke_py: could not create the tools environment", file=sys.stderr)
            return 2
        lock = PY / "requirements-release.txt"
        install = run([str(tools_python), "-m", "pip", "install", "--require-hashes", "--only-binary", ":all:", "--disable-pip-version-check", "-r", str(lock)])
        if install.returncode != 0:
            print("pack_smoke_py: the build tools did not install (the package index is needed):\n" + (install.stderr or install.stdout)[-600:], file=sys.stderr)
            return 2
        source = work / "source"
        shutil.copytree(PY, source, ignore=shutil.ignore_patterns(".venv", "__pycache__", "*.egg-info", "build", "dist", ".coverage", ".mypy_cache"))
        out = work / "dist"
        build = run([str(tools_python), "-m", "build", "--no-isolation", "--outdir", str(out), str(source)])
        if build.returncode != 0:
            print("pack_smoke_py: the build failed:\n" + (build.stderr or build.stdout)[-800:], file=sys.stderr)
            return 2
        wheels, sdists = sorted(out.glob("*.whl")), sorted(out.glob("*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            print(f"pack_smoke_py: expected one wheel and one source distribution, found {len(wheels)} and {len(sdists)}", file=sys.stderr)
            return 2
        defects = list_defects(wheels[0], sdists[0]) + metadata_defects(wheels[0])
        defects += installed_defects(wheels[0], work / "consumer")
    for defect in defects:
        print("DEFECT:", defect, file=sys.stderr)
    if not defects:
        print("pack smoke (Python): OK")
    return 1 if defects else 0


if __name__ == "__main__":
    sys.exit(main())
