# 教程：mini-mcp — 用一条 stdio 上的 JSON-RPC 2.0，把工具/数据标准化地暴露给模型

> 前置：读过 mini-hermes 教程（了解"工具注册与调用"是什么样子）会更顺；不强制。
> 你只需要知道：agent 想调用外部能力（算一道数、读一段数据）。
> 预计 25 分钟。全程离线，无需 API key，零第三方依赖。

## 0. 30 秒跑起来

```bash
cd /Users/bytedance/Projects/mini-agents/projects/mini-mcp
python3 -m mini_mcp.demo
```

你会看到一串带箭头的日志。留意开头这两行——它们就是本教程要拆解的**线协议（wire protocol）**：

```
1) initialize (handshake + capability negotiation)
  -> [client -> server] {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "mini-2024-11-05", "capabilities": {}, "clientInfo": {"name": "mini-mcp-host", "version": "0.1.0"}}}
  <- [server -> client] {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "mini-2024-11-05", "capabilities": {"tools": {}, "resources": {}, "prompts": {}}, "serverInfo": {"name": "mini-mcp-example", "version": "0.1.0"}, "_negotiated": {"clientRequested": "mini-2024-11-05", "agreed": "mini-2024-11-05"}}}
```

以及调用一个工具时，真实往返的两帧：

```
2) tools/list + tools/call (model-controlled)
  -> [client -> server] {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "add", "arguments": {"a": 2, "b": 40}}}
  <- [server -> client] {"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "42"}], "isError": false}}
```

`->` 是 client 写进 server 的 stdin 的一行 JSON；`<-` 是从 server 的 stdout 读回来的一行 JSON。**整个 MCP，本质就是这些一来一回的 JSON 行。** 这就是我们要拆的东西。

## 1. 从一个问题出发

假设你在做一个 LLM 运行时（host）。模型想"加两个数"、"读一份会议记录"。这些能力的实现，可能是：

- 别人写的、用 **Go / Rust / TypeScript** 的进程；
- 一个你不想（也不该）把源码 import 进自己进程的第三方服务；
- 一个明天可能换实现、但**接口不能变**的东西。

如果每接一个能力就写一套私有的调用约定，你会得到 N×M 个适配器：N 个 host × M 个工具提供方，谁都不通用。这正是集成领域的老问题——**没有标准协议，生态就长不起来**。

MCP（Model Context Protocol）的回答是：**定一个协议，不定框架。** 只要双方都说这套"线上的话"，host 用什么语言、server 用什么语言、跑在同一台机器还是另一个进程，都无所谓。于是问题变成三个很具体的子问题：

1. **消息长什么样？** —— 用 JSON-RPC 2.0（请求/响应/错误的固定形状）。
2. **消息怎么跨进程传？** —— stdio 传输：一行一个 JSON，写进对方的 stdin、从对方的 stdout 读。
3. **一开始怎么对齐？暴露哪些东西？** —— `initialize` 握手 + 能力协商，然后暴露三个原语：tools / resources / prompts。

本项目（约 480 行、零依赖）把这三件事**原样**复刻出来，砍掉了所有工程加固，好让你一眼看穿协议本身。

## 2. 核心思路（先讲人话）

把 MCP 想成两个进程之间的一条**电话线**。host（你的 App / 模型运行时）拨号拉起 server 子进程，之后双方只通过这条线说话，说的都是"一行一个 JSON 对象"：

```
   ┌──────────── host 进程（client） ────────────┐
   │                                              │
   │   写:  json.dumps(req) + "\n"  ───────────▶  │ server.stdin
   │   读:  readline() 解析 JSON    ◀───────────   │ server.stdout
   └───────────────────┬──────────────────────────┘
                       │  stdio transport
                       │  newline-delimited JSON-RPC 2.0
          ┌────────────▼─────────────┐
          │          server          │
          │  read stdin → dispatch → write stdout
          │                          │
          │  三个原语（按"谁控制"分）：│
          │   • tools      模型控制   tools/list · tools/call
          │   • resources  应用控制   resources/list · resources/read
          │   • prompts    用户控制   prompts/list · prompts/get
          └──────────────────────────┘
```

两个正交的点：

- **消息形状**（JSON-RPC 2.0）：每个请求带一个自增 `id`，响应用同一个 `id` 关联回去；成功走 `result`，失败走 `error`（带标准错误码）。
- **传输**（stdio）：不需要 HTTP、不需要端口，就用子进程的标准输入输出。一行就是一帧。

而"暴露什么"分成三个原语，划分维度是**谁在控制这次调用**：

