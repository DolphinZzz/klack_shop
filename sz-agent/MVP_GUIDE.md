# `sz-agent` 最小 MVP 架构与代码执行流程指南

> 本文档对应分支 `refactor/agent-mvp`，面向需要快速读懂每一行代码并按自身思路渐进式扩展的开发者。

---

## 1. MVP 设计定位与代码地图

参考 `hm-insurance` 项目的设计哲学，本 MVP 刻意剔除了双协程队列（`asyncio.Queue`）、消息双写（独立 `cs_messages` 表）以及冗长的中间件/工厂嵌套，只保留最直观的 **5 件事**：

1. **一张会话归属表（`chat_threads`）**：只存 `id`、`user_id`、`title` 与时间戳，保证会话不跨用户越权访问；
2. **一份唯一记忆源（`AsyncPostgresSaver`）**：所有对话历史和分支计数都由 LangGraph Checkpointer 自动持久化到 PostgreSQL，读历史直接调 `agent.aget_state()`；
3. **一条极简流式通道（`EventSourceResponse` + `astream_events(..., version="v3")`）**：路由器/service 直接用 `async for ... yield ServerSentEvent(...)` 一遍流到底；
4. **一把路由隐身锁（`tags=["nostream"]` + `Command(goto=...)`）**：意图分类模型打上 `nostream` 标签天然不往前端吐 JSON，节点返回 `Command` 直接跳转到目标分支；
5. **一条通透骨架 + 三个业务占位节点**：先跑通「寒暄快路径 + 闲聊子图 + 占位分支」，后续你要加导购工具、售后 RAG 还是人工工单，直接把对应占位函数替换成子图即可。

### 全项目代码地图

| 层级 | 文件路径 | 核心职责 |
| :--- | :--- | :--- |
| **应用入口** | [`app/main.py`](app/main.py) | `lifespan` 装配数据库、Checkpointer 与编译主图；全局异常处理；挂载 3 组路由 |
| **基础设施** | [`app/core/config.py`](app/core/config.py) | 读取 `.env`（应用配置、`POSTGRES_DSN`、DeepSeek 模型配置、`AGENT_INTERNAL_SECRET`） |
| | [`app/core/exceptions.py`](app/core/exceptions.py) | 业务异常基类 `ApplicationError`（自带 `status_code` / `code` / `message`） |
| | [`app/core/logging.py`](app/core/logging.py) | 统一控制台日志格式，抑制 `httpx` / `httpcore` / `sqlalchemy` 冗余日志 |
| | [`app/common/models.py`](app/common/models.py) | ORM 基类 `Base` 与 `CreateAtMixin` / `UpdateAtMixin` 时间戳混入 |
| | [`app/infra/database.py`](app/infra/database.py) | 异步 SQLAlchemy 引擎、`AsyncSessionFactory`、请求级 `get_session` 与自动建表 |
| | [`app/infra/checkpointer.py`](app/infra/checkpointer.py) | `psycopg_pool.AsyncConnectionPool` 与 `AsyncPostgresSaver` 生命周期管理 |
| **智能体编排** | [`app/agents/schemas.py`](app/agents/schemas.py) | 5 类路由意图常量 `Intent`、`RouteResult` 与共享状态 `CustomerAgentState` |
| | [`app/agents/intent_router.py`](app/agents/intent_router.py) | 正则寒暄快路径（你好/谢谢/再见）+ `IntentRouter` 结构化意图分类 |
| | [`app/agents/chitchat.py`](app/agents/chitchat.py) | `ChitChatWorkflow` 闲聊子图（支持连续闲聊 `MAX_COUNT = 2` 上限控制） |
| | [`app/agents/orchestrator.py`](app/agents/orchestrator.py) | `route_node`、`recommend_order_node` 等占位节点与 `init_customer_agent()` |
| **会话模块** | [`app/modules/chat_thread/`](app/modules/chat_thread/router.py) | `/api/v1/chat-threads` 会话增删改查、归属校验与 Checkpointer 历史消息读取 |
| **流式对话** | [`app/modules/chat/`](app/modules/chat/service.py) | `/api/v1/chat` 校验归属并调用 `astream_events(v3)` 逐片推送 SSE |
| **商城兼容层** | [`app/modules/client_compat/router.py`](app/modules/client_compat/router.py) | `/internal/cs/client/**` 校验内网密钥并委托给 MVP 服务，无缝对接 Java 与 `sz-pc` |

---

## 2. 服务启动执行顺序（`lifespan`）

当你执行 `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload` 时，服务按以下顺序完成装配：

