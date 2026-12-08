# VGN / IQUNIX / ATK / MelGeek Keyboard Catalog & Official Manual RAG Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 10 real keyboards (with multi-SKU specs & OSS-hosted images) across VGN (mandatory V98Pro), IQUNIX, ATK, and MelGeek into KlackShop MySQL, acquire and vectorize their official manuals into PostgreSQL + Milvus under `category="product_guide"`, and wire product-manual RAG retrieval into `sz-agent`'s online customer service.

**Architecture:** Offline data ingestion pairs deterministic MySQL product IDs (`15..24` via idempotent Liquibase SQL `019_keyboard_brands_seed.sql`) with a static `manuals_manifest.json` so `ingest_rag.py` tags every manual's parent/child chunks with `category="product_guide"` and its exact `product_id`. Online retrieval splits `QueryTransformer` by domain (`policy` vs `product_guide`), isolates `retrieve_policy_clause` from manuals, introduces `retrieve_product_manual` (with automatic `product_id` fallback), and routes manual/usage questions to a dedicated `product_guide` advisor while also mounting `retrieve_product_manual` on `recommend_order` for mid-shopping follow-ups.

**Tech Stack:** Python 3.12 (`uv`, LangChain/LangGraph 1.0, SQLAlchemy 2.0, PyMilvus, ReportLab, PyPDF, MinerU, Pytest), MySQL 8.4 (Liquibase SQL), PostgreSQL 18, Milvus 2.4, Qiniu S3-compatible OSS (`klackshop`).

**Spec:** `docs/superpowers/specs/2026-12-08-keyboard-catalog-and-manual-rag-design.md`

## Global Constraints

- Explicit `shop_product.id` range `15..24` (existing products `1..14` must remain untouched); `VGN V98Pro` (`id=15`) is mandatory.
- Every seeded keyboard must match existing `shop_product` conventions: `express_id=1`, `express_name='顺丰快递'`, `is_postage=1`, `postage=0.00`, `unit_name='把'`, `give_integral = ROUND(price * 100, 2)`, `is_show=1`, `is_del=0`, `activity='0'`, `is_customizable=0` on all new SKUs, exactly 1 `is_default=1` SKU per product, `shop_product.price = MIN(sku.price)`, `shop_product.stock = SUM(sku.stock)`.
- Liquibase script path: `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql`, `--liquibase formatted sql`, fully idempotent on repeated execution.
- Product images hosted on Qiniu OSS (`http://toxug0ns7.sabkt.gdipper.com/product/20261208/...`) with HTTP 200 verification (fallback to HTTP 200 verified official CDN URL only if OSS upload is blocked).
- Manual PDFs stored in `sz-agent/knowledge_docs/` named `11_<slug>_manual.pdf` .. `20_<slug>_manual.pdf`, registered 1:1 with `product_id` `15..24` in `sz-agent/knowledge_docs/manuals_manifest.json` (`category="product_guide"`). Existing 4 policy PDFs (`01_`..`04_`) must remain intact.
- Do not modify `sz-pc`, `sz-admin`, or `sz-boot-parent` Java source code.
- Never fabricate keyboard shortcuts or hardware specifications; AI responses must cite manual title, section, and page numbers from retrieved chunks.

## Review Focus

- `retrieve_product_manual` called with a wrong/sibling `product_id` (0 hits) must automatically retry with `product_id=None` within `categories=["product_guide"]` instead of returning empty — pinned in Task 2.
- `retrieve_policy_clause` called with `category=None` must filter to `["consumer_law", "mall_policy", "faq"]` so keyboard manuals never leak into after-sales legal answers — pinned in Task 2.
- Keyboard manual content containing hardware syntax (`FN + \|`, `2.4G`, `RGB`, `status LED`, `0.02mm RT`) must be preserved intact by `retrieve_product_manual` without destructive policy-regex stripping — pinned in Task 2.
- `ingest_rag.py` run when `manuals_manifest.json` is absent or when re-running with `--force` after metadata updates must never crash or create duplicate `kb_documents` rows, and must propagate `product_id` — pinned in Task 1.
- Unauthenticated guest users asking a manual question (`product_guide` intent) or asking a manual follow-up inside `recommend_order` must both have `retrieve_product_manual` available without accessing user addresses or order creation tools — pinned in Task 3.

---

## File Structure