| 原语 | 谁控制 | 典型用途 | 方法对 |
|---|---|---|---|
| tools | **模型** | LLM 自己决定调用的函数 | `tools/list` · `tools/call` |
| resources | **应用** | App 决定摆出来、按 URI 读的数据 | `resources/list` · `resources/read` |
| prompts | **用户** | 用户从菜单里选的、带参模板 | `prompts/list` · `prompts/get` |

记住这张图，下面就顺着一次真实调用走一遍代码。

## 3. 跟着代码走一遍

我们按**执行顺序**走主链路：host 拉起 server → `initialize` 协商 → `tools/list` → `tools/call` 被 server 分发 → 底层的帧读写。每步给出 `file:line` 和"为什么"。

### 3.1 host 把 server 当子进程拉起（stdio 传输的起点）

`mini_mcp/client.py:50` 的 `start()`：

```python
self._proc = subprocess.Popen(
    self.command,
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=sys.stderr,
    text=True,
    bufsize=1,
)
```

**为什么是 stdio？** 因为它是所有语言、所有平台都自带的进程间通道——不用起 HTTP server、不用挑端口、不用鉴权。host 只要能 `Popen` 一个命令，就能和任何 MCP server 通话。注意三个细节：`text=True` 让管道收发的是 `str`（省得自己编解码）；`bufsize=1` 是行缓冲，让帧尽快刷出去；`stderr=sys.stderr` 把 server 的日志**引到 stderr**——因为 **stdout 是神圣的 JSON-RPC 通道**，任何往 stdout 打印的非协议内容都会污染帧、破坏协议（server 侧的注释 `server.py:206` 也强调"日志必须走 stderr"）。

demo 里拉起的命令见 `mini_mcp/demo.py:32`：`[sys.executable, "-m", "mini_mcp.example_server"]`。而 `example_server.py:88-89` 的 `if __name__ == "__main__": build_server().serve()` 就是那个"被拉起后变成 stdio server"的入口。

### 3.2 initialize 握手 + 能力协商

拉起后第一件事一定是 `initialize`。client 侧 `mini_mcp/client.py:101`：

```python
def initialize(self) -> dict:
    result = self._call("initialize", {
        "protocolVersion": PROTOCOL_VERSION,
        "capabilities": {},   # 真实 host 会在这里声明 sampling / roots
        "clientInfo": {"name": self.client_name, "version": "0.1.0"},
    })
    self.server_capabilities = result.get("capabilities", {})
    self.server_info = result.get("serverInfo", {})
    return result
```

client 把自己支持的 `protocolVersion` 报过去。server 侧在 `mini_mcp/server.py:139` 处理：

```python
def _on_initialize(self, params: dict) -> dict:
    client_version = (params or {}).get("protocolVersion")
    return {
        "protocolVersion": PROTOCOL_VERSION,
        "capabilities": self.capabilities(),
        "serverInfo": {"name": self.name, "version": self.version},
        "_negotiated": {"clientRequested": client_version, "agreed": PROTOCOL_VERSION},
    }
```

**为什么要握手？** 因为双方是独立进程、独立实现，得先对齐"说哪个版本的协议"、"你到底能提供什么"。这里的 `capabilities()`（`server.py:122`）就是**能力协商**的核心：

```python
def capabilities(self) -> dict:
    caps: dict = {}
    if self._tools:
        caps["tools"] = {}
    if self._resources:
        caps["resources"] = {}
    if self._prompts:
        caps["prompts"] = {}
    return caps
```

**某个 key 出现 = "我能服务这一组原语"。** client 收到后存进 `self.server_capabilities`，之后才知道该不该去 `tools/list`。真实 MCP 会在每个 key 下再嵌 `listChanged` / `subscribe` 等子开关，这里为清晰省掉了，但协商的**形状**一模一样。

### 3.3 tools/list — 先问"你有哪些工具"

`mini_mcp/client.py:112` 的 `list_tools()` 只是一个薄封装：`self._call("tools/list").get("tools", [])`。server 侧 `server.py:151`：

```python
def _on_tools_list(self, params: dict) -> dict:
    return {"tools": [t.definition() for t in self._tools.values()]}
```

每个工具的线上形状由 `Tool.definition()`（`server.py:50`）给出，注意 `inputSchema` 是 **camelCase**（线协议约定），而 Python 侧字段叫 `input_schema`：

```python
return {
    "name": self.name,
    "description": self.description,
    "inputSchema": self.input_schema,
}
```

