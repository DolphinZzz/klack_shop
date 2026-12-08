# VGN / IQUNIX / ATK / MelGeek 键盘商品补齐与官方手册 RAG 向量化设计方案

> 日期：2026-12-08  
> 适用仓库：`KlackShop`（`sz-boot-parent` + `sz-agent`）  
> 状态：待审阅（Draft for Approval）

---

## 1. 背景与核心目标（Intent & Why）

当前咔嗒造物商城（`klack_shop`）仅有 14 款在售商品，其中机械键盘仅 3 款（WOB Rainy75、雷柏 V500PRO、ikbc C108），且 `sz-agent` 智能客服知识库仅收录了 4 份消费者权益保护法规与商城售后服务规范 PDF。

本次需求的核心动机是：**扩充真实、丰富的外设商品与多规格 SKU 数据量，并将对应型号的官方产品说明书向量化接入 RAG，使智能客服能够基于官方手册准确解答具体键盘的使用与配置问题**——例如用户直接提问：

> “VGN V98Pro 系列怎么调整键盘灯效？”  
> “IQUNIX Magi65 怎么切换蓝牙设备？”  
> “ATK68 怎么恢复出厂设置 / 怎么用网页驱动调磁轴 RT？”  
> “MelGeek Mojo68 怎么配对 2.4G？”

---

## 2. 目标、非目标与反目标

### 2.1 目标（Goals）
1. **商城商品与 SKU 扩充**：从互联网整理 **VGN、IQUNIX、ATK、MelGeek** 四个品牌的代表性键盘（每品牌 2～3 款，共 10 款，**必含 VGN V98Pro 系列**），补齐完整的商品主信息、参数详情页 HTML、多维度规格属性（配色/版本、轴体方案等）与 SKU 库存/价格/条码数据，写入本地 MySQL `klack_shop` 并沉淀为幂等 Liquibase 迁移脚本。
2. **官方手册采集与标准化**：从各品牌官方网站或官方支持中心获取每一款新增键盘对应的官方说明书，统一以 PDF 格式沉淀至 `sz-agent/knowledge_docs/`，并建立与 `shop_product.id` 的精确映射清单。
3. **手册 RAG 向量化入库**：通过 `sz-agent` 现有 MinerU / Markdown 切分 + PostgreSQL 父子块 + Milvus 混合向量（1024 维 DashScope 稠密向量 + 中文 BM25 稀疏向量）流水线，将全部键盘说明书以 `category="product_guide"` 及对应 `product_id` 完成向量化入库。
4. **智能客服手册问答闭环**：打通 `sz-agent` 在线意图路由、领域化 Query Transform、产品手册检索工具与 Agent 回复链路，使已登录用户与访客提问具体键盘的灯效调节、三模连接、蓝牙配对、FN 组合键、驱动配置、恢复出厂设置等问题时，均可基于检索结果附带《手册名称》、章节与页码准确作答。

### 2.2 非目标（Non-Goals）
- 不改动 `sz-pc` / `sz-admin` 前端页面布局、样式或接口契约（现有商品列表/详情、管理端知识库管理、客服聊天浮窗均天然兼容）。
- 不改动 `sz-boot-parent` Java 业务代码（仅新增 Liquibase 数据迁移 SQL 脚本）。
- 不为新键盘开启键帽来图客制化生产工单流程（新增标准量产键盘 SKU 的 `is_customizable` 保持 `0`）。
- 不抓取第三方非官方评测文章充当说明书，不爬取受验证码/反爬拦截的页面。

### 2.3 反目标（Anti-Goals）
- **严禁编造组合键或硬件参数**：若官方手册未记载某项快捷键，AI 必须如实说明未在官方手册中查到，严禁凭通用印象猜测 `FN + X`。
- **严禁污染售后法规检索**：售后退换货/运费/消法问答不得召回键盘说明书噪声；反之，产品使用手册问答不得受售后法规 HyDE 模板干扰。
- **严禁破坏既有数据与迁移兼容性**：不得覆盖现有 1～14 号商品及 4 份既有法规文档，不得导致 Java 启动时 Liquibase 报主键冲突或校验失败。
- **严禁外链防盗链导致商品图裂图**：优先将商品主图与轮播图转存至项目已配置的七牛云 OSS（`klackshop` 桶），确保 C 端与后台稳定渲染。

