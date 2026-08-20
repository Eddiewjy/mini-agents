# Hermes Agent — 核心架构与抽象数据模型

> 阅读对象：[NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)（v0.20.0）。
> 目标：先 get 核心架构 + 抽象数据模型，再看一个可运行的微型复刻（`minihermes/`）。

这是一个非常成熟、体量庞大的代码库（仅 `agent/` 就约 11.5 万行 Python）。但真正"承重"的抽象只集中在少数几个文件里；其余大部分是 provider 适配器、重试、计费、压缩、安全加固——阅读核心时可以先跳过。下面按 7 个维度给出，并附 `file:line` 指针（相对 clone 出的仓库根）。

---

## 一句话架构

> **一个 `AIAgent` 巨型运行时对象** + **一个 turn 循环**（用户消息 → 若干次「LLM 调用 ⇄ 工具批次」→ 一条最终回答）+ **一个 turn 结束后 fork 出的、只能写记忆/技能的后台复盘进程**。消息全程是 OpenAI chat 格式的**纯 dict 列表**，没有统一 Message 类。

```
cli.py / run_agent.py
      │  agent_init.init_agent(...)  → 构造并配置 AIAgent（上帝对象）
      ▼
AIAgent.run_conversation(user_msg)                      run_agent.py:7895 （转发）
      └─► conversation_loop.run_conversation(...)        conversation_loop.py:1422
             ├─ 序幕：build_turn_context(...)            turn_context.py:430  → TurnContext
             │     · 恢复/构建 system prompt
             │     · 记忆 prefetch 注入到「用户消息」里（不进 system，保 cache）
             ├─ while 未超预算：                          conversation_loop.py:1634
             │     · 拼 api_messages（剥离内部 sidecar 字段）
             │     · resp = provider 调用                 build_api_kwargs → transport
             │     · assistant = build_assistant_message  → {content, tool_calls, reasoning}
             │     · 有 tool_calls → 执行、把结果作为 role:"tool" 追加 → 继续循环
             │     · 无 tool_calls → final_response = content → break
             └─ 收尾：finalize_turn(...)                  turn_finalizer.py:7737
                   └─ 若需复盘 → spawn_background_review_thread(...)   background_review.py:1093
```

---

## 1. 主循环（Main loop）

- 入口 `agent/conversation_loop.py::run_conversation`（`:1422`）。`AIAgent.run_conversation`（`run_agent.py:7895`）只是设置计费/relay 上下文后转发。
- **两段式**：
  1. **序幕（每 turn 一次）** → `agent/turn_context.py::build_turn_context`（`:430`），返回 `TurnContext` dataclass。做的事：stdio 保护、清洗用户消息、system prompt 恢复或构建、建立 DB 会话行、预压缩、`pre_llm_call` 插件钩子、外部记忆 prefetch。
  2. **工具调用循环** → `while api_call_count < max_iterations and iteration_budget.remaining > 0`（`:1634`）。每轮：
     - 消费 `/steer`、`/redirect` 插话（`:1705`）。
     - **构造 `api_messages`**：结构化克隆每条消息、剥离 bookkeeping sidecar（`api_content`、`display_kind`、`_row_id`、`reasoning`）、注入本轮临时上下文、规范 tool_calls、前置 system message、打 prompt-cache 标记（`:1830-2126`）。
     - **LLM 调用**：`run_llm_execution_middleware(api_kwargs, _perform_api_call, ...)`（`:2726`）。
     - **归一化**响应为 `assistant_message`（`.content` / `.tool_calls` / `.reasoning_content`），见 `build_assistant_message`（`chat_completion_helpers.py:1611`）。
     - **分支**（`:6349`）：有 `tool_calls` → 校验工具名、去重 id、`_execute_tool_calls(...)`（`:6766`），结果作为 `role:"tool"` 消息追加后继续；无 → `final_response = content`（`:6991`）终止。
     - 每步增量落库 SQLite。
- **收尾** → `agent/turn_finalizer.py::finalize_turn`（`:7737`），条件满足则拉起后台复盘。

「turn」的定义：**一条用户消息 → N 次 LLM 调用（每次之间夹一批工具执行）→ 一条最终 assistant 回答**。LLM/工具/结果的串接完全遵循 OpenAI 约定：assistant 消息带 `tool_calls`，每个结果是一条独立的 `{"role":"tool", "tool_call_id":...}` 消息。

## 2. 抽象数据模型（最重要）

**关键洞察：消息是纯 dict，不是类。** 全库用 OpenAI chat-completion 形状的字典列表，"schema" 就是一组约定的 key + 内部 sidecar。