`inputSchema` 是一段 JSON-Schema，告诉模型"这个工具要什么参数"——模型据此生成合法的 `arguments`。

### 3.4 tools/call — server 的方法分发器

调用工具时，client 走 `client.py:115`：`self._call("tools/call", {"name": name, "arguments": arguments or {}})`。请求到达 server 后，先经过**方法表分发**。方法表在 `server.py:101` 定义：

```python
self._methods: dict[str, Callable[[dict], Any]] = {
    "initialize": self._on_initialize,
    "tools/list": self._on_tools_list,
    "tools/call": self._on_tools_call,
    "resources/list": self._on_resources_list,
    "resources/read": self._on_resources_read,
    "prompts/list": self._on_prompts_list,
    "prompts/get": self._on_prompts_get,
}
```

serve 循环用 `method` 字符串查这张表（`server.py:222`）。命中后进入 `_on_tools_call`（`server.py:154`）：

```python
name = params.get("name")
args = params.get("arguments", {}) or {}
tool = self._tools.get(name)
if tool is None:
    raise JsonRpcError(INVALID_PARAMS, f"unknown tool: {name!r}")
try:
    payload = tool.handler(args)
except JsonRpcError:
    raise
except Exception as e:  # 工具内部崩溃 -> 标记 isError 的正常 result，而非传输层错误
    return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
return {"content": [{"type": "text", "text": str(payload)}], "isError": False}
```

**这里有个关键设计：两种错误走两条通道。**
- 工具**没找到 / 方法非法** → `raise JsonRpcError` → 变成 JSON-RPC `error` 帧（协议层错误）。
- 工具**找到了但执行时抛异常** → 捕获后返回 `isError: True` 的**正常 result**（业务层错误）。

为什么要分？因为"工具算错了"是模型该看到并可能重试的业务结果；"根本没这个方法"是调用方写错了协议。二者语义不同，且无论哪种，**传输永远不会因为一个 handler 崩溃而中断**（`server.py:231` 兜底捕获一切异常）。

### 3.5 协议框架：一行一个 JSON 的读写

分发完，server 要把 result 写回去。所有帧的读写都收敛在 `mini_mcp/protocol.py`。写帧 `protocol.py:79`：

```python
def write_frame(stream: TextIO, msg: dict) -> None:
    stream.write(json.dumps(msg, ensure_ascii=False) + "\n")
    stream.flush()
```

**为什么 write 之后必须 flush？** 这是 stdio 传输**不死锁**的命门。想象一下：client 写完 `tools/call` 请求后，会立刻阻塞在 `readline()` 等 server 回话；而 server 算完 result、`write()` 到自己的 stdout 缓冲区里——如果**不 flush**，那一行 JSON 就卡在缓冲区里没送出去，client 的 `readline()` 永远等不到换行符，server 又在等 client 的下一条请求……双方互等，**死锁**。`flush()` 保证"换行符立刻落地"，对端才能读到完整一帧。（client 侧 `Popen(bufsize=1)` 是行缓冲，起同样作用。）

读帧 `protocol.py:89`：

```python
def read_frame(stream: TextIO) -> Optional[dict]:
    while True:
        line = stream.readline()
        if line == "":       # EOF：对端关了流
            return None
        line = line.strip()
        if not line:         # 跳过空行，容忍杂散换行
            continue
        return json.loads(line)
```

`readline()` 读到换行为止 = 正好一帧；读到 `""`（EOF）返回 `None`。这个 `None` 一路传到 serve 循环 `server.py:216` 的 `if req is None: break`——所以当 client 在 `close()`（`client.py:66`）里关掉 server 的 stdin 发出 EOF，server 循环就**干净退出**，子进程结束。整条命的生老病死，全靠这条 stdio 线。

serve 循环把上面所有环节串起来，见 `server.py:210-236`：读帧 → 查方法表 → 分发 → 写帧，一次一帧、顺序处理。

## 4. 亲眼看到它工作

把第 3 节的机制对回 demo 的真实输出（`python3 -m mini_mcp.demo`）：

**3.2 的握手与能力协商** ← 这两帧：

```
-> {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "mini-2024-11-05", "capabilities": {}, ...}}
<- {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "mini-2024-11-05", "capabilities": {"tools": {}, "resources": {}, "prompts": {}}, ...}}
```

client 报 `mini-2024-11-05`，server 回 `capabilities: {tools, resources, prompts}`——正是 `capabilities()` 里"有哪组就报哪组"。demo 还额外打印了：

