# Craticula Python: walking skeleton

This folder is the first step of the Python port. It is a **skeleton**: a conformance driver that compiles one family of the shared
fixtures, `sort-paging`, to **PostgreSQL** SQL with bound parameters, and nothing else. It is **not published** to PyPI, it claims no
conformance beyond that family, and its package name is a placeholder.

What it proves: the folder layout, the toolchain (Python 3.11 or newer, strict types, no runtime dependency, locked development tools),
and the public CI path. The real port starts in the features after it.

## Run it

Needs Python 3.11 or newer.

```bash
cd python
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install --require-hashes --only-binary :all: -r requirements-dev.txt
python -m mypy                                          # strict type check
python -m coverage run -m unittest discover -s tests -t .
python -m coverage report                               # fails below 90% line and branch coverage
python ../conformance/run.py --driver "python3 driver.py" --only "sort-paging/*#postgres"
python ../conformance/run.py --driver "python3 driver.py" --only "*#rejection"      # the 33 shared rejections
python ../conformance/run.py --driver "python3 driver.py" --only "*#mssql"          # likewise postgres, mysql, oracle, sqlite
```

The runner is the same one that grades the C# and TypeScript implementations (`conformance/run.py`, defined in
`spec/conformance-runner.md`). The narrowed run is a debugging aid; a driver that answers only one family fails the rest of the tree on
purpose.

## What the driver compiles

An AG Grid request against a `GridSchema`, to a parameterised query for **PostgreSQL, SQL Server, MySQL, Oracle or SQLite** (feature 021):
filters, sorting with SEM-1 case rules, SEM-3 null positions and SEM-6's stable-key tiebreak, paging, grouping and aggregation, the
count query of count mode, the set-values query, the export projection and the schema's static filter. The hello declares the five
dialects; each passes every fixture that carries its artifact (246, 61, 57, 55 and 57). **MongoDB** and **OpenSearch** (feature 022) compile too: a pipeline or a search body built as an ordered document, with the case, null,
grouping, count, set-values and time-limit rules of the spec; they pass 232 and 231 fixtures. The **CSV and TSV writer** (feature 023) answers `writer` requests: RFC 4180 quoting, CRLF, an optional byte order mark and header row, invariant cell formatting by type, and formula-injection hardening; it passes the 12 writer fixtures.

In front of the compiler sits the full request adapter (feature 020): the strict JSON reader, GridSchema validation, the AG Grid
request parser (filters, dates, groups, export, set values) and the allowlist, limit and coercion stages. A request the stages
refuse is answered with the same `rejectedAt` and `reason` as the C# and TypeScript drivers; the driver declares the `rejection`
capability, so the 33 shared rejection fixtures pass.

Values are always bound parameters. The only text of a request or schema that reaches the SQL is a column name the schema declares,
quoted by the dialect's one `quote_identifier`; a column the schema does not declare is refused. `python3 scripts/lint-sec2-py.py`
fails when query text is built from anything else.

## Layout

| Path | Holds |
|---|---|
| `src/craticula/` | the package: `jsonio` (strict JSON), `errors`, `limits`, `schema`, `ir`, `agrid/` (request parser), `stages`, `harness`, `sort`, `sql/` (dialects and the builder), `mongo/`, `search/`, `export/` (the writer), `backends`, `compiler`, `protocol`, `driver` |
| `driver.py` | the launcher the runner starts; it adds `src` to the import path |
| `tests/` | `unittest` tests, one class per scenario group |
| `requirements-dev.txt` | the hash-pinned development tools (`mypy`, `coverage`, `jsonschema` for the tests, and their dependencies) |