---

## 3. 系统约束（Constraints）

1. **MySQL 商城表结构约束**：
   - `shop_product` 现有最大 `id=14`，新增商品采用确定性显式主键（`15..24`），以便与 RAG 知识库中的 `product_id` 精确对齐。
   - 必填与约定字段需与现有 1～14 号商品保持一致：`express_id=1`、`express_name='顺丰快递'`、`is_postage=1`、`postage=0.00`、`unit_name='把'`、`give_integral = ROUND(price * 100, 2)`、`is_show=1`、`is_del=0`、`activity='0'`。
   - `shop_product_attr.attr_values` 为英文逗号分隔值，`shop_product_attr_value.sku` 为各属性值的英文逗号组合（与现有 `秘银阳极220目,雪顶芒芒轴` 格式一致），每款商品恰有一条 `is_default=1` 的默认 SKU。
2. **Liquibase 迁移约束**：
   - 脚本路径：`sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql`（紧接 `018_keycap_work_order.sql`）。
   - 必须使用 `--liquibase formatted sql` 且所有 `INSERT` 必须幂等（重复执行或先手动导入本地库再启动 Java 均不报错）。
3. **OSS 图片托管约束**：
   - `sz-boot-parent/config/dev/oss.yml` 已配置七牛云 S3 兼容桶 `klackshop`（公开访问域名 `http://toxug0ns7.sabkt.gdipper.com`），现有 1～14 号商品图片均托管于该域名下 `product/YYYYMMDD/` 路径。
4. **RAG 双库与检索约束**：
   - PostgreSQL `kb_documents` 对 `file_sha256` 有唯一约束；`parent_chunks` / `child_chunks` 与 Milvus Collection 均已存在 `category`（支持 `product_guide`）和 `product_id` 字段。
   - 本地 Docker 中 MySQL、PostgreSQL、Milvus 及 `sz-agent/.env` 中的 `DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`、`MINERU_API_TOKEN` 均已就绪。

---

## 4. 方案对比与选型（Approaches）

| 维度 | 方案 A（已选定）：商品/手册关联入库 + 独立手册检索与路由闭环 | 方案 B：最小侵入合并入 `after_sales` 售后顾问 | 方案 C：仅数据与离线 RAG 入库，不改线上客服 |
| :--- | :--- | :--- | :--- |
| **商城商品与 SKU** | 4 品牌 10 款键盘写入 MySQL + Liquibase 幂等脚本 + OSS 图片 | 同方案 A | 同方案 A |
| **RAG 离线入库** | `category="product_guide"` + `product_id` 绑定 + 说明书专用 Markdown 优化 Prompt | 同方案 A | 仅入库默认配置，缺少手册专用 Prompt 优化 |
| **线上客服路由与工具** | 新增 `retrieve_product_manual` 工具、`product_guide` 独立意图与顾问节点，并在 `recommend_order` 同步挂载该工具；`QueryTransformer` 按领域切换 Prompt | 仅改 `intent_router` 与 `after_sales_advisor` Prompt，与法规共用 `retrieve_policy_clause` | 不改动线上 Agent |
| **优缺点取舍** | 改动面覆盖数据、入库脚本与 `sz-agent` 在线链路，但问答最精准，导购途中追问灯效/配对无缝衔接，法规与手册完全隔离无互相污染 | 代码改动少，但导购与使用咨询跨分支割裂，法规条文与说明书混检易引入召回噪声 | 零代码风险，但用户问“VGN V98Pro 怎么调灯效”会被分到无 RAG 工具的导购分支，无法达成目标 |

