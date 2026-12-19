# 后台客服知识库 RAG 检索调试跨端契约

- **Feature**: `kb-rag-search-debug`
- **基线分支**: `DolphinZzz/feat-mineru-pdf-image` (`aa835fc`)
- **文档状态**: 已确认（Contract-First 唯一事实源）
- **Human Gate**: 无（纯只读调试能力，不涉及资金、权限体系核心改造、删表或不可逆数据迁移）

---

## 1. 背景与目标

在后台管理端「客服知识库管理」（`sz-admin` -> `/shop/cs-knowledge`）新增 **RAG 检索调试（召回与精排测试）** 入口：
1. 允许运营/开发人员输入任意测试问题（如 `VGN s99的按键背光RGB灯效有哪些？`），指定分类或单个知识库文档及单次调优参数，直接发起真实线上混合检索链路。
2. 完整透出检索各阶段过程数据：**查询规划（Query Rewrite / Multi-hop / HyDE）** → **稠密（Dense）+ 稀疏（BM25）子查询召回** → **RRF 粗排融合候选** → **Rerank 精排与阈值过滤（含排名变化与降级标记）** → **PostgreSQL 父块回溯与说明书插图回补** → **可选大模型参考回答**。
3. 支持前端在调试抽屉内对最终精排父块进行轻量人工标注（「相关」/「不相关」），实时计算本次检索的 `Precision@K` 等质量指标，方便手动验证 RAG 准确率与召回率。

---

## 2. 数据模型与迁移要点

- **数据库变更**：**无新增表、无字段变更、无 Liquibase / Alembic 迁移**。
- **持久化策略**：
  - `POST /admin/cs/kb/search-debug` 与 `POST /internal/cs/admin/kb/search-debug` 均为**纯只读检索调试接口**，不写入 `cs_sessions`、`cs_messages`、`kb_documents` 或任何业务/向量数据。
  - 人工相关性标注（相关/不相关）及 `Precision@K` 统计仅保存在前端当前调试抽屉会话内存态，切换查询或关闭抽屉即重置，不落库。

---

## 3. 接口与鉴权契约

### 3.1 管理端网关透传接口（Java `sz-boot-parent`）

- **Endpoint**: `POST /admin/cs/kb/search-debug`
- **Controller**: `com.sz.admin.shop_system.agent.controller.AdminCsController#searchDebugKb`
- **鉴权与注解**：
  - `@Operation(summary = "管理端知识库 RAG 检索与精排调试")`
  - `@SaCheckLogin`
  - `@SaCheckPermission("cs.kb.query_table")`（复用既有知识库只读权限，不修改 RBAC 核心或新增菜单 SQL）
  - `@DebounceIgnore`
- **透传目标**: `POST /internal/cs/admin/kb/search-debug`（透传请求体 JSON、安全清洗后的请求头与 `currentAdminIdentity()`）
- **超时约定**:
  - 在 `AgentProxyService` 新增带 `Duration timeout` 重载的 `forwardJson` 方法，原有无参超时重载默认 `30s`（`JSON_REQUEST_TIMEOUT`）保持完全不变。
  - `searchDebugKb` 显式使用 **`60s`** 请求超时（覆盖查询重写 + 向量嵌入 + Milvus 检索 + Rerank + 可选 DeepSeek 参考回答耗时）。
- **网关测试要求**:
  - `AgentProxyServiceTest` 的 `expectedAdminPermissions` 同步登记 `Map.entry("searchDebugKb", "cs.kb.query_table")`，管理端端点总数断言从 `10` 更新为 `11`。
  - 补充 `/admin/cs/kb/search-debug` 透传行为及身份头转发单元测试。

### 3.2 内部 AI 服务接口（Python `sz-agent`）

