# mini-bytedcli — a micro MVP of a layered CLI architecture

A ~400-line, zero-dependency, runnable replica of the core patterns behind an
internal 220-domain CLI (`bytedcli`). Built to make the architecture and the
abstract data model tangible.

## Run it

```bash
node bin/minicli.js                              # root help (exit 0)
node bin/minicli.js weather                      # parent help (exit 0)
node bin/minicli.js weather search               # WEATHER_INPUT_ERROR + hint (exit 1)
node bin/minicli.js weather search -j            # same error, as a JSON envelope
npm test                                         # offline tests, no auth / no network
```

## The layered model (what bytedcli is really about)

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

### Cross-layer invariants (copied from bytedcli's AGENTS.md)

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

## MVP file → bytedcli source map

| minicli | bytedcli |
| --- | --- |
| `src/cli/index.js` | `src/cli/index.ts` (+ Commander shim ≈ `commander`) |
| `src/api/index.js` `makeLazyNamespace` | `src/api/index.ts` + `src/utils/lazy_namespace.ts` |
| `src/api/weather/{types,client,parsers,api,index}.js` | `src/api/<domain>/{types,client,parsers,api,index}.ts` |
| `src/cli/handlers/weather/search.js` | `src/cli/handlers/<domain>/*.ts` |
| `src/cli/commands/weather/index.js` | `src/cli/commands/<domain>/index.ts` |
| `src/utils/{http,schema,output,error,config}.js` | `src/utils/{http,schema,output,error,config}` |
| `src/presenters/index.js` | `src/presenters/*` (`renderPagedTable`) |

## What was intentionally left out

The real bytedcli adds, on top of this same skeleton: `src/services/<domain>`
for cross-API orchestration, an `src/auth/*` layer (SSO/PAT/JWT, 401 auto-refresh),
an MCP server reusing the command tree, real Zod schemas, proxy/retry/HTTP2
transport, per-domain `AGENTS.md` conventions, and a `bytedcli-dev` build/validate CLI.