| File | Action | Responsibility |
| :--- | :---: | :--- |
| `sz-agent/app/rag/pipeline.py` | Modify | Add `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` and branch `_optimize_markdown` by `doc.category` |
| `sz-agent/scripts/ingest_rag.py` | Modify | Load `manuals_manifest.json`, resolve `(title, category, product_id)`, pass `product_id` to `pipeline.ingest_document` |
| `sz-agent/app/rag/query_transform.py` | Modify | Add `PRODUCT_GUIDE_QUERY_TRANSFORM_PROMPT` and `domain` parameter to `QueryTransformer.transform` |
| `sz-agent/app/rag/retriever.py` | Modify | Pass `domain="product_guide"` to `QueryTransformer` when `categories == ["product_guide"]` |
| `sz-agent/app/agents/tools.py` | Modify | Isolate `retrieve_policy_clause` default categories; add `retrieve_product_manual` tool with `product_id` fallback |
| `sz-agent/app/agents/schemas.py` | Modify | Add `"product_guide"` to `Intent` literal |
| `sz-agent/app/agents/intent_router.py` | Modify | Add `product_guide` classification rules to `SYSTEM_PROMPT` |
| `sz-agent/app/agents/product_guide_advisor.py` | Create | Dedicated product manual advisor agent (`init_product_guide_advisor`) |
| `sz-agent/app/agents/shopping_tools.py` | Modify | Export `retrieve_product_manual` in `SHOPPING_TOOLS` & `GUEST_SHOPPING_TOOLS` |
| `sz-agent/app/agents/recommend_order.py` | Modify | Add manual-lookup guidance to `SHOPPING_ADVISOR_SYSTEM_PROMPT` & `GUEST_SHOPPING_ADVISOR_SYSTEM_PROMPT` |
| `sz-agent/app/agents/orchestrator.py` | Modify | Register `product_guide` node and `route_node` transition |
| `sz-agent/tests/test_product_manual_rag.py` | Create | Comprehensive unit tests covering Tasks 1–3 and all 5 Review Focus items |
| `sz-boot-parent/.../1.3.0/019_keyboard_brands_seed.sql` | Create | Idempotent Liquibase SQL seeding 10 keyboards (`id` `15..24`), attrs, and SKUs |
| `sz-agent/knowledge_docs/manuals_manifest.json` | Create | Static metadata manifest mapping 10 manual PDFs to `product_id` `15..24` |
| `sz-agent/knowledge_docs/11_*.pdf` .. `20_*.pdf` | Create | 10 official keyboard manual PDFs |

---

### Task 1: Offline RAG Pipeline & Manifest Ingestion Upgrade

**Files:**
- Modify: `sz-agent/app/rag/pipeline.py:30-40,157-208,403-407`
- Modify: `sz-agent/scripts/ingest_rag.py:20-160`
- Test: `sz-agent/tests/test_product_manual_rag.py`

**Interfaces:**
- Consumes: `RAGPipeline.ingest_document(doc_id, *, product_id=None, ...)` in `sz-agent/app/rag/pipeline.py`
- Produces:
  - `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT: str` in `sz-agent/app/rag/pipeline.py`
  - `RAGPipeline._optimize_markdown(self, raw_markdown: str, doc_title: str, *, category: str = "mall_policy") -> str`
  - `load_manuals_manifest(docs_dir: Path) -> dict[str, dict[str, Any]]` in `sz-agent/scripts/ingest_rag.py`
  - `resolve_document_metadata(pdf_path: Path, manifest: dict[str, dict[str, Any]] | None = None) -> tuple[str, str, int | None]` in `sz-agent/scripts/ingest_rag.py`

- [ ] **Step 1: Write failing tests for manifest resolution, missing manifest handling, manual optimization prompt selection, and `product_id` propagation**