- **Endpoint**: `POST /internal/cs/admin/kb/search-debug`
- **路由归属**: `app/modules/kb_admin/router.py`（继承路由器级依赖 `Depends(verify_internal_secret)`，强制校验 `X-Internal-Secret`）
- **请求/响应模型**: `app/modules/kb_admin/schemas.py`

### 3.3 Request JSON Schema (`KbSearchDebugRequest`)

```json
{
  "query": "VGN s99的按键背光RGB灯效有哪些？",
  "categories": ["product_guide"],
  "doc_id": null,
  "product_id": null,
  "top_k": 4,
  "fetch_k": 12,
  "rerank_top_n": null,
  "rerank_min_score": null,
  "enable_query_rewrite": true,
  "enable_hyde": true,
  "enable_multi_hop": true,
  "enable_rerank": true,
  "enable_image_backfill": true,
  "generate_answer": false
}
```

| 字段 | 类型 | 必填 | 默认值 | 校验与业务规则 |
|---|---|---|---|---|
| `query` | `string` | 是 | - | 去除首尾空白后长度 `1..500`，全空白返回 `422` |
| `categories` | `string[] \| null` | 否 | `null` | 每项必须在 `{"consumer_law", "mall_policy", "faq", "product_guide"}` 内，后端去重保序；`[]` 归一化为 `null`（表示全部分类）；含非法值返回 `422` |
| `doc_id` | `string \| null` | 否 | `null` | 非空时必须为合法 UUID 格式（空字符串视为 `null`），否则返回 `422` |
| `product_id` | `int \| null` | 否 | `null` | 非空时必须 `>= 1`，否则返回 `422` |
| `top_k` | `int` | 否 | `4` | 范围 `1..20`，最终返回精排父块数量上限（不包含额外回补插图父块） |
| `fetch_k` | `int` | 否 | `12` | 范围 `1..50`，每个子查询在 Dense / Sparse 单路召回条数上限 |
| `rerank_top_n` | `int \| null` | 否 | `null` | 非空时范围 `1..50`；为 `null` 时按线上默认 `max(top_k * 2, 6)` 计算 |
| `rerank_min_score` | `float \| null` | 否 | `null` | 非空时范围 `0.0..1.0`；为 `null` 时取 `settings.rag.rerank_min_score` |
| `enable_query_rewrite` | `bool` | 否 | `true` | 是否启用查询改写 |
| `enable_hyde` | `bool` | 否 | `true` | 是否启用 HyDE 假设性文档拼接稠密检索 |
| `enable_multi_hop` | `bool` | 否 | `true` | 是否启用多跳子查询拆解（最多 3 个子查询） |
| `enable_rerank` | `bool` | 否 | `true` | `true` 走 Reranker 重排；`false` 跳过 Reranker 直接按 RRF 分数与顺序回溯父块 |
| `enable_image_backfill` | `bool` | 否 | `true` | `true` 且存在命中父块时执行 `find_related_image_parents(..., max_extra=1)` 补全视觉插图父块（标记 `is_image_backfill=true`） |
| `generate_answer` | `bool` | 否 | `false` | 默认关闭；`true` 且 `final_parents` 非空时调用 DeepSeek 仅依据本次召回父块生成参考答案（不落库、不中断检索返回） |

### 3.4 Response JSON Schema (`KbSearchDebugResponse`)

