import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

// Feature 017, T001 (US1-AS4, US3-AS1): the manifest rules and the spec version the README states.
const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const manifest = JSON.parse(readFileSync(`${ROOT}package.json`, "utf8")) as Record<string, unknown>;

describe("US1-AS4: the manifest", () => {
  it("is the public package craticula 0.1.0, no longer private", () => {
    assert.equal(manifest["name"], "craticula");
    assert.equal(manifest["version"], "0.1.0");
    assert.equal(manifest["private"], undefined);
    assert.equal(manifest["license"], "Apache-2.0");
    assert.equal(manifest["type"], "module");
    assert.deepEqual(manifest["engines"], { node: ">=22" });
  });

  it("has no runtime dependency and at most three development dependencies", () => {
    assert.equal(manifest["dependencies"], undefined);
    assert.equal(manifest["peerDependencies"], undefined);
    assert.equal(manifest["optionalDependencies"], undefined);
    assert.ok(Object.keys(manifest["devDependencies"] as object).length <= 3);
  });

  it("has no lifecycle script", () => {
    const scripts = Object.keys(manifest["scripts"] as object);
    for (const hook of ["preinstall", "install", "postinstall", "prepare", "prepack", "postpack", "prepublish", "prepublishOnly", "publish", "postpublish"]) {
      assert.ok(!scripts.includes(hook), hook);
    }
  });

  it("exposes only the entry point and the driver, and packs an allow-list", () => {
    assert.deepEqual(manifest["exports"], { ".": { types: "./dist/src/index.d.ts", default: "./dist/src/index.js" } });
    assert.deepEqual(manifest["bin"], { "craticula-conformance-driver": "dist/src/driver.js" });
    assert.deepEqual(manifest["files"], ["dist/src", "README.md", "LICENSE"]);
  });
});

describe("US3-AS1: the README states the spec version", () => {
  it("names the version of spec/VERSION", () => {
    const spec = readFileSync(`${ROOT}../spec/VERSION`, "utf8").trim();
    assert.match(readFileSync(`${ROOT}README.md`, "utf8"), new RegExp(`passes spec version ${spec.replaceAll(".", "\\.")}`));
  });
});