**最终选定：方案 A**（经用户明确确认）。核心原因在于本项目既有法规检索与新增产品手册检索语义分布差异大，唯有按 `category="product_guide"` 隔离工具、按领域调整 Query Transform，并同时支持独立使用咨询分支与导购中追问，才能稳定、无幻觉地回答“VGN V98Pro 怎么调灯效”这类真实问题。

---

## 5. 详细设计

### 5.1 商城键盘商品与 SKU 设计

#### 5.1.1 候选商品矩阵（共 10 款，覆盖全部键盘二级分类）

现有键盘分类（`pid=1`）：
- `101`：客制化套件（CNC/铝坨坨）
- `102`：磁轴 / 电竞键盘
- `103`：三模无线机械键盘（当前 0 商品，本次补齐）
- `104`：矮轴 / 便携键盘（当前 0 商品，本次补齐）
- `105`：静音办公 / 静电容键盘

规划新增 10 款代表型号（显式 `shop_product.id` 为 `15..24`）：

| `product_id` | 品牌 | 型号（拟定） | `cate_id` | 配列与核心定位 | 规划 SKU 维度 |
| :---: | :--- | :--- | :---: | :--- | :--- |
| **15** | **VGN** | **VGN V98Pro**（V2/V3 三模客制化机械键盘，**必选**） | `103` | 98 配列、三模无线、Gasket、RGB、热插拔 | 配色版本 × 轴体方案（如极地狐/蒸汽波/知夏等） |
| **16** | **VGN** | **VGN S99 Pro** 三模客制化机械键盘 | `103` | 98 配列、三模、6000mAh、金属配重 | 配色工艺 × 轴体方案 |
| **17** | **VGN** | **VGN N75 Pro** 三模无线机械键盘 | `103` | 75 配列、三模、旋钮/彩屏、Gasket | 配色版本 × 轴体方案 |
| **18** | **IQUNIX** | **IQUNIX Magi65 / Magi65 Pro** 铝坨坨矮轴三模键盘 | `104` | 65 配列、CNC 铝壳、矮轴、VIA 改键 | 机身配色 × 版本/轴体 |
| **19** | **IQUNIX** | **IQUNIX EZ63** 磁轴电竞机械键盘 | `102` | 63 配列、全铝机身、磁玉轴/星闪磁轴、8K RT | 配色版本 × 磁轴方案 |
| **20** | **IQUNIX** | **IQUNIX ZX75** 重力波三模客制化机械键盘 | `101` | 75 配列、三模、热插拔、多媒体旋钮 | 主题配色 × 轴体方案 |
| **21** | **ATK** | **ATK68 / ATK68 V2** 磁轴电竞机械键盘 | `102` | 68 配列、铝合金上盖、磁轴 RT、8K 回报率 | 配色版本 × 磁轴方案 |
| **22** | **ATK** | **ATK RS7 / RS7 Pro** 电竞磁轴机械键盘 | `102` | 75 配列、CNC 铝壳、佳达隆磁玉轴、ATK HUB | 版本配色 × 磁轴方案 |
| **23** | **MelGeek** | **MelGeek MADE68 Pro** 磁轴电竞机械键盘 | `102` | 68 配列、灯箱氛围灯、磁轴 RT/DKS、Hive 驱动 | 主题配色 × 磁轴方案 |
| **24** | **MelGeek** | **MelGeek Mojo68** 透明三模客制化机械键盘 | `103` | 68 配列、透明 Gasket、蓝牙 8 设备 + 2.4G + 有线 | 主题配色 × 轴体方案 |

> 注：以上价格、轴体选项、电池容量、尺寸重量均以官网/公开电商实际在售信息为准；**非 V98Pro 型号**若某款在官网无法获取完整可用说明书，实施时允许同品牌替换为官方手册最完整的同级热门型号（详见第 6 节）。