```json
{
  "query": "VGN s99的按键背光RGB灯效有哪些？",
  "effective_params": {
    "categories": ["product_guide"],
    "doc_id": null,
    "product_id": null,
    "top_k": 4,
    "fetch_k": 12,
    "rerank_window_size": 24,
    "rerank_top_n": 8,
    "rerank_min_score": 0.15,
    "enable_query_rewrite": true,
    "enable_hyde": true,
    "enable_multi_hop": true,
    "enable_rerank": true,
    "enable_image_backfill": true,
    "generate_answer": false
  },
  "query_plan": {
    "original_query": "VGN s99的按键背光RGB灯效有哪些？",
    "rewritten_query": "VGN S99 机械键盘 按键背光 RGB 灯效模式与调节方法",
    "sub_queries": ["VGN S99 按键背光 RGB 灯效模式"],
    "hyde_document": "...",
    "is_multi_hop": false,
    "fallback_used": false,
    "elapsed_ms": 412.3
  },
  "retrieval_process": {
    "sub_query_traces": [
      {
        "sub_query": "VGN S99 按键背光 RGB 灯效模式",
        "dense_query": "VGN S99 按键背光 RGB 灯效模式\n...",
        "dense_hit_count": 12,
        "sparse_hit_count": 8,
        "dense_hits": [
          {
            "chunk_id": "sub_001",
            "parent_id": "parent_uuid",
            "doc_id": "doc_uuid",
            "clause_name": "VGN S99 说明书",
            "category": "product_guide",
            "section_path": ["VGN S99 说明书", "05 灯效调节"],
            "page": 1,
            "chunk_index": 3,
            "content": "...",
            "score": 0.8421,
            "rank": 1,
            "channel": "dense"
          }
        ],
        "sparse_hits": []
      }
    ],
    "rrf_candidates": [
      {
        "chunk_id": "sub_001",
        "parent_id": "parent_uuid",
        "doc_id": "doc_uuid",
        "clause_name": "VGN S99 说明书",
        "category": "product_guide",
        "section_path": ["VGN S99 说明书", "05 灯效调节"],
        "page": 1,
        "chunk_index": 3,
        "content": "...",
        "rrf_score": 0.0328,
        "rrf_rank": 1,
        "dense_rank": 1,
        "dense_score": 0.8421,
        "sparse_rank": 2,
        "sparse_score": 14.32,
        "in_rerank_window": true
      }
    ],
    "rerank_stage": {
      "enabled": true,
      "model": "gte-rerank-v2",
      "rerank_query": "VGN S99 机械键盘 按键背光 RGB 灯效模式与调节方法",
      "input_count": 18,
      "returned_count": 6,
      "filtered_out_count": 2,
      "min_score": 0.15,
      "fallback_used": false,
      "fallback_reason": null,
      "elapsed_ms": 235.8,
      "items": [
        {
          "chunk_id": "sub_001",
          "parent_id": "parent_uuid",
          "doc_id": "doc_uuid",
          "clause_name": "VGN S99 说明书",
          "category": "product_guide",
          "section_path": ["VGN S99 说明书", "05 灯效调节"],
          "page": 1,
          "chunk_index": 3,
          "content": "...",
          "rrf_rank": 1,
          "rrf_score": 0.0328,
          "rerank_rank": 1,
          "rerank_score": 0.9124,
          "rank_delta": 0,
          "passed_threshold": true,
          "selected_for_parent": true
        }
      ]
    },
    "stage_timings_ms": {
      "query_transform": 412.3,
      "vector_recall": 185.4,
      "rrf_merge": 1.2,
      "rerank": 235.8,
      "parent_fetch": 14.6,
      "image_backfill": 0.0,
      "answer_generation": 0.0,
      "total": 849.3
    }
  },
  "final_parents": [
    {
      "rank": 1,
      "parent_id": "parent_uuid",
      "doc_id": "doc_uuid",
      "product_id": 12,
      "clause_name": "VGN S99 说明书",
      "category": "product_guide",
      "section_path": ["VGN S99 说明书", "05 灯效调节"],
      "page": 1,
      "score": 0.9124,
      "score_source": "rerank",
      "is_image_backfill": false,
      "content": "...",
      "images": [
        {
          "url": "https://cdn.example.com/kb-assets/doc_uuid/s04-f0.png",
          "caption": "灯效按键示意图"
        }
      ],
      "matched_children": [
        {
          "chunk_id": "sub_001",
          "chunk_index": 3,
          "page": 1,
          "content": "...",
          "score": 0.9124,
          "rrf_rank": 1,
          "rerank_rank": 1
        }
      ],
      "metadata": {
        "source": "knowledge_docs/vgn_s99.pdf",
        "filename": "vgn_s99.pdf",
        "page": 1,
        "chunk_id": "parent_004",
        "chunk_index": 4,
        "total_chunks": 12,
        "chunk_size": 328
      }
    }
  ],
  "generated_answer": {
    "enabled": false,
    "model": null,
    "answer": null,
    "elapsed_ms": 0.0,
    "error": null
  },
  "summary": {
    "dense_total_hits": 12,
    "sparse_total_hits": 8,
    "rrf_candidate_count": 18,
    "rerank_input_count": 18,
    "rerank_passed_count": 6,
    "rerank_filtered_count": 2,
    "final_parent_count": 4,
    "image_backfill_count": 0
  }
}
```