```
     negotiated: {"clientRequested": "mini-2024-11-05", "agreed": "mini-2024-11-05"}
     server capabilities: {"tools": {}, "resources": {}, "prompts": {}}
```

**3.4 的 tools/call 分发 + isError 通道** ← 这两帧（注意 `id: 3` 一进一出配对，就是 JSON-RPC 的关联模型）：

```
-> {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "add", "arguments": {"a": 2, "b": 40}}}
<- {"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "42"}], "isError": false}}
```

`add(2, 40)` 命中方法表 → `_on_tools_call` 执行 handler → 包成 `content` 块、`isError: false` 返回。

**3.4 的"方法/参数非法走 error 帧"** ← demo 第 5 段故意调一个不存在的工具：

```
-> {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "does_not_exist", "arguments": {}}}
<- {"jsonrpc": "2.0", "id": 8, "error": {"code": -32602, "message": "unknown tool: 'does_not_exist'"}}
     caught expected error: [-32602] unknown tool: 'does_not_exist'
```

`-32602` 是 `INVALID_PARAMS`（`protocol.py:33`）。这一帧走的是 `error` 而不是 `result`——和 3.4 说的"两条通道"完全对上。

**三原语各自的 list + 取用** ← demo 第 2/3/4 段分别打了 tools、resources、prompts 的六种方法，比如资源读取：

```
<- {"jsonrpc": "2.0", "id": 5, "result": {"contents": [{"uri": "mem://notes", "mimeType": "text/plain", "text": "meeting notes:\n- ship mini-mcp\n- keep it under 600 lines\n- offline demo"}]}}
```

## 5. 动手实验（改一行看变化）

> 只改 `mini_mcp/example_server.py`，然后重跑 `python3 -m mini_mcp.demo`。这些是"先预测、再验证"的小练习。

### 实验 A：加一个新工具，并调用它

在 `example_server.py` 的 `build_server()` 里（`echo` 之后、resources 之前）加一个工具：

```python
server.add_tool(
    name="multiply",
    description="Multiply two numbers.",
    input_schema={
        "type": "object",
        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
        "required": ["a", "b"],
    },
    handler=lambda args: args["a"] * args["b"],
)
```

再在 `demo.py:48` 附近加一行调用：`client.call_tool("multiply", {"a": 6, "b": 7})`。

**预测**：`tools/list` 的输出里会多出 `multiply`；调用返回 `{"content": [{"type": "text", "text": "42"}], "isError": false}`。跑一遍，看 `tools available: ['add', 'echo', 'multiply']` 是否出现——你会发现**不用改协议、不用改 client、不用改 serve 循环**，只注册一下就通了。这就是"注册即暴露"。

### 实验 B：发一个未知方法，看 -32601

在 demo 的 `with Client(...) as client:` 块里，`initialize()` 之后加：

```python
try:
    client._call("tools/kaboom", {})
except Exception as e:
    print("unknown method ->", e)
```

**预测**：不同于实验里的"未知工具"（`-32602`），这次是"未知**方法**"。server 的方法表里查不到 `tools/kaboom`，走 `server.py:223-224` 返回 `METHOD_NOT_FOUND`。实测输出：

```
unknown method -> [-32601] no such method: 'tools/kaboom'
```

`-32601` 是 `METHOD_NOT_FOUND`（`protocol.py:32`）。对比记忆：**方法不存在 → -32601；方法存在但参数/目标非法（如未知工具/未知资源）→ -32602。**

### 实验 C：让工具在执行时崩溃，观察 isError（而非 error 帧）

直接调用已存在的 `add`，但给个字符串参数：

```python
r = client.call_tool("add", {"a": 1, "b": "oops"})
print("type-mismatch ->", r)
```

**预测**：`add` 这个方法**存在**，所以不会走 `-32602`；handler 内部 `1 + "oops"` 抛 `TypeError`，被 `_on_tools_call` 的 `except Exception` 捕获，包成 `isError: True` 的**正常 result**。实测：

```
type-mismatch -> {'content': [{'type': 'text', 'text': "TypeError: unsupported operand type(s) for +: 'int' and 'str'"}], 'isError': True}
```

传输没有中断、连接照常复用——这正是"业务错误 vs 协议错误"分道的价值。

## 6. 自检小测

<details><summary>Q1：MCP 的 stdio 传输里，"一帧"是怎么界定的？为什么 write 之后一定要 flush？</summary>
A：一帧 = 一行 = 一个 `json.dumps(msg)+"\n"`；读端用 `readline()` 读到换行就是完整一帧（见 `protocol.py:85` / `:95`）。必须 flush 是因为对端阻塞在 `readline()` 等换行符，不 flush 则数据卡在缓冲区、双方互等造成**死锁**。</details>