1. **模块导入阶段（[`app/main.py`](app/main.py#L1-L17)）**：
   - 导入 [`settings`](app/core/config.py#L81) 并自动从 `sz-agent/.env` 解析环境变量；
   - 执行 `configure_logging(settings.logging.level)` 初始化控制台日志。
2. **`lifespan` 启动前置阶段（[`app/main.py`](app/main.py#L20-L34)）**：
   - `await init_database()`：测试 PostgreSQL `SELECT 1`，并通过 `Base.metadata.create_all` **幂等自动创建 `chat_threads` 表**（无需手动跑迁移脚本）；
   - `checkpointer = await init_checkpointer()`：打开 `AsyncConnectionPool`，执行 `await checkpointer.setup()` 自动建好 `checkpoints`、`checkpoint_blobs`、`checkpoint_writes`、`checkpoint_migrations` 4 张记忆表；
   - `app.state.agent = await init_customer_agent(checkpointer)`：组装并编译主 `StateGraph`（含 `route`、`chitchat` 子图及 4 个分支节点），挂载到全局 `app.state.agent` 供所有请求共享。
3. **优雅停机阶段（[`app/main.py`](app/main.py#L35-L38)）**：
   - 收到退出信号后依次执行 `close_database()` 和 `close_checkpointer()`，释放连接池。

> **注意**：`IntentRouter.route_model` 和 `ChitChatWorkflow.model` 均采用了 `@property` 延迟初始化，只有在实际触发模型调用时才实例化 `ChatDeepSeek`，因此本地跑单元测试或查看 Swagger 文档时不会因为没配外部 Key 而启动报错。

---

## 3. 双入口架构：独立调试接口 vs 商城 Java 透传兼容层

为了既能像 `hm-insurance` 一样用极简接口直接调 Python（`/api/v1/**`），又不影响现有商城前端 `sz-pc` 通过 Java 网关（`:9991`）发起请求（`/internal/cs/client/**`），两条入口在 FastAPI 内汇合到同一套 MVP 服务：

```mermaid
flowchart LR
    SWAGGER["Swagger / curl 调试端"] -->|"x-user-id"| CHAT_THREAD["/api/v1/chat-threads"]
    SWAGGER -->|"x-user-id"| CHAT_API["/api/v1/chat"]

    SZPC["sz-pc 商城前端 (:9850)"] -->|"Bearer Token"| JAVA["Java 鉴权网关 (:9991, CorsFilter)"]
    JAVA -->|"X-Internal-Secret + X-User-Id"| COMPAT["/internal/cs/client/** (client_compat)"]

    CHAT_THREAD --> THREAD_SVC["ChatThreadService"]
    CHAT_API --> CHAT_SVC["ChatService"]
    COMPAT -->|"复用"| THREAD_SVC
    COMPAT -->|"复用并转换 SSE 事件名"| CHAT_SVC

    THREAD_SVC --> PG[("PostgreSQL (chat_threads + checkpoints)")]
    CHAT_SVC --> AGENT["LangGraph 主状态图 (app.state.agent)"]
    AGENT --> PG
```

### 两个关键细节说明

1. **为什么 Python 端不配置 `CORSMiddleware`？**
   - 前端 `sz-pc`（`:9850`）的所有客服请求都由 Java 网关（`:9991`）统一接收并转发；Java 已经通过 `CorsFilter` 添加了 `Access-Control-Allow-Origin: *`。
   - 如果 Python 端也开启 `CORSMiddleware`，Java 的 `AgentProxyService.toResponseEntity()` 会把 Python 的响应头原封不动复制给浏览器，导致响应同时出现多个 `Access-Control-Allow-Origin` 或 `*` 与 `Allow-Credentials: true` 冲突，Chrome 会直接拦截响应体。因此跨域头统一交给 Java 网关处理，Python 保持纯内网无跨域中间件。
2. **兼容层怎么把 MVP 的 SSE 事件转成 `sz-pc` 认识的格式？**
   - MVP 核心 [`ChatService.chat_stream()`](app/modules/chat/service.py#L43-L50) 只产出两种简单事件：`event: message`（文本片段）和 `event: done`（`data="END"`）；
   - 兼容路由 [`chat_stream_compat()`](app/modules/client_compat/router.py#L147-L181) 先在进入生成器之前通过 `Depends(require_owned_thread_dep())` 校验会话归属（越权直接返回 404 JSON），再在首句自动更新标题，然后先下发一帧 `event: meta`，再把内部的 `message` 转成 `token`（`{"delta": ...}`）、把 `done` 转成 `{"message_id": ..., "finish_reason": "stop"}`。

---

## 4. 一次对话的完整代码执行流程（核心精讲）

下面这张时序图展示了一次请求进入 `ChatService.chat_stream()` 之后，LangGraph 内部 3 条典型执行路径是如何工作的：

```mermaid
sequenceDiagram
    autonumber
    participant Client as 调用方 (/api/v1/chat 或 compat)
    participant Svc as ChatService.chat_stream
    participant Graph as LangGraph 主图 (orchestrator)
    participant Router as route_node / IntentRouter
    participant Branch as 目标分支节点 (chitchat 或占位节点)
    participant PG as AsyncPostgresSaver

    Client->>Svc: 传入 user_id + thread_id + message
    Svc->>PG: required_owner(user_id, thread_id) 校验会话归属
    Svc->>Graph: astream_events(HumanMessage, thread_id, version="v3")
    Graph->>PG: 自动按 thread_id 加载历史 messages 与 active_workflow

    Graph->>Router: 进入 START -> route_node
    Router->>Router: match_social_intent(query)

    alt 路径 A：命中寒暄正则 ("你好" / "谢谢" / "再见")
        Router-->>Graph: Command(update={"active_workflow":"chitchat","messages":[AIMessage]}, goto=END)
        Note over Svc,Router: 不调大模型！astream_events 收到整包 AIMessage
        Svc-->>Client: yield ServerSentEvent(data=固定欢迎语, event="message")
    else 路径 B：未命中寒暄 -> DeepSeek 结构化分类 (tags=["nostream"])
        Router->>Router: route_model.invoke(...) 返回 RouteResult(intent, reason)
        Note over Svc,Router: 因为绑定了 tags=["nostream"]，分类结果不会泄露到 SSE 流
        Router-->>Graph: Command(update={"active_workflow": intent, ...}, goto=intent)

        alt intent == "chitchat" (进入 ChitChatWorkflow 子图)
            Graph->>Branch: 检查 previous_workflow 与 chitchat_count
            alt chitchat_count < 2
                Branch->>Branch: model.invoke([SystemMessage, *messages])
                loop 模型每吐出一个词片
                    Branch-->>Svc: event["params"]["data"][0]["delta"]["text"]
                    Svc-->>Client: yield ServerSentEvent(data=delta_text, event="message")
                end
            else chitchat_count >= 2 (连续闲聊超限)
                Branch-->>Svc: 返回固定业务引导语 AIMessage
                Svc-->>Client: yield ServerSentEvent(data=引导语, event="message")
            end
        else intent 为 recommend_order / after_sales / human_handoff / fallback
            Graph->>Branch: 执行对应占位/兜底节点，返回固定提示 AIMessage
            Svc-->>Client: yield ServerSentEvent(data=提示文案, event="message")
        end
    end

    Graph->>PG: 自动保存本轮最新 State 与 messages 到 checkpoints 表
    Svc-->>Client: yield ServerSentEvent(data="END", event="done")
```

### 源码逐路径拆解

1. **路径 A：寒暄正则快路径（0 次大模型调用）**
   - 用户发送 `"你好！"` → [`route_node`](app/agents/orchestrator.py#L28-L63) 提取最后一条消息文本调用 `router.route(query, context)`；
   - [`match_social_intent()`](app/agents/intent_router.py#L63-L71) 先去掉空格和标点，匹配 `SOCIAL_PATTERNS` 中的 `greeting` / `thanks` / `goodbye`；
   - 命中后直接返回固定欢迎语字符串，`route_node` 返回 `Command(update={"active_workflow": "chitchat", "messages": [AIMessage(...)]}, goto=END)`，直接结束图执行；
   - 在 [`ChatService.chat_stream()`](app/modules/chat/service.py#L38-L43) 中，由于不是大模型逐词生成，而是节点直接返回完整 `AIMessage`，命中 `isinstance(data, AIMessage)` 分支并推出欢迎语。

2. **路径 B：大模型路由 + 闲聊子图流式输出 + 连续轮次上限**
   - 用户发送 `"今天心情真好，聊两句"` → 正则未命中，调用 [`IntentRouter.route_model`](app/agents/intent_router.py#L86-L99)；
   - 注意这里给路由模型同时绑定了 `.with_structured_output(RouteResult)` 和 `.with_config({"tags": ["nostream"]})`：**`nostream` 标签会告诉 LangGraph 不要把 `route_model` 的输出发往 `messages` 流事件**，所以内部意图 JSON 永远不会暴露给用户；
   - 返回 `intent="chitchat"` 后，`Command(..., goto="chitchat")` 进入 [`ChitChatWorkflow.chitchat()`](app/agents/chitchat.py#L51-L74)：
     - 如果上一轮不是闲聊（`state.get("previous_workflow") != "chitchat"`），计数器重置为 `0`；
     - 达到 `MAX_COUNT = 2` 时，直接返回固定文案把用户拉回「外设选购与订单售后」正题；
     - 未达上限则调用 `self.model.invoke(...)`，虽然写法是同步 `invoke`，但在 `astream_events(..., version="v3")` 下 LangGraph 会自动捕获底层的流式事件 `data["delta"]["text"]`，在 [`ChatService.chat_stream()`](app/modules/chat/service.py#L44-L47) 中逐字推送给前端。

3. **路径 C：占位节点与异常兜底**
   - 如果用户问 `"推荐一款打游戏用的机械键盘"`，路由器识别为 `recommend_order`，`Command` 直接跳转到 [`recommend_order_node`](app/agents/orchestrator.py#L66-L72) 返回占位提示语；
   - 如果路由调用异常（例如 DeepSeek 网络超时或密钥无效），[`IntentRouter.route()`](app/agents/intent_router.py#L115-L117) 会捕获异常并优雅降级为 `fallback` 分支。

4. **会话历史读取与删除清理**
   - **读取历史（[`ChatThreadService.get_chat_history()`](app/modules/chat_thread/service.py#L65-L90)）**：先校验会话归属，再调 `await self.agent.aget_state({"configurable": {"thread_id": str(thread_id)}})`，过滤掉工具调用消息，只提取 `HumanMessage` 和非空 `AIMessage` 返回给前端。
   - **删除会话（[`ChatThreadService.remove()`](app/modules/chat_thread/service.py#L41-L52)）**：在同一个事务里先调 `await checkpointer.adelete_thread(str(thread_id))` 清空 PostgreSQL 检查点快照，再删除 `chat_threads` 行。

---

## 5. 下一步扩展指南（按你的思路逐个「填肉」）

当前 [`orchestrator.py`](app/agents/orchestrator.py#L66-L97) 里预留了 3 个可直接替换的业务分支。后续扩展任意一个模块只需要 3 步：

1. **定义该分支的工具集（Tools）**：参考 `langchain.tools.tool` 编写查询商城或检索知识库的工具；
2. **用 `create_agent` 或子图替换对应的占位函数**：把 `orchestrator.py` 中的 `builder.add_node("recommend_order", recommend_order_node)` 替换为你新写的 `init_recommend_order_agent()`；
3. **如需要返回卡片或下单确认中断**：在需要兼容 `sz-pc` 卡片的地方，将子图事件通过 [`client_compat/router.py`](app/modules/client_compat/router.py) 映射到 `card` 或 `interrupt` SSE 事件即可。

> **小提示**：原完整版实现（包含 10 个商城/RAG 工具、MinerU 解析、Milvus 向量入库、LangGraph `interrupt()` 订单确认下单、后台管理台工单与知识库接口）均完整保留在本地 `master` 分支，遇到具体模块想参考之前写法时，随时可以执行命令只读查看，例如：
>
> ```bash
> git show master:sz-agent/app/agent/subgraphs/recommend_order.py
> git show master:sz-agent/app/agent/tools/shopping_tools.py
> ```

---

## 6. 访客模式与 Redis TTL 会话存储

商城未登录访客（无 `Authorization` 请求头）也可直接打开 `sz-pc` 右下角客服抽屉使用智能导购与咨询服务：

- **身份与网关透传**：
  - 前端在 `localStorage` 中生成并缓存 `kc_cs_guest_id`，未登录请求 `/client/cs/sessions/**` 时携带 `X-Guest-Id`。
  - Java `SaTokenConfig` 对 4 个会话路由放行至 `ClientCsController.resolveClientOrGuestIdentity()`：若请求携带 `Authorization` 则严检用户登录态，绝不降级；未携带则校验 `X-Guest-Id` 并覆盖下发内网头至 Python。`/client/cs/tickets/**` 与 `/client/cs/sessions/*/resume/stream` 始终强制登录。
- **能力范围隔离**：
  - 访客运行无状态图 `app.state.guest_agent`（`is_guest=True`）：支持寒暄秒回、普通闲聊、商品推荐/库存查询（`GUEST_SHOPPING_TOOLS`，物理剥离地址与下单工具）以及公开售后规则 RAG 问答；触发代下单或转人工工单时提示并引导登录。
- **Redis TTL 存储**：
  - 访客会话索引与消息历史均保存在 Redis（[`GuestChatStore`](app/modules/guest_chat/store.py)，默认 DB `1`，键前缀 `kada:cs:guest`，默认 TTL `GUEST_SESSION_TTL_SECONDS=86400` 秒，读写滑动续期），到期自动过期删除，零 PostgreSQL 写入。
