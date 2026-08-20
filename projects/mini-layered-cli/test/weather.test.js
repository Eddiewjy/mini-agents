"use strict";
// Offline handler + api test — runs with no auth and no real network, per the
// project's testing convention. We inject a fake fetch via setFetch.

const test = require("node:test");
const assert = require("node:assert");

const { setFetch } = require("../src/utils/http");
const { setJsonMode } = require("../src/utils/output");
const { handleWeatherSearch } = require("../src/cli/handlers/weather");

function fakeCityEnvelope() {
  return {
    ok: true,
    status: 200,
    text: async () =>
      JSON.stringify({
        code: 0,
        data: {
          pageNo: 1,
          pageSize: 20,
          total: 1,
          // upstream uses mixed case on purpose to exercise normalization
          rows: [{ Name: "Beijing", country: "CN", Temp_C: 21 }],
        },
      }),
  };
}

test("searchCities normalizes case-drifted fields", async () => {
  setJsonMode(false);
  setFetch(async () => fakeCityEnvelope());
  const { searchCities } = require("../src/api/weather");
  const page = await searchCities({ keyword: "beijing", pageNo: 1, pageSize: 20 });
  assert.equal(page.rows[0].name, "Beijing");
  assert.equal(page.rows[0].tempC, 21);
  assert.equal(page.total, 1);
});

test("handler rejects empty keyword with a hinted input error", async () => {
  setJsonMode(false);
  await assert.rejects(
    () => handleWeatherSearch({ keyword: "", page: 1, pageSize: 20 }),
    (err) => {
      assert.equal(err.code, "WEATHER_INPUT_ERROR");
      assert.ok(err.hint && err.hint.length > 0);
      return true;
    },
  );
});

test("schema error surfaces on drifted envelope", async () => {
  setJsonMode(false);
  setFetch(async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ code: 0, data: {} }) }));
  const { searchCities } = require("../src/api/weather");
  await assert.rejects(
    () => searchCities({ keyword: "x", pageNo: 1, pageSize: 20 }),
    (err) => {
      assert.equal(err.code, "WEATHER_SCHEMA_ERROR");
      return true;
    },
  );
});