#### 5.1.2 图片与详情页规范
- 每款键盘准备 2～5 张真实产品外观/细节图，上传至项目现有七牛云 OSS 桶 `klackshop`（前缀 `product/20261208/`），得到 `http://toxug0ns7.sabkt.gdipper.com/product/20261208/<slug>_<idx>.<ext>` 链接；若某次上传因环境网络/凭证受限失败，则回退使用经过 HTTP 200 校验可稳定访问的官方 CDN 图片 URL 并在交付说明中注明。
- `shop_product.desc` 沿用现有 1 号商品（WOB Rainy75）的 HTML 模板结构：标题 + 核心卖点摘要 + 参数明细表格（品牌/型号/配列/结构/连接方式/轴体热插拔/键帽/背光/电池/驱动与兼容系统）+ 多张展示图。
- `shop_product.price` 取对应商品所有有效 SKU 中的最低价，`shop_product.stock` 取所有有效 SKU 库存之和，`bar_code` 沿用 `KC-<品牌缩写>-<型号>-<序号>` 规则。

#### 5.1.3 幂等数据库脚本
- 文件：`sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/019_keyboard_brands_seed.sql`
- 策略：
  - `shop_product` 使用 `INSERT INTO shop_product (id, ...) SELECT ... WHERE NOT EXISTS (SELECT 1 FROM shop_product WHERE id = ...)`；
  - `shop_product_attr` 按 `(product_id, attr_name)` 去重插入；
  - `shop_product_attr_value` 按 `(product_id, sku)` 去重插入；
  - 执行方式：先直接应用到本地 MySQL `klack_shop` 供后续入库与联调验证，同时保证后续 Java 服务启动跑 Liquibase 执行 `019_keyboard_brands_seed.sql` 时完全幂等无冲突。

---

### 5.2 官方说明书采集、PDF 标准化与清单设计

#### 5.2.1 采集来源与保真原则
- 仅从各品牌官方渠道采集：
  - **VGN**：`vgnlab.com.cn` / `vgnlab.com` V-HUB 驱动与说明书下载页（如 V98Pro、S99、N75 官方 PDF）
  - **IQUNIX**：`iqunix.com/pages/user-guide-software`、`iqunix.com/blogs/support/...`、`ez.iqunix.com` 官方支持文档
  - **ATK**：`atk.store/pages/user-manual`、`atkgear.com` / `hub.atk.pro` 官方说明书
  - **MelGeek**：`melgeek.cn` / `melgeek.com` 官方下载中心与支持文档
- **PDF 标准化规则**：
  - 官网直接提供 PDF 的型号：原样下载至 `sz-agent/knowledge_docs/`。
  - 官网仅提供在线 HTML 说明书页或图文手册的型号：完整抓取官方页面原文（保留所有按键组合表、灯效切换表、模式切换、电量查询、系统切换、恢复出厂设置、驱动地址、规格参数及官方出处 URL），使用 Python（如 ReportLab / WeasyPrint / PyMuPDF，内嵌中文字体）排版导出为清晰的多页文本可选 PDF，放入 `sz-agent/knowledge_docs/`，确保 `PdfPageMapper` 与 `MinerUDocumentParser` 均可高质量提取页码与表格。
- 命名规范：`11_vgn_v98pro_manual.pdf` ～ `20_melgeek_mojo68_manual.pdf`（两位序号与既有 `01_`～`04_` 法规文件区分清晰）。

#### 5.2.2 知识库清单文件 `sz-agent/knowledge_docs/manuals_manifest.json`
在 `sz-agent/knowledge_docs/` 下新增静态元数据清单，显式声明每份产品手册的元信息，避免靠文件名猜测：

```json
[
  {
    "file_name": "11_vgn_v98pro_manual.pdf",
    "title": "VGN V98Pro 三模机械键盘官方使用说明书",
    "category": "product_guide",
    "product_id": 15,
    "brand": "VGN",
    "model": "V98Pro",
    "official_source_url": "https://vgnlab.com.cn/..."
  }
]
```

---

