import { BACKENDS, type CompileOptions } from "./backends.js";
import { writeJson } from "./doc/ordered.js";
import { CompileError } from "./errors.js";

export { compile, type Artifact } from "./compile.js";
export { parseRequest, type ParsedRequest } from "./agrid/request.js";
export { parseSchema, type Field, type FieldType, type GridSchema } from "./schema.js";
export { writeCsv, writeCsvToBuffer, CsvWriterError, type CsvColumn, type CsvOptions, type Row, type Sink } from "./export/csv.js";
export { resolveOptions } from "./export/options.js";
export { CompileError, type ErrorKind, type RejectedAt, type RejectionReason } from "./errors.js";
export type { CompileOptions } from "./backends.js";
export { SPEC_VERSION } from "./protocol.js";

/** The backends the package compiles for, in the order the conformance driver declares them. */
export const BACKEND_NAMES: readonly string[] = [...BACKENDS.keys()];

/** The artifact of a request for one backend, as the JSON text the conformance runner compares (key order and number text included). */
export function compileToJson(backend: string, schema: unknown, request: unknown, options: CompileOptions = {}, countMode = false): string {
  const compileFor = BACKENDS.get(backend);
  if (compileFor === undefined) throw new CompileError("Unsupported", `The backend '${backend.slice(0, 64)}' is not one this package declares (${BACKEND_NAMES.join(", ")}).`);
  return writeJson(compileFor(schema, request, options, countMode));
}