Create `sz-agent/tests/test_product_manual_rag.py` with tests:
- `test_load_manuals_manifest_missing_file_returns_empty(tmp_path)`: calling `load_manuals_manifest(tmp_path)` returns `{}`.
- `test_resolve_document_metadata_uses_manifest_and_falls_back(tmp_path)`: write `manuals_manifest.json` containing `{"file_name": "11_vgn_v98pro_manual.pdf", "title": "VGN V98Pro 官方说明书", "category": "product_guide", "product_id": 15}`; assert `resolve_document_metadata` returns `("VGN V98Pro 官方说明书", "product_guide", 15)` for the manifest entry and `("中华人民共和国消费者权益保护法", "consumer_law", None)` for `01_consumer_rights_protection_law.pdf`.
- `test_pipeline_optimize_markdown_uses_manual_prompt_for_product_guide()`: pass a fake optimizer model capturing system prompt messages; assert `category="product_guide"` sends `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` (containing `"FN"` / `"快捷键"` preservation instructions) whereas `category="mall_policy"` sends `MARKDOWN_OPTIMIZATION_PROMPT`.
- `test_run_ingest_propagates_product_id_and_updates_metadata_on_force(tmp_path)`: using SQLite in-memory async session + mocked `RAGPipeline.ingest_document` + fake PDF + `manuals_manifest.json`, verify `ingest_document` is called with `product_id=15`, and re-running with `force=True` after changing manifest `title` updates the existing `KbDocument` row without creating a duplicate.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest tests/test_product_manual_rag.py -v`
Expected: FAIL (`ImportError` for `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT`, `load_manuals_manifest`, `resolve_document_metadata`).

- [ ] **Step 3: Implement `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` and category branching in `sz-agent/app/rag/pipeline.py`**

- Define `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` instructing DeepSeek to structure keyboard user manuals (`# 型号官方使用说明书`, `## 连接模式与配对`, `## 灯光效果与快捷键`, `## 系统切换与指示灯`, `## 恢复出厂与驱动配置`, `## 规格参数`), keep all FN key combinations/LED colors/timings/driver URLs verbatim, format shortcut lists cleanly as Markdown tables or bullet lists, and remove page-number noise.
- Update `_optimize_markdown(self, raw_markdown: str, doc_title: str, *, category: str = "mall_policy") -> str` to pick `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` when `category == "product_guide"`, else `MARKDOWN_OPTIMIZATION_PROMPT`.
- Update `ingest_document` call site (`line 406`) to pass `category=doc.category`.

- [ ] **Step 4: Implement manifest loading and `product_id` propagation in `sz-agent/scripts/ingest_rag.py`**

- Add `MANIFEST_FILENAME = "manuals_manifest.json"`, `load_manuals_manifest(docs_dir: Path) -> dict[str, dict[str, Any]]` (returns `{}` when absent; parses JSON list indexed by `file_name` and raises clear `ValueError` only on malformed JSON), and `resolve_document_metadata(pdf_path: Path, manifest: dict[str, dict[str, Any]] | None = None) -> tuple[str, str, int | None]`.
- In `run_ingest(...)`: load manifest once; call `resolve_document_metadata`; when `doc` already exists, also refresh `doc.title = title` and `doc.category = category`; pass `product_id=product_id` into `pipeline.ingest_document(...)`.