#### 关键字段语义与边界约定
1. **`rerank_window_size`**: 按生产逻辑取值 `max(fetch_k * 2, 16)`；`rrf_candidates` 返回全部 RRF 融合去重后的子块（并标明 `in_rerank_window`），方便排查高 rank 未进入 Rerank 窗口的情况。
2. **`rerank_stage.items`**:
   - 包含所有送入 Rerank 的候选（`in_rerank_window == true`）；若关闭 Rerank（`enable_rerank=false`），`items` 可为空列表且 `enabled=false`、`returned_count=0`、`filtered_out_count=0`。
   - **必须保留被 `min_score` 过滤掉的候选**：由 `DashScopeReranker.arerank_with_trace` 保留模型返回的全部打分项，对 `< min_score` 的项设置 `passed_threshold: false`、`selected_for_parent: false`，但保留其真实 `rerank_score` 与排序位置 `rerank_rank`，`filtered_out_count` 统计这些被过滤项数量。
   - **禁止二次静默降级覆盖分数**：若 Reranker 接口报错或未配置 `DASHSCOPE_API_KEY`，`rerank_stage.fallback_used = true`，`fallback_reason` 记录脱敏中文原因（如 `"未配置 DASHSCOPE_API_KEY，已降级为 RRF 排序"` 或 `"Reranker 调用异常，已降级为 RRF 排序"`，禁止泄露 key/header），并将 `final_parents[*].score_source` 置为 `"rrf"`。
   - **`rank_delta`**: 当 `rerank_rank` 非空时计算为 `rrf_rank - rerank_rank`（正值代表 Rerank 后排名上升，负值代表下降，0 代表不变）；`rerank_rank` 为 `null`（未被模型 `top_n` 返回且无分值）时 `rank_delta = null`。
3. **`final_parents`**:
   - 按最终展示顺序排列，`rank` 从 `1` 递增；
   - 由常规检索选出的父块：`is_image_backfill = false`，`score_source` 为 `"rerank"`（Rerank 正常启用且未降级）或 `"rrf"`（关闭 Rerank 或 Rerank 降级）；
   - 由 `find_related_image_parents` 回补的父块：`is_image_backfill = true`，`score_source = "image_backfill"`，`matched_children = []`；
   - `images` 从 `parent.metadata_json.images` 提取并过滤非 `http://` / `https://` 链接；
   - `metadata` 复用既有 `KbChunkMetadataResponse` 结构（标准 7 项切片 metadata）。
4. **`generated_answer`**:
   - 当 `generate_answer = false` 时：`enabled=false, model=null, answer=null, elapsed_ms=0.0, error=null`。
   - 当 `generate_answer = true` 且 `final_parents` 为空时：`enabled=true, model=null, answer=null, elapsed_ms=0.0, error="未检索到可用依据，已跳过参考回答生成"`。
   - 当 `generate_answer = true` 且 `final_parents` 非空时：使用 `settings.llm`（DeepSeek）以只读问答 Prompt（严禁编造、只能依据传入的 `final_parents` 正文与 `images` 作答）生成参考答案；若未配置 `DEEPSEEK_API_KEY` 或调用失败，**不抛出 HTTP 500**，而是填写脱敏中文 `error` 并正常返回全量检索过程数据。

