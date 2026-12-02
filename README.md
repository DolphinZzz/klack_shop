# 咔嗒造物商城（KlackCraft）

> 面向客制化机械键盘与桌面外设的全栈电商平台与多智能体（Multi-Agent + Hybrid RAG）智能客服系统。

<p>
  <img src="https://img.shields.io/badge/Java-21-orange?logo=openjdk" alt="Java 21" />
  <img src="https://img.shields.io/badge/Spring%20Boot-3.5.5-brightgreen?logo=springboot" alt="Spring Boot 3.5.5" />
  <img src="https://img.shields.io/badge/Python-3.12-blue?logo=python" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/FastAPI%20%2B%20LangGraph-1.0-009688?logo=fastapi" alt="FastAPI + LangGraph 1.0" />
  <img src="https://img.shields.io/badge/Vue-3.5%20%2B%20TypeScript-42b883?logo=vuedotjs" alt="Vue 3.5 + TypeScript" />
  <img src="https://img.shields.io/badge/Vite-6.3-646cff?logo=vite" alt="Vite 6.3" />
  <img src="https://img.shields.io/badge/Docker%20Compose-GHCR%20CI%2FCD-2496ed?logo=docker" alt="Docker Compose + GHCR" />
</p>

## 项目简介

**咔嗒造物商城（KlackCraft / `klack_shop`）** 是一个集 **C 端商城前台**、**中后台运营系统**、**高并发优惠券秒杀与多引擎 MQ 底座** 以及 **多智能体 + 双阶段混合 RAG 智能客服** 于一体的全栈工程项目，仓库由四个协同工作的核心子项目组成：

- **`sz-boot-parent`**：基于 Spring Boot 3.5.5 + Java 21 的电商与权限后端服务（`sz-service-admin`），承担双端鉴权、商品/订单/营销/售后核心交易、Redis Lua 秒杀、多引擎 MQ 策略抽象与智能客服内网网关职责。
- **`sz-agent`**：基于 Python 3.12 + FastAPI + LangGraph 1.0 的 AI 智能客服服务，集成正则寒暄秒回、DeepSeek 结构化意图识别、导购下单（含 HITL `interrupt` 人工确认）、售后规则双阶段混合 RAG 检索与转人工工单闭环。
- **`sz-pc`**：基于 Vue 3.5 + TypeScript + Vite 6 + Element Plus 的 C 端 PC 商城前台，内置多会话 SSE 流式 AI 客服浮窗与富交互消息卡片。
- **`sz-admin`**：基于 Vue 3.5 + TypeScript + Element Plus 的中后台运营管理系统，覆盖商城商品/订单/营销管理、RBAC 权限、MQ 消息日志追踪以及 AI 客服知识库与工单运维。

---

## 系统架构

### 总体架构

```mermaid
flowchart TB
    subgraph ClientLayer["前端接入层"]
        pc["sz-pc 商城前台 (Vue 3.5 + Nginx :9850)"]
        admin["sz-admin 运营后台 (Vue 3.5 + Nginx :9800)"]
    end

    subgraph GatewayLayer["Java 核心网关与业务服务"]
        java["sz-service-admin (Spring Boot 3.5.5 :9991 /api)"]
    end

    subgraph AgentLayer["Python AI 智能体服务"]
        agent["sz-agent (FastAPI + LangGraph 1.0 :8000)"]
    end

    subgraph DataLayer["数据与基础设施层"]
        mysql["MySQL 8.4 (klack_shop + Liquibase)"]
        redis["Redis 7 (缓存 + Sa-Token + Lua 秒杀)"]
        mq["MQ 消息队列 (RabbitMQ 3.13 / RocketMQ / Kafka)"]
        oss["AWS S3 / MinIO (对象存储)"]
        pg["PostgreSQL 18 (kada_cs + Checkpointer + 父子分块)"]
        milvus["Milvus 2.4 / Zilliz Cloud (1024维稠密 + BM25 稀疏)"]
    end

    subgraph ExternalAI["外部 AI 模型服务"]
        deepseek["DeepSeek (对话 / 意图路由 / 工单摘要 / MD 优化)"]
        dashscope["DashScope (text-embedding-v4 + gte-rerank-v2)"]
        mineru["MinerU Cloud API (PDF 文档解析)"]
    end

    pc -->|"/api (SSE proxy_buffering off)"| java
    admin -->|"/api"| java
    java -->|"鉴权透传 /internal/cs/** (X-Internal-Secret)"| agent
    agent -->|"内网商城查询与直购建单 /internal/agent/**"| java

    java --> mysql
    java --> redis
    java --> mq
    java --> oss

    agent --> pg
    agent --> milvus
    agent --> deepseek
    agent --> dashscope
    agent --> mineru
```