- **消息 key**：`role`（system/user/assistant/tool）、`content`（str 或多模态 `list[{type,...}]`）、`tool_calls`（assistant，`{id,type:"function",function:{name,arguments}}`，arguments 是 JSON 字符串）、`tool_call_id`/`name`（tool 结果）、`reasoning`/`reasoning_content`。
- **内部 sidecar（永不发给 provider）**：`api_content`（上次发送的精确字节，保 prompt-cache 稳定）、`display_kind`/`display_metadata`（UI 时间线）、`_row_id`、`finish_reason` 等。发送前由 `_clone_message_for_send` 剥离。
- **`TurnContext`**（`turn_context.py:401`，`@dataclass`）：序幕产出的每-turn 状态。字段含 `messages`、`active_system_prompt`、`effective_task_id`、`turn_id`、`should_review_memory`、`ext_prefetch_cache` 等。
- **`SkillNode`**（`learning_graph.py:28`，`@dataclass`）：`name, category, source("base"|"profile"), use_count, state, created_by, pinned, related`。学习图的节点。
- **`ToolEntry`**（`tools/registry.py:201`，`__slots__`）：工具定义记录（见 §3）。
- **`AIAgent`**（`run_agent.py:412`）：**上帝对象**，`__init__` 约 150 个参数，持有 model/provider 配置、`tools`、`valid_tool_names`、`iteration_budget`、`context_compressor`、`session_id`、回调等。循环函数都接收 `agent` 并原地修改它。
- **持久化**：`hermes_state.py` / `hermes_state_schema.py`（`SessionSchemaMixin`，`:85`）SQLite。`_rows_to_conversation` 重建 dict 列表。
- **Trajectory**（`trajectory.py`）：ShareGPT 格式 JSONL，`<think>`↔`<REASONING_SCRATCHPAD>` 互转。

## 3. 工具系统

- **单例注册表** `tools/registry.py::ToolRegistry`（`:414`），实例 `registry`；工具文件在 import 时自注册。
- **契约** `registry.register(name, toolset, schema, handler, check_fn=None, is_async=False, ...)`（`:562`），存为 `ToolEntry`。
  - `schema`：OpenAI function schema（`{name, description, parameters:{type:"object", properties, required}}`）。
  - `handler`：`Callable(args: dict, **kwargs) -> str | dict`；返回 str 或多模态封装 `{"_multimodal":True, "content":[...]}`。
  - `check_fn`：零参可用性探针（缓存 ~30s），如是否有 docker / playwright。
- **给模型看的定义** `get_definitions(tool_names)`（`:717`）→ `[{"type":"function","function":{...}}]`，按 `check_fn` 过滤。
- **派发** `dispatch(name, args, **kwargs)`（`:801`）→ 查表、async 桥接、捕获所有异常转 `tool_error(...)` JSON、归一化结果。
- **Toolsets**：`toolsets.py` 的 `TOOLSETS` dict（`:107`）分组，`_HERMES_CORE_TOOLS`（`:31`）是默认集。
- **执行编排** `agent/tool_executor.py`：顺序 `:1603` / 并发 `:758` / 分段 `:2365`；结果转 `role:"tool"` 由 `make_tool_result_message`（`tool_dispatch_helpers.py:533`）完成，并把不可信来源（web/browser/mcp）结果包在 `<untrusted_tool_result>` 里防注入。

## 4. System Prompt 组装（三层缓存）

`agent/system_prompt.py::build_system_prompt_parts`（`:152`）产出 **3 个有序缓存层**，`build_system_prompt`（`:569`）拼接后整会话缓存在 `agent._cached_system_prompt`（会话内不重渲染，以保住上游 prompt cache）：

- **`stable`**：跨会话稳定前缀——身份（SOUL.md 或默认）、任务完成/并行工具/工具使用等指导。
- **`context`**：workspace 快照 + 上下文文件（项目级 `AGENTS.md` 类）+ 调用方 `system_message`。
- **`volatile`**：**技能索引**（`prompt_builder.build_skills_system_prompt`，`:1680`）+ 记忆快照 + 用户画像 + 时间戳。**学习循环的产物就体现在这一层。**

指导块只在对应工具被加载时才注入（按 `agent.valid_tool_names` 门控）。文本常量与子构造器在 `prompt_builder.py`。

## 5. 自我进化学习循环（招牌功能）

三个协作件：**skills（做事方法）**、**memory（用户是谁/要什么）**、**turn 后 fork 的复盘进程**。

- **触发**：`finalize_turn` 检查 `_should_review_memory`（序幕里设），拉起 `background_review.py::spawn_background_review_thread`（`:1093`）。`/refine` 可手动带 `focus` 触发。
- **复盘怎么做**（`background_review.py` 顶部文档）：把 agent **fork** 成一个独立 `AIAgent`，工具白名单**仅限 memory + 技能管理**（其余运行时拒绝），同鉴权。喂给它对话摘要（`_digest_history`，`:123`）和三种 prompt 之一：
  - `_MEMORY_REVIEW_PROMPT`——酌情写入记忆；
  - `_SKILL_REVIEW_PROMPT`——主动把经验沉淀为**类级伞形技能**（丰富的 SKILL.md），把纠正编码为 pitfalls，优先 patch 当前已加载的技能；受保护技能（bundled/hub/pinned/external）不可动；
  - `_COMBINED_REVIEW_PROMPT`。
  - fork 的写入直达 memory/skill 存储，**不扰动主对话和 prompt cache**。