### 3.5 错误码约定

| HTTP 状态码 | 场景 | 返回格式 |
|---|---|---|
| `401` / `403` | 管理端未登录或无 `cs.kb.query_table` 权限；内网 `X-Internal-Secret` 校验失败 | Java / FastAPI 标准错误响应 |
| `422` | `query` 为空或超长、非法 `categories`、非法 UUID 格式 `doc_id`、`top_k`/`fetch_k`/`rerank_min_score` 越界 | FastAPI `detail` |
| `502` / `503` | Milvus 集合不可用、Embedding 模型鉴权/连接失败、PostgreSQL 不可达 | FastAPI `{"detail": "..."}`（脱敏中文说明，严禁输出环境变量值、API Key 或堆栈） |

---

## 4. 向后兼容性与实现约束

### 4.1 后端兼容性约束（`sz-agent` + `sz-boot-parent`）
1. **严禁破坏线上接口与签名**：
   - `QueryTransformer.transform(query, conversation_context="")` 保留原签名与行为，新增 `transform_with_overrides(query, conversation_context="", *, enable_rewrite=None, enable_hyde=None, enable_multi_hop=None) -> tuple[QueryPlan, bool]`（第 2 个返回值表示是否发生异常/无模型降级）。
   - `DashScopeReranker.arerank(query, candidates, *, top_n, min_score=0.0)` 保留原签名与行为，新增 `arerank_with_trace(...)` 返回完整 `RerankTraceResult`（包含被过滤项、未返回项及 `fallback_used`/`fallback_reason`）。
   - `ParentChunkRetriever.retrieve(...)` 保留原签名与行为，新增 `retrieve_with_trace(...)` 执行完整分步追踪并返回调试所需结构化 trace。
2. **禁止泄露敏感信息**：任何 `fallback_reason`、`generated_answer.error`、HTTP `detail` 均需对异常文本做长度限制与脱敏，严禁出现 `Bearer `、API Key 或数据库连接串。
3. **Java `AgentProxyService` 兼容**：保留原 5 参 `forwardJson(...)` 签名并委托给带 `Duration timeout` 的重载，不影响现有任何接口超时策略。