### LangGraph 智能客服编排流程

`sz-agent` 采用 `StateGraph` + `Command` 直连跳转模式进行多智能体编排，并通过 `AsyncPostgresSaver` 持久化多轮会话状态与断点：

```mermaid
flowchart LR
    start(("START")) --> route["route 意图路由"]

    route -->|"正则寒暄快路径 (零 Token 秒回)"| endNode(("END"))
    route -->|"chitchat"| chitchat["chitchat 闲聊子图 (MAX_COUNT=2)"]
    route -->|"recommend_order"| rec["recommend_order 导购与下单子图"]
    route -->|"after_sales"| rag["after_sales 售后规则 RAG 顾问"]
    route -->|"force_ticket / human_handoff"| handoff["human_handoff 转人工工单子图"]
    route -->|"fallback"| fallback["fallback 低置信度兜底"]

    rec -->|"prepare_order_draft 生成草稿"| interruptNode["interrupt 人工确认卡片"]
    interruptNode -->|"confirm 确认"| createOrder["幂等直购建单 -> 收银台卡"]
    interruptNode -->|"cancel 取消"| cancelOrder["取消草稿提示"]

    rag -->|"retrieve_policy_clause"| ragEnd["附带文档/章节/页码出处作答"]

    chitchat --> endNode
    createOrder --> endNode
    cancelOrder --> endNode
    ragEnd --> endNode
    handoff --> endNode
    fallback --> endNode
```

---

## 核心功能模块

### 1. C 端商城前台（`sz-pc`）

- **商品逛买与营销**：首页轮播与资讯公告、多级分类检索、商品详情与多规格 SKU（客制化套件/轴体/键帽/桌搭配件）、限时秒杀专区、领券中心。
- **交易履约与个人中心**：购物车、订单确认、30 分钟超时待支付收银台（默认启用余额支付，配置可扩展微信/支付宝开关）、订单列表/详情与物流追踪、售后服务单（退货/换货/退款）、收货地址管理、我的优惠券、余额充值与充值活动、积分账单、收藏夹、浏览足迹与商品评价。
- **嵌入式智能客服浮窗**（`CustomerServiceWidget` / `ChatMessageCards` / `MyTicketPanel`）：
  - 多会话新建/切换/删除，SSE 流式打字机输出；
  - `marked` + `DOMPurify` 安全渲染 Markdown 回复，支持 RAG 条款引用（文档名/章节/页码）折叠溯源；
  - 富交互消息卡片：商品推荐卡（查看详情 / 一键选购）、缺失收货地址自动引导跳转卡、下单草稿确认卡（选择收货地址 / 确认创建待支付订单 / 取消）、建单成功跳转收银台卡；
  - 集成「我的工单」进度查看面板，实时跟进人工客服回复与处理状态。

### 2. 中后台运营管理（`sz-admin`）

- **商城业务管理（`shop_system`）**：商品与多规格属性、商品分类、限时秒杀、优惠券发放与核销、订单管理与状态流转、售后单审核、运费模板、首页轮播图、首页资讯及分类、会员管理、用户账单、充值与充值活动管理。
- **AI 客服运维管理**：
  - **知识库管理（`csKnowledge`）**：上传 PDF 文档并触发 MinerU 异步解析与入库、重新索引、删除文档，支持在线预览优化后的 Markdown 文本及父子分片与 Metadata 详情。
  - **客服工单管理（`csTicket`）**：工单分页筛选、工单详情与历史对话上下文回放、人工回复、工单关闭。
- **系统底座与监控工具（`system` / `toolbox`）**：RBAC 角色/菜单/按钮权限、数据权限（`data-scope`）、部门/字典/参数/文件管理、站内信、登录日志、**MQ 发送/消费消息日志与一键消费追踪（`sysMqLog`）**、代码生成器。