### 5.3 离线 RAG 解析与向量化流水线升级

#### 5.3.1 `sz-agent/app/rag/pipeline.py`
1. **分类型 Markdown 优化 Prompt**：
   - 保留现有 `MARKDOWN_OPTIMIZATION_PROMPT` 服务于 `consumer_law` / `mall_policy` / `faq`。
   - 新增 `MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` 服务于 `category == "product_guide"`：
     - 要求按产品说明书结构组织层级标题（`# 型号官方使用说明书`、`## 连接模式与配对`、`## 灯光效果与快捷键`、`## 系统切换与指示灯`、`## 恢复出厂与驱动配置`、`## 规格参数` 等）；
     - **严禁改动或删减任何 FN 组合键、按键名、长按秒数、指示灯颜色、电压电流参数、驱动网址**；
     - 将组合键与灯效说明整理为清晰的 Markdown 表格或无序列表，便于切分与精确召回。
2. **解析器健壮性**：
   - 沿用现有 MinerU 解析；若遇到个别纯文本导出 PDF 或 MinerU 临时异常，保留现有报错日志机制，且对直接由官方网页结构化生成的 PDF 确保 MinerU 解析后表格完整、无乱码。
3. **父子切分与双库写入**：
   - 保持 `RAGPipeline.ingest_document(doc_id, product_id=...)` 接口兼容，写入 PostgreSQL（`kb_documents`、`parent_chunks`、`child_chunks`）与 Milvus（`dense` 1024 维 + `sparse` 中文 BM25 + `category="product_guide"` + `product_id=<int>`）。
   - 同时为避免大表格被截断在父子块外，保持 `section_header = " > ".join(section_path) + "\n"` 注入每个子块，并在 `section_path` 首级保证携带产品型号名（如 `VGN V98Pro 官方使用说明书 > 背光灯效调节`），大幅提升稀疏 BM25 与稠密向量的型号区分度。

#### 5.3.2 `sz-agent/scripts/ingest_rag.py`
- 启动时自动加载 `docs_dir / "manuals_manifest.json"`（若存在），按 `file_name` 匹配 `title`、`category`、`product_id`。
- 传递给 `pipeline.ingest_document(doc_id, product_id=product_id, ...)`，并确保已有 4 份法规文档的原有行为完全不变（未命中清单时沿用 `_KNOWN_DOCUMENT_META` 与 `infer_document_metadata`）。
- 支持 `--file` 增量单文件入库与全量幂等重跑（检测 SHA-256 与已有 `parent_chunks` 跳过已完成文档，或 `--force` 强制重建）。

---

### 5.4 在线混合检索与智能客服架构升级

#### 5.4.1 `sz-agent/app/rag/query_transform.py` 与 `retriever.py`
- **问题根因**：现有 `QUERY_TRANSFORM_SYSTEM_PROMPT` 硬编码了“售后与法规知识库检索查询优化器”，要求生成“假设性法规条款摘录”，会严重误导键盘使用手册的稠密向量检索。
- **改动**：
  - 在 `QueryTransformer.transform(query, conversation_context="", *, domain: Literal["policy", "product_guide"] = "policy")` 中增加 `domain` 参数（默认 `"policy"` 保持完全向后兼容）。
  - 当 `domain == "product_guide"` 时，使用 `PRODUCT_GUIDE_QUERY_TRANSFORM_PROMPT`：
    - `rewritten_query`：保留精准品牌名、型号名（如 `VGN V98Pro`）与功能诉求（如“背光灯效切换、亮度、速度、颜色调节 FN 组合键”）；
    - `sub_queries`：多问拆分（如同时问“怎么连蓝牙”和“怎么调灯光”时拆分为 2 条），单问保留 1 条；
    - `hyde_document`：仅生成中性功能术语描述（不编造具体按键组合，避免把错误组合键带入向量检索）。
  - 在 `ParentChunkRetriever.retrieve(...)` 中，当 `categories == ["product_guide"]` 时自动传入 `domain="product_guide"`，其余场景保持 `"policy"`。

