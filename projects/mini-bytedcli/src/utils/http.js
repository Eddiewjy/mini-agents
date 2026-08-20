"use strict";
// HTTP layer — mirrors bytedcli src/utils/http/*.
// Single choke point for timeout, error shaping, and an injectable fetch (tests
// swap `setFetch` instead of hitting the network). All API clients go through here.

const { getConfig } = require("./config");
const { HttpError } = require("./error");

let fetchImpl = globalThis.fetch;

// Test seam: swap the transport without touching call sites.
function setFetch(fn) {
  const prev = fetchImpl;
  fetchImpl = fn;
  return prev;
}

async function httpGetJson(url, options = {}) {
  const timeoutMs = options.timeoutMs ?? getConfig().httpTimeoutMs;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response;
  try {
    response = await fetchImpl(url, {
      method: "GET",
      headers: { accept: "application/json", ...options.headers },
      signal: controller.signal,
    });
  } catch (error) {
    throw new HttpError(`Request to ${url} failed: ${error.message}`, {
      endpoint: url,
      cause: error,
    });
  } finally {
    clearTimeout(timer);
  }

  const text = await response.text();
  // Guard before unwrapping: a login redirect returns HTML, not JSON. Surface a
  // clear error with a preview instead of passing `undefined` downstream.
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new HttpError(`Expected JSON from ${url} but got non-JSON`, {
      endpoint: url,
      statusCode: response.status,
      details: { preview: text.slice(0, 120) },
    });
  }
  if (!response.ok) {
    throw new HttpError(`HTTP ${response.status} from ${url}`, {
      endpoint: url,
      statusCode: response.status,
      code: response.status,
      details: parsed,
    });
  }
  return parsed;
}

module.exports = { httpGetJson, setFetch };
