# 教程：mini-layered-cli — 一个能长到几百条命令还不腐化的 CLI，靠的是"严格向下分层"

> 前置：会读 JavaScript / Node，知道 `require` 怎么组织模块即可。不需要读过前面几篇（本篇自包含），
> 但如果读过 `mini-mcp` 的"工具暴露给模型"会更有共鸣——这次我们换个视角：工具本身怎么组织。
> 预计 20 分钟。全程离线，无需 API key，无需网络。

## 0. 30 秒跑起来

```bash
cd /Users/bytedance/Projects/mini-agents/projects/mini-layered-cli
node bin/mini-cli.js weather search
```

你会看到：

```
Error: Missing --keyword
Hint: Provide a city keyword, e.g. mini-cli weather search --keyword beijing
```

退出码是 `1`。再换成 JSON 模式跑一遍：

```bash
node bin/mini-cli.js weather search -j
```

```
{"status":"error","data":null,"error":{"message":"Missing --keyword","code":"WEATHER_INPUT_ERROR","hint":"Provide a city keyword, e.g. mini-cli weather search --keyword beijing"},"context":{"execution_time_ms":0,"timestamp":"2026-08-21T06:48:58.830Z"}}
```

留意三个关键现象，它们就是本教程要拆解的东西：

1. **同一个错误**，text 模式给人看（`Error:` + `Hint:`），JSON 模式给机器看（一行 `{status,data,error,context}` 信封）。
2. 错误带一个**结构化 code**：`WEATHER_INPUT_ERROR`，还有可以**直接复制粘贴**的修复提示 `hint`。
3. 命令是 `weather search`——两层路径，而且它**只接受 `--flags`**，没有位置参数。

一个"玩具" CLI 为什么要搞得这么讲究？往下看。

## 1. 从一个问题出发

假设你在一家公司维护一个内部命令行工具。它一开始只有 3 条命令，后来业务爆炸：
`user`、`repo`、`deploy`、`metrics`、`ticket`、`weather`……每个域下面又有 `search / get / create / update`。
半年后它有 **200 多条命令**，十几个人往里加代码。

如果不设计，典型的腐化是这样的：

- 有人在**命令注册**的地方顺手写了个 HTTP 请求（"就一行嘛"）。
- 有人在**渲染表格**的函数里塞了业务判断。
- 上游 API 返回的字段一会儿叫 `Name` 一会儿叫 `name`，于是**每个** handler 都写一遍 `row.name || row.Name`。
- 有的命令输出纯文本，有的输出 JSON，有的报错抛异常、有的打印一行字符串、有的直接 `process.exit(2)`——
  想给这个 CLI 写自动化脚本？祝你好运。

问题的本质是：**当能力数量增长，"每个功能自己怎么方便怎么来"会让整个工具变成一团意大利面。**
你需要一套**所有命令都必须遵守的、可预测的规则**，而且这套规则要靠"结构"来强制，而不是靠"大家自觉"。

这份 mini 用一个玩具 `weather` 域，把这套规则浓缩成 ~400 行可运行代码。核心答案就一句话：

> **让数据严格地向下单向流动，每一层只干一件事，永远不许回头。**

## 2. 核心思路（先讲人话）

想象一条**只能往下走的流水线**。请求从最上面的命令行进来，一层层往下传，
到最底层发出真正的 HTTP 请求，再把干净的数据交回来。每一层职责单一：

```
argv (命令行原始参数)
 │
 ▼
cli/index.js           ← 路由层：认全局 flag、建命令树、找到叶子命令、兜底 catch
 │
 ▼
commands/weather/      ← 命令层：只声明有哪些 --选项，然后把活儿转给 handler。零逻辑。
 │
 ▼
handlers/weather/      ← 处理层：① 校验输入 ② 调 api ③ 组装输出。不碰 HTTP、不做跨域编排。
 │
 ▼
api/weather/           ← 域层：一个自包含的域
 │   client.js         ·   拼 host / URL / header
 │   api.js            ·   真正发请求（唯一发 HTTP 的地方）
 │   parsers.js        ·   在边界上校验 + 归一化成干净的数据模型
 │   types.js          ·   schema 规格 + 抽象数据模型
 │
 ▼
utils/                 ← 共享基建：http · schema · output · error · config
presenters/            ← 纯文本渲染（只在 text 模式被调用）
```

