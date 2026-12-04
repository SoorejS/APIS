const { test } = require("node:test");
const assert = require("node:assert/strict");
const { globSync } = require("./index.cjs");
test("Next ESLint root directory glob contract", () => {
  assert.ok(globSync("src/*", { onlyDirectories: true }).includes("src/app"));
  assert.deepEqual(globSync("src/lib/api-types.ts", { onlyDirectories: true }), []);
  assert.throws(() => globSync("x".repeat(4097)), TypeError);
});
