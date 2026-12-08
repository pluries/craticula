import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { compile } from "../src/compile.js";
import { CompileError } from "../src/errors.js";

// Spec 025. Scenarios US1-AS1 (strict refusal, flat and drill-down leaf), US1-AS2 (lenient drop), US1-AS3 (flag absent or true), FR-003 (stable-key tiebreaker).
function schema(mode: string, costSortable?: boolean, idSortable?: boolean): unknown {
  const physical = (column: string): object => ({ sql: { column } });
  return {
    mode,
    source: "t",
    stableKey: "id",
    fields: {
      id: { type: "int64", physical: physical("id"), ...(idSortable === undefined ? {} : { sortable: idSortable }) },
      name: { type: "string", groupable: true, physical: physical("name") },
      cost: { type: "decimal", physical: physical("cost"), ...(costSortable === undefined ? {} : { sortable: costSortable }) },
    },
  };
}

function request(sort: object[], leaf = false): Record<string, unknown> {
  return {
    startRow: 0,
    endRow: 10,
    rowGroupCols: leaf ? [{ id: "name", displayName: "Name", field: "name" }] : [],
    valueCols: [],
    pivotCols: [],
    pivotMode: false,
    groupKeys: leaf ? [{ type: "string", value: "x" }] : [],
    filterModel: null,
    sortModel: sort,
  };
}

const COST = [{ colId: "cost", sort: "asc" }];

describe("spec 025: sortable", () => {
  for (const leaf of [false, true]) {
    it(`US1-AS1: strict mode refuses a sort on a sortable:false field (leaf=${leaf})`, () => {
      assert.throws(
        () => compile(schema("strict", false), request(COST, leaf)),
        (error: unknown) => error instanceof CompileError && error.rejectedAt === "allowlist" && error.reason === "unknown-field",
      );
    });

    it(`US1-AS2: lenient mode drops the item and keeps the others (leaf=${leaf})`, () => {
      const sql = compile(schema("lenient", false), request([...COST, { colId: "name", sort: "desc" }], leaf)).sql;
      const order = sql.split("ORDER BY")[1] ?? "";
      assert.ok(!order.includes('"cost"'), order);
      assert.ok(order.includes('"name"'), order);
    });
  }

  it("US1-AS3: sortable absent or true still sorts", () => {
    for (const flag of [undefined, true]) {
      assert.ok(compile(schema("strict", flag), request(COST)).sql.includes('ORDER BY "cost" ASC'));
    }
  });

  it("FR-003: the appended stable-key tiebreaker is not subject to the flag", () => {
    const sql = compile(schema("strict", undefined, false), request([{ colId: "name", sort: "asc" }])).sql;
    assert.ok(sql.includes('NULLS LAST, "id" ASC NULLS LAST LIMIT'), sql);
  });
});