- [ ] **Step 5: Run tests to verify Task 1 passes**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest tests/test_product_manual_rag.py tests/test_rag.py -v`
Expected: PASS (all new Task 1 tests + all existing RAG tests).

- [ ] **Step 6: Commit Task 1**

```bash
git -C /Users/car/Project/KlackShop add sz-agent/app/rag/pipeline.py sz-agent/scripts/ingest_rag.py sz-agent/tests/test_product_manual_rag.py
git -C /Users/car/Project/KlackShop commit -m "feat(rag): 支持产品说明书清单 product_id 透传与手册专用 Markdown 优化"
```

---

### Task 2: Domain-Aware Query Transform & Isolated Manual Retrieval Tool

**Files:**
- Modify: `sz-agent/app/rag/query_transform.py:14-120`
- Modify: `sz-agent/app/rag/retriever.py:72-95`
- Modify: `sz-agent/app/agents/tools.py:54-96`
- Test: `sz-agent/tests/test_product_manual_rag.py`

**Interfaces:**
- Consumes: `ParentChunkRetriever.retrieve(query, k=4, *, product_id=None, categories=None, ...)`
- Produces:
  - `PRODUCT_GUIDE_QUERY_TRANSFORM_PROMPT: str` in `sz-agent/app/rag/query_transform.py`
  - `QueryTransformer.transform(self, query: str, conversation_context: str = "", *, domain: Literal["policy", "product_guide"] = "policy") -> QueryPlan`
  - `POLICY_DEFAULT_CATEGORIES: tuple[str, ...] = ("consumer_law", "mall_policy", "faq")` in `sz-agent/app/agents/tools.py`
  - `retrieve_product_manual(query: str, product_id: int | None = None, k: int = 4) -> str` (LangChain `@tool`) in `sz-agent/app/agents/tools.py`

- [ ] **Step 1: Write failing tests for domain-aware query transform, policy/manual isolation, `product_id` fallback, and shortcut preservation**

Append tests to `sz-agent/tests/test_product_manual_rag.py`:
- `test_query_transformer_switches_prompt_by_domain()`: verify `domain="product_guide"` sends `PRODUCT_GUIDE_QUERY_TRANSFORM_PROMPT` (explicitly forbidding fabrication of key combinations in HyDE) and `domain="policy"` sends `QUERY_TRANSFORM_SYSTEM_PROMPT`.
- `test_retriever_selects_product_guide_domain_automatically()`: mock `QueryTransformer.transform`, `HybridMilvusVectorStore`, `DashScopeReranker`; call `retriever.retrieve("VGN V98Pro 怎么调灯效", categories=["product_guide"])` and assert `transform` received `domain="product_guide"`; call with `categories=["mall_policy"]` and assert `domain="policy"`.
- `test_retrieve_policy_clause_excludes_product_guide_by_default()`: mock `get_retriever`; call `retrieve_policy_clause.ainvoke({"query": "七天无理由退货运费"})`; assert `retrieve` was called with `categories=["consumer_law", "mall_policy", "faq"]`.
- `test_retrieve_product_manual_falls_back_when_product_id_misses()`: mock `get_retriever` so first call `(product_id=999, categories=["product_guide"])` returns `[]` and second call `(product_id=None, categories=["product_guide"])` returns a VGN V98Pro parent chunk; assert tool retries and returns the manual citation + content.
- `test_retrieve_product_manual_preserves_hardware_shortcuts()`: mock retrieved parent content containing `"FN + \\| 切换背光灯效，FN + ↑/↓ 调节亮度，2.4G 模式长按 FN + 4$ 3秒，status LED 指示灯，0.02mm RT"`; assert all key sequences and technical tokens remain intact in `retrieve_product_manual` output with `【手册依据 1】` and page citation.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest tests/test_product_manual_rag.py -v`
Expected: FAIL (`ImportError` for `PRODUCT_GUIDE_QUERY_TRANSFORM_PROMPT` / `retrieve_product_manual`).

- [ ] **Step 3: Implement domain-aware `QueryTransformer` and `ParentChunkRetriever` wiring**

- In `sz-agent/app/rag/query_transform.py`: add `PRODUCT_GUIDE_QUERY_TRANSFORM_PROMPT` (rewrites preserving brand/model name and operation intent; splits multi-question usage queries; HyDE produces neutral manual terminology without fabricating specific FN key bindings); add `domain: Literal["policy", "product_guide"] = "policy"` to `transform(...)`.
- In `sz-agent/app/rag/retriever.py`: compute `domain = "product_guide" if categories and set(categories) == {"product_guide"} else "policy"` and pass `domain=domain` to `self._query_transformer.transform(...)`.

- [ ] **Step 4: Isolate `retrieve_policy_clause` and implement `retrieve_product_manual` in `sz-agent/app/agents/tools.py`**

- Define `POLICY_DEFAULT_CATEGORIES = ("consumer_law", "mall_policy", "faq")`. In `retrieve_policy_clause`, set `categories = [category] if category else list(POLICY_DEFAULT_CATEGORIES)`.
- Implement `@tool async def retrieve_product_manual(query: str, product_id: int | None = None, k: int = 4) -> str`:
  - Call `retriever.retrieve(query, k=max(1, min(k, 8)), product_id=product_id, categories=["product_guide"])`.
  - If empty and `product_id is not None`, retry once with `product_id=None, categories=["product_guide"]`.
  - If still empty, return clear anti-hallucination message telling the LLM not to invent shortcuts and suggest human handoff.
  - Format each hit with `【手册依据 i】`, `手册：《clause_name》（filename）`, `章节：...`, `页码：第 ... 页 | 相关度：...`, and `正文：\n{parent.content.strip()}` (no destructive `sanitize_customer_clause_text` stripping of hardware tokens).