#### 5.4.2 `sz-agent/app/agents/tools.py`
1. **隔离现有售后工具**：`retrieve_policy_clause` 在未显式传 `category` 时，默认检索 `["consumer_law", "mall_policy", "faq"]`（排除 `product_guide`），防止键盘说明书污染法规问答。
2. **新增 `retrieve_product_manual` 工具**：
   ```python
   @tool
   async def retrieve_product_manual(
       query: str,
       product_id: int | None = None,
       k: int = 4,
   ) -> str:
   ```
   - 固定限定 `categories=["product_guide"]`。
   - 若传入了 `product_id`，先按 `product_id` 精确隔离检索；若召回为空（例如同系列型号或用户只提系列名），自动降级为 `product_id=None` 在整个 `product_guide` 分类内二次检索一次。
   - 返回格式清晰包含：`【手册依据 i】`、手册名称（`《clause_name》`）、章节路径、页码、相关度与原文（**不做**针对订单状态枚举的破坏性正则清洗，仅确保无内部字段泄漏，完整保留 `FN + \|`、`RGB`、`2.4G`、`RT` 等硬件操作原文）。

#### 5.4.3 意图路由与多智能体编排（`schemas.py` / `intent_router.py` / `orchestrator.py` / `product_guide_advisor.py` / `recommend_order.py`）
1. **新增独立意图 `product_guide`**：
   - `schemas.py`：`Intent` 增加 `"product_guide"`。
   - `intent_router.py`：在 `SYSTEM_PROMPT` 中明确区分：
     - `product_guide`：用户询问具体外设/键盘的**使用方法、快捷键/组合键、灯效/背光调节、三模连接/蓝牙/2.4G 配对、Mac/Win 系统切换、电量查询、恢复出厂设置、驱动/网页驱动/VIA/磁轴 RT 参数配置、指示灯含义或硬件使用故障排查**。
     - `recommend_order`：商品推荐、选购咨询、价格/库存/SKU 查询、对比选购、收货地址与下单购买。
     - `after_sales`：订单状态、发货物流、退换货、退款及消费者权益保护或商城服务规则咨询。
2. **新增 `sz-agent/app/agents/product_guide_advisor.py`**：
   - 挂载工具：`[retrieve_product_manual, search_products, get_product_detail_and_skus]`（同时兼容登录用户与访客模式，无任何下单或个人隐私数据访问权限）。
   - 系统提示词规则：
     - 收到产品使用/灯效/配对/快捷键/驱动/故障问题时，优先调用 `retrieve_product_manual` 检索（必要时可先用 `search_products` 确认型号与 `product_id`），调用前不输出过渡语；
     - 严格基于召回的手册内容分步骤/表格给出精确按键操作，清晰标明出处（《手册名称》、章节、页码）；
     - 严禁凭经验编造任何组合键或操作步骤；若手册未覆盖或商城暂未收录该型号说明书，如实告知并建议转人工客服。
3. **在 `recommend_order` 中同步挂载 `retrieve_product_manual`**：
   - 将 `retrieve_product_manual` 加入 `SHOPPING_TOOLS` 与 `GUEST_SHOPPING_TOOLS`，并在 `SHOPPING_ADVISOR_SYSTEM_PROMPT` / `GUEST_SHOPPING_ADVISOR_SYSTEM_PROMPT` 补充一条规则：当用户在选购咨询过程中追问某款商品的灯光调节、连接方式、快捷键或驱动配置细节时，可直接调用 `retrieve_product_manual` 核实后作答，避免生硬切出导购对话。
4. **编排接入（`orchestrator.py`）**：
   - 注册 `product_guide` 节点并接入 `route_node` 条件路由（带图消息保护规则同步保留 `product_guide` 之外的既有逻辑；无图时按路由结果直达 `product_guide`）。

---

### 5.5 测试与验收标准

