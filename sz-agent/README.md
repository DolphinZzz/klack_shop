# `sz-agent` 极简 MVP（参考 `hm-insurance` 风格重构）

> 分支说明：当前分支 `refactor/agent-mvp` 将 `sz-agent` 精简为清晰直观、易于逐模块扩展的最小可运行版本（MVP），完整多端集成版保留在 `master` 分支随时查阅复用。
>
> **架构与代码执行流程详解**：请阅读 [MVP_GUIDE.md](./MVP_GUIDE.md)（包含启动生命周期、双入口流向、`astream_events(v3)` 逐行执行流程与下一步扩展指南）。

---

## 1. 目录结构

```text
sz-agent/
├── app/
│   ├── main.py                      # FastAPI 入口：lifespan 装配数据库、Checkpointer 与主图
│   ├── core/                        # config.py（读取 .env）、exceptions.py、logging.py
│   ├── common/                      # SQLAlchemy Base 与时间戳混入类
│   ├── infra/                       # 异步数据库引擎与 AsyncPostgresSaver 检查点池
│   ├── agents/
│   │   ├── schemas.py               # Intent 枚举、RouteResult、CustomerAgentState
│   │   ├── intent_router.py         # 正则寒暄秒回 + DeepSeek 结构化意图识别（tags=["nostream"]）
│   │   ├── chitchat.py              # 闲聊子图（带连续闲聊轮次限制 MAX_COUNT=2）
│   │   └── orchestrator.py          # StateGraph 主编排图（Command 直连跳转 + 待扩展占位节点）
│   └── modules/
│       ├── chat_thread/             # /api/v1/chat-threads：会话 CRUD + Checkpointer 历史读取
│       ├── chat/                    # /api/v1/chat：EventSourceResponse 流式 SSE 对话
│       └── client_compat/           # /internal/cs/client/**：Java 网关与 sz-pc 兼容透传层
├── MVP_GUIDE.md                     # 极简 MVP 架构设计、代码执行流程与扩展指南
├── tests/
│   └── test_mvp.py                  # MVP 核心单测与接口集成测试
└── docker-compose.yml               # 本地 PostgreSQL 18 + Milvus 编排
```

---

## 2. 启动与调试步骤

### 2.1 启动 PostgreSQL 并准备 `.env`

```bash
cd sz-agent
docker compose up -d postgres
# 如尚未创建 .env：cp .env.example .env 并填入 DEEPSEEK_API_KEY
```

### 2.2 启动服务（自动建表）

```bash
cd sz-agent
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

启动后可直接访问 Swagger 接口文档调试：`http://127.0.0.1:8000/docs`。

---

## 3. 快速验证示例（curl）

```bash
# 1. 创建会话（返回 thread_id）
curl -s -X POST http://127.0.0.1:8000/api/v1/chat-threads \
  -H "Content-Type: application/json" \
  -H "x-user-id: 1001" \
  -d '{"title": "键盘选购咨询"}'

# 2. 寒暄快路径测试（正则秒回，不消耗 LLM Token）
curl -N -X POST http://127.0.0.1:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -H "x-user-id: 1001" \
  -d '{"thread_id": "<替换成上一步的id>", "message": "你好"}'

# 3. 闲聊大模型流式测试
curl -N -X POST http://127.0.0.1:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -H "x-user-id: 1001" \
  -d '{"thread_id": "<替换成上一步的id>", "message": "今天心情不错，聊两句"}'

# 4. 读取持久化会话记忆历史
curl -s http://127.0.0.1:8000/api/v1/chat-threads/<替换成上一步的id>/messages \
  -H "x-user-id: 1001"
```

---

## 4. 运行测试

```bash
cd sz-agent
uv run pytest -v
```
