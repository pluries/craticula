import type { Field } from "../schema.js";

/** A refusal of the writer's settings, a cell or a column, raised before the first byte where the settings allow it. */
export class CsvWriterError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CsvWriterError";
  }
}

export interface CsvOptions {
  readonly delimiter: string;
  readonly bom: boolean;
  readonly headerRow: boolean;
  readonly decimalSeparator: string;
  /** EXP-6: prefix a text cell that starts with a formula character. On by default; only the host can turn it off. */
  readonly hardenFormulaInjection: boolean;
}

export interface CsvColumn {
  readonly colId: string;
  readonly header: string;
  readonly type: Field["type"];
  /** EXP-5: the field's own date pattern and decimal separator. */
  readonly format?: { readonly datePattern?: string; readonly decimalSeparator?: string } | undefined;
}

const KNOWN = new Set(["delimiter", "bom", "headerRow", "decimalSeparator", "hardenFormulaInjection"]);

function describe(character: string): string {
  return { "\t": String.raw`\t`, "\r": String.raw`\r`, "\n": String.raw`\n` }[character] ?? character;
}

function singleCharacter(value: unknown, name: string): string {
  if (typeof value !== "string" || value.length !== 1) throw new CsvWriterError(`'${name}' must be exactly one character.`);
  return value;
}

function flag(value: unknown, name: string): boolean {
  if (typeof value !== "boolean") throw new CsvWriterError(`'${name}' must be true or false.`);
  return value;
}

function isQuotingCharacter(character: string): boolean {
  return character === '"' || character === "\r" || character === "\n";
}

/** EXP-4: the settings for an export format with the host's overrides, validated (the decimal separator may not be the delimiter, EXP-5). */
export function resolveOptions(format: "csv" | "tsv", config: Readonly<Record<string, unknown>> = {}): CsvOptions {
  for (const key of Object.keys(config)) {
    if (!KNOWN.has(key)) throw new CsvWriterError(`The writer setting '${key}' is not one of ${[...KNOWN].join(", ")}.`);
  }
  const presetDelimiter = format === "tsv" ? "\t" : ",";
  const delimiter = config["delimiter"] === undefined ? presetDelimiter : singleCharacter(config["delimiter"], "delimiter");
  const decimalSeparator = config["decimalSeparator"] === undefined ? "." : singleCharacter(config["decimalSeparator"], "decimalSeparator");
  const options: CsvOptions = {
    delimiter,
    bom: config["bom"] === undefined ? true : flag(config["bom"], "bom"),
    headerRow: config["headerRow"] === undefined ? true : flag(config["headerRow"], "headerRow"),
    decimalSeparator,
    hardenFormulaInjection: config["hardenFormulaInjection"] === undefined ? true : flag(config["hardenFormulaInjection"], "hardenFormulaInjection"),
  };
  validateOptions(options);
  return options;
}

/** The file-wide rules, run by `resolveOptions` and again by the writer, so options built by hand are held to them before the first byte. */
export function validateOptions(options: CsvOptions): void {
  for (const [name, value] of [["delimiter", options.delimiter], ["decimal separator", options.decimalSeparator]] as const) {
    if (value.length !== 1) throw new CsvWriterError(`The ${name} must be exactly one character.`);
    if (isQuotingCharacter(value)) throw new CsvWriterError(`The ${name} '${describe(value)}' is one of the characters RFC 4180 quoting is built on (a quote, CR, LF).`);
  }
  if (options.decimalSeparator === options.delimiter) {
    throw new CsvWriterError(`EXP-5: the decimal separator and the delimiter are both '${describe(options.delimiter)}': every fractional number would be written as a quoted string where a number belongs.`);
  }
}

/** EXP-5: a per-field decimal separator is held to the same rule as the file-wide one, and a field's date pattern must be applicable. */
export function checkColumns(options: CsvOptions, columns: readonly CsvColumn[], validatePattern: (pattern: string) => void): void {
  validateOptions(options);
  if (columns.length === 0) throw new CsvWriterError("EXP-1(b): the export resolves to no columns at all: a file with no columns is a file of blank lines.");
  for (const column of columns) {
    const pattern = column.format?.datePattern;
    if (pattern !== undefined) validatePattern(pattern);
    const separator = column.format?.decimalSeparator;
    if (separator === undefined) continue;
    if (separator === options.delimiter) {
      throw new CsvWriterError(`EXP-5: field '${column.colId}' declares the decimal separator '${describe(separator)}', which is also the delimiter: every fractional number in that column would be written as a quoted string.`);
    }
    if (separator.length !== 1 || isQuotingCharacter(separator)) {
      throw new CsvWriterError(`EXP-5: field '${column.colId}' declares a decimal separator that is not one character or is a quote, CR or LF.`);
    }
  }
}