几条**跨层铁律**（invariant），后面每一节你都会亲眼看到它们被落实：

- **命令层不写逻辑**；**处理层不发 HTTP、不做跨 API 编排**；底层永远不反向依赖上层。
- **只用 `--flags`，没有位置参数**；父命令裸跑时打印帮助并 `exit 0`。
- **只有一种输出契约**：handler 永远调 `outputResult(...)`。默认文本；`-j/--json` 输出一行 `{status,data,error,context}` 信封。
- **在边界上校验**：上游返回的原始 JSON 由 schema 校验、并在 `parsers.js` 里归一化（`Name→name`、`Temp_C→tempC`），
  上层只会看到干净的数据模型。
- **结构化错误**：字符串 code `{DOMAIN}_INPUT_ERROR / _NOT_FOUND / _ERROR / SCHEMA_PARSE_ERROR / HTTP_ERROR`；
  输入类错误带一个可复制的 `hint`。顶层 catch 把任何东西都变成 `AppError`。
- **配置优先级**：CLI > ENV > 默认值。
- **可注入的传输层**：`setFetch()` 让测试不连网、不鉴权也能跑。

## 3. 跟着代码走一遍

我们跟着 `node bin/mini-cli.js weather search --keyword beijing` 这次请求，**从上往下**穿过每一层。
每步给出 `文件:行` + 片段 + 为什么。

### 3.1 入口：把异常收敛成"一种失败方式"

`bin/mini-cli.js:10-17` —— 入口极短，只做一件事：跑 `runCli()`，并给它套一个**顶层 catch**。

```js
runCli().catch((error) => {
  const appError = toAppError(error);
  if (!isJsonMode()) {
    console.error(`Error: ${appError.message}`);
    if (appError.hint) console.error(`Hint: ${appError.hint}`);
  }
  process.exitCode = 1;
});
```

为什么这么写：不管底层抛的是什么牛鬼蛇神，`toAppError`（见 3.7）都会把它变成统一的 `AppError`。
text 模式在这里打印 `Error:`/`Hint:`；JSON 模式**不在这里打印**——因为 JSON 信封已经在 handler 里发出去了（见 3.4）。
无论哪种，失败就是 `exitCode = 1`。这就是"只有一种失败方式"。

### 3.2 路由层：认全局 flag、建树、走到叶子

`src/cli/index.js:72-95` —— `runCli` 是整条流水线的调度器。

```js
async function runCli(argv = process.argv.slice(2)) {
  const jsonMode = argv.includes("-j") || argv.includes("--json");
  setJsonMode(jsonMode);
  setConfig({ jsonMode });
  const rest = argv.filter((a) => a !== "-j" && a !== "--json");

  const program = createCommand("mini-cli");
  registerWeatherCommands(program);
  // ...走命令树，消费掉 weather、search 两段路径，找到叶子命令
```

它先把全局 flag `-j/--json` 认出来并**从 argv 里剥掉**（`src/cli/index.js:74-77`），
剩下的 `rest` 才是命令路径。然后 `registerWeatherCommands(program)` 把命令树搭好（见 3.3）。

接着是那段"走到叶子"的核心逻辑（`src/cli/index.js:83-94`）：

```js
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
```

为什么这么写：`while` 沿着 `weather → search` 一段段往下走。如果停在一个"有子命令但没有 action"的父节点
（比如只敲 `weather`），就打印帮助并**正常返回**（`exit 0`）——这就落实了"父命令裸跑打印帮助"这条铁律。
只有走到真正的叶子命令，才 `parseOpts` 解析 `--flags` 再执行它的 `action`。

> 那个 `createCommand`（`src/cli/index.js:16-56`）是一个 ~40 行的迷你 Commander 替身，
> 用来在零依赖前提下模拟 `.command().option().action()`。它是脚手架，不是重点，扫一眼即可。

### 3.3 命令层：只声明选项，零逻辑

`src/cli/commands/weather/index.js:8-24` —— 注意这一层**没有任何业务逻辑**。

```js
function registerWeatherCommands(program) {
  const weather = program.command("weather").description("Weather lookup commands");
  weather.action(() => weather.outputHelp());          // 父命令裸跑 → 帮助

  const search = weather.command("search").description("Search cities by keyword");
  search
    .option("--keyword <keyword>", "City keyword to search")
    .option("--page <n>", "Page number", (v) => Number(v), 1)
    .option("--page-size <n>", "Page size", (v) => Number(v), 20)
    .action((opts) =>
      handleWeatherSearch({ keyword: opts.keyword, page: opts.page, pageSize: opts.pageSize }),
    );
}
```

