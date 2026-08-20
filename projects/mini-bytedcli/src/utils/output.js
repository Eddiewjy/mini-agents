"use strict";
// Output layer — mirrors bytedcli src/utils/output.ts.
// The dual-mode contract: text by default, single-line JSON envelope under -j.
// Handlers ALWAYS call outputResult; renderers only run in text mode.

const { toErrorPayload } = require("./error");

let jsonMode = false;

function setJsonMode(enabled) {
  jsonMode = enabled;
}
function isJsonMode() {
  return jsonMode;
}

// The canonical machine-readable envelope: { status, data, error, context }.
function outputResult(status, data, error, context) {
  if (!jsonMode) return; // text mode renders via presenters instead
  const envelope = {
    status,
    data: data === undefined ? null : data,
    error: error == null ? null : toErrorPayload(error, context ?? {}),
    context: context ?? {},
  };
  process.stdout.write(`${JSON.stringify(envelope)}\n`);
}

// Attaches timing + endpoint to the envelope's context, like contextWithTime.
function contextWithTime(startMs, apiEndpoint) {
  const context = {
    execution_time_ms: Date.now() - startMs,
    timestamp: new Date().toISOString(),
  };
  if (apiEndpoint) context.api_endpoint = apiEndpoint;
  return context;
}

module.exports = { setJsonMode, isJsonMode, outputResult, contextWithTime };
