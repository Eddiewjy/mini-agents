"use strict";
// API domain: weather — mirrors src/api/<domain>/.
// This barrel re-exports the public API surface. Handlers import from here
// (`require("../../api")` -> `api.weather`) and never reach into sub-files.

const { searchCities } = require("./api");

module.exports = { searchCities };
