import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import { resolveOptions } from "../src/export/options.js";
import { writeCsv, type Row } from "../src/export/csv.js";
import { answerFor, helloLine } from "../src/protocol.js";

// Feature 016, T010 (US1-AS1, US1-AS2): the writer fixtures through the driver's own request path, byte for byte, and a property test
// that an RFC 4180 reader gets every cell back.
const FIXTURES = fileURLToPath(new URL("../../../spec/fixtures/", import.meta.url));

function compact(path: string): string {
  return readFileSync(path, "utf8").replace(/\r?\n/g, " ");
}

function writerCases(): { id: string; dir: string; expected: string }[] {
  const found: { id: string; dir: string; expected: string }[] = [];
  for (const category of readdirSync(FIXTURES, { withFileTypes: true })) {
    if (!category.isDirectory() || category.name === "schemas") continue;
    for (const entry of readdirSync(`${FIXTURES}${category.name}`, { withFileTypes: true })) {
      const dir = `${FIXTURES}${category.name}/${entry.name}/`;
      const expected = ["export.csv", "export.tsv"].map((name) => `${dir}expected/${name}`).find(existsSync);
      if (entry.isDirectory() && expected !== undefined) found.push({ id: `${category.name}/${entry.name}#writer`, dir, expected });
    }
  }
  return found;
}

function lineFor(id: string, dir: string): string {
  const config = existsSync(`${dir}writerConfig.json`) ? `,"writerConfig":${compact(`${dir}writerConfig.json`)}` : "";
  return `{"id":${JSON.stringify(id)},"kind":"writer","schema":${compact(`${dir}schema.json`)},"agGridRequest":${compact(`${dir}agGridRequest.json`)},"rowStream":${compact(`${dir}rowStream.json`)}${config}}`;
}

describe("US1-AS1: the writer fixtures", () => {
  const cases = writerCases();

  it("finds the 12 writer fixtures", () => assert.equal(cases.length, 12));

  for (const { id, dir, expected } of cases) {
    it(`${id} writes the expected bytes`, () => {
      const outcome = answerFor(lineFor(id, dir));
      assert.ok("answer" in outcome, JSON.stringify(outcome));
      const reply = JSON.parse(outcome.answer) as { id: string; bytes?: string; error?: unknown };
      assert.equal(reply.error, undefined, JSON.stringify(reply.error));
      assert.deepEqual(Buffer.from(reply.bytes ?? "", "base64"), readFileSync(expected));
    });
  }

  it("declares the writer capability next to the rejection one", () => {
    assert.deepEqual((JSON.parse(helloLine()) as { hello: { capabilities: string[] } }).hello.capabilities, ["rejection", "writer"]);
  });

  it("answers a writer request without an export request with the malformed-request error", () => {
    const line = '{"id":"w","kind":"writer","schema":{"mode":"strict","source":"s","stableKey":"id","fields":{"id":{"type":"int64","physical":{"sql":{"column":"id"}}}}},"agGridRequest":{"startRow":0,"endRow":1},"rowStream":{"columns":["id"],"rows":[]}}';
    const outcome = answerFor(line);
    assert.ok("answer" in outcome);
    assert.match(outcome.answer, /"error":\{"kind":"InvalidRequest"/);
  });
});

/** A minimal RFC 4180 reader: quoted fields with doubled quotes, CRLF records. */
function readRecords(text: string, delimiter: string): string[][] {
  const records: string[][] = [];
  let record: string[] = [];
  let field = "";
  let quoted = false;
  for (let at = 0; at < text.length; at += 1) {
    const c = text.charAt(at);
    if (quoted) {
      if (c === '"' && text.charAt(at + 1) === '"') {
        field += '"';
        at += 1;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === delimiter) {
      record.push(field);
      field = "";
    } else if (c === "\r" && text.charAt(at + 1) === "\n") {
      record.push(field);
      records.push(record);
      record = [];
      field = "";
      at += 1;
    } else field += c;
  }
  return records;
}

describe("US1-AS2: an RFC 4180 reader gets every cell back", () => {
  const alphabet = ['a', 'Z', ' ', ',', ';', '\t', '"', '\r', '\n', 'é', '日', '😀', '=', '+', '-', '@', "'"];
  let seed = 20261128;
  const next = (): number => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    return seed / 4294967296;
  };
  const text = (): string => Array.from({ length: Math.floor(next() * 8) }, () => alphabet[Math.floor(next() * alphabet.length)]).join("");

  for (const delimiter of [",", ";", "\t"]) {
    it(`for 300 generated rows with delimiter ${JSON.stringify(delimiter)}`, async () => {
      const rows: Row[] = Array.from({ length: 300 }, () => ({ a: text(), b: text() }));
      const columns = [
        { colId: "a", header: "a", type: "string" as const },
        { colId: "b", header: "b", type: "string" as const },
      ];
      const chunks: Uint8Array[] = [];
      await writeCsv(rows, columns, resolveOptions("csv", { delimiter, bom: false, hardenFormulaInjection: false }), (chunk) => void chunks.push(chunk));
      const records = readRecords(Buffer.concat(chunks).toString("utf8"), delimiter);
      assert.equal(records.length, rows.length + 1);
      rows.forEach((row, index) => assert.deepEqual(records[index + 1], [row["a"], row["b"]]));
    });
  }
});
