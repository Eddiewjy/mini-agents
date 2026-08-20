"use strict";
// src/api/weather/types.js — schema specs + the domain's abstract data model.
// The raw upstream envelope shape lives here as validation specs; typed shapes
// are documented in JSDoc since this MVP is plain JS.

// Upstream envelope: { code, message, data: { pageNo, pageSize, total, rows: [...] } }
const CityEnvelopeSchema = {
  data: { type: "object" },
};

const CityPageSchema = {
  pageNo: { type: "number", optional: true },
  pageSize: { type: "number", optional: true },
  total: { type: "number", optional: true },
  rows: { type: "array" },
};

/**
 * @typedef {Object} CityPage      normalized domain model
 * @property {number} pageNo
 * @property {number} pageSize
 * @property {number} total
 * @property {Array<Object>} rows  each row: { name, country, tempC }
 */

module.exports = { CityEnvelopeSchema, CityPageSchema };
