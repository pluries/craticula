# craticula

Compiles AG Grid server-side row model (SSRM) requests into native, injection-safe queries for PostgreSQL, SQL Server, MySQL, Oracle,
SQLite, MongoDB and OpenSearch, and writes safe CSV and TSV exports. It only compiles: it never opens a connection or runs a query.
Values are always bound parameters, names come only from the schema you declare, and request size is capped.

This is the TypeScript port of the [Craticula](https://github.com/pluries/craticula) library. It passes spec version 1.0.0 (984 conformance cases:
seven backends, 33 shared rejections and 12 CSV writer outputs), graded by the same runner as the C# reference. It needs Node 22 or newer, has
no runtime dependency and ships ES modules only. Version 0.x: the public API may still change.

```ts
import { compileToJson, BACKEND_NAMES, SPEC_VERSION } from "craticula";

const artifact = compileToJson("postgres", schema, agGridRequest); // JSON text: { dialect, sql, params }
```

`compile` returns the PostgreSQL artifact as an object; `parseSchema` and `parseRequest` expose the schema and the request stages; `writeCsv`
and `writeCsvToBuffer` turn rows into a CSV or TSV file (RFC 4180, a byte order mark, formula-injection hardening on by default). Refusals are
`CompileError` and `CsvWriterError`.

## Develop it

Needs Node 22 or newer. Python 3.10 or newer runs the shared runner.

```bash
cd typescript
npm ci
npm test            # builds, then runs the package tests
npm run conformance # the shared runner against the driver, narrowed to sort-paging on PostgreSQL
```

The runner is the same one that grades the C# implementation (`conformance/run.py`, defined in `spec/conformance-runner.md`). The
narrowed run is a debugging aid; a driver that answers only one family fails the rest of the tree on purpose.

## What the driver compiles

An AG Grid request against a `GridSchema`, to a parameterised query for five SQL dialects: PostgreSQL, SQL Server, MySQL, Oracle and
SQLite. It covers filters (every operator, `not`, set and range conditions), sorting with SEM-1 case rules, SEM-3 null positions and
SEM-6's stable-key tiebreak, paging, grouping with drill-down and aggregates, count mode, the distinct-values query of a set filter,
the export projection and the schema's static filter. The runner reports 246 of 246 passed for PostgreSQL and every case of the other
four. MongoDB and OpenSearch artifacts and the CSV writer follow in the same driver.

Before that, every request goes through the stages a host runs: the AG Grid request becomes the IR, then the allowlist over every
column it names (sort, group, aggregation, set-values target, filter), the SEC-3 limits (depth 8, 64 leaves, 1,000 values in a set,
page size 1,000, each configurable and none switchable off) and the coercion of values to the declared field types. The driver
declares the `rejection` capability, so the 33 shared rejection fixtures run against it:

```bash
python3 ../conformance/run.py --driver "node dist/src/driver.js" --only "*#rejection"
```

`npm test` also prints line coverage of `src/` and fails below 90%.

Values are always bound parameters. The only text of a request or schema that reaches the SQL is a column name the schema
declares, quoted by the dialect's one `quoteIdentifier`; a column the schema does not declare is refused. `python3 scripts/lint-sec2-ts.py`
fails when query text is built from anything else.

## The CSV and TSV writer

`src/export/` turns rows into a CSV or TSV file. It never touches a database: an execution adapter yields the rows, and `writeCsv`
(an iterable or async iterable in, a sink out, the row count back) writes each record as it arrives and stops on an abort signal.
`writeCsvToBuffer` returns the same file as one buffer for a caller that holds its rows.

- RFC 4180: CRLF line ends, quoting by the configured delimiter, a UTF-8 byte order mark and a header row by default, a `;` preset.
- Invariant culture, with a per-field `datePattern` and `decimalSeparator` from the schema. A decimal separator equal to the
  delimiter is refused before the first byte.
- Formula-injection hardening is on by default: a text cell or header that starts with `=`, `+`, `-`, `@`, a tab or a carriage
  return gets a leading `'`. Only the host can switch it off. Numbers, dates and booleans are never prefixed.

The driver declares the `writer` capability, so the 12 writer fixtures run against it:

```bash
python3 ../conformance/run.py --driver "node dist/src/driver.js" --only "*#writer"
```
