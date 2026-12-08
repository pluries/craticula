#!/usr/bin/env python3
"""Pack smoke for the Python package (feature 024): builds the source distribution and the wheel from a copy of `python/`, checks both file lists and
the metadata, installs the wheel into an empty environment without a network, imports it, compiles a fixture request, and runs the conformance runner
against the installed `craticula-driver`. Python 3.11+ standard library; the build tools come from `python/requirements-release.txt` (hash-pinned) into a
throwaway environment, so the first step needs the package index. No registry is written. Exit 0 clean, 1 a defect (printed), 2 an environment error."""
import email
import gzip
import re
import shutil
import subprocess
import sys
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


_BLOCK = 512
_LIMIT = 64 * 1024 * 1024  # a source distribution of this package is a few hundred kilobytes; more is a defect, not a reason to keep reading


def _octal(field: bytes) -> int:
    text = field.split(b"\0", 1)[0].strip()
    return int(text, 8) if text else 0


def _pax_path(data: bytes) -> str | None:
    """The `path` of a pax extended header: records of `<length> <key>=<value>\\n`."""
    found = None
    while data:
        space = data.find(b" ")
        if space < 1 or not data[:space].isdigit():
            return None
        length = int(data[:space])
        record = data[space + 1 : length - 1]
        key, _, value = record.partition(b"=")
        if key == b"path":
            found = value.decode("utf-8", "replace")
        data = data[length:]
    return found


def tar_entries(path: Path) -> list[tuple[str, str]]:
    """The (name, kind) of every entry of a gzip-compressed tar file, `kind` being `file`, `dir`, `link` (symbolic or hard), `device` or `other`.

    It only lists: the headers are read and the contents are skipped, so nothing is ever extracted (a source distribution is inspected, not expanded).
    """
    entries: list[tuple[str, str]] = []
    long_name: str | None = None
    consumed = 0
    with gzip.open(path, "rb") as stream:
        while True:
            header = stream.read(_BLOCK)
            consumed += len(header)
            if len(header) < _BLOCK or header == b"\0" * _BLOCK or consumed > _LIMIT:
                break
            size = _octal(header[124:136])
            flag = header[156:157] or b"0"
            padded = (size + _BLOCK - 1) // _BLOCK * _BLOCK
            body = stream.read(padded)[:size]
            consumed += padded
            if flag == b"x":
                long_name = _pax_path(body) or long_name
                continue
            if flag in (b"L",):
                long_name = body.split(b"\0", 1)[0].decode("utf-8", "replace")
                continue
            if flag in (b"g", b"K"):
                continue
            prefix = header[345:500].split(b"\0", 1)[0].decode("utf-8", "replace")
            name = long_name or ((prefix + "/" if prefix else "") + header[0:100].split(b"\0", 1)[0].decode("utf-8", "replace"))
            long_name = None
            kinds = {b"0": "file", b"7": "file", b"5": "dir", b"1": "link", b"2": "link", b"3": "device", b"4": "device"}
            entries.append((name, kinds.get(flag, "other")))
    return entries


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
    entries = tar_entries(sdist)
    sdist_files = [name for name, kind in entries if kind == "file"]
    links = [name for name, kind in entries if kind in ("link", "device", "other")]
    defects = [f"link, device or unknown entry in the source distribution: {name}" for name in links]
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
    if metadata.get_all("Requires-Dist") != project["dependencies"]:
        defects.append("the wheel's runtime dependencies are " + ", ".join(metadata.get_all("Requires-Dist") or ["none"]) + "; pyproject says " + ", ".join(project["dependencies"] or ["none"]))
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