1. **MySQL 商城数据验收**：
   - `shop_product` 新增 10 款键盘（覆盖 VGN、IQUNIX、ATK、MelGeek，必含 VGN V98Pro），每款均有完整 `shop_product_attr` 与多条 `shop_product_attr_value`（SKU），且每款恰有 1 条 `is_default=1`。
   - 图片 URL 经 HTTP HEAD/GET 检查可正常加载（状态码 200）。
   - `019_keyboard_brands_seed.sql` 重复执行幂等无报错。
2. **RAG 向量化入库验收**：
   - 10 份官方说明书 PDF 均存入 `sz-agent/knowledge_docs/` 并在 `manuals_manifest.json` 登记完整。
   - 运行 `uv run python -m scripts.ingest_rag` 全部进入 PostgreSQL `kb_documents`（`status='INDEXED'`，`category='product_guide'`，`chunk_count > 0`），`parent_chunks` 与 `child_chunks` 的 `product_id` 与 MySQL 商品 ID 严格一致，Milvus 集合写入成功。
3. **自动化单测验收**：
   - 在 `sz-agent/tests/` 新增/补充测试覆盖：`manuals_manifest.json` 加载与 `product_id` 入库透传、`MANUAL_MARKDOWN_OPTIMIZATION_PROMPT` 分流、`QueryTransformer(domain="product_guide")`、隔离测试（`retrieve_policy_clause` 不串查 `product_guide`、`retrieve_product_manual` 只查 `product_guide` 且支持 `product_id` 缺失回退）、`intent_router` 与 `orchestrator` 的 `product_guide` 路由与顾问单测。
   - 运行全量 `pytest` 全部通过，无回归。
4. **真实端到端检索问答验证**：
   - 对接本地真实 PostgreSQL + Milvus + DashScope + DeepSeek，实测核心场景查询：
     - **核心用例**：“VGN V98Pro 怎么调整键盘灯效？” → 精准召回 VGN V98Pro 官方说明书，返回准确 FN 灯效组合键及出处页码；
     - **跨品牌抽检**：IQUNIX、ATK、MelGeek 各抽检 1 个使用问题（如蓝牙配对、恢复出厂设置、驱动/RT 调节），确认召回对应品牌型号手册且不串型号；
     - **回归抽检**：售后法规问题（如“七天无理由退货运费谁承担”）仍精准召回法规与商城服务规范，无手册污染。

---

## 6. 留给实施者的决策空间（What's Left to the Builder）

1. **非 V98Pro 型号的同品牌微调**：若表 5.1.1 中除 VGN V98Pro 外的某个型号在官网缺少公开完整的说明书，实施者可在**同一品牌**下替换为官方手册最完整的代表性在售键盘（例如 VGN A75/V87、IQUNIX OG80/Magi75、ATK V75X/RS6/Z87、MelGeek Modern97/Mojo84 等），确保 4 个品牌各有 2～3 款、总数 8～12 款，且商品与官方手册严格 1:1 配套。
2. **SKU 组合数量与定价细节**：每款键盘设计 2～3 个配色/版本 × 2～3 种真实轴体（约 4～9 个 SKU/款），具体价格参考当前公开市场零售价合理设定，`cost` 取 `price * 0.65` 左右，`ot_price` 取 `price * 1.15` 左右，库存设置在 30～150 之间。
3. **官方网页转 PDF 工具选型**：对仅提供官网 HTML 说明书的型号，实施者可选择当前 Python 环境最简洁可靠的方式（如 ReportLab / WeasyPrint / PyMuPDF + macOS 系统自带中文字体如 PingFang/STHeiti）生成文字可选、章节清晰的 PDF。
4. **OSS 上传辅助脚本**：可在 `scratch/` 或 `sz-agent/scripts/` 使用一次性 Python (`boto3` / S3 兼容协议) 脚本上传商品图至七牛云 `klackshop` 桶，避免向业务仓库遗留临时脚本或硬编码新凭证。