- [ ] **Step 5: Run tests to verify Task 2 passes**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest tests/test_product_manual_rag.py tests/test_rag.py -v`
Expected: PASS.

- [ ] **Step 6: Commit Task 2**

```bash
git -C /Users/car/Project/KlackShop add sz-agent/app/rag/query_transform.py sz-agent/app/rag/retriever.py sz-agent/app/agents/tools.py sz-agent/tests/test_product_manual_rag.py
git -C /Users/car/Project/KlackShop commit -m "feat(rag): 实现产品手册领域查询改写与 retrieve_product_manual 隔离检索工具"
```

---

### Task 3: Online Product Guide Agent, Intent Routing & Shopping Advisor Dual-Mount

**Files:**
- Modify: `sz-agent/app/agents/schemas.py:7-15`
- Modify: `sz-agent/app/agents/intent_router.py:14-25`
- Create: `sz-agent/app/agents/product_guide_advisor.py`
- Modify: `sz-agent/app/agents/shopping_tools.py:1-15,604-618`
- Modify: `sz-agent/app/agents/recommend_order.py:33-59`
- Modify: `sz-agent/app/agents/orchestrator.py:1-184`
- Test: `sz-agent/tests/test_product_manual_rag.py`

**Interfaces:**
- Consumes: `retrieve_product_manual` (`app.agents.tools`), `search_products`, `get_product_detail_and_skus` (`app.agents.shopping_tools`)
- Produces:
  - `Intent` including `"product_guide"` in `sz-agent/app/agents/schemas.py`
  - `init_product_guide_advisor(*, use_checkpointer: bool = True, guest_mode: bool = False) -> CompiledStateGraph` in `sz-agent/app/agents/product_guide_advisor.py`
  - `PRODUCT_GUIDE_TOOLS = [retrieve_product_manual, search_products, get_product_detail_and_skus]`

- [ ] **Step 1: Write failing tests for `product_guide` intent routing, advisor (logged-in + guest), and `recommend_order` dual-mount**

Append tests to `sz-agent/tests/test_product_manual_rag.py`:
- `test_schemas_accept_product_guide_intent()`: assert `RouteResult(intent="product_guide", reason="询问键盘灯效调节").intent == "product_guide"`.
- `test_shopping_tools_include_retrieve_product_manual_for_user_and_guest()`: assert `retrieve_product_manual` is in both `SHOPPING_TOOLS` and `GUEST_SHOPPING_TOOLS`, while `prepare_order_draft` and `list_user_addresses` remain excluded from `GUEST_SHOPPING_TOOLS` and `PRODUCT_GUIDE_TOOLS`.
- `test_orchestrator_routes_manual_question_to_product_guide_for_user_and_guest()`: mock `IntentRouter.route_model` to return `RouteResult(intent="product_guide", reason="VGN V98Pro 灯效调节")`, mock `product_guide_advisor.create_agent` to return a deterministic `AIMessage` citing VGN V98Pro manual; verify `init_customer_agent(MemorySaver(), guest_mode=False)` and `init_customer_agent(None, guest_mode=True)` both execute `product_guide` node, set `active_workflow == "product_guide"`, and return the manual answer without requiring `user_id`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest tests/test_product_manual_rag.py -v`
Expected: FAIL (`ValidationError` on `product_guide` intent / `ImportError` on `product_guide_advisor`).

- [ ] **Step 3: Implement `product_guide` intent, `product_guide_advisor.py`, `recommend_order` dual-mount, and `orchestrator.py` wiring**

- `sz-agent/app/agents/schemas.py`: add `"product_guide"` to `Intent`.
- `sz-agent/app/agents/intent_router.py`: add `- product_guide：询问具体键盘/外设的使用方法、灯效与背光调节、FN 组合键/快捷键、三模/蓝牙/2.4G 连接配对、Mac/Win 系统切换、电量查询、恢复出厂设置、驱动/网页驱动/VIA/磁轴 RT 参数配置、指示灯含义或硬件使用故障排查` to `SYSTEM_PROMPT`.
- Create `sz-agent/app/agents/product_guide_advisor.py`: define `PRODUCT_GUIDE_SYSTEM_PROMPT`, `GUEST_PRODUCT_GUIDE_ADDON`, `PRODUCT_GUIDE_TOOLS = [retrieve_product_manual, search_products, get_product_detail_and_skus]`, and `async def init_product_guide_advisor(*, use_checkpointer: bool = True, guest_mode: bool = False) -> CompiledStateGraph` (mirroring `after_sales_advisor.py` style).
- `sz-agent/app/agents/shopping_tools.py`: import `retrieve_product_manual` from `app.agents.tools` and include it in `GUEST_SHOPPING_TOOLS` and `SHOPPING_TOOLS`.
- `sz-agent/app/agents/recommend_order.py`: add a concise rule to `SHOPPING_ADVISOR_SYSTEM_PROMPT` and `GUEST_SHOPPING_ADVISOR_SYSTEM_PROMPT` allowing direct `retrieve_product_manual` calls when users ask usage/lighting/pairing/driver questions during shopping.
- `sz-agent/app/agents/orchestrator.py`: import `init_product_guide_advisor`, add `"product_guide"` to `route_node` Command literal, register node `"product_guide"` and edge `("product_guide", END)`. In `image_urls` guard (`line 103`), include `"product_guide"` alongside `("after_sales", "human_handoff", "product_guide")`.

