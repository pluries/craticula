import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import * as api from "../src/index.js";
import { answerFor } from "../src/protocol.js";

// Feature 017, T001 (US1-AS1, US3-AS3): the public entry point and that a compile through it equals the driver's answer.
const FIXTURE = fileURLToPath(new URL("../../../spec/fixtures/sort-paging/001-single-key-string-asc-nulls-last-default/", import.meta.url));
const read = (name: string): string => readFileSync(`${FIXTURE}${name}`, "utf8");

describe("US1-AS1: the entry point", () => {
  it("exports the compile functions, the parser, the writer, the errors and the spec version", () => {
    for (const name of ["compile", "compileToJson", "BACKEND_NAMES", "parseSchema", "parseRequest", "writeCsv", "writeCsvToBuffer", "resolveOptions", "CompileError", "CsvWriterError", "SPEC_VERSION"]) {
      assert.ok(name in api, `${name} is not exported`);
    }
  });

  it("names the seven backends in the driver's order", () => {
    assert.deepEqual([...api.BACKEND_NAMES], ["postgres", "mssql", "mysql", "oracle", "sqlite", "mongo", "search"]);
  });

  it("compiles a fixture request to the artifact the driver answers with, for every backend", () => {
    for (const backend of api.BACKEND_NAMES) {
      const line = `{"id":"x","backend":"${backend}","schema":${read("schema.json").replace(/\r?\n/g, " ")},"agGridRequest":${read("agGridRequest.json").replace(/\r?\n/g, " ")}}`;
      const outcome = answerFor(line);
      assert.ok("answer" in outcome);
      const driver = (JSON.parse(outcome.answer) as { artifact: unknown }).artifact;
      const direct = JSON.parse(api.compileToJson(backend, JSON.parse(read("schema.json")), JSON.parse(read("agGridRequest.json")))) as unknown;
      assert.deepEqual(direct, driver, backend);
    }
  });

  it("refuses a backend it does not declare", () => {
    assert.throws(() => api.compileToJson("db2", {}, {}), api.CompileError);
  });

  it("states the spec version of spec/VERSION", () => {
    assert.equal(api.SPEC_VERSION, readFileSync(fileURLToPath(new URL("../../../spec/VERSION", import.meta.url)), "utf8").trim());
  });
});
