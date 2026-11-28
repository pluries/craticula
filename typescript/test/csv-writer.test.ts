import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { CsvWriterError, resolveOptions } from "../src/export/options.js";
import { writeCsv, type CsvColumn } from "../src/export/csv.js";
import { formatDatePattern, parseDatePattern } from "../src/export/pattern.js";

// Feature 016, T001 and T002 (US1 to US4): the CSV and TSV writer, EXP-4 to EXP-6, as the unit tests can reach it.
const BOM = [0xef, 0xbb, 0xbf];
const column = (colId: string, type: CsvColumn["type"], extra: Partial<CsvColumn> = {}): CsvColumn => ({ colId, header: colId, type, ...extra });

async function write(rows: Iterable<Record<string, unknown>>, columns: CsvColumn[], config: Record<string, unknown> = {}, format: "csv" | "tsv" = "csv"): Promise<string> {
  const chunks: Uint8Array[] = [];
  await writeCsv(rows as never, columns, resolveOptions(format, config), (chunk) => void chunks.push(chunk));
  const bytes = Buffer.concat(chunks);
  assert.deepEqual([...bytes.subarray(0, 3)], config["bom"] === false ? [...bytes.subarray(0, 3)] : BOM);
  return bytes.subarray(config["bom"] === false ? 0 : 3).toString("utf8");
}

describe("US1-AS3, US1-AS4: structure, defaults and settings", () => {
  const columns = [column("a", "string"), column("b", "int64")];

  it("writes the byte order mark, a header row and CRLF record ends by default", async () => {
    assert.equal(await write([{ a: "x", b: 1 }], columns), "a,b\r\nx,1\r\n");
  });

  it("takes a delimiter, no byte order mark and no header row from the settings, and a tab for TSV", async () => {
    assert.equal(await write([{ a: "x", b: 1 }], columns, { delimiter: ";", headerRow: false }), "x;1\r\n");
    const bytes: Uint8Array[] = [];
    await writeCsv([{ a: "x", b: 1 }], columns, resolveOptions("csv", { bom: false }), (chunk) => void bytes.push(chunk));
    assert.equal(Buffer.concat(bytes).toString("utf8"), "a,b\r\nx,1\r\n");
    assert.equal(await write([{ a: "x", b: 1 }], columns, {}, "tsv"), "a\tb\r\nx\t1\r\n");
  });

  it("quotes a field with the delimiter, a quote, CR or LF, doubling each quote, and writes null and an empty string as empty fields", async () => {
    const text = await write([{ a: 'say "hi", ok', b: null }, { a: "line\nbreak", b: 2 }, { a: "cr\rhere", b: 3 }, { a: "", b: 4 }, { b: 5 }], columns);
    assert.equal(text, 'a,b\r\n"say ""hi"", ok",\r\n"line\nbreak",2\r\n"cr\rhere",3\r\n,4\r\n,5\r\n');
  });

  it("quotes by the configured delimiter, not a fixed comma", async () => {
    assert.equal(await write([{ a: "a;b", b: "c,d" }], [column("a", "string"), column("b", "string")], { delimiter: ";" }), 'a;b\r\n"a;b";c,d\r\n');
  });

  it("is deterministic", async () => {
    const rows = [{ a: "x", b: 1 }, { a: "=y", b: 2 }];
    assert.equal(await write(rows, columns), await write(rows, columns));
  });
});