### 3. 高并发优惠券抢购与多引擎 MQ 架构（`sz-common-mq`）

- **原子抢券与幂等回滚**：基于 Redis Lua 脚本（`coupon_seckill.lua`）完成原子预扣库存与一人一券防重；生产端异常或确定性业务失败时调用 `coupon_seckill_rollback.lua` 执行幂等安全回滚。
- **三引擎策略无侵入切换**：`sz-common-mq` 抽象统一 `MqTemplate` 与 `MqConsumerHandler`，业务层对具体 MQ API 零依赖。在 `config/{dev,local,preview,prod}/mq.yml` 中修改 `sz.mq.type`（`rabbitmq` / `rocketmq` / `kafka`）即可切换引擎，`MqAutoConfigurationImportFilter` 自动屏蔽未启用引擎的自动配置与 Actuator 健康检查。
- **分级死信治理与双台账闭环**：
  - 确定性业务失败（券不存在、已禁用、已过期、DB 库存不足）跳过重试直接回滚 Redis 并转入死信留痕；
  - 瞬时系统/DB 异常有限次重试（默认 3 次）耗尽后转入死信队列并保留 Redis 占坑，待 DB 恢复后人工重放补单；
  - 通过 `MqMessageLogStore` SPI 落库 `sys_mq_send_log` 与 `sys_mq_consume_log`，支持消费端按 `(message_id, consumer_group)` 幂等去重与后台一键消费追踪。

### 4. 多智能体客服与双阶段混合 RAG（`sz-agent`）

- **离线知识库构建**（`RAGPipeline` + `scripts/ingest_rag.py`）：
  - 预置 4 份法规与商城服务规范 PDF（《消费者权益保护法》《消费者权益保护法实施条例》《网络购买商品七日无理由退货暂行办法》《咔嗒造物商城发货时效、运费与售后退换货服务规范》）；
  - MinerU 云端解析 PDF → DeepSeek 分段结构化整理（含截断保护与确定性正则兜底）→ `MarkdownHeaderTextSplitter` 切分父块、`RecursiveCharacterTextSplitter` 切分子块（默认 `500` 字 / `50` 重叠）→ 双库写入（PostgreSQL 存储父子块台账，Milvus / Zilliz Cloud 存储 `text-embedding-v4` 1024 维稠密向量与 `jieba` 中文 BM25 稀疏向量）。
- **在线检索增强**（`ParentChunkRetriever`）：Query 重写 / HyDE / Multi-hop → 稠密 + BM25 稀疏并行召回 → RRF 倒数排序融合 → DashScope `gte-rerank-v2` 精排与最低分过滤 → 按 `parent_id` 回查 PostgreSQL 完整父块上下文。
- **业务合规与安全边界**：由 Java 网关统一校验身份并透传 `X-Internal-Secret`；AI 严禁编造商品/政策、严禁向用户暴露数据库内部字段名与状态枚举，且不具备任何代为付款/扣款权限（仅引导用户前往收银台完成支付）。

---

## 技术栈一览

| 维度 | 核心技术与版本 |
| :--- | :--- |
| **Java 后端 (`sz-boot-parent`)** | Java 21（启用虚拟线程）、Spring Boot 3.5.5、MyBatis-Flex 1.11.1、Sa-Token 1.44.0（JWT + Redis）、Liquibase、HikariCP 7.0.2、SpringDoc / Knife4j 4.5.0、AWS S3 SDK 2.32.29（兼容 MinIO/OSS）、Spring AMQP / RocketMQ 2.3.4 / Spring Kafka、FastExcel 1.2.0、ip2region 2.7.0 |
| **Python Agent (`sz-agent`)** | Python 3.12、`uv`、FastAPI、Uvicorn、LangChain >= 1.0、LangGraph >= 1.0、`langgraph-checkpoint-postgres`、SQLAlchemy 2.0（`asyncpg`）+ `psycopg`、PyMilvus >= 2.5.0、DeepSeek API、DashScope（`text-embedding-v4` / `gte-rerank-v2`）、`mineru-open-sdk`、`jieba`、`pypdf`、Pytest |
| **商城前台 (`sz-pc`)** | Vue 3.5.13、TypeScript 5.7、Vite 6.3.4、Pinia 2.3.1（持久化插件）、Vue Router 4.5.1、Element Plus 2.9.9、Axios 1.9.0、Sass、`marked` + `DOMPurify` |
| **管理后台 (`sz-admin`)** | Vue 3.5.13、TypeScript 5.2、Vite 6.3.4、Pinia 2.3.1、Vue Router 4.5.1、Element Plus 2.9.9、Axios 1.9.0、ECharts 6.0、WangEditor 5、VueUse、vue-i18n |
| **基础设施与 DevOps** | MySQL 8.4、Redis 7、RabbitMQ 3.13、PostgreSQL 18、Milvus 2.4.15 / Zilliz Cloud Serverless、Nginx 1.27、Docker Compose、GitHub Actions + GHCR |

