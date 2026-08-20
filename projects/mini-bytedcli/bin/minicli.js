#!/usr/bin/env node
"use strict";
// bin/minicli.js — entry point. Mirrors bytedcli_main.ts top-level catch:
// text mode prints a readable error, JSON mode already emitted the envelope in
// the handler; either way exit code is 1 on failure.

const { runCli, isJsonMode } = require("../src/cli");
const { toAppError } = require("../src/utils/error");

runCli().catch((error) => {
  const appError = toAppError(error);
  if (!isJsonMode()) {
    console.error(`Error: ${appError.message}`);
    if (appError.hint) console.error(`Hint: ${appError.hint}`);
  }
  process.exitCode = 1;
});