- [ ] **Step 4: Run full `sz-agent` test suite**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest -v`
Expected: ALL tests pass (including `test_product_manual_rag.py`, `test_rag.py`, `test_recommend_order.py`, `test_mvp.py`, `test_custom_keycap_*.py`, `test_guest_redis.py`, `test_tickets.py`).

- [ ] **Step 5: Commit Task 3**

```bash
git -C /Users/car/Project/KlackShop add sz-agent/app/agents/schemas.py sz-agent/app/agents/intent_router.py sz-agent/app/agents/product_guide_advisor.py sz-agent/app/agents/shopping_tools.py sz-agent/app/agents/recommend_order.py sz-agent/app/agents/orchestrator.py sz-agent/tests/test_product_manual_rag.py
git -C /Users/car/Project/KlackShop commit -m "feat(agent): 接入 product_guide 手册问答意图分支并在导购顾问双挂载手册检索工具"
```

---

### Task 4: Research Real Models, Upload Images to OSS, Write & Apply Idempotent MySQL Seed (`019_keyboard_brands_seed.sql`)

**Files:**
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql`

**Interfaces:**
- Consumes: Existing `shop_category` (`101..105`), `shop_product` (`1..14`), Qiniu OSS config (`sz-boot-parent/config/dev/oss.yml`)
- Produces:
  - 10 live `shop_product` rows (`id` `15..24`) with matching `shop_product_attr` and `shop_product_attr_value` rows in MySQL `klack_shop`
  - Verified mapping of `(product_id, brand, model, cate_id, official_manual_url)` consumed by Task 5

- [ ] **Step 1: Verify exact 10 models & confirm official manual availability for each**

Confirm online official specifications, switch/color variants, market prices, official product images, and official manual URLs for all 10 models (`id` `15..24`):
- VGN (3): `15` = **VGN V98Pro** (mandatory), `16` = VGN S99 Pro (or sibling with full official manual), `17` = VGN N75 Pro (or sibling)
- IQUNIX (3): `18` = IQUNIX Magi65 / Magi65 Pro, `19` = IQUNIX EZ63, `20` = IQUNIX ZX75 (or sibling with full official manual)
- ATK (2): `21` = ATK68 / V2, `22` = ATK RS7 / RS7 Pro (or sibling with full official manual)
- MelGeek (2): `23` = MelGeek MADE68 Pro, `24` = MelGeek Mojo68 (or sibling with full official manual)

- [ ] **Step 2: Download official product images and upload to Qiniu OSS `klackshop` bucket**

Using a scratch script in `<Artifact Directory Path>/scratch/upload_product_images.py` (never committed to repo), fetch 2–4 clean official product images per keyboard, upload to Qiniu S3 endpoint `s3.ap-southeast-1.qiniucs.com` bucket `klackshop` under `product/20261208/<slug>_<idx>.<ext>`, and verify every resulting `http://toxug0ns7.sabkt.gdipper.com/product/20261208/...` URL returns HTTP 200 with `image/*` content-type. (If OSS upload fails for any network/auth reason, fall back to HTTP 200 verified official CDN URLs and record that explicitly.)

- [ ] **Step 3: Write idempotent Liquibase migration `019_keyboard_brands_seed.sql`**