---

## 仓库目录结构

```text
.
├── .env.deploy.example                 # 生产/全栈 Docker 部署环境变量模板
├── .github/workflows/ci-cd.yml         # 按模块增量检测、测试、构建推送 GHCR 与自动 CD 流水线
├── docker-compose.build.yaml           # 本地源码构建覆盖编排文件
├── docker-compose.yaml                 # 全栈 Docker Compose 编排（含 2C2G 低内存调优）
├── docs/superpowers/                   # 核心架构设计与实施规格文档
├── sz-boot-parent/                     # Java 21 + Spring Boot 3.5.5 后端父工程
│   ├── Dockerfile
│   ├── config/{dev,local,preview,prod}/# 多环境拆分配置（mysql/redis/mq/oss/sa-token/agent 等）
│   ├── sz-build/ & sz-dependencies/    # 构建基线与统一依赖版本管理
│   ├── sz-common/                      # 通用核心、安全、Redis、OSS、MQ 策略抽象 (sz-common-mq) 等
│   └── sz-service/sz-service-admin/    # 电商业务、Liquibase 迁移、Lua 脚本与 Agent 鉴权透传网关
├── sz-agent/                           # Python 3.12 智能客服与混合 RAG 服务
│   ├── Dockerfile
│   ├── pyproject.toml & uv.lock
│   ├── .env.example
│   ├── docker/milvus/                  # 本地 Milvus 单机配置
│   ├── knowledge_docs/                 # 预置法规与商城售后规范 PDF
│   ├── scripts/ingest_rag.py           # 离线知识库解析与双库入库脚本
│   ├── app/
│   │   ├── main.py                     # FastAPI 入口与生命周期装配
│   │   ├── core/ & common/ & infra/    # 配置、异常、日志、PG Checkpointer 与商城内网客户端
│   │   ├── agents/                     # 意图路由、导购下单、RAG 售后顾问、闲聊与转人工子图
│   │   ├── rag/                        # MinerU 解析、父子切分、BM25+Milvus 混合检索与重排
│   │   └── modules/                    # chat、chat_thread、client_compat、kb_admin、tickets 接口
│   └── tests/                          # Pytest 单测与集成测试
├── sz-pc/                              # C 端 PC 商城前台（Vue 3 + TypeScript + Vite）
│   ├── Dockerfile & nginx/default.conf
│   └── src/                            # 页面视图、API、Pinia 状态与嵌入式 AI 客服组件
└── sz-admin/                           # 中后台运营管理系统（Vue 3 + TypeScript + Vite）
    ├── Dockerfile & nginx/default.conf
    └── src/views/                      # 系统管理 (system)、电商与客服运维 (shop_system)、代码生成 (toolbox)
```

---

## 快速开始与部署指南

### 方式一：Docker Compose 全栈一键部署（推荐）

根编排文件 [`docker-compose.yaml`](./docker-compose.yaml) 已内置面向 **2C2G 低内存环境** 的参数调优（如 MySQL 64M Buffer Pool、Redis 64MB 内存上限、PostgreSQL 32MB `shared_buffers`、JVM `-Xmx384m` + SerialGC）。

#### 1. 准备环境变量

```bash
cp .env.deploy.example .env
```

编辑 `.env`，重点配置以下关键参数：