- **Skills**：`SKILL.md` + YAML frontmatter（`name/description/version/metadata.hermes.{tags,related_skills,category}`），路径 `skills/<category>/<name>/SKILL.md`（bundled/base）与 `~/.hermes/skills/`（profile/agent 创建）。解析 `skill_utils.py::parse_frontmatter`（`:174`）；创建/编辑经 `skill_manage` 工具；用量统计 `~/.hermes/skills/.usage.json`。
- **Curator**（`curator.py`）：后台技能**维护**，**按闲置触发**。自动状态迁移 active→stale→archived（`apply_automatic_transitions`，`:305`），LLM 合并重叠技能成伞形；只动 agent 创建的、非 pinned/bundled。
- **Memory**（`memory_manager.py::MemoryManager`，`:364`）：内建 provider（总在最前，写 `~/.hermes/memories/` 下 `MEMORY.md`/`USER.md`）+ 最多一个外部 provider。Provider 实现 `MemoryProvider` ABC（`memory_provider.py:81`）：`is_available/initialize/system_prompt_block/prefetch(query)/queue_prefetch/sync_turn/get_tool_schemas/handle_tool_call`。prefetch 结果经 `TurnContext.ext_prefetch_cache` 注入到**用户消息**（不进 system，保 cache 前缀）。
- **Learning graph**（`learning_graph.py`）：可视化聚合层。`build_learning_graph()`（`:254`）从**学到的**技能 + 记忆块（`MEMORY.md`/`USER.md` 按 `\n§\n` 切分）建节点，从 `related_skills` 与词法重叠建边，供桌面端学习面板用。

## 6. LLM Provider 抽象

**没有统一 ABC**；抽象是一个 `api_mode` 开关 + 通过 `agent._get_transport()` 拿到的 transport 对象。

- **核心** `chat_completion_helpers.build_api_kwargs(agent, api_messages, tools_for_api)`（`:1330`）按 `agent.api_mode` 分支：
  - `anthropic_messages` → `anthropic_adapter.py`
  - `bedrock_converse` → `bedrock_adapter.py`（原生 boto3 Converse）
  - `codex_responses` → `codex_responses_adapter.py`（OpenAI Responses API）
  - default → OpenAI chat-completions（同时服务 OpenRouter/Ollama/LM Studio/Moonshot/Gemini-compat 等）
- 另有 `gemini_native_adapter.py`、`vertex_adapter.py`、`azure_identity_adapter.py`；`moa` provider（`moa_loop.py`）做 Mixture-of-Agents 聚合。
- **统一接口/归一化**：无论哪种模式，返回原始 `response` 后由 `build_assistant_message`（`:1611`）归一成 `{content, tool_calls, reasoning}`。实际派发被 `run_llm_execution_middleware` 包裹（加卡死检测/中断/流式）。故共同接口是：**build_api_kwargs → transport 调用 → build_assistant_message → 统一形状**。

## 7. 入口

- `cli.py`（~878KB）：用户侧 CLI/TUI，解析子命令，构造 `AIAgent`，跑 REPL，逐条消息调 `run_conversation`。
- `run_agent.py`（~381KB）：定义 `AIAgent`（`:412`），`run_conversation`（`:7895`）转发进 `conversation_loop`。
- `agent/agent_init.py`（~143KB）：`init_agent(...)`（`:459`）把原始配置变成就绪的 `AIAgent`（provider 路由、model 元数据、压缩阈值、toolset 加载、memory provider、缓存 system prompt）。
- **会话启动流**：`cli.py`（或 `batch_runner.py`/`mini_swe_runner.py`/`mcp_serve.py`）→ `init_agent` → 每条消息 `run_conversation`（序幕 → 工具循环 → 收尾）。

---

## MVP 到底需要复刻什么（对照 `minihermes/`）

| Hermes 概念 | 原始文件 | MVP 文件 |
|---|---|---|
| 纯 dict 消息 + 每-turn holder | `conversation_loop.py` / `turn_context.py` | `agent.py`（`Agent.messages`） |
| turn 循环（LLM ⇄ 工具 ⇄ 结果） | `conversation_loop.py:1634-6991` | `agent.py::Agent.run_turn` |
| 工具注册表 register/get_definitions/dispatch | `tools/registry.py` | `registry.py` |
| 三层 system prompt | `system_prompt.py` | `system_prompt.py` |
| SKILL.md + frontmatter + 索引进 prompt | `skill_utils.py` / `prompt_builder.py` | `skills.py` |
| MEMORY.md + prefetch 注入用户消息 | `memory_provider.py` / `memory_manager.py` | `memory.py` |
| turn 后 fork 出「只写记忆/技能」的复盘 | `background_review.py` | `agent.py::background_review` |
| provider 归一化 build_assistant_message | `chat_completion_helpers.py` | `providers.py`（`AssistantMessage`） |

**刻意省略**（工程加固，MVP 不需要）：prompt cache 字节稳定、并发/分段工具执行、上下文压缩、计费/配额、7 种终端后端、MoA、trajectory 压缩、大量 provider 适配器、prompt 注入沙箱、SQLite 持久化（MVP 用内存列表 + 磁盘 MD 文件）。