### 4.2 前端实现与安全约束（`sz-admin`）
1. **入口与权限**：在 `sz-admin/src/views/shop_system/csKnowledge/index.vue` 的 `#tableHeader` 区域新增「检索调试」按钮（`v-auth="'cs.kb.query_table'"`），打开 `KbSearchDebugDrawer.vue`（参考 `KbChunkViewerDrawer.vue` 宽抽屉样式，宽度建议 `1060px`）。
2. **核心交互**：
   - 查询输入区：支持回车触发检索，提供示例快捷填充（如 `VGN s99的按键背光RGB灯效有哪些？`、`V98Pro V3 有线模式开关拨到哪`）。
   - 基础筛选：文档分类多选（`KB_DOCUMENT_CATEGORY_OPTIONS`）与指定文档单选（复用 `getKbDocumentListApi({ status: 'INDEXED', limit: 100 })` 下拉加载已入库文档，支持清空与本地关键字过滤）。
   - 折叠高级参数：`top_k`（1–20，默认 4）、`fetch_k`（1–50，默认 12）、`rerank_min_score`（0–1 步长 0.05，默认 0.15）、开关 `enable_query_rewrite` / `enable_hyde` / `enable_multi_hop` / `enable_rerank` / `enable_image_backfill`、`generate_answer`（默认关闭）。
   - 概览指标条：展示 `total` 耗时、`dense_total_hits` / `sparse_total_hits`、`rrf_candidate_count`、`rerank_passed_count` / `rerank_filtered_count`（若 `rerank_stage.fallback_used` 为真则显示醒目 warning tag 与原因）、`final_parent_count`（含回补标记），以及当前会话人工标注统计（`已标注 X/K`，`Precision@K = XX%`）。
   - 可选参考回答卡片：仅当 `generated_answer.enabled` 为 true 时渲染，展示模型名、耗时、回答内容或脱敏 `error` 提示。
   - 3 个 Tab 视图：
     1. **最终精排父块（`final_parents`）**：按 `rank` 展示父块卡片、`score` 与 `score_source` 标签、`is_image_backfill` 标识、章节路径、命中子块展开（展示 `rrf_rank` / `rerank_rank` / `score`）、仅允许 `http://` / `https://` URL 的 `<el-image>` 插图预览，以及每张卡片独立的「相关 / 不相关 / 清除」标注按钮组。
     2. **粗排 vs 精排对比（RRF vs Rerank）**：表格展示 `rrf_rank`、`rrf_score`、`rerank_rank`、`rerank_score`、`rank_delta`（上升↑ / 下降↓ / 持平）、`dense_rank` / `sparse_rank`、状态标签（`通过阈值并入选` / `通过阈值未进TopK` / `低于阈值过滤` / `未在TopN返回`）与子块文本预览（可点击展开全文）。
     3. **查询规划与检索过程**：展示 `original_query` → `rewritten_query`、`is_multi_hop`、`sub_queries`、`hyde_document`、各阶段耗时分布，以及每个子查询的 `dense_hits` 与 `sparse_hits` 召回明细。
3. **安全与工程规范**：
   - **严禁使用 `v-html`** 渲染知识库切片文本、HyDE 文档、Markdown 或大模型回答（统一使用文本插值 + `white-space: pre-wrap`）。
   - 插图 URL 必须校验 `^https?://` 后再传给 `<el-image>`。
   - 严禁安装新的 npm 依赖，不修改 `package.json` / `pnpm-lock.yaml` / `package-lock.json`。
   - `searchDebugKbApi` 显式设置 `timeout: 65000`；组件内需具备请求序列号 `searchSeq` 防竞态覆盖、`searching` 防连点锁与抽屉关闭状态安全清理。

---

## 5. 并行开发边界（Owned Paths）

为保证多 Git Worktree 并行开发零合并冲突，各方写入边界严格互斥：

| 角色 | 写入白名单 (`Owned Paths`) | 禁止触碰 |
|---|---|---|
| `@开发-领导` | `docs/contracts/kb-rag-search-debug.md` | 任何源码、迁移脚本、配置文件 |
| `@开发-后端` | `sz-agent/app/rag/query_transform.py`<br>`sz-agent/app/rag/reranker.py`<br>`sz-agent/app/rag/retriever.py`<br>`sz-agent/app/modules/kb_admin/schemas.py`<br>`sz-agent/app/modules/kb_admin/router.py`<br>`sz-agent/tests/test_kb_search_debug.py`<br>`sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/controller/AdminCsController.java`<br>`sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/service/AgentProxyService.java`<br>`sz-boot-parent/sz-service/sz-service-admin/src/test/java/com/sz/admin/shop_system/agent/AgentProxyServiceTest.java` | `sz-admin/`、`sz-pc/`、`docs/`、真实 `.env` |
| `@开发-前端` | `sz-admin/src/api/types/shop_system/cs.ts`<br>`sz-admin/src/api/modules/shop_system/cs.ts`<br>`sz-admin/src/views/shop_system/csKnowledge/index.vue`<br>`sz-admin/src/views/shop_system/csKnowledge/components/KbSearchDebugDrawer.vue` | `sz-agent/`、`sz-boot-parent/`、`sz-pc/`、`docs/`、锁文件 |

---

## 6. 测试与验收标准