- **数据库与中间件密码**：`MYSQL_PASSWORD`、`REDIS_PASSWORD`、`RABBITMQ_PASSWORD`、`POSTGRES_PASSWORD`
- **内网互信与鉴权密钥**：`AGENT_INTERNAL_SECRET`（Java 与 `sz-agent` 必须一致）、`SA_TOKEN_JWT_SECRET`
- **大模型与解析凭证**：`DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`、`MINERU_API_TOKEN`
- **向量数据库（二选一）**：
  - **2C2G 低内存推荐（Zilliz Cloud Serverless）**：填写控制台的 `MILVUS_URI`（`https://...`）与 `MILVUS_TOKEN`。
  - **本地自建 Milvus 容器**：设置 `MILVUS_URI=http://milvus:19530` 且 `MILVUS_TOKEN` 留空，并在启动时追加 `--profile local-milvus`。

#### 2. 启动全栈服务

```bash
# 方式 A：直接拉取 GHCR 预构建镜像启动（推荐）
docker compose --env-file .env up -d

# 如使用本地自建 Milvus，请追加 profile 参数：
docker compose --env-file .env --profile local-milvus up -d

# 方式 B：从本地源码构建镜像并启动
docker compose --env-file .env -f docker-compose.yaml -f docker-compose.build.yaml up -d --build
```

> Java 后端启动后会自动执行 Liquibase 脚本（`sz-service-admin` 启动首次约需 30~90 秒完成表结构初始化与健康检查）。

#### 3. 初始化离线 RAG 知识库

服务启动就绪后，执行以下命令将 `sz-agent/knowledge_docs/` 中的预置 PDF 解析并写入 PostgreSQL 与 Milvus / Zilliz Cloud：

```bash
docker exec -it klackcraft-agent python -m scripts.ingest_rag
```

常用可选参数：`--force`（强制重建全量文档）、`--recreate-collection`（Schema 不兼容时重建向量集合）、`--skip-optimize`（跳过大模型 Markdown 整理以加速）。

---

### 方式二：本地源码开发启动

#### 1. 本地环境要求

