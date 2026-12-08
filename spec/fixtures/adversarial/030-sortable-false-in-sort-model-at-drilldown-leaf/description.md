# 030 — `sortable:false` colId referenced by `sortModel` at a drill-down leaf

## What makes this adversarial
The request is a drill-down leaf (`rowGroupCols` is `region`, its one `groupKeys` entry is consumed, so the answer is raw
rows), and its `sortModel` sorts by `amount`, a field present in `schema.json` but declared `sortable: false` (SC-2). A
grouped grid sends exactly this request when a user expands a group and clicks a header. 029 proves the flag on a flat
request; this case proves it is not lost once the request carries a group, where an implementation that checks sort
columns only for flat requests would let the order of a hidden column through.

## Which validation stage must catch it
**Allowlist**, with reason `unknown-field`, as in 029. At a grouped level the compiler resolves the group column and the
aggregate ids itself (GRP-4), so only the `sortable` flag is checked on the names the schema declares.

## Requirement ids
SC-1, SC-2, SEC-1, AR-9, GRP-4.
