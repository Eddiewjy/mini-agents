"use strict";
// src/api/index.js — lazy api barrel, mirrors src/api/index.ts + makeLazyNamespace.
// Each domain is materialized on first property access so the CLI does not load
// every domain's module graph on startup (bytedcli has 220 of them).

function makeLazyNamespace(loader) {
  let loaded = false;
  const target = {};
  const ensure = () => {
    if (!loaded) {
      Object.assign(target, loader());
      loaded = true;
    }
    return target;
  };
  return new Proxy(target, {
    get(_t, p, r) {
      ensure();
      return Reflect.get(target, p, r);
    },
    // set/has kept minimal for the MVP; bytedcli implements the full trap set
    // so tests can reassign api.weather.searchCities for mocking.
    set(_t, p, v, r) {
      ensure();
      return Reflect.set(target, p, v, r);
    },
  });
}

module.exports = {
  weather: makeLazyNamespace(() => require("./weather")),
};
