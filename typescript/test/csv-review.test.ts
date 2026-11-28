import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { writeCsv, type CsvColumn } from "../src/export/csv.js";
import { CsvWriterError, resolveOptions, type CsvOptions } from "../src/export/options.js";
import { parseDatePattern } from "../src/export/pattern.js";
import { answerFor } from "../src/protocol.js";

// Feature 016, T012: the findings of the review round, each as a case.
const column = (type: CsvColumn["type"], format?: CsvColumn["format"]): CsvColumn => ({ colId: "c", header: "h", type, format });

async function text(rows: unknown[], columns: CsvColumn[], options: CsvOptions = resolveOptions("csv", { bom: false })): Promise<string> {
  const chunks: Uint8Array[] = [];
  await writeCsv(rows as never, columns, options, (chunk) => void chunks.push(chunk));
  return Buffer.concat(chunks).toString("utf8");
}

describe("review: hardening is the host's switch", () => {
  it("a writer request cannot switch it off", () => {
    const schema = '{"mode":"strict","source":"s","stableKey":"id","fields":{"id":{"type":"string","physical":{"sql":{"column":"id"}}}}}';
    const line = `{"id":"w","kind":"writer","schema":${schema},"agGridRequest":{"exportFormat":"csv","exportScope":"all","startRow":null,"endRow":null},"rowStream":{"columns":["id"],"rows":[{"id":"=1+2"}]},"writerConfig":{"hardenFormulaInjection":false}}`;
    const outcome = answerFor(line);
    assert.ok("answer" in outcome);
    assert.match(outcome.answer, /"error":/);
  });

  it("options built by hand without the flag still harden", async () => {
    const options = { delimiter: ",", bom: false, headerRow: true, decimalSeparator: "." } as unknown as CsvOptions;
    assert.equal(await text([{ c: "=1+2" }], [column("string")], options), "h\r\n'=1+2\r\n");
  });
});

describe("review: the file-wide settings are checked before the first byte", () => {
  const base = { delimiter: ",", bom: false, headerRow: true, decimalSeparator: ".", hardenFormulaInjection: true };
  for (const [name, options] of [
    ["a separator equal to the delimiter", { ...base, decimalSeparator: "," }],
    ["a two-character delimiter", { ...base, delimiter: ", " }],
    ["a quote as the delimiter", { ...base, delimiter: '"' }],
  ] as const) {
    it(`refuses ${name} and writes nothing`, async () => {
      const chunks: Uint8Array[] = [];
      await assert.rejects(writeCsv([{ c: 1.5 }] as never, [column("double")], options, (chunk) => void chunks.push(chunk)), CsvWriterError);
      assert.equal(chunks.length, 0);
    });
  }
});

describe("review: values the C# writer refuses are refused", () => {
  const refused = (type: CsvColumn["type"], value: unknown) => assert.rejects(text([{ c: value }], [column(type)]), CsvWriterError, `${type} ${String(value)}`);

  it("dates", async () => {
    for (const value of ["2024-1-011", "1-1-1-2024", "0000-01-01", "2024-02-30"]) await refused("date", value);
  });
  it("date-times with more than seven fraction digits or a local year below 1", async () => {
    for (const value of ["2024-01-01T00:00:00.12345678Z", "0000-12-31T23:30:00-01:00"]) await refused("datetime", value);
  });
  it("int64 out of range or unsafe", async () => {
    for (const value of [1e21, 9007199254740993, 2n ** 65n, "99999999999999999999"]) await refused("int64", value);
  });
  it("int64 digit text is canonical", async () => {
    assert.equal(await text([{ c: "007" }, { c: "-0" }, { c: 9223372036854775807n }], [column("int64")]), "h\r\n7\r\n0\r\n9223372036854775807\r\n");
  });
});

describe("review: date patterns", () => {
  it("refuses a one-character pattern, which .NET reads as a standard format", () => {
    for (const pattern of ["d", "M", "s", "T", "F", ",", "/"]) assert.throws(() => parseDatePattern(pattern), CsvWriterError, pattern);
  });
  it("refuses a backslash inside a quoted literal", () => {
    assert.throws(() => parseDatePattern("'a\\'yyyy"), CsvWriterError);
  });
});

describe("US1-AS5: the same input gives the same bytes", () => {
  it("writes equal bytes twice", async () => {
    const rows = [{ c: "=x" }, { c: 'a"b' }, { c: null }];
    const first = await text(rows, [column("string")]);
    assert.equal(await text(rows, [column("string")]), first);
  });
});