- **JDK** >= 21（推荐 Eclipse Temurin 21）
- **Maven** >= 3.9
- **Node.js** >= 20
- **Python** >= 3.12 + [`uv`](https://docs.astral.sh/uv/)
- **Docker**（用于快速拉起中间件基础设施）

#### 2. 启动基础中间件

```bash
# 在项目根目录启动 MySQL、Redis、RabbitMQ 与 PostgreSQL
docker compose up -d mysql redis rabbitmq postgres

# 若需在本地运行 Milvus（而非连接 Zilliz Cloud）：
docker compose --profile local-milvus up -d milvus
```

#### 3. 启动 Java 后端（`sz-boot-parent`）

1. 检查 `sz-boot-parent/config/dev/` 下的配置（默认 `SPRING_PROFILES_ACTIVE=dev`，连接本地 `127.0.0.1:3306/klack_shop`、`127.0.0.1:6379`、`127.0.0.1:5672` 与 `http://127.0.0.1:8000`）。
2. 在 IDE 中直接运行 `com.sz.AdminApplication`（位于 `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/AdminApplication.java`），或使用 Maven 打包启动：

```bash
mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am package -DskipTests
java -jar sz-boot-parent/sz-service/sz-service-admin/target/sz-service-admin-*.jar --spring.profiles.active=dev
```

#### 4. 启动 Python AI 服务（`sz-agent`）

```bash
cd sz-agent
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY、DASHSCOPE_API_KEY、MINERU_API_TOKEN，并确保 AGENT_INTERNAL_SECRET 与 Java 端一致

uv sync
# 可选：离线解析并导入知识库文档
uv run python -m scripts.ingest_rag

# 启动 FastAPI 服务
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 5. 启动前端应用

```bash
# 启动 C 端商城前台（默认端口 9850）
cd sz-pc
npm ci
npm run dev

# 另开终端，启动管理后台（本地开发默认端口 9848）
cd sz-admin
npm install --legacy-peer-deps
npm run dev
```

---

## 服务端口与访问地址总览

| 服务 / 中间件 | 容器名称 | Docker 部署端口 | 本地开发端口 | 说明 / 探活与文档地址 |
| :--- | :--- | :--- | :--- | :--- |
| **C 端商城前台 (`sz-pc`)** | `klackcraft-pc-web` | `9850` | `9850` | `http://localhost:9850`（Nginx 反向代理 `/api`） |
| **运营管理后台 (`sz-admin`)** | `klackcraft-admin-web` | `9800` | `9848` | Docker：`http://localhost:9800` / 本地：`http://localhost:9848` |
| **Java 核心后端 (`sz-service-admin`)** | `klackcraft-java-admin` | `9991` | `9991` | API 前缀 `/api`，健康检查 `http://localhost:9991/api/actuator/health` |
| **Python AI 服务 (`sz-agent`)** | `klackcraft-agent` | `8000` | `8000` | 健康检查 `http://localhost:8000/health`，Swagger `http://localhost:8000/docs` |
| **MySQL 8.4** | `klackcraft-mysql` | `3306` | `3306` | 默认库 `klack_shop`（Liquibase 自动管理表结构） |
| **Redis 7** | `klackcraft-redis` | `6379` | `6379` | 缓存、会话与 Lua 原子秒杀 |
| **RabbitMQ 3.13** | `klackcraft-rabbitmq` | `5672` / `15672` | `5672` / `15672` | 管理台 `http://localhost:15672`（默认 `admin/admin`） |
| **PostgreSQL 18** | `klackcraft-postgres` | `5432` | `5432` | 默认库 `kada_cs`（存储会话记忆、工单、父子分块） |
| **Milvus 2.4 (`local-milvus`)** | `klackcraft-milvus` | `19530` / `9091` | `19530` / `9091` | 向量检索端口 `19530`，健康检查 `http://localhost:9091/healthz` |

---

## 测试验证与 CI/CD 流水线

### 本地测试与构建校验

以下命令与 GitHub Actions CI 保持一致：

```bash
# 1. Java 后端单元测试（排除需外部环境的 LiveVerification 与批量造数测试）
mvn -B -f sz-boot-parent/pom.xml \
  -pl sz-service/sz-service-admin -am test \
  -DskipTests=false \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -Dtest='!*LiveVerificationTest,!*BatchGenerateTest'

# 2. Python Agent 单元测试
cd sz-agent && uv run --frozen --extra dev pytest -v

# 3. C 端商城前台类型检查与生产构建
cd sz-pc && npm run type-check && npm run build

# 4. 管理后台生产构建
cd sz-admin && npm run build-only
```

### GitHub Actions CI/CD（[`.github/workflows/ci-cd.yml`](./.github/workflows/ci-cd.yml)）

- **增量变更矩阵**：基于 `dorny/paths-filter` 自动识别 `sz-boot-parent/**`、`sz-agent/**`、`sz-admin/**`、`sz-pc/**` 目录变更，仅运行受影响模块的测试并打包对应多阶段 Docker 镜像；推送 `v*` Tag 或手动触发 `workflow_dispatch`（`build_all=true`）时全量构建。
- **GHCR 镜像发布**：自动登录 `ghcr.io` 并推送带分支、语义化版本、短 SHA 与 `latest` 标签的 `linux/amd64` 镜像。
- **自动部署（CD）**：当仓库配置了 `SERVER_HOST`、`SERVER_USER`、`SERVER_SSH_KEY`（可选 `SERVER_PORT`、`DEPLOY_DIR`、`GHCR_PULL_TOKEN`）Secrets 时，流水线自动通过 SCP 同步 `docker-compose.yaml` 与 Milvus 配置并 SSH 登录目标服务器拉取最新镜像滚动重启。

---

## 相关设计文档与致谢

- [优惠券抢购 MQ 架构改造设计文档](./docs/superpowers/specs/2026-11-25-coupon-seckill-mq-design.md)
- [智能客服 Agent 架构设计文档](./docs/superpowers/specs/2026-11-26-kada-cs-agent-design.md)
- [环境变量部署模板](./.env.deploy.example)
- [Docker Compose 编排文件](./docker-compose.yaml) / [源码构建覆盖文件](./docker-compose.build.yaml)

**致谢与协议说明**：本项目的管理后台底座与脚手架基于开源项目 [Sz-Admin](https://szadmin.cn/)（`sz-boot-parent` 与 `sz-admin` 遵循各自目录下的 Apache-2.0 协议，详见 `LICENSE` 与 `THIRD_PARTY_LICENSE.md`）进行二次开发与业务扩展。
