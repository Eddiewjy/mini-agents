"use strict";
// src/api/weather/api.js — the HTTP-issuing functions. Compose client + http + parsers.
// This is the only file that turns options into an actual request.

const { httpGetJson } = require("../../utils/http");
const { buildWeatherUrl, buildWeatherHeaders } = require("./client");
const { parseCityPage } = require("./parsers");

async function searchCities(options) {
  const url = buildWeatherUrl(
    "v1/cities/search",
    { keyword: options.keyword, pageNo: options.pageNo, pageSize: options.pageSize },
    options.baseUrl,
  );
  const raw = await httpGetJson(url, { headers: buildWeatherHeaders() });
  return parseCityPage(url, raw);
}

module.exports = { searchCities };
