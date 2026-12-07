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
python -m pip install --require-hashes --only-binary :all: -r requirements-dev.lock
python -m mypy                                          # strict type check
python -m coverage run -m unittest discover -s tests -t .
python -m coverage report                               # fails below 90% line and branch coverage
python ../conformance/run.py --driver "python3 driver.py" --only "sort-paging/*#postgres"
```

The runner is the same one that grades the C# and TypeScript implementations (`conformance/run.py`, defined in
`spec/conformance-runner.md`). The narrowed run is a debugging aid; a driver that answers only one family fails the rest of the tree on
purpose.

## What the driver compiles

An AG Grid request against a `GridSchema`, to a parameterised PostgreSQL query: sorting with SEM-1 case rules, SEM-3 null positions and
SEM-6's stable-key tiebreak, paging as bound `LIMIT` and `OFFSET`, and the default export projection. Everything else (filters, grouping,
other databases, the writer) gets an `error` answer.

Values are always bound parameters. The only text of a request or schema that reaches the SQL is a column name the schema declares,
quoted by the one function `quote_identifier`; a column the schema does not declare is refused.

## Layout

| Path | Holds |
|---|---|
| `src/craticula/` | the package: `jsonio` (strict JSON), `schema`, `sort`, `postgres`, `compiler`, `protocol`, `driver` |
| `driver.py` | the launcher the runner starts; it adds `src` to the import path |
| `tests/` | `unittest` tests, one class per scenario group |
| `requirements-dev.lock` | the hash-pinned development tools (`mypy`, `coverage` and their dependencies) |
