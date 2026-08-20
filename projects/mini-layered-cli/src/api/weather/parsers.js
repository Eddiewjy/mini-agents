"use strict";
// src/api/weather/parsers.js — validate the raw envelope and normalize to the
// domain model. Field normalization (case drift, nesting) is contained here so
// handlers/presenters only ever see clean lowerCamelCase fields.

const { parseOrThrow } = require("../../utils/schema");
const { CityEnvelopeSchema, CityPageSchema } = require("./types");

function parseCityPage(endpoint, payload) {
  const envelope = parseOrThrow(CityEnvelopeSchema, payload, {
    endpoint,
    code: "WEATHER_SCHEMA_ERROR",
  });
  const page = parseOrThrow(CityPageSchema, envelope.data, {
    endpoint,
    code: "WEATHER_SCHEMA_ERROR",
  });
  return {
    pageNo: page.pageNo ?? 1,
    pageSize: page.pageSize ?? 20,
    total: page.total ?? page.rows.length,
    rows: page.rows.map((row) => ({
      // normalize upstream case drift (Name/name, Temp_C/tempC) at the boundary
      name: row.name ?? row.Name ?? "",
      country: row.country ?? row.Country ?? "",
      tempC: row.tempC ?? row.Temp_C ?? null,
    })),
  };
}

module.exports = { parseCityPage };