为什么这么写：命令层的唯一职责是**声明"这条命令长什么样"**——有哪些 `--flags`、默认值是什么、
路由到哪个 handler。它自己**不校验、不请求、不渲染**。所有选项都是 `--flags`（没有位置参数），
这样 200 条命令的参数风格才能整齐划一。真正干活的 `handleWeatherSearch` 在下一层。

### 3.4 处理层：校验 → 调 api → 组装输出

`src/cli/handlers/weather/search.js:11-21` —— 第一件事就是**在边界上校验输入**。

```js
async function handleWeatherSearch(options) {
  const startMs = Date.now();
  if (!options.keyword || options.keyword.trim() === "") {
    const error = new AppError("Missing --keyword", {
      code: "WEATHER_INPUT_ERROR",
      hint: "Provide a city keyword, e.g. mini-cli weather search --keyword beijing",
    });
    outputResult("error", null, error, contextWithTime(startMs));
    throw error;
  }
```

这正是第 0 节你看到的那条错误的产地。注意它做了两件事：`outputResult(...)`（JSON 模式吐信封）
**和** `throw error`（让 3.1 的顶层 catch 兜住、设 exit code）。code 是 `WEATHER_INPUT_ERROR`，还带 `hint`。

校验通过后（`src/cli/handlers/weather/search.js:23-44`）：

```js
const result = await api.weather.searchCities({
  keyword: options.keyword, pageNo: options.page, pageSize: options.pageSize,
});

outputResult(
  "success",
  { rows: result.rows, total: result.total, page: result.pageNo, page_size: result.pageSize },
  null,
  contextWithTime(startMs, "Weather API"),
);

if (isJsonMode()) return;                          // JSON 模式：信封已发，收工

renderPagedTable(
  "Cities", ["Name", "Country", "Temp(°C)"],
  result.rows.map((r) => [r.name, r.country, r.tempC]),
  { total: result.total, page: result.pageNo, size: result.pageSize },
);
```

为什么这么写——这段是"双模输出契约"的核心：

- **不管什么模式，都先调 `outputResult(...)`**。在 JSON 模式下它吐出信封；在 text 模式下它是 no-op（见 3.6）。
- 然后 `if (isJsonMode()) return;`——JSON 模式到此结束，**绝不**再打印表格（否则信封就不是"单行可解析"了）。
- 只有 text 模式才走到 `renderPagedTable`（见 3.8）。

还要注意 handler **只是调用** `api.weather.searchCities`——它**不知道**也**不关心** URL 怎么拼、请求怎么发。
它拿到的 `result.rows[i].name / .tempC` 已经是干净的小驼峰字段了。这就是"处理层不碰 HTTP、只看干净模型"。

### 3.5 域层入口：懒加载 + 只从 barrel 进

handler 里的 `require("../../../api")` 拿到的是 `src/api/index.js:30-32` 导出的对象：

```js
module.exports = {
  weather: makeLazyNamespace(() => require("./weather")),
};
```

`makeLazyNamespace`（`src/api/index.js:6-28`）用一个 `Proxy`，在**第一次访问** `api.weather` 时才
`require("./weather")` 把这个域的模块图加载进来。

```js
function makeLazyNamespace(loader) {
  let loaded = false;
  const target = {};
  const ensure = () => { if (!loaded) { Object.assign(target, loader()); loaded = true; } return target; };
  return new Proxy(target, { get(_t, p, r) { ensure(); return Reflect.get(target, p, r); }, /* set... */ });
}
```

为什么这么写：一个真实 CLI 可能有几百个域，**启动时不该把每个域的模块图都加载一遍**。
懒加载让 `weather search` 只付出 weather 这一个域的加载成本。

而 `require("./weather")` 命中的是域的 **barrel** `src/api/weather/index.js:6-8`：

```js
const { searchCities } = require("./api");
module.exports = { searchCities };
```

为什么这么写：barrel 定义了这个域**对外暴露的公共 API 面**。上层只从这里进，
**永远不许**直接 `require("../../../api/weather/parsers")` 之类地伸进域内部。域内部怎么拆文件是它自己的事。

