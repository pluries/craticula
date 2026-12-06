import { parseIsoInstant, validCalendar } from "../agrid/dates.js";
import { formatNumber } from "../doc/ordered.js";
import { formatDatePattern, parseDatePattern, type DateParts } from "./pattern.js";
import { CsvWriterError, type CsvColumn, type CsvOptions } from "./options.js";

/** A cell of a row: the writer reads it by the column's declared type. A decimal, a date and a date-time are ISO text. */
export type Cell = string | number | bigint | boolean | null | undefined;

export interface Formatted {
  readonly text: string;
  /** EXP-6: a cell the writer formatted from a number, date, date-time or boolean is never prefixed. */
  readonly machine: boolean;
}

const refuse = (column: CsvColumn, expected: string): CsvWriterError => new CsvWriterError(`The cell of column '${column.colId}' is not ${expected}, which the column's declared type '${column.type}' needs.`);

function isDigits(text: string): boolean {
  return text.length > 0 && [...text].every((c) => c >= "0" && c <= "9");
}

/** A decimal's text as .NET prints it after parsing: leading zeros dropped, the scale kept, and a zero loses its sign. */
function canonicalDecimal(text: string): string | undefined {
  const negative = text.startsWith("-");
  const [integer = "", fraction] = (negative ? text.slice(1) : text).split(".");
  if (!isDigits(integer) || (fraction !== undefined && !isDigits(fraction))) return undefined;
  const whole = integer.replace(/^0+(?=\d)/, "");
  const allZero = [...whole, ...(fraction ?? "")].every((c) => c === "0");
  const sign = negative && !allZero ? "-" : "";
  const scale = fraction === undefined ? "" : "." + fraction;
  return sign + whole + scale;
}

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

function datePartsOf(text: string): DateParts | undefined {
  const match = ISO_DATE.exec(text);
  if (match === null) return undefined;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  if (year < 1 || !validCalendar(year, month, day)) return undefined;
  return { year, month, day, hour: 0, minute: 0, second: 0, fraction: "" };
}

function offsetText(minutes: number): string {
  const sign = minutes < 0 ? "-" : "+";
  const absolute = Math.abs(minutes);
  const hours = String(Math.floor(absolute / 60)).padStart(2, "0");
  const rest = String(absolute % 60).padStart(2, "0");
  return sign + hours + ":" + rest;
}

function formatDate(value: Cell, column: CsvColumn): string {
  if (typeof value !== "string") throw refuse(column, "an ISO date text");
  const parts = datePartsOf(value);
  if (parts === undefined) throw refuse(column, "a valid yyyy-MM-dd date");
  const pattern = column.format?.datePattern;
  return pattern === undefined ? value : formatDatePattern(parseDatePattern(pattern), parts);
}

function formatDatetime(value: Cell, column: CsvColumn): string {
  const instant = typeof value === "string" ? parseIsoInstant(value) : undefined;
  if (instant === undefined || instant.year < 1 || instant.fraction.length > 7) throw refuse(column, "an ISO-8601 date-time with an offset, a year from 1 and at most seven fraction digits");
  const parts: DateParts = instant;
  const pattern = column.format?.datePattern;
  if (pattern !== undefined) return formatDatePattern(parseDatePattern(pattern), parts);
  const two = (n: number) => String(n).padStart(2, "0");
  const trimmed = formatDatePattern(parseDatePattern("FFFFFFF"), parts);
  const point = trimmed.length === 0 ? "" : "." + trimmed;
  const day = [String(instant.year).padStart(4, "0"), two(instant.month), two(instant.day)].join("-");
  const time = [two(instant.hour), two(instant.minute), two(instant.second)].join(":");
  return day + "T" + time + point + offsetText(instant.offsetMinutes);
}

function withSeparator(text: string, column: CsvColumn, options: CsvOptions): string {
  const separator = column.format?.decimalSeparator ?? options.decimalSeparator;
  return separator === "." ? text : text.replaceAll(".", separator);
}

const INT64_MIN = -(2n ** 63n);
const INT64_MAX = 2n ** 63n - 1n;

function formatInt64(value: Cell, column: CsvColumn): string {
  let whole: bigint;
  if (typeof value === "bigint") whole = value;
  else if (typeof value === "number" && Number.isSafeInteger(value)) whole = BigInt(value);
  else if (typeof value === "string" && /^-?\d+$/.test(value)) whole = BigInt(value);
  else throw refuse(column, "a whole number within the 64-bit range (a JavaScript number must be a safe integer)");
  if (whole < INT64_MIN || whole > INT64_MAX) throw refuse(column, "a whole number within the 64-bit range");
  return whole.toString();
}

function formatDecimal(value: Cell, column: CsvColumn): string {
  const canonical = typeof value === "string" ? canonicalDecimal(value) : undefined;
  if (canonical === undefined) throw refuse(column, "a decimal text");
  return canonical;
}

function formatDouble(value: Cell, column: CsvColumn): string {
  if (typeof value !== "number" || !Number.isFinite(value)) throw refuse(column, "a finite number");
  return formatNumber(value);
}

function formatBoolean(value: Cell, column: CsvColumn): string {
  if (typeof value !== "boolean") throw refuse(column, "true or false");
  return value ? "true" : "false";
}

/** EXP-5: a cell as invariant text, by the column's declared type, and whether it is machine-formatted. */
export function formatCell(value: Cell, column: CsvColumn, options: CsvOptions): Formatted {
  if (value === null || value === undefined) return { text: "", machine: false };
  switch (column.type) {
    case "string":
      if (typeof value !== "string") throw refuse(column, "text");
      return { text: value, machine: false };
    case "int64":
      return { text: formatInt64(value, column), machine: true };
    case "double":
      return { text: withSeparator(formatDouble(value, column), column, options), machine: true };
    case "boolean":
      return { text: formatBoolean(value, column), machine: true };
    case "decimal":
      return { text: withSeparator(formatDecimal(value, column), column, options), machine: true };
    case "date":
      return { text: formatDate(value, column), machine: true };
    default:
      return { text: formatDatetime(value, column), machine: true };
  }
}
