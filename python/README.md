# craticula (Python)

Craticula turns [AG Grid](https://www.ag-grid.com/) server-side row model requests into native, injection-safe queries for PostgreSQL, SQL Server,
MySQL, Oracle, SQLite, MongoDB and OpenSearch or Elasticsearch, and writes the export file. It is **compile only**: it never opens a connection or
runs a query. Values are always bound parameters (or data inside a document), and every name comes from the schema you declare, never from the request.

This is the Python port of the [Craticula](https://github.com/pluries/craticula) reference implementation (C#). It has no runtime dependency on Linux and macOS; on Windows it needs `tzdata` (installed with it).

## Install

```bash
python -m pip install craticula
```

Needs Python 3.11 or newer.

## Use

```python
import json
from craticula import compile_request, parse_schema  # also: compile_mongo, compile_search, parse_request, write_csv, CompileError
from craticula.jsonio import read_json

schema = read_json(open("schema.json", encoding="utf-8").read())      # your GridSchema
request = read_json(open("request.json", encoding="utf-8").read())    # the AG Grid request from the grid

artifact = compile_request(schema, request)         # PostgreSQL by default
print(artifact.sql)                                  # SELECT * FROM "orders" WHERE ... ORDER BY ... LIMIT $1 OFFSET $2
print(artifact.params)                               # [100, 0]
```

`read_json` is a strict reader (no duplicate keys, no `NaN`, bounded depth and size); use it for what arrives from a client. A request the library
refuses raises `CompileError`, which carries the stage and the reason (`allowlist`, `resourceLimits`, `typeCoercion`, `requestParsing`).

The package also installs the conformance driver as `craticula-driver`, which the shared conformance runner starts.

## Which spec version it passes

The package passes version **1.0.0** of the Craticula specification: all **988** fixtures of the shared conformance runner (seven backends, 35
rejections and 13 CSV and TSV writer outputs), with the runner unchanged. The package version (`0.1.0`) moves on its own; see
[VERSIONING.md](https://github.com/pluries/craticula/blob/main/VERSIONING.md).

## Notes

- On Windows, time-zone names (date filters with a zone) need the `tzdata` package; `pip install craticula` installs it there. Linux and macOS use the system time-zone database.
- Execution (running the compiled query) is not part of this package; the C# adapters are the reference for that.
- Licence: Apache-2.0.

## Develop

From the repository's `python/` folder:

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install --require-hashes --only-binary :all: -r requirements-dev.txt
python -m mypy                                                  # strict type check
python -m coverage run -m unittest discover -s tests -t .
python -m coverage report                                       # fails below 90% line and branch coverage
python ../conformance/run.py --driver "python3 driver.py"      # the whole fixture tree
bash ../scripts/pack-smoke-py.sh                                # build both distributions, install the wheel, run the runner on it
```

| Path | Holds |
|---|---|
| `src/craticula/` | the package: `jsonio` (strict JSON), `errors`, `limits`, `schema`, `ir`, `agrid/` (request parser), `stages`, `harness`, `sort`, `sql/` (dialects and the builder), `mongo/`, `search/`, `export/` (the writer), `backends`, `compiler`, `protocol`, `driver` |
| `driver.py` | the launcher the runner starts from a checkout; it adds `src` to the import path |
| `tests/` | `unittest` tests |
| `requirements-dev.txt` | the hash-pinned development tools |
| `requirements-release.txt` | the hash-pinned build tools used by the pack smoke and the release workflow |
