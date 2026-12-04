// Minimal adapter for the sole fast-glob call in Next's ESLint plugin: globSync(rootDir, {onlyDirectories:true}).
// Scoped npm override; this deliberately does not implement the unrelated fast-glob API.
const fs = require("node:fs");
exports.globSync = function globSync(patterns, options = {}) {
  const list = Array.isArray(patterns) ? patterns : [patterns];
  if (list.some((pattern) => typeof pattern !== "string" || pattern.length > 4096)) {
    throw new TypeError("Expected bounded root directory patterns");
  }
  const matches = [...fs.globSync(list)].map((path) => path.replaceAll("\\", "/"));
  return options.onlyDirectories ? matches.filter((path) => fs.statSync(path).isDirectory()) : matches;
};