describe("US2-AS1, US2-AS2, US2-AS3, US2-AS4: formula-injection hardening (EXP-6)", () => {
  const text = [column("t", "string")];

  it("prefixes a text cell that starts with =, +, -, @, a tab or a carriage return, before quoting", async () => {
    for (const trigger of ["=", "+", "-", "@", "\t", "\r"]) {
      const out = await write([{ t: `${trigger}x` }], text, { headerRow: false });
      assert.ok(out.startsWith(`'${trigger}x`) || out.startsWith(`"'${trigger}x`), JSON.stringify(out));
    }
    assert.equal(await write([{ t: "=a,b" }], text, { headerRow: false }), '"\'=a,b"\r\n');
  });

  it("never prefixes a machine-formatted cell, so a negative number stays a number", async () => {
    const columns = [column("n", "int64"), column("d", "decimal"), column("x", "double"), column("b", "boolean"), column("day", "date")];
    const out = await write([{ n: -5, d: "-1.50", x: -2.5, b: false, day: "2026-01-05" }], columns, { headerRow: false });
    assert.equal(out, "-5,-1.50,-2.5,false,2026-01-05\r\n");
  });

  it("prefixes a header that starts with a trigger, being client text", async () => {
    assert.equal(await write([], [column("t", "string", { header: "=HYPERLINK(1)" })]), "'=HYPERLINK(1)\r\n");
  });

  it("writes nothing extra when hardening is switched off, for cells and headers", async () => {
    const out = await write([{ t: "=x" }], [column("t", "string", { header: "=h" })], { hardenFormulaInjection: false });
    assert.equal(out, "=h\r\n=x\r\n");
  });

  it("keeps a payload with a quote, a newline, the delimiter and a leading = inert and correct", async () => {
    assert.equal(await write([{ t: '=1,"x"\ny' }], text, { headerRow: false }), '"\'=1,""x""\ny"\r\n');
  });
});

describe("US3-AS1, US3-AS2, US3-AS3, US3-AS4: formatting (EXP-5) and refusals", () => {
  it("formats with the invariant culture: decimals as text, numbers, booleans, dates and date-times", async () => {
    const columns = [column("d", "decimal"), column("n", "int64"), column("x", "double"), column("b", "boolean"), column("day", "date"), column("at", "datetime")];
    const row = { d: "1234.50", n: 9007199254740993n, x: 1e21, b: true, day: "2026-01-05", at: "2026-01-05T10:00:00Z" };
    assert.equal(await write([row], columns, { headerRow: false }), "1234.50,9007199254740993,1E+21,true,2026-01-05,2026-01-05T10:00:00+00:00\r\n");
    assert.equal(await write([{ at: "2026-01-05T10:00:00.1230000+02:00" }], [column("at", "datetime")], { headerRow: false }), "2026-01-05T10:00:00.123+02:00\r\n");
  });

  it("canonicalises a decimal the way .NET prints it, and applies the separator", async () => {
    const columns = [column("d", "decimal")];
    assert.equal(await write([{ d: "007.50" }], columns, { headerRow: false }), "7.50\r\n");
    assert.equal(await write([{ d: "-0.00" }], columns, { headerRow: false }), "0.00\r\n");
    assert.equal(await write([{ d: "1234.50" }], columns, { headerRow: false, delimiter: ";", decimalSeparator: "," }), "1234,50\r\n");
  });

  it("applies a per-field date pattern and decimal separator, leaving the other columns on the file-wide setting", async () => {
    const columns = [column("day", "date", { format: { datePattern: "dd/MM/yyyy" } }), column("d", "decimal", { format: { decimalSeparator: "," } }), column("e", "decimal")];
    assert.equal(await write([{ day: "2026-01-05", d: "1.5", e: "2.5" }], columns, { headerRow: false, delimiter: ";" }), "05/01/2026;1,5;2.5\r\n");
  });

  it("refuses, before any byte, a decimal separator equal to the delimiter, in the settings or on a field, naming the field", async () => {
    const sunk: Uint8Array[] = [];
    const sink = (chunk: Uint8Array) => void sunk.push(chunk);
    const field = column("d", "decimal", { format: { decimalSeparator: ";" } });
    await assert.rejects(writeCsv([], [field], resolveOptions("csv", { delimiter: ";" }), sink), (error: unknown) => error instanceof CsvWriterError && error.message.includes("'d'"));
    assert.throws(() => resolveOptions("csv", { delimiter: ";", decimalSeparator: ";" }), CsvWriterError);
    assert.equal(sunk.length, 0);
  });

  it("refuses a delimiter or separator that is a quote, CR or LF, or longer than one character", () => {
    for (const config of [{ delimiter: '"' }, { delimiter: "\r" }, { delimiter: "\n" }, { delimiter: ",;" }, { delimiter: "" }, { decimalSeparator: '"' }, { decimalSeparator: "ab" }]) {
      assert.throws(() => resolveOptions("csv", config), CsvWriterError, JSON.stringify(config));
    }
  });

  it("refuses a date pattern no formatter can apply, an empty one included, and an export with no columns", async () => {
    for (const datePattern of ["", "dd/QQ/yyyy", "yyyy-MM-dd'unterminated"]) {
      await assert.rejects(writeCsv([], [column("day", "date", { format: { datePattern } })], resolveOptions("csv", {}), () => undefined), CsvWriterError, datePattern);
    }
    await assert.rejects(writeCsv([], [], resolveOptions("csv", {}), () => undefined), CsvWriterError);
  });

  it("refuses a cell of the wrong type for its column, naming the column", async () => {
    await assert.rejects(write([{ n: "abc" }], [column("n", "int64")]), (error: unknown) => error instanceof CsvWriterError && error.message.includes("'n'"));
    await assert.rejects(write([{ day: "05/01/2026" }], [column("day", "date")]), CsvWriterError);
  });
});

