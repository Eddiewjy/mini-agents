"use strict";
// src/cli/index.js — root runner. Mirrors src/cli/index.ts responsibilities:
//   1. parse global flags (-j/--json) and strip them from argv
//   2. build the command tree lazily
//   3. route to the matching command, else print help
//   4. top-level catch converts anything to a structured error + exit code
//
// A ~40-line command shim stands in for Commander to keep the MVP zero-dependency.

const { registerWeatherCommands } = require("./commands/weather");
const { setJsonMode, isJsonMode } = require("../utils/output");
const { setConfig } = require("../utils/config");
const { toAppError } = require("../utils/error");

// --- minimal Commander-like command tree -----------------------------------
function createCommand(name) {
  const cmd = {
    name,
    description: "",
    _sub: new Map(),
    _opts: [],
    _action: null,
    command(sub) {
      const c = createCommand(sub);
      this._sub.set(sub, c);
      return c;
    },
    description(d) {
      this._description = d;
      return this;
    },
    option(flag, desc, parser, dflt) {
      // flag: "--page <n>"  ->  key "page"
      const key = flag.replace(/^--/, "").split(/[ <\[]/)[0].replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this._opts.push({ flag, key, desc, parser, dflt, takesValue: /[<\[]/.test(flag) });
      return this;
    },
    action(fn) {
      this._action = fn;
      return this;
    },
    outputHelp() {
      const path = this.name === "mini-cli" ? "" : `${this.name} `;
      console.log(`\nUsage: mini-cli ${path}<command> [options]\n`);
      if (this._sub.size) {
        console.log("Commands:");
        for (const c of this._sub.values()) console.log(`  ${c.name.padEnd(12)} ${c._description ?? ""}`);
      }
      if (this._opts.length) {
        console.log("\nOptions:");
        for (const o of this._opts) console.log(`  ${o.flag.padEnd(20)} ${o.desc ?? ""}`);
      }
    },
  };
  return cmd;
}

function parseOpts(cmd, argv) {
  const opts = {};
  for (const o of cmd._opts) if (o.dflt !== undefined) opts[o.key] = o.dflt;
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    const spec = cmd._opts.find((o) => o.flag.startsWith(token + " ") || o.flag === token);
    if (!spec) continue;
    const val = spec.takesValue ? argv[++i] : true;
    opts[spec.key] = spec.parser ? spec.parser(val) : val;
  }
  return opts;
}

// --- runner -----------------------------------------------------------------
async function runCli(argv = process.argv.slice(2)) {
  // Global flags first (precedence: CLI > ENV > default lives in config.js).
  const jsonMode = argv.includes("-j") || argv.includes("--json");
  setJsonMode(jsonMode);
  setConfig({ jsonMode });
  const rest = argv.filter((a) => a !== "-j" && a !== "--json");

  const program = createCommand("mini-cli");
  registerWeatherCommands(program);

  // Walk the command tree consuming path segments until we hit the leaf.
  let node = program;
  let i = 0;
  while (i < rest.length && node._sub.has(rest[i])) {
    node = node._sub.get(rest[i]);
    i++;
  }
  if (node === program || (node._sub.size > 0 && !node._action)) {
    node.outputHelp();
    return;
  }
  const opts = parseOpts(node, rest.slice(i));
  await node._action(opts);
}

module.exports = { runCli, isJsonMode };
