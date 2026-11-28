import { parseRequest } from "../agrid/request.js";
import { isRecord } from "../agrid/values.js";
import { CompileError } from "../errors.js";
import { JsonNumber } from "../json.js";
import { parseSchema, type Field } from "../schema.js";
import { writeCsvToBuffer, type Row } from "./csv.js";
import type { Cell } from "./format.js";
import { resolveOptions, type CsvColumn } from "./options.js";

const malformed = (message: string): CompileError => new CompileError("InvalidRequest", message, { rejectedAt: "requestParsing", reason: "malformed-request" });

/** Decodes a row-stream cell by the field's declared type, as an execution adapter would hand it over (`row-stream.schema.json`). */
function decode(value: unknown, field: Field, colId: string): Cell {
  if (value === null || value === undefined) return null;
  const number = value instanceof JsonNumber ? value : undefined;
  switch (field.type) {
    case "string":
    case "decimal":
    case "date":
    case "datetime":
      if (typeof value !== "string") throw new Error(`Cell '${colId}' must be a JSON string.`);
      return value;
    case "int64":
      if (number === undefined || !/^-?\d+$/.test(number.text)) throw new Error(`Cell '${colId}' must be a whole JSON number.`);
      return BigInt(number.text);
    case "double":
      if (number === undefined) throw new Error(`Cell '${colId}' must be a JSON number.`);
      return number.value;
    default:
      if (typeof value !== "boolean") throw new Error(`Cell '${colId}' must be a JSON boolean.`);
      return value;
  }
}

/** A writer request (`conformance-runner.md` §2.2): the export columns from the schema and request, the rows decoded by type, the bytes written. */
export function writerBytes(schemaValue: unknown, requestValue: unknown, rowStream: unknown, writerConfig: unknown): Uint8Array {
  const schema = parseSchema(schemaValue);
  const exportSpec = parseRequest(requestValue, schema).export;
  if (exportSpec === undefined) throw malformed("A writer request must carry an export request (exportFormat, EXP-1).");
  if (!isRecord(rowStream) || !Array.isArray(rowStream["rows"])) throw malformed("A writer request must carry a rowStream with a 'rows' array.");
  const config = writerConfig === undefined || writerConfig === null ? {} : writerConfig;
  if (!isRecord(config)) throw malformed("'writerConfig' must be a JSON object.");
  if ("hardenFormulaInjection" in config) throw malformed("'writerConfig' has no 'hardenFormulaInjection' member: hardening is the host's switch, never a request's (EXP-6).");
  const options = resolveOptions(exportSpec.format, config);
  const columns: CsvColumn[] = exportSpec.columnSpecs.map((spec) => {
    const field = schema.fields.get(spec.colId);
    if (field === undefined) throw malformed(`The export column '${spec.colId}' is not declared.`);
    return { colId: spec.colId, header: spec.header, type: field.type, ...(spec.format === undefined ? {} : { format: spec.format }) };
  });
  const rows = (rowStream["rows"] as unknown[]).map((raw): Row => {
    const row = isRecord(raw) ? raw : {};
    const cells: Record<string, Cell> = {};
    for (const column of columns) cells[column.colId] = decode(row[column.colId], schema.fields.get(column.colId)!, column.colId);
    return cells;
  });
  return writeCsvToBuffer(rows, columns, options);
}
