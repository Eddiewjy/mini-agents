"use strict";
// src/cli/handlers/weather/search.js — CLI entry. Validates input, calls api,
// assembles output. It emits the JSON envelope unconditionally and renders a
// table only in text mode. Never contains cross-API orchestration or HTTP.

const api = require("../../../api");
const { renderPagedTable } = require("../../../presenters");
const { AppError } = require("../../../utils/error");
const { contextWithTime, isJsonMode, outputResult } = require("../../../utils/output");

async function handleWeatherSearch(options) {
  const startMs = Date.now();
  // Input validation errors carry a copy-pasteable hint (project convention).
  if (!options.keyword || options.keyword.trim() === "") {
    const error = new AppError("Missing --keyword", {
      code: "WEATHER_INPUT_ERROR",
      hint: "Provide a city keyword, e.g. mini-cli weather search --keyword beijing",
    });
    outputResult("error", null, error, contextWithTime(startMs));
    throw error;
  }

  try {
    const result = await api.weather.searchCities({
      keyword: options.keyword,
      pageNo: options.page,
      pageSize: options.pageSize,
    });

    outputResult(
      "success",
      { rows: result.rows, total: result.total, page: result.pageNo, page_size: result.pageSize },
      null,
      contextWithTime(startMs, "Weather API"),
    );

    if (isJsonMode()) return;

    renderPagedTable(
      "Cities",
      ["Name", "Country", "Temp(°C)"],
      result.rows.map((r) => [r.name, r.country, r.tempC]),
      { total: result.total, page: result.pageNo, size: result.pageSize },
    );
  } catch (error) {
    outputResult("error", null, error, contextWithTime(startMs, "Weather API"));
    throw error;
  }
}

module.exports = { handleWeatherSearch };
