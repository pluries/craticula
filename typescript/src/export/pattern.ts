import { CsvWriterError } from "./options.js";

/**
 * The date-pattern subset (D-003): the .NET custom tokens `yy`, `yyyy`, `M`, `MM`, `d`, `dd`, `H`, `HH`, `m`, `mm`, `s`, `ss`, runs of `f` and
 * `F` (up to seven), quoted literals, backslash escapes and the separators `/ - : . , space T`. Anything else is a pattern no formatter can apply.
 */
export type PatternPart = { readonly literal: string } | { readonly token: string };

export interface DateParts {
  readonly year: number;
  readonly month: number;
  readonly day: number;
  readonly hour: number;
  readonly minute: number;
  readonly second: number;
  /** The fraction digits as written, without the point. */
  readonly fraction: string;
}

const TOKENS = new Set(["yy", "yyyy", "M", "MM", "d", "dd", "H", "HH", "m", "mm", "s", "ss"]);
const SEPARATORS = new Set(["/", "-", ":", ".", ",", " ", "T"]);

function invalid(pattern: string, why: string): CsvWriterError {
  return new CsvWriterError(`EXP-5: the date pattern '${pattern}' is one no formatter can apply (${why}).`);
}

function quoted(pattern: string, start: number): { text: string; end: number } {
  const close = pattern.indexOf("'", start + 1);
  if (close < 0) throw invalid(pattern, "an unterminated quoted literal");
  const text = pattern.slice(start + 1, close);
  if (text.includes("\\")) throw invalid(pattern, "a backslash inside a quoted literal");
  return { text, end: close + 1 };
}

function run(pattern: string, start: number): string {
  let end = start;
  while (end < pattern.length && pattern[end] === pattern[start]) end += 1;
  return pattern.slice(start, end);
}

function isToken(text: string): boolean {
  const letter = text[0];
  return TOKENS.has(text) || ((letter === "f" || letter === "F") && text.length <= 7);
}

/** Reads a pattern once: an empty pattern and any letter outside the subset are refused. */
export function parseDatePattern(pattern: string): readonly PatternPart[] {
  if (pattern.length === 0) throw invalid(pattern, "an empty pattern is .NET's alias for the general format");
  if (pattern.length === 1) throw invalid(pattern, "a one-character pattern is a .NET standard format, not a custom one");
  const parts: PatternPart[] = [];
  let at = 0;
  while (at < pattern.length) {
    const character = pattern.charAt(at);
    if (character === "'") {
      const literal = quoted(pattern, at);
      parts.push({ literal: literal.text });
      at = literal.end;
    } else if (character === "\\" && at + 1 < pattern.length) {
      parts.push({ literal: pattern.charAt(at + 1) });
      at += 2;
    } else if (SEPARATORS.has(character)) {
      parts.push({ literal: character });
      at += 1;
    } else {
      const text = run(pattern, at);
      if (!isToken(text)) throw invalid(pattern, `'${text}' is not a supported token`);
      parts.push({ token: text });
      at += text.length;
    }
  }
  return parts;
}

function trimZeros(digits: string): string {
  let end = digits.length;
  while (end > 0 && digits[end - 1] === "0") end -= 1;
  return digits.slice(0, end);
}

const two = (value: number): string => String(value).padStart(2, "0");

function fieldText(token: string, parts: DateParts): string {
  switch (token[0]) {
    case "y":
      return token === "yy" ? two(parts.year % 100) : String(parts.year).padStart(4, "0");
    case "M":
      return token === "M" ? String(parts.month) : two(parts.month);
    case "d":
      return token === "d" ? String(parts.day) : two(parts.day);
    case "H":
      return token === "H" ? String(parts.hour) : two(parts.hour);
    case "m":
      return token === "m" ? String(parts.minute) : two(parts.minute);
    case "s":
      return token === "s" ? String(parts.second) : two(parts.second);
    default: {
      const digits = parts.fraction.padEnd(token.length, "0").slice(0, token.length);
      return token.startsWith("F") ? trimZeros(digits) : digits;
    }
  }
}

/** Applies a parsed pattern. A run of `F` drops its trailing zeros, and the point before it when nothing is left. */
export function formatDatePattern(parts: readonly PatternPart[], date: DateParts): string {
  let text = "";
  for (const part of parts) {
    if ("literal" in part) {
      text += part.literal;
      continue;
    }
    const field = fieldText(part.token, date);
    if (field.length === 0 && part.token.startsWith("F") && text.endsWith(".")) text = text.slice(0, -1);
    text += field;
  }
  return text;
}
