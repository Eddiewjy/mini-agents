"use strict";
// Config resolution.
// Precedence is the project-wide invariant: CLI overrides > ENV > defaults.

const DEFAULTS = {
  httpTimeoutMs: 10_000,
  jsonMode: false,
};

// CLI-level overrides set once at startup by the root command.
const overrides = {};

function setConfig(partial) {
  Object.assign(overrides, partial);
}

function getConfig() {
  return {
    httpTimeoutMs:
      overrides.httpTimeoutMs ??
      (process.env.MINI_CLI_HTTP_TIMEOUT_MS ? Number(process.env.MINI_CLI_HTTP_TIMEOUT_MS) : undefined) ??
      DEFAULTS.httpTimeoutMs,
    jsonMode: overrides.jsonMode ?? DEFAULTS.jsonMode,
  };
}

module.exports = { getConfig, setConfig };
