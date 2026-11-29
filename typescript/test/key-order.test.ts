import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { parseRequest } from "../src/agrid/request.js";
import { keysInOrder, readJson } from "../src/json.js";
import { answerFor } from "../src/protocol.js";
import { parseSchema } from "../src/schema.js";

// Bug #4131: a column id that looks like a whole number keeps its place in the JSON the request or schema was written in.
const FIELDS = '"name":{"type":"string","physical":{"sql":{"column":"p_name"}}},"10":{"type":"int64","physical":{"sql":{"column":"p_ten"}}},"2":{"type":"int64","physical":{"sql":{"column":"p_two"}}},"b":{"type":"string","physical":{"sql":{"column":"p_b"}}}';
const SCHEMA = `{"mode":"strict","source":"t","stableKey":"name","fields":{${FIELDS}}}`;
const FILTER = '{"name":{"filterType":"text","type":"equals","filter":"x"},"10":{"filterType":"number","type":"equals","filter":1},"2":{"filterType":"number","type":"equals","filter":2}}';

describe("Bug #4131: declared order of integer-like keys", () => {
  it("the reader remembers the order the keys were written in", () => {
    assert.deepEqual(keysInOrder(readJson('{"b":1,"10":2,"2":3,"a":4}') as object), ["b", "10", "2", "a"]);
  });

  it("falls back to the object's own keys for an object the reader did not make", () => {
    assert.deepEqual(keysInOrder({ b: 1, a: 2 }), ["b", "a"]);
  });

  it("a schema keeps its fields in the declared order", () => {
    assert.deepEqual([...parseSchema(readJson(SCHEMA)).fields.keys()], ["name", "10", "2", "b"]);
  });

  it("the default export columns follow the declared order", () => {
    const request = readJson('{"exportFormat":"csv","exportScope":"all","startRow":null,"endRow":null}');
    const parsed = parseRequest(request, parseSchema(readJson(SCHEMA)), {});
    assert.deepEqual(parsed.export?.columns, ["name", "10", "2", "b"]);
  });

  it("the conditions of a filter model keep the order of the request", () => {
    const line = `{"id":"x","backend":"postgres","schema":${SCHEMA},"agGridRequest":{"startRow":0,"endRow":5,"filterModel":${FILTER}}}`;
    const outcome = answerFor(line);
    assert.ok("answer" in outcome);
    const sql = (JSON.parse(outcome.answer) as { artifact: { sql: string } }).artifact.sql;
    assert.match(sql, /WHERE \("p_name" COLLATE craticula_ci = \$1 AND "p_ten" = \$2 AND "p_two" = \$3\)/);
  });

  it("the MongoDB projection follows the declared order", () => {
    const mongo = '{"mode":"strict","source":"t","stableKey":"name","fields":{"name":{"type":"string","physical":{"mongo":{"path":"name"}}},"10":{"type":"int64","physical":{"mongo":{"path":"ten"}}},"2":{"type":"int64","physical":{"mongo":{"path":"two"}}},"b":{"type":"string","physical":{"mongo":{"path":"b"}}}}}';
    const line = `{"id":"x","backend":"mongo","schema":${mongo},"agGridRequest":{"exportFormat":"csv","exportScope":"all","startRow":null,"endRow":null}}`;
    const outcome = answerFor(line);
    assert.ok("answer" in outcome);
    assert.ok(outcome.answer.includes('{"$project":{"name":1,"10":"$ten","2":"$two","b":1,"_id":0}}'), outcome.answer);
  });
});