### 3.6 域层·client：只拼 URL 和 header

`src/api/weather/api.js:9-17` —— 域层真正的入口函数，它**编排** client + http + parsers 三步：

```js
async function searchCities(options) {
  const url = buildWeatherUrl(
    "v1/cities/search",
    { keyword: options.keyword, pageNo: options.pageNo, pageSize: options.pageSize },
    options.baseUrl,
  );
  const raw = await httpGetJson(url, { headers: buildWeatherHeaders() });
  return parseCityPage(url, raw);
}
```

第一步 `buildWeatherUrl` 来自 `src/api/weather/client.js:15-21`，client 层**只干拼装**，不发请求、不解析：

```js
function buildWeatherUrl(path, query, baseUrl) {
  const url = new URL(path, `${resolveWeatherBaseUrl(baseUrl)}/`);
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v != null && String(v).trim() !== "") url.searchParams.set(k, String(v));
  }
  return url.toString();
}
```

而 `resolveWeatherBaseUrl`（`src/api/weather/client.js:7-13`）就是**配置优先级**铁律的落地：
`baseUrl`（CLI 传入）> `process.env.WEATHER_BASE_URL`（ENV）> 常量 `BASE_URL`（默认）。

### 3.7 域层·http：唯一的传输咽喉 + 注入点

`src/api/weather/api.js` 第 15 行的 `httpGetJson` 来自 `src/utils/http.js`。这是**整个 CLI 唯一发 HTTP 的地方**。

`src/utils/http.js:9-16` 是让离线测试成为可能的关键——**可注入的 fetch**：

```js
let fetchImpl = globalThis.fetch;
function setFetch(fn) {          // 测试的接缝：换掉传输层而不动任何调用点
  const prev = fetchImpl;
  fetchImpl = fn;
  return prev;
}
```

`src/utils/http.js:38-58` 还演示了另一条工程经验——**先守卫再拆包**：

```js
const text = await response.text();
let parsed;
try { parsed = JSON.parse(text); }
catch {
  throw new HttpError(`Expected JSON from ${url} but got non-JSON`, {
    endpoint: url, statusCode: response.status, details: { preview: text.slice(0, 120) },
  });
}
if (!response.ok) {
  throw new HttpError(`HTTP ${response.status} from ${url}`, { endpoint: url, statusCode: response.status, code: response.status, details: parsed });
}
```

为什么这么写：真实世界里一个失效的登录会返回 HTML 而不是 JSON。如果直接 `res.json()` 就会抛一个天书异常。
这里主动 catch 并给出 `preview`，报错时你一眼就知道"哦是被重定向到登录页了"。

### 3.8 域层·parsers：在边界上校验 + 归一化

`raw`（原始上游 JSON）交给 `src/api/weather/parsers.js:9-28`。这是**验证边界**——本节最重要的一段。

```js
function parseCityPage(endpoint, payload) {
  const envelope = parseOrThrow(CityEnvelopeSchema, payload, { endpoint, code: "WEATHER_SCHEMA_ERROR" });
  const page = parseOrThrow(CityPageSchema, envelope.data, { endpoint, code: "WEATHER_SCHEMA_ERROR" });
  return {
    pageNo: page.pageNo ?? 1,
    pageSize: page.pageSize ?? 20,
    total: page.total ?? page.rows.length,
    rows: page.rows.map((row) => ({
      // 在边界上归一化上游的大小写漂移（Name/name、Temp_C/tempC）
      name: row.name ?? row.Name ?? "",
      country: row.country ?? row.Country ?? "",
      tempC: row.tempC ?? row.Temp_C ?? null,
    })),
  };
}
```

为什么这么写——这一层是整套架构的"净化器"：

1. **先校验**：`parseOrThrow` 拿 `types.js` 里的 schema 去卡原始数据。字段缺了、类型错了，
   就抛一个带 code `WEATHER_SCHEMA_ERROR` 的结构化错误（校验器实现见 `src/utils/schema.js:10-30`）。
2. **再归一化**：上游可能今天返回 `Name`、明天返回 `name`，`Temp_C` 还是 `tempC`——这些脏活**只在这里做一次**。
   出了这个函数，`rows[i]` 保证是干净的 `{ name, country, tempC }`。

`types.js`（`src/api/weather/types.js:7-16`）存放 schema 规格和抽象数据模型：

