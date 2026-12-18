# CSV writer — a date pattern's literal is not an EXP-6 trigger

**Proves:** a `date` or `datetime` cell is outside EXP-6's formula-injection hardening, byte for byte. The host's
`format.datePattern` is `\=dd` (a backslash-escaped literal `=` followed by the day), so the cell text starts with `=`
and the writer does **not** prefix it with `'`: `expected/export.csv` holds `=05` and `=14`.

## Why this is the contract

EXP-6 hardens *values*: text and number cells whose text a spreadsheet could read as a formula. A date cell is rendered
from the host's schema pattern, never from a request, and a pattern the host writes is the host's own trust (SC-2,
EXP-5). Prefixing it would change every writer for a case no request can reach, so the scope stays narrow and is
written down here and in `semantics.md`. A host that does not want a leading `=` does not declare one.

## Scenario

Fixture 026's request, row stream, `writerConfig.json` (`;`), dataset and expected rows, unchanged. The only
difference is `schema.json`'s `orderDate.format.datePattern`: `\=dd` instead of `dd/MM/yyyy`, and therefore
`expected/export.csv`. `totalAmount` keeps its `,` separator; no compiler sees the pattern, so
`expected/postgres.artifact.json` is byte-identical to 026's.

## Requirement ids
EXP-5 (per-field date pattern), EXP-6 (scope), SC-2.
