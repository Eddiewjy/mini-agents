"use strict";
// src/api/index.js — lazy api barrel (makeLazyNamespace).
// Each domain is materialized on first property access so the CLI does not load
// every domain's module graph on startup (a real CLI may have hundreds).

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
    // set/has kept minimal for the MVP; a full implementation would add the
    // complete trap set so tests can reassign api.weather.searchCities for mocking.
    set(_t, p, v, r) {
      ensure();
      return Reflect.set(target, p, v, r);
    },
  });
}

module.exports = {
  weather: makeLazyNamespace(() => require("./weather")),
};