describe("the date-pattern subset (D-003)", () => {
  const apply = (pattern: string, iso: string) => formatDatePattern(parseDatePattern(pattern), { year: Number(iso.slice(0, 4)), month: Number(iso.slice(5, 7)), day: Number(iso.slice(8, 10)), hour: Number(iso.slice(11, 13) || 0), minute: Number(iso.slice(14, 16) || 0), second: Number(iso.slice(17, 19) || 0), fraction: iso.slice(20) });

  it("formats the supported tokens, literals and separators", () => {
    assert.equal(apply("yyyy-MM-dd", "2026-01-05"), "2026-01-05");
    assert.equal(apply("d/M/yy", "2026-01-05"), "5/1/26");
    assert.equal(apply("dd.MM.yyyy HH:mm:ss", "2026-01-05T07:08:09"), "05.01.2026 07:08:09");
    assert.equal(apply("yyyy-MM-dd'T'HH:mm:ss.fff", "2026-01-05T07:08:09.1239"), "2026-01-05T07:08:09.123");
    assert.equal(apply("yyyy-MM-dd'T'HH:mm:ss.FFF", "2026-01-05T07:08:09.1000"), "2026-01-05T07:08:09.1");
    assert.equal(apply("H:m:s", "2026-01-05T07:08:09"), "7:8:9");
    assert.equal(apply("'on' dd", "2026-01-05"), "on 05");
  });
});

describe("US4-AS1, US4-AS2, US4-AS3: streaming and cancellation", () => {
  const columns = [column("a", "int64")];

  it("writes rows as they arrive, never collects them, and returns the count", async () => {
    const seen: number[] = [];
    let sinkCalls = 0;
    async function* rows() {
      for (let i = 0; i < 5; i += 1) {
        seen.push(sinkCalls);
        yield { a: i };
      }
    }
    const count = await writeCsv(rows(), columns, resolveOptions("csv", {}), () => void (sinkCalls += 1));
    assert.equal(count, 5);
    assert.ok(seen.at(-1)! > seen[0]!, `the sink was called while rows were still being pulled: ${seen}`);
  });

  it("stops on an abort signal, throws its reason, pulls no further row and writes nothing more", async () => {
    const controller = new AbortController();
    let pulled = 0;
    async function* rows() {
      for (let i = 0; i < 100; i += 1) {
        pulled += 1;
        if (i === 2) controller.abort(new Error("cancelled"));
        yield { a: i };
      }
    }
    const chunks: Uint8Array[] = [];
    await assert.rejects(writeCsv(rows(), columns, resolveOptions("csv", {}), (chunk) => void chunks.push(chunk), controller.signal), /cancelled/);
    assert.ok(pulled <= 4, `pulled ${pulled}`);
  });

  it("writes nothing at all, not even the byte order mark, when the signal is already aborted", async () => {
    const controller = new AbortController();
    controller.abort(new Error("early"));
    const chunks: Uint8Array[] = [];
    await assert.rejects(writeCsv([{ a: 1 }], columns, resolveOptions("csv", {}), (chunk) => void chunks.push(chunk), controller.signal), /early/);
    assert.equal(chunks.length, 0);
  });

  it("lets a failing sink reach the caller and pulls no further row", async () => {
    let pulled = 0;
    function* rows() {
      for (let i = 0; i < 100; i += 1) {
        pulled += 1;
        yield { a: i };
      }
    }
    let calls = 0;
    await assert.rejects(
      writeCsv(rows(), columns, resolveOptions("csv", {}), () => {
        calls += 1;
        if (calls === 3) throw new Error("disk full");
      }),
      /disk full/,
    );
    assert.ok(pulled <= 3, `pulled ${pulled}`);
  });
});