<details><summary>Q2：`-32601` 和 `-32602` 分别在什么时候返回？</summary>
A：`-32601`（METHOD_NOT_FOUND）——请求的 `method` 不在 server 方法表里，如 `tools/kaboom`（`server.py:223`）。`-32602`（INVALID_PARAMS）——方法存在，但目标/参数非法，如调用一个未注册的工具名或未知资源 URI（`server.py:160`、`server.py:181`）。</details>

<details><summary>Q3：工具"没找到"和工具"执行时抛异常"，返回的东西有什么本质区别？</summary>
A：没找到 → `raise JsonRpcError` → 变成 JSON-RPC **`error` 帧**（协议层）。执行时抛异常 → 捕获后返回 `isError: True` 的**正常 `result` 帧**（业务层）。二者语义不同，且后者不会中断传输（`server.py:159-171`）。</details>

<details><summary>Q4：initialize 里的"能力协商"具体协商了什么？client 怎么用协商结果？</summary>
A：协商 `protocolVersion`（双方对齐协议版本）和 `capabilities`（server 声明支持哪些原语组，见 `server.py:122`——有 tools 就报 `tools`，有 resources 就报 `resources`）。client 把它存进 `self.server_capabilities`（`client.py:108`），据此判断能不能去 list/call 某类原语。</details>

<details><summary>Q5：三个原语按"谁控制"如何区分？各自的两个方法是什么？</summary>
A：tools = 模型控制（`tools/list` · `tools/call`）；resources = 应用控制、按 URI 读（`resources/list` · `resources/read`）；prompts = 用户控制、带参模板（`prompts/list` · `prompts/get`）。见 `server.py:5-11` 的说明与 `server.py:101-108` 的方法表。</details>

<details><summary>Q6：server 的日志为什么必须打到 stderr？</summary>
A：因为 stdout 是 JSON-RPC 帧的专用通道，任何往 stdout 写的非协议内容都会混进帧流、破坏 `readline()` 解析。所以 client 把 server 的 `stderr` 透传出来（`client.py:57`），server 侧也在 `serve()` 注释里强调日志走 stderr（`server.py:206`）。</details>

## 7. 回到真实项目

**本教程对应的 mini 文件：**

- `mini_mcp/protocol.py` — JSON-RPC 2.0 消息形状 + stdio「一行一 JSON」的读写与 flush 契约。
- `mini_mcp/server.py` — 注册三原语、`capabilities()` 组装、方法表分发、serve 循环。
- `mini_mcp/client.py` — 拉起 server 子进程、`initialize` 握手、各原语的薄封装。
- `mini_mcp/example_server.py` — 2 工具 + 1 资源 + 1 prompt 的注册示例。
- `mini_mcp/demo.py` — 端到端 stdio 往返，逐帧打印线协议。

**mini → 真实 MCP 源码映射**（详见本目录 `README.md` 的映射表）：`protocol.py` ≈ `mcp/types.py` + `mcp/client/stdio`、`mcp/server/stdio`；`server.py` ≈ `mcp/server/lowlevel/server.py`；`client.py` ≈ `mcp/client/stdio` + `mcp/client/session.py::ClientSession`。真实 SDK 用 anyio 异步流 + pydantic 类型校验，这里用阻塞文件对象 + 顺序处理，逻辑等价、更易读。

**真实 MCP 在此之上还加了什么**（就是 README 的"刻意省略项"）：

- 其它 transport：SSE / Streamable HTTP（这里只留最能讲清协议的 stdio）。
- notifications（无 `id` 的单向消息）、`*/list_changed`、`resources/subscribe` 订阅更新。
- sampling（server 反向请求 host 调 LLM）、roots（host 向 server 暴露文件根）。
- 鉴权 / OAuth、进度与取消、分页 cursor、日志与 tracing 等工程加固。

砍掉这些后，`initialize` 握手 + 三原语 + JSON-RPC/stdio 这条**承重主链路**与真实 MCP 完全一致——一条命令即可离线看到全过程。想接真实 server，把 `Client(command=[...])` 指向任何 MCP stdio server 命令即可尝试互通（仅需对齐 `protocolVersion` 到真实日期版本，如 `"2024-11-05"`）。

**推荐的下一篇教程**：[`mini-layered-cli`](../mini-layered-cli/TUTORIAL.md) —— 一个有几百个能力的工具层，怎么**分层设计**才不会腐化。
