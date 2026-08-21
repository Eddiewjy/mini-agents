# mini-mcp — Model Context Protocol 的微型可运行复刻（约 480 行，零依赖）

一个约 480 行、**零第三方依赖**、可**完全离线运行**的微型复刻，蒸馏自
[Model Context Protocol](https://modelcontextprotocol.io)（参考实现
[modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk)）。
只用 Python 标准库（`json` / `subprocess` / `sys`），不装真实的 `mcp` 包，不联网。

MCP 首先是**协议**而非框架，所以这份复刻把焦点钉在**线协议**本身：JSON-RPC 2.0
消息 + stdio 传输 + `initialize` 能力协商 + 三个服务端原语。

> 📖 想从 0 学？读 [手把手教程 `TUTORIAL.md`](./TUTORIAL.md)（本 README 是参考手册）。

## 运行

```bash
# 从本项目目录运行：真实 stdio 端到端往返，逐帧打印 JSON-RPC
python3 -m mini_mcp.demo
```

demo 会 `subprocess` 拉起示例 server，做完 `initialize` 握手与能力协商，然后
依次 list/call 一个工具、读一个资源、取一个 prompt，并把**两个方向的原始
JSON-RPC 帧**都打印出来。退出码 0。

## 核心心智模型（这东西到底是什么）

MCP = **一条线上的 JSON-RPC 2.0**。host 拉起 server 子进程，双方只通过
server 的 stdin/stdout 用「一行一个 JSON」互发消息：

```
        ┌──────────────── host (你的 App / LLM 运行时) ────────────────┐
        │                                                              │
        │   Client  ──(1) json.dumps(request)+"\n" 写入 server.stdin──▶ │
        │           ◀─(2) 从 server.stdout readline() 读 response ─────  │
        └──────────────────────────┬───────────────────────────────────┘
                                    │  stdio transport
                                    │  (newline-delimited JSON-RPC 2.0)
                     ┌──────────────▼───────────────┐
                     │            Server            │
                     │  read stdin → dispatch → write stdout
                     │                              │
                     │   三个原语（按"谁控制"划分）：  │
                     │   • tools      模型控制  tools/list · tools/call
                     │   • resources  应用控制  resources/list · resources/read
                     │   • prompts    用户控制  prompts/list · prompts/get
                     └──────────────────────────────┘
```

每帧就是一个 JSON-RPC 对象：

```
request   {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{...}}
response  {"jsonrpc":"2.0","id":3,"result":{...}}
error     {"jsonrpc":"2.0","id":8,"error":{"code":-32602,"message":"..."}}
```

`initialize` 时双方交换 `protocolVersion` 与 `capabilities`——server 只在其
`capabilities` 里列出自己**支持的原语组**，这就是**能力协商**。

## mini 文件 → 真实源码映射

| mini 文件 | 真实源码 | 复刻了什么 |
|---|---|---|
| `mini_mcp/protocol.py` | `mcp/types.py` + `mcp/client/stdio`、`mcp/server/stdio` | JSON-RPC 2.0 请求/响应/错误的消息形状；stdio「一行一个 JSON」的读写与 flush 契约 |
| `mini_mcp/server.py` | `mcp/server/lowlevel/server.py` | 注册 tools/resources/prompts、`ServerCapabilities` 组装、方法路由与 serve 循环 |
| `mini_mcp/client.py` | `mcp/client/stdio` + `mcp/client/session.py::ClientSession` | 拉起 server 子进程、`initialize` 握手、`list_*/call_tool/read_resource/get_prompt` 封装 |
| `mini_mcp/example_server.py` | SDK `examples/` 里的示例 server | 2 个工具 + 1 个资源 + 1 个 prompt 的注册示例 |
| `mini_mcp/demo.py` | SDK client 示例 / `mcp dev` | 端到端 stdio 往返，逐帧展示线协议 |

## 可以观察到的忠实行为

1. **真实的 stdio 传输**：client 用 `subprocess.Popen` 拉起 server，帧是
   `json.dumps(msg)+"\n"` 写进 stdin、`readline()` 从 stdout 读出——与真实
   MCP stdio transport 完全同构；关 stdin 发 EOF，server 循环随之干净退出。
2. **JSON-RPC 2.0 语义**：每个请求带自增 `id`，响应按 `id` 关联；成功走
   `result`、失败走 `error`（含标准错误码，如未知工具 `-32602`）。
3. **initialize 能力协商**：demo 打印 `_negotiated`，可见 client 请求的版本、
   server 同意的版本，以及 server 在 `capabilities` 里声明支持哪些原语组。
4. **三原语的"控制轴"**：tools（模型控制、可调用）、resources（应用控制、按
   URI 读）、prompts（用户控制、带参模板）各有 list + 取用两个方法。
5. **工具错误的两种通道**：工具**内部抛异常**→ 返回 `isError:true` 的正常
   result；**方法/参数非法**→ 返回 JSON-RPC `error` 帧。传输永不因 handler 崩溃而中断。

## 刻意省略（真实 MCP 有、这里为清晰而砍掉）

- **其它 transport**：SSE / Streamable HTTP。只保留最能讲清协议的 stdio。
- **notifications**（无 `id` 的单向消息）与 `*/list_changed`、`resources/subscribe` 订阅更新。
- **sampling**（server 反向请求 host 调用 LLM）与 **roots**（host 向 server 暴露文件根）。
- **鉴权 / OAuth、进度与取消、分页 cursor、日志与 tracing**：纯工程加固。
- **pydantic 类型校验、anyio 异步与并发**：这里用阻塞文件对象 + 顺序处理，逻辑等价、更易读。

以上都属于工程加固或扩展能力；砍掉它们后，`initialize` 握手 + 三原语 + JSON-RPC/stdio
这条**承重主链路**依然与真实 MCP 完全一致，一条命令即可离线端到端看到全过程。

## 接真实 MCP（如适用）

把 `Client(command=[...])` 指向任何真实的 MCP stdio server 命令即可尝试互通
（消息形状一致，仅 `protocolVersion` 字符串需对齐真实的日期版本，如
`"2024-11-05"`）；反之，本项目的 server 也可被真实 host 以 stdio 方式拉起。
生产环境请直接使用官方 [`mcp`](https://github.com/modelcontextprotocol/python-sdk) SDK。