Create `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql`:
- Header: `--liquibase formatted sql` and changesets `--changeset car:20261208_019_01` .. `03`.
- Insert `shop_product` (`15..24`) with `WHERE NOT EXISTS (SELECT 1 FROM shop_product WHERE id = ...)`, complete HTML `desc` (title, highlights, parameter table, product images), `express_id=1`, `express_name='顺丰快递'`, `is_postage=1`, `postage=0.00`, `unit_name='把'`, `give_integral=ROUND(price*100, 2)`, `is_show=1`, `is_del=0`, `activity='0'`.
- Insert `shop_product_attr` (`WHERE NOT EXISTS (SELECT 1 FROM shop_product_attr WHERE product_id = ... AND attr_name = ...)`).
- Insert `shop_product_attr_value` (4–9 realistic SKUs per keyboard, `is_customizable=0`, exactly 1 `is_default=1` per product, `WHERE NOT EXISTS (SELECT 1 FROM shop_product_attr_value WHERE product_id = ... AND sku = ...)`).
- Sync `shop_product.price`, `ot_price`, `stock`, `give_integral` from `shop_product_attr_value` aggregates for IDs `15..24`.

- [ ] **Step 4: Apply SQL twice to local MySQL `klack_shop` and verify integrity**

Run:
```bash
docker exec -i mysql mysql --default-character-set=utf8mb4 -uroot -p123456 klack_shop < /Users/car/Project/KlackShop/sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql
docker exec -i mysql mysql --default-character-set=utf8mb4 -uroot -p123456 klack_shop < /Users/car/Project/KlackShop/sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql
```
Verify SQL assertions:
```bash
docker exec mysql mysql --default-character-set=utf8mb4 -uroot -p123456 klack_shop -e "
SELECT p.id, p.cate_id, p.product_name, p.price, p.stock,
       COUNT(v.id) AS sku_cnt, SUM(v.is_default) AS default_cnt,
       MIN(v.price) AS min_sku_price, SUM(v.stock) AS sum_sku_stock,
       SUM(v.is_customizable) AS custom_cnt
FROM shop_product p
LEFT JOIN shop_product_attr_value v ON v.product_id = p.id AND v.is_del = 0
WHERE p.id BETWEEN 15 AND 24 AND p.is_del = 0
GROUP BY p.id ORDER BY p.id;
"
```
Expected: 10 rows (`15..24`), every row has `sku_cnt >= 4`, `default_cnt = 1`, `price = min_sku_price`, `stock = sum_sku_stock`, `custom_cnt = 0`.

- [ ] **Step 5: Commit Task 4**

```bash
git -C /Users/car/Project/KlackShop add sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql
git -C /Users/car/Project/KlackShop commit -m "feat(db): 新增 VGN/IQUNIX/ATK/MelGeek 十款键盘商品与多规格 SKU 幂等迁移脚本"
```

---

### Task 5: Acquire Official Keyboard Manuals, Standardize to PDF & Create `manuals_manifest.json`

**Files:**
- Create: `sz-agent/knowledge_docs/11_vgn_v98pro_manual.pdf` .. `sz-agent/knowledge_docs/20_<slug>_manual.pdf` (10 files)
- Create: `sz-agent/knowledge_docs/manuals_manifest.json`

**Interfaces:**
- Consumes: Final `(product_id, brand, model, official_manual_url)` table from Task 4
- Produces: 10 valid PDF manuals + `manuals_manifest.json` matching schema consumed by `load_manuals_manifest` (Task 1)

- [ ] **Step 1: Acquire official manual content from all 4 brands' official websites**

For each of the 10 models (`15..24`):
- Download the official PDF directly if hosted on the brand's official download center (`vgnlab.com.cn`, `iqunix.com`, `atk.store`, `melgeek.cn`/`melgeek.com`).
- Where the official site publishes the manual as web HTML/images rather than a downloadable PDF, fetch the verbatim official manual content (covering connection modes, Bluetooth/2.4G pairing, FN lighting controls, brightness/speed/color shortcuts, Win/Mac switching, battery check, indicator lights, factory reset, driver URL, specifications) and render a structured, text-selectable multi-page Chinese/bilingual PDF via `reportlab` using macOS system Chinese font (e.g. `STHeiti` / `PingFang` / `Songti`) with clear `#` / `##` section headings and tables.

- [ ] **Step 2: Write `sz-agent/knowledge_docs/manuals_manifest.json`**

List all 10 PDFs (`11_...` .. `20_...`) with exact `file_name`, `title`, `"category": "product_guide"`, `product_id` (`15..24`), `brand`, `model`, and `official_source_url`.

- [ ] **Step 3: Validate every PDF and manifest entry**