```js
const CityEnvelopeSchema = { data: { type: "object" } };
const CityPageSchema = {
  pageNo: { type: "number", optional: true }, pageSize: { type: "number", optional: true },
  total: { type: "number", optional: true }, rows: { type: "array" },
};
```

这就是"validate at the boundary"的全部意义：**脏数据止于 parsers，上面所有层都活在干净世界里。**
你的 200 个 handler 再也不用各写各的 `row.name || row.Name`。

### 3.9 底层基建：output / error / config / presenter

数据回到 handler 后，最后一步是输出。`src/utils/output.js:18-27` 定义了**唯一的机器可读信封**：

```js
function outputResult(status, data, error, context) {
  if (!jsonMode) return;                     // text 模式交给 presenter，不在这里打印
  const envelope = {
    status,
    data: data === undefined ? null : data,
    error: error == null ? null : toErrorPayload(error, context ?? {}),
    context: context ?? {},
  };
  process.stdout.write(`${JSON.stringify(envelope)}\n`);
}
```

结构化错误来自 `src/utils/error.js`：`AppError`/`HttpError` 类（`src/utils/error.js:6-24`）带 `code`/`hint`/`endpoint`，
`toAppError`（`src/utils/error.js:27-31`）保证顶层 catch 永不丢上下文，
`toErrorPayload`（`src/utils/error.js:34-43`）把它压成信封里的 `error` 字段。

text 模式则走 `src/presenters/index.js:5-19` 的 `renderPagedTable`——**纯渲染，无副作用、无逻辑**，
它只负责把二维数组对齐成表格打印出来。

至此，一次请求完整地从 argv 走到了屏幕，且每一层都只干了自己那一件事。

## 4. 亲眼看到它工作

把第 3 节讲的机制和第 0 节的**真实输出**对上号。

**现象一：同一个错误的双模输出。** 跑 `node bin/mini-cli.js weather search`（text 模式）打印：

```
Error: Missing --keyword
Hint: Provide a city keyword, e.g. mini-cli weather search --keyword beijing
```

这两行是 `bin/mini-cli.js:12-14` 的顶层 catch 打的（3.1）。而错误本体、code、hint 是
`src/cli/handlers/weather/search.js:15-18` 造出来的（3.4）。

换 `-j` 再跑，同一个错误变成一行信封：

```
{"status":"error","data":null,"error":{"message":"Missing --keyword","code":"WEATHER_INPUT_ERROR","hint":"..."},"context":{"execution_time_ms":0,"timestamp":"2026-08-21T06:48:58.830Z"}}
```

← 这行信封是 `src/utils/output.js:26` 的 `process.stdout.write` 吐的（3.9）。
`context` 里的 `execution_time_ms` / `timestamp` 来自 `contextWithTime`（`src/utils/output.js:30-37`）。
**同一份逻辑，两种受众**——这就是"一种输出契约"。

**现象二：归一化真的发生了。** 跑 `npm test`：

```
✔ searchCities normalizes case-drifted fields (1.9ms)
✔ handler rejects empty keyword with a hinted input error (0.8ms)
✔ schema error surfaces on drifted envelope (0.18ms)
ℹ tests 3   ℹ pass 3   ℹ fail 0
```

- 第 1 个用例（`test/weather.test.js:30-38`）喂进去的是 `{ Name: "Beijing", ..., Temp_C: 21 }`（大写、下划线），
  断言拿回来的是 `page.rows[0].name === "Beijing"`、`tempC === 21`——这就是 3.8 那几行 `row.name ?? row.Name` 在干活。
- 而且这个测试**没连任何网络**：`test/weather.test.js:32` 的 `setFetch(async () => fakeCityEnvelope())`
  把传输层换成了假的（3.7 的注入点）。
- 第 3 个用例（`test/weather.test.js:52-62`）喂了个 `data: {}`（缺 `rows`），断言拿到 `code === "WEATHER_SCHEMA_ERROR"`
  ——这就是 3.8 边界校验在挡脏数据。

## 5. 动手实验（改一行看变化）

> 建议先把当前状态记住，实验后改回去。这些都是"改一处 → 预测 → 验证"。

### 实验 A：注入假 fetch，让表格真的渲染出来

第 0 节我们只看到了报错，因为没连真实 API。现在借测试的注入点让**成功路径**跑起来。
新建一个临时脚本（不改仓库文件），比如 `/tmp/try-render.js`：

