"use strict";
// Schema validation — mirrors bytedcli's parseOrThrow over Zod. To keep the MVP
// dependency-free this is a tiny hand-rolled validator; the contract is identical:
// validate the raw envelope at the boundary, throw a structured SCHEMA_PARSE_ERROR
// on drift, and hand typed data to the rest of the app.

const { AppError } = require("./error");

// spec: { field: { type: "string"|"number"|"array"|"object", optional?: bool } }
function parseOrThrow(spec, value, context = {}) {
  const code = context.code ?? "SCHEMA_PARSE_ERROR";
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new AppError(`Expected an object at <root>`, { code, endpoint: context.endpoint });
  }
  for (const [field, rule] of Object.entries(spec)) {
    const present = field in value;
    if (!present) {
      if (rule.optional) continue;
      throw new AppError(`Missing required field '${field}'`, { code, endpoint: context.endpoint });
    }
    const actual = Array.isArray(value[field]) ? "array" : typeof value[field];
    if (actual !== rule.type) {
      throw new AppError(
        `Field '${field}' expected ${rule.type} but got ${actual}`,
        { code, endpoint: context.endpoint },
      );
    }
  }
  return value;
}

module.exports = { parseOrThrow };