Run verification one-liner in `sz-agent`:
```bash
cd /Users/car/Project/KlackShop/sz-agent && uv run python -c "
import json
from pathlib import Path
from pypdf import PdfReader

docs = Path('knowledge_docs')
manifest = json.loads((docs / 'manuals_manifest.json').read_text(encoding='utf-8'))
assert len(manifest) == 10, len(manifest)
pids = set()
for item in manifest:
    p = docs / item['file_name']
    assert p.is_file() and p.read_bytes().startswith(b'%PDF'), p
    reader = PdfReader(str(p))
    text = '\n'.join((page.extract_text() or '') for page in reader.pages).strip()
    assert len(text) >= 200, (p.name, len(text))
    assert item['category'] == 'product_guide'
    pids.add(item['product_id'])
    print(f'OK {p.name}: pages={len(reader.pages)} chars={len(text)} pid={item[\"product_id\"]}')
assert pids == set(range(15, 25)), pids
"
```
Expected: All 10 PDFs pass with `OK`, `pages >= 1`, `chars >= 200`, and `pids == {15..24}`.

- [ ] **Step 4: Commit Task 5**

```bash
git -C /Users/car/Project/KlackShop add sz-agent/knowledge_docs/manuals_manifest.json sz-agent/knowledge_docs/1*.pdf sz-agent/knowledge_docs/2*.pdf
git -C /Users/car/Project/KlackShop commit -m "docs(kb): 补齐 VGN/IQUNIX/ATK/MelGeek 官方键盘说明书 PDF 与元数据清单"
```

---

### Task 6: Offline RAG Vectorization & Live End-to-End Verification

**Files:**
- Runtime state updated: PostgreSQL `kada_cs` (`kb_documents`, `parent_chunks`, `child_chunks`), Milvus `kada-cs-milvus`, `sz-agent/kb_storage/markdown/` cache

**Interfaces:**
- Consumes: `scripts/ingest_rag.py` (Task 1), `retrieve_product_manual` & `retrieve_policy_clause` (Task 2), `init_customer_agent` (Task 3), seeded MySQL products (Task 4), 10 manual PDFs + manifest (Task 5)

- [ ] **Step 1: Run offline RAG ingestion for all new keyboard manuals**

Run:
```bash
cd /Users/car/Project/KlackShop/sz-agent && uv run python -m scripts.ingest_rag
```
Expected: Exit code `0`; existing 4 policy docs logged as skipped (`INDEXED`); all 10 new manual PDFs parsed, optimized, split into parent/child chunks, and indexed into PostgreSQL + Milvus.

- [ ] **Step 2: Verify PostgreSQL & Milvus ingestion counts and `product_id` alignment**

Run:
```bash
docker exec kada-cs-postgres psql -U kada -d kada_cs -c "
SELECT d.title, d.category, d.status, d.chunk_count,
       COUNT(DISTINCT p.id) AS parents, MIN(p.product_id) AS pid
FROM kb_documents d
LEFT JOIN parent_chunks p ON p.doc_id = d.id
GROUP BY d.id ORDER BY d.category, pid NULLS FIRST, d.file_name;
"
```
Expected: 14 total rows — 4 existing (`consumer_law` / `mall_policy`, `pid IS NULL`) + 10 new (`product_guide`, `status = 'INDEXED'`, `chunk_count > 0`, `parents > 0`, `pid` covering `15..24`).

- [ ] **Step 3: Execute live end-to-end retrieval & agent Q&A verification**

Run a live verification script in `sz-agent` against real PostgreSQL + Milvus + DashScope + DeepSeek covering:
1. **Core user scenario**: `"VGN V98Pro 系列的产品怎么调整键盘灯效？"` via `retrieve_product_manual` (both with `product_id=15` and `product_id=None`) AND full `init_customer_agent` invocation → verifies intent routed to `product_guide`, retrieves VGN V98Pro manual, outputs accurate FN lighting shortcuts and citation.
2. **Cross-brand spot checks**: 1 usage question each for IQUNIX, ATK, MelGeek → verifies each hits the matching brand/model manual with zero cross-model hallucination.
3. **Policy isolation regression check**: `"七天无理由退货运费谁承担？"` via `retrieve_policy_clause` → verifies returned documents are strictly `consumer_law`/`mall_policy`, zero `product_guide` chunks.

- [ ] **Step 4: Run full automated test suite to confirm zero regressions**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run pytest -v`
Expected: 100% PASS.