```js
const { setFetch } = require("/Users/bytedance/Projects/mini-agents/projects/mini-layered-cli/src/utils/http");
const { setJsonMode } = require("/Users/bytedance/Projects/mini-agents/projects/mini-layered-cli/src/utils/output");
const { handleWeatherSearch } = require("/Users/bytedance/Projects/mini-agents/projects/mini-layered-cli/src/cli/handlers/weather");
setJsonMode(false);
setFetch(async () => ({ ok: true, status: 200, text: async () =>
  JSON.stringify({ code: 0, data: { pageNo: 1, pageSize: 20, total: 2,
    rows: [{ Name: "Beijing", country: "CN", Temp_C: 21 }, { name: "Tokyo", Country: "JP", tempC: 18 }] } }) }));
handleWeatherSearch({ keyword: "b", page: 1, pageSize: 20 });
```

跑 `node /tmp/try-render.js`。**预测**：`renderPagedTable`（3.8/3.9）会打印一张对齐的 `Cities` 表，
两行城市，末尾一行 `Page 1 · 2/2 rows · size 20`。注意上游那两行**故意大小写混乱**，但表格里全是干净字段——
归一化在 parsers 层就抹平了。改 `setJsonMode(true)` 再跑，预测：不再有表格，只剩一行 `status:"success"` 信封。

### 实验 B：加一个已经声明好的 `--page`，看它一路穿到信封

`--page` 其实已经注册了（`src/cli/commands/weather/index.js:15`），默认值 1。用实验 A 的脚本，把调用改成
`handleWeatherSearch({ keyword: "b", page: 3, pageSize: 5 })` 并开 `setJsonMode(true)`。
**预测**：信封的 `data.page` 变成 3、`page_size` 变成 5（来自 `src/cli/handlers/weather/search.js:31-33`
把 `result.pageNo/pageSize` 映射进 `data`）。这说明选项从命令层一路无损地穿到了输出契约里。
想加真·新选项（比如 `--sort <field>`）？照着 `.option(...)` 加一行，再在 handler 里透传即可——**命令层永远只声明，不实现**。

### 实验 C：把归一化器改坏，看边界校验/归一化的作用

打开 `src/api/weather/parsers.js:24`，把
`name: row.name ?? row.Name ?? "",`
改成
`name: row.name ?? "",`（去掉对大写 `Name` 的兜底）。

跑 `npm test`。**预测**：第一个用例 `searchCities normalizes case-drifted fields` 会**失败**——
因为上游给的是 `Name: "Beijing"`，现在 `name` 归一化成了 `""`，断言 `rows[0].name === "Beijing"` 不成立。
这直观说明：归一化一旦缺失，脏数据就会漏到上层。**改回去。**

再做一个：把 `src/api/weather/types.js:15` 的 `rows: { type: "array" }` 改成
`rows: { type: "array", optional: true }`。用实验 A 的脚本但让 fetch 返回 `data: {}`（没有 rows）。
**预测**：原本会抛 `WEATHER_SCHEMA_ERROR`（`test/weather.test.js:52-62` 那个用例正是在验这个），
现在 schema 放行了，代码会往下走到 `page.rows.map(...)` 然后因 `rows` 是 `undefined` 崩掉。
这说明 schema 就是那道**在边界上拦截脏数据**的闸门，缺了它错误就从"清晰的 SCHEMA 错误"退化成"深处的 TypeError"。**改回去。**

## 6. 自检小测

<details><summary>Q1：为什么"发 HTTP"这件事被限制在 <code>api.js</code>（经由 <code>utils/http.js</code>）一个地方？如果某个 handler 图省事直接 <code>fetch</code> 会破坏什么？</summary>

A：单一咽喉带来三个好处：① 超时、错误整形、"非 JSON 就报清楚"等策略只写一份（`src/utils/http.js:18-59`）；
② 有唯一注入点 `setFetch`（`src/utils/http.js:12-16`），测试才能整体离线；③ 分层不被击穿。
handler 直接 fetch 会绕过归一化和统一错误整形，还会让离线测试失效——正是第 1 节说的腐化的起点。</details>

<details><summary>Q2：<code>outputResult</code> 在 text 模式下直接 <code>return</code> 什么都不干（<code>src/utils/output.js:19</code>），那 text 模式的输出到底是谁打印的？</summary>

