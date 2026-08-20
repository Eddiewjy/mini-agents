"use strict";
// src/api/weather/client.js — host/URL/header assembly. No parsing, no orchestration.
// Mirrors resolveXxxBaseUrl + buildXxxUrl + buildXxxHeaders.

const BASE_URL = "https://api.example.com"; // placeholder host per doc conventions

function resolveWeatherBaseUrl(baseUrl) {
  const cli = baseUrl?.trim();
  if (cli) return cli.replace(/\/+$/, "");
  const env = process.env.WEATHER_BASE_URL?.trim();
  if (env) return env.replace(/\/+$/, "");
  return BASE_URL;
}

function buildWeatherUrl(path, query, baseUrl) {
  const url = new URL(path, `${resolveWeatherBaseUrl(baseUrl)}/`);
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v != null && String(v).trim() !== "") url.searchParams.set(k, String(v));
  }
  return url.toString();
}

function buildWeatherHeaders() {
  // Real domains would inject SSO cookie / JWT here.
  return { "x-call-source": "mini-cli" };
}

module.exports = { resolveWeatherBaseUrl, buildWeatherUrl, buildWeatherHeaders };
