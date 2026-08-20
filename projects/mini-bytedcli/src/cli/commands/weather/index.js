"use strict";
// src/cli/commands/weather/index.js — command registration only: options + routing.
// No business logic. Options are always --flags (no positional args), per convention.
// The parent command prints help (exit 0) when invoked with no subcommand.

const { handleWeatherSearch } = require("../../handlers/weather");

function registerWeatherCommands(program) {
  const weather = program.command("weather").description("Weather lookup commands");
  weather.action(() => weather.outputHelp());

  const search = weather.command("search").description("Search cities by keyword");
  search
    .option("--keyword <keyword>", "City keyword to search")
    .option("--page <n>", "Page number", (v) => Number(v), 1)
    .option("--page-size <n>", "Page size", (v) => Number(v), 20)
    .action((opts) =>
      handleWeatherSearch({
        keyword: opts.keyword,
        page: opts.page,
        pageSize: opts.pageSize,
      }),
    );
}

module.exports = { registerWeatherCommands };