A：成功时由 `presenters` 的 `renderPagedTable` 打印表格（handler 在 `isJsonMode()` 为假时才调它，
`src/cli/handlers/weather/search.js:37-44`）；失败时由 `bin/mini-cli.js:12-14` 的顶层 catch 打印 `Error:`/`Hint:`。
`outputResult` 只在 JSON 模式吐信封。这样"给机器看"和"给人看"两条路径互不干扰。</details>

<details><summary>Q3：上游今天把字段从 <code>tempC</code> 改成了 <code>temp_c</code>，你要改几个文件、改哪里？</summary>

A：只改一个地方：`src/api/weather/parsers.js:26` 那行归一化，加上 `?? row.temp_c` 兜底。
handler、presenter、命令层完全不用动——因为它们只认归一化之后的 `tempC`。这正是"边界归一化"省下的维护成本。</details>

<details><summary>Q4：只敲 <code>node bin/mini-cli.js weather</code>（不带子命令）为什么是 exit 0 打印帮助，而 <code>weather search</code>（缺 keyword）是 exit 1？</summary>

A：`weather` 是"有子命令但自己没 action 的父节点"，`src/cli/index.js:89-92` 命中后 `outputHelp()` 并 `return`（正常结束）。
`weather search` 是叶子命令，会执行 handler，handler 在 `src/cli/handlers/weather/search.js:14` 校验到空 keyword，
抛 `WEATHER_INPUT_ERROR`，被顶层 catch 设成 `exitCode = 1`。前者是"你没说要干嘛"，后者是"你要干但参数不对"。</details>

<details><summary>Q5：<code>makeLazyNamespace</code>（<code>src/api/index.js:6-28</code>）解决的是什么规模问题？对只有一个域的本 MVP 有必要吗？</summary>

A：它解决的是"域可能有几百个"时的启动开销——只在 `api.weather` 被访问时才加载 weather 的模块图，其余域不付加载成本。
对只有一个域的 MVP 它确实"没必要"，放在这里是为了**演示真实 CLI 的模式**：让上层通过统一的 `api.<domain>` 面访问，
底层可以随时替换成懒加载而调用方无感。</details>

## 7. 回到真实项目

**本教程对应的文件**（就是你刚走过的那条链路，接上 README 的映射表）：

| 层 | 本 mini 的文件 |
| --- | --- |
| 入口 + 顶层 catch | `bin/mini-cli.js` |
| 路由 runner（+ Commander 替身） | `src/cli/index.js` |
| 懒加载 api barrel | `src/api/index.js`（`makeLazyNamespace`） |
| 命令层（只声明选项） | `src/cli/commands/weather/index.js` |
| 处理层（校验/调用/输出） | `src/cli/handlers/weather/search.js` |
| 域层（schema→client→request→parse） | `src/api/weather/{types,client,api,parsers,index}.js` |
| 共享基建 | `src/utils/{http,schema,output,error,config}.js` |
| 纯渲染 | `src/presenters/index.js` |
| 离线测试（注入 fetch） | `test/weather.test.js` |

**真实项目在此之上还加了什么**（就是 README 的"刻意省略项"）——骨架不变，工程加固：

- 一层 `services/<domain>`，专门做**跨 API 编排**（handler 依旧不碰 HTTP，只调 service）。
- 一层 `auth/*`：SSO / PAT / JWT、401 自动刷新。
- 一个复用同一棵命令树的 **MCP server**（把 CLI 能力也暴露给模型——这正是 `mini-mcp` 那篇的主题）。
- 真正的 schema 校验（如 Zod）取代本篇手搓的 `parseOrThrow`。
- 代理 / 重试 / HTTP2 传输层，按域的约定文档，以及独立的 build/validate 开发 CLI。

**一句话收束**：这些都是"加固"，承重的那根梁始终是——**严格的向下单向分层**。理解了它，
你再去读任何一个有几百条命令的大型 CLI，都能一眼认出"这是命令层、这是 handler、这是域、这是 utils"，
并立刻知道一个新功能该往哪一层放。

**推荐的下一篇**：你已经走到学习路径的第 6 篇（最后一篇）。可以回头对照
[`mini-mcp`](../mini-mcp/TUTORIAL.md)——同一棵命令树如何被 MCP 协议暴露给模型；
或回到[学习总纲](../../docs/README.md)看这套 mini 如何拼成完整的 agent 心智模型。
