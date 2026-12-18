# 029 — `sortable:false` colId referenced by `sortModel`

## What makes this adversarial
`sortModel` sorts on `costBasis`, a colId that IS present in `schema.json`'s `fields` but declared
`sortable: false` (SC-2). Unlike 002 (a colId absent from the allowlist entirely), this colId exists and
is otherwise usable (filterable); the host has deliberately excluded it from the ordering surface, and the
allowlist must honour that exclusion. Ordering by a column leaks its relative values even when the column is
never returned, which is why the flag exists.

## Which validation stage must catch it
**Allowlist.** A sort colId is checked against the schema like every other colId reference, and then against
`sortable`. A known-but-not-sortable colId is refused with the same reason an undeclared sort colId gets
(`unknown-field`), as `groupable: false` already is for `rowGroupCols`. Lenient mode drops the sort item
instead (dropping a sort only widens the result's order, never the rows). The stable-key tiebreaker SEM-6
appends is not a request sort item and is not subject to the flag.

## Requirement ids
SC-1, SC-2, SEC-1, AR-9 (sort spec), SEM-6.
