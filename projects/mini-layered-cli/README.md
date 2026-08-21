# mini-layered-cli — a micro MVP of a layered CLI architecture

A ~400-line, zero-dependency, runnable replica of the core patterns behind a
large, multi-domain command-line tool. Built to make the architecture and the
abstract data model tangible, using a toy `weather` domain as the example.

> 📖 想从 0 学？读 [手把手教程 `TUTORIAL.md`](./TUTORIAL.md)（本 README 是参考手册）。

## Run it

```bash
node bin/mini-cli.js                              # root help (exit 0)
node bin/mini-cli.js weather                      # parent help (exit 0)
node bin/mini-cli.js weather search               # WEATHER_INPUT_ERROR + hint (exit 1)
node bin/mini-cli.js weather search -j            # same error, as a JSON envelope
npm test                                          # offline tests, no auth / no network
```

## The layered model (what this architecture is really about)

Data flows **down** through strict layers; nothing reaches backward.

```
argv
 └─ cli/index.js            root runner: global flags, build tree, route, top-level catch
     └─ cli/commands/*      registration only — options (--flags), no logic
         └─ cli/handlers/*  validate input, call api, assemble output (text OR json)
             └─ api/<domain>/
                 ├─ api.js       issues the request (client + http + parsers)
                 ├─ client.js    host / URL / header assembly
                 ├─ parsers.js   validate envelope + normalize to domain model
                 └─ types.js     schema specs + the abstract data model
                     └─ utils/   http · schema · output · error · config  (shared infra)
                         └─ presenters/  pure text rendering
```

### Cross-layer invariants

- **Commands never hold logic**; **handlers never do cross-API orchestration or HTTP**;
  **services** (not needed in this MVP) never depend back on cli/presenters.
- **Options only** — `--keyword`, `--page`; no positional args. Parent commands
  print help and exit 0 when run bare.
- **One output contract**: handlers always call `outputResult(...)`. Text is the
  default; `-j/--json` emits a single-line `{status,data,error,context}` envelope.
- **Validate at the boundary**: raw upstream JSON is checked by a schema and
  normalized (case drift like `Name`→`name`, `Temp_C`→`tempC`) in `parsers.js`.
  Everything above only sees the clean domain model.
- **Structured errors**: string codes `{DOMAIN}_INPUT_ERROR` / `_NOT_FOUND` /
  `_ERROR` / `SCHEMA_PARSE_ERROR` / `HTTP_ERROR`; input errors carry a
  copy-pasteable `hint`. The top-level catch turns anything into an `AppError`.
- **Config precedence**: CLI > ENV > default.
- **Injectable transport**: `setFetch()` lets tests run with no auth and no network.

## MVP layout

| file | role |
| --- | --- |
| `src/cli/index.js` | root runner + a tiny Commander-style shim |
| `src/api/index.js` (`makeLazyNamespace`) | lazy-loads each domain's module graph on demand |
| `src/api/weather/{types,client,parsers,api,index}.js` | one self-contained domain: schema → client → request → parse |
| `src/cli/handlers/weather/search.js` | validate input, call api, assemble output |
| `src/cli/commands/weather/index.js` | option registration only |
| `src/utils/{http,schema,output,error,config}.js` | shared infrastructure |
| `src/presenters/index.js` | pure text rendering (`renderPagedTable`) |

## What was intentionally left out

A production CLI of this shape typically adds, on top of the same skeleton: a
`services/<domain>` layer for cross-API orchestration, an `auth/*` layer
(SSO/PAT/JWT, 401 auto-refresh), an MCP server reusing the command tree, real
schema validation (e.g. Zod), proxy/retry/HTTP2 transport, per-domain
convention docs, and a separate build/validate dev CLI. Those are engineering
hardening — the load-bearing idea is the strict downward layering above.
