import { formatCell, type Cell } from "./format.js";
import { checkColumns, type CsvColumn, type CsvOptions } from "./options.js";
import { parseDatePattern } from "./pattern.js";

export type { CsvColumn, CsvOptions } from "./options.js";
export type Row = Readonly<Record<string, Cell>>;
export type Sink = (chunk: Uint8Array) => void | Promise<void>;

const TRIGGERS = new Set(["=", "+", "-", "@", "\t", "\r"]);
const BOM = new Uint8Array([0xef, 0xbb, 0xbf]);
const RECORD_END = "\r\n";

/** EXP-6: prefixes a field that starts with a formula character, on the field text and before quoting. */
function harden(text: string, enabled: boolean): string {
  return enabled && text.length > 0 && TRIGGERS.has(text.charAt(0)) ? `'${text}` : text;
}

/** EXP-4: RFC 4180 quoting by the configured delimiter. */
function quote(text: string, delimiter: string): string {
  const needs = text.includes(delimiter) || text.includes('"') || text.includes("\r") || text.includes("\n");
  return needs ? `"${text.replaceAll('"', '""')}"` : text;
}

function field(text: string, options: CsvOptions, hardened: boolean): string {
  return quote(harden(text, hardened && options.hardenFormulaInjection !== false), options.delimiter);
}

function headerRecord(columns: readonly CsvColumn[], options: CsvOptions): string {
  return columns.map((column) => field(column.header, options, true)).join(options.delimiter) + RECORD_END;
}

function dataRecord(row: Row, columns: readonly CsvColumn[], options: CsvOptions): string {
  const fields = columns.map((column) => {
    const formatted = formatCell(row[column.colId], column, options);
    return field(formatted.text, options, !formatted.machine);
  });
  return fields.join(options.delimiter) + RECORD_END;
}

function stopIfAborted(signal: AbortSignal | undefined): void {
  if (signal?.aborted === true) throw signal.reason ?? new Error("The export was cancelled.");
}

/**
 * Writes rows as a CSV or TSV file to a sink and returns the number of data rows written. The settings are checked before the first byte; a
 * row is written as it arrives and never kept; an abort signal (EXP-7's hook) stops the export and throws its reason.
 */
export async function writeCsv(rows: Iterable<Row> | AsyncIterable<Row>, columns: readonly CsvColumn[], options: CsvOptions, sink: Sink, signal?: AbortSignal): Promise<number> {
  checkColumns(options, columns, (pattern) => {
    parseDatePattern(pattern);
  });
  stopIfAborted(signal);
  const encoder = new TextEncoder();
  if (options.bom) await sink(BOM);
  if (options.headerRow) await sink(encoder.encode(headerRecord(columns, options)));
  let count = 0;
  for await (const row of rows) {
    stopIfAborted(signal);
    await sink(encoder.encode(dataRecord(row, columns, options)));
    count += 1;
  }
  return count;
}

/** The same file as one buffer, for a caller that holds its rows (the conformance driver): no sink, no signal. */
export function writeCsvToBuffer(rows: Iterable<Row>, columns: readonly CsvColumn[], options: CsvOptions): Uint8Array {
  checkColumns(options, columns, (pattern) => {
    parseDatePattern(pattern);
  });
  const encoder = new TextEncoder();
  const chunks: Uint8Array[] = [];
  if (options.bom) chunks.push(BOM);
  if (options.headerRow) chunks.push(encoder.encode(headerRecord(columns, options)));
  for (const row of rows) chunks.push(encoder.encode(dataRecord(row, columns, options)));
  const buffer = new Uint8Array(chunks.reduce((sum, chunk) => sum + chunk.length, 0));
  let at = 0;
  for (const chunk of chunks) {
    buffer.set(chunk, at);
    at += chunk.length;
  }
  return buffer;
}

export { CsvWriterError } from "./options.js";