### 6.1 白盒测试验收标准（`@开发-测试白盒` / 单测）
- **Python (`sz-agent`)**：
  1. `QueryTransformer.transform_with_overrides` 在不同开关组合（关闭 rewrite / 关闭 hyde / 关闭 multi-hop）下均正确保留或改写查询，异常/无 key 时 `fallback_used=True`。
  2. `DashScopeReranker.arerank_with_trace` 正确保留低于 `min_score` 的过滤项（`passed_threshold=False`），`fallback_used=True` 仅在无 key 或异常时触发且错误原因不含敏感密钥。
  3. `ParentChunkRetriever.retrieve_with_trace` 正确计算 `rrf_candidates`（含 `dense_rank`/`sparse_rank`/`in_rerank_window`）、`rank_delta = rrf_rank - rerank_rank`、`enable_rerank=False` 直通 RRF、`enable_image_backfill=True` 时回补父块标记 `is_image_backfill=True`、`categories` 与 `doc_id` 过滤透传。
  4. `POST /internal/cs/admin/kb/search-debug`：鉴权校验（无/错 `X-Internal-Secret` 拒绝）、参数边界校验（空 query / 非法 category / 非法 doc_id UUID 返回 `422`）、`generate_answer=False` 不调用 LLM、`generate_answer=True` 正常返回及异常降级不破坏主响应。
  5. 既有线上 `ParentChunkRetriever.retrieve()` 行为与现有全部测试保持 100% 通过。
- **Java (`sz-boot-parent`)**：
  - `AgentProxyServiceTest` 全量通过，`AdminCsController` 11 个端点权限注解断言与 `/admin/cs/kb/search-debug` 透传测试通过。
- **前端 (`sz-admin`)**：
  - `npm run type-check`（修改文件与 `csKnowledge/*` 0 错误）、`eslint` 0 errors/warnings、`prettier --check` 通过、`npm run build-only` 构建成功；代码静态检查无 `v-html`、无非 `http/https` 图片渲染。

### 6.2 黑盒端到端验收标准（`@开发-测试黑盒`）
1. **权限门禁**：未登录调用 `POST /admin/cs/kb/search-debug` 返回未登录错误；无 `cs.kb.query_table` 权限账号不可见按钮且接口返回无权限错误。
2. **真实检索过程核验**：在本地合流后环境登录 `sz-admin` 打开「客服知识库管理」→ 点击「检索调试」→ 输入 `VGN s99的按键背光RGB灯效有哪些？`（及 `V98Pro V3 有线模式开关拨到哪`），验证：
   - 正常展示查询规划（改写查询 / 子查询 / HyDE）、子查询稠密/稀疏召回明细、RRF 粗排与 Rerank 精排对比（含分值与升降序标记）、最终精排父块与关联插图；
   - 调整 `rerank_min_score`（如 `0.15` vs `0.8`）与关闭 `enable_rerank`，观察过滤条数与 `score_source` 变化符合预期；
   - 勾选「同时生成大模型参考答案」能返回基于检索片段的回答且未污染在线 `cs_sessions` / `cs_messages`；
   - 手动点击「相关 / 不相关」标注按钮，顶部 `Precision@K` 指标实时准确刷新。

---

## 7. 风险清单与人工门禁

- **风险 1（外部模型超时）**：启用 HyDE + Rerank + 可选 DeepSeek 回答时总耗时可能接近 `15s–40s`。通过 Java 网关 `60s` 超时与前端 `65s` 超时覆盖，且大模型参考回答默认关闭、异常时降级写入 `generated_answer.error` 而不影响检索结果返回。
- **风险 2（测试环境数据依赖）**：真实 RAG 召回验证依赖 Milvus 集合、PostgreSQL 切片与真实 `DASHSCOPE_API_KEY` / `DEEPSEEK_API_KEY`；若目标查询对应型号说明书尚未入库，需在测试时确认已入库或先上传对应说明书。
- **人工门禁（Human Gate）**：**无**。
