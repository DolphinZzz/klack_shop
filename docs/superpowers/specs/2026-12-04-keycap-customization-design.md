# 咔嗒造物商城（KlackCraft）键帽图案客制化全链路设计文档

> **日期**：2026-12-04  
> **目标仓库**：`/Users/car/Project/KlackShop`  
> **涉及子项目**：`sz-boot-parent`（`sz-service-admin`）、`sz-pc`（PC 商城前台）、`sz-agent`（Python FastAPI + LangGraph 智能客服）、`sz-admin`（运营管理后台）  
> **选定方案**：**方案 A（独立定制履约表 `shop_order_customization` + `sz-agent` 独立定制意图与子图 + 聊天原生传图与确认卡片兜底 + `sz-admin` 独立定制管理页与发货门禁）**

---

## 1. 业务意图、目标、非目标与反目标

### 1.1 业务意图与背景

咔嗒造物商城（KlackCraft）主营客制化机械键盘、套件、轴体与键帽等外设。当前商品已支持多规格 SKU、常规商城下单及智能客服导购下单，但尚不支持**键帽图案客制化**。客户期望面向部分键盘 SKU 开放客制化图案服务：用户在**下单提交前**上传自己喜欢的键帽图案图片（无论走商城常规结算还是通过 `sz-agent` 智能客服下单），付款成功后由运营/客服人员审图确认并线下对接定制厂家制作，**制作完成后**才允许后台对该订单执行发货。

### 1.2 核心目标

1. **SKU 级客制化能力开关**：在商品规格库存表 `shop_product_attr_value` 增加 `is_customizable` 标记，支持管理端按 SKU 独立勾选「支持客制化」，并全链路透出至 `sz-pc` 商品详情、购物车/预下单、订单展示及 `sz-agent` 导购/定制工具。
2. **统一「下单提交前上传图案」硬约束**：无论是通过商城确认下单页（`orderConfirm.vue`）还是通过智能客服（`sz-agent`）购买可定制 SKU，均必须在**创建待支付订单前**完成定制图案上传与绑定；未绑定有效定制图片的定制商品禁止创建订单。
3. **独立定制履约表（`shop_order_customization`）**：参照现有售后表 `shop_order_after_sale` 模式，按订单内每个定制 `cart_id` 独立建行落库，保存定制图案 URL、客户备注、审核状态、驳回原因、审核人、对接厂家名称、生产单号与节点时间，天然支持单笔订单内「普通 SKU + 定制 SKU」混合购买或「多把不同定制图案键盘」逐项审核与生产。
4. **智能客服定制下单子图与原生传图体验（`sz-agent` + `sz-pc`）**：
   - 在 `sz-agent` 意图路由器与主图新增 `custom_keycap_order` 意图及独立子图，引导用户选择支持客制化的键盘 SKU、接收用户上传的定制图片并绑定下单草稿，经 LangGraph `interrupt` 人工确认卡片预览/替换图片后生成待支付正式订单并跳转收银台；
   - `sz-pc` 客服浮窗支持输入框直接上传图片（经 Java OSS 接口落盘返回 URL），同时在下单确认卡片支持预览、替换或补传图片。
5. **运营后台定制管理与发货强门禁（`sz-admin` + `sz-boot-parent`）**：
   - 新增「定制订单管理」独立菜单页面，集中完成看图审核（通过并派单厂家 / 驳回重传）、维护厂家单号与进度备注、标记制作完成；
   - 在已有订单管理列表与订单详情抽屉补充定制状态及「定制信息」Tab；
   - 在 `ShopOrderServiceImpl#deliver` 事务内实施强制发货门禁：若订单包含任意未处于「制作完成」状态的定制履约项，禁止发货。

### 1.3 非目标（Non-Goals）

- **不做在线键帽图文编辑器 / 3D 渲染预览 / 在线裁图**：用户直接上传成图即可，后台提供大图预览与原图下载供厂家制图使用。
- **不接入多模态视觉大模型自动审图或版权检测**：`sz-agent` 继续采用纯文本 DeepSeek 模型，图案清晰度、布局与合规性由人工在 `sz-admin` 审核。
- **不对接外部定制厂家开放平台 API / Webhook**：运营人员在 `sz-admin` 审核通过后线下联系厂家制作，并在后台登记厂家名称、生产单号与生产备注、手动推进制作完成。
- **不自动创建 `cs_tickets` 客服工单进行跨库同步**：用户已确认采用 `sz-admin` 统一订单域状态机闭环（MySQL 内部事务一致），不引入 PG 工单 ↔ MySQL 定制单双向同步复杂度。
- **不改造未发货订单自助售后/仅退款边界**：现有 `ShopOrderAfterSaleServiceImpl` 保持仅限已收货/已评价订单（`status == 2 || 3`）申请售后；已支付未发货的定制订单在待审核或驳回阶段如需取消退款，走现有「转人工客服工单」协商处理。
- **本期不在 `sz-agent` 的 `after_sales_advisor` 中新增个人订单/定制进度实时查询工具**：买家在 `sz-pc` 订单列表与订单详情页查看定制审核及厂家生产进度，本期 `sz-agent` 专注完成定制意图识别、传图与下单闭环。
- **不在限时秒杀流程支持客制化** `【默认决策】`：秒杀抢购强调高并发极速占坑，若某 SKU 标记为可定制，秒杀接口 `reserveFlashSale` 直接拦截并提示改走常规下单渠道。
- **不向未登录访客开放图片上传与客服定制建单** `【默认决策】`：沿用现有访客隔离策略，未登录访客可咨询“哪些键盘支持定制”及查看定制 SKU，尝试传图或定制下单时提示登录（返回 `login_required` 卡片）。

### 1.4 反目标（Anti-Goals）

- **绝不允许未完工的定制订单发货**：无论通过 `sz-admin` 界面还是直接调用 `POST /server/shopOrder/deliver`，只要存在任意有效定制项状态不为 `4 (COMPLETED)`，必须报错拦截。
- **绝不允许含定制 SKU 的订单绕过图案校验建单**：`/client/shopOrder/order/create` 与 `/internal/agent/users/{userId}/orders/direct-create` 均必须在后端强校验每个定制 SKU 已绑定合法图片 URL。
- **绝不接收未校验的文件或非法外链**：图片上传必须经过登录鉴权、大小上限与扩展名/MIME 白名单校验；写入数据库的定制图 URL 必须校验为受信任格式。
- **绝不向大模型暴露 `user_id` 入参**：继续通过 `RunnableConfig` 注入可信 `user_id`，并在 Java `/internal/agent/**` 二次核验归属，杜绝 IDOR 与 Prompt Injection 越权。
- **绝不破坏现有非定制商品与普通订单主链路**：普通 SKU 与无定制项的订单行为、状态流转（`ShopOrderStatusEnum`）及原 `recommend_order` 体验保持完全兼容。

---

## 2. 需求澄清记录与架构方案对比

### 2.1 需求澄清结论

1. **定制图片上传时机**：经需求对齐，由最初设想的“支付完成后上传”统一调整为 **“下单提交前上传”**（商城确认下单页与 `sz-agent` 智能客服下单链路保持完全一致）。
2. **支付后审核与厂家生产流转**：经确认采用 **`sz-admin` 统一“定制订单履约”状态机**（不走跨库工单同步），厂家生产采用线下联系对接 + 后台登记生产单号与状态推进。
3. **未发货阶段售后与 Agent 进度查询边界**：经二次确认——(a) 保持现有售后边界不变，不开放已支付未发货订单自助“仅退款”，待审核或驳回阶段如需取消退款走人工客服工单；(b) 本期 `sz-agent` 专注新增 `custom_keycap_order` 定制下单闭环，不在 `after_sales_advisor` 新增个人订单/定制进度实时查询工具（买家在 `sz-pc` 订单详情页查看定制审核与生产进度）。

### 2.2 技术方案对比与选型结论

| 对比维度 | 方案 A（选定）：独立定制表 + 独立定制子图（聊天原生传图 + 卡片兜底） | 方案 B（轻量折中）：独立定制表 + 仅确认卡片上传 | 方案 C（极简改表）：定制字段直接挂购物车与订单主表 |
| :--- | :--- | :--- | :--- |
| **MySQL 数据建模** | 新增 `shop_order_customization`（按订单内每个定制 `cart_id` 建行），与 `shop_order` 解耦 | 同方案 A，新建 `shop_order_customization` | 复用 `shop_product_cart` 存图，在 `shop_order` 增加整单定制状态与厂家字段 |
| **混合订单 / 多把定制** | 原生支持同一订单内普通键盘与多把不同图案定制键盘逐项审图、驳回重传、完工 | 原生支持 | 整单共享套态，无法对其中一把键盘单独驳回或登记不同图案 |
| **Agent 传图交互** | 聊天框可直接上传图片，状态跨轮记住图片并自动带入确认卡片；卡片内也支持补传/替换 | 聊天框不改，仅在弹出确认卡片后于卡片内上传 | 同方案 B |
| **`sz-admin` 运维形态** | 新增「定制订单管理」独立菜单工作台 + 订单详情抽屉「定制信息」Tab + 发货门禁 | 仅在订单列表与详情抽屉内嵌操作，无独立待审列表 | 仅在订单表内嵌操作 |
| **选型结论** | **选定**。结构与现有 `shop_order_after_sale` 一致、边界清晰、支持多定制项，且完美契合 `sz-agent` 对话上传图片的自然交互 | 备选 | 否决（状态耦合重、无法支撑一单多定制项） |

---

## 3. 全局业务流程与状态机设计

### 3.1 端到端业务流程图

```mermaid
flowchart TD
    U["用户选购支持客制化的键盘 SKU"] --> Entry{"下单入口"}

    Entry -->|"商城前台 sz-pc"| MallConfirm["确认下单页 orderConfirm<br/>为定制商品行上传图案（必填）+ 备注"]
    Entry -->|"智能客服 sz-agent"| AgentRoute["意图路由识别 custom_keycap_order"]

    AgentRoute --> AgentChat["custom_keycap_order 子图<br/>推荐定制键盘 + 聊天上传图案（或选品后卡片补传）"]
    AgentChat --> AgentInterrupt["interrupt 下单确认卡片<br/>预览图案 / 替换图片 / 选地址 / 确认"]
    AgentInterrupt -->|"校验图片非空"| CreateOrder

    MallConfirm -->|"校验每个定制项图片非空"| CreateOrder["后端建单（同事务）<br/>shop_order(paid=0) + shop_order_customization(status=0 待支付)"]

    CreateOrder --> PayPage["收银台 /order_payment 完成支付"]
    CreateOrder -.->|"超时未付取消"| CustomCancel["定制单 -> 5 已取消"]

    PayPage -->|"支付成功回调落库"| PendingAudit["定制单自动流转 -> 1 待审核确认"]

    PendingAudit --> AdminAudit{"sz-admin 客服/运营审图"}
    AdminAudit -->|"驳回（必填驳回原因）"| Rejected["2 审核驳回待重传"]
    Rejected -->|"用户在订单详情重传图案"| PendingAudit

    AdminAudit -->|"通过（必填厂家名称，登记生产单号）"| InProd["3 厂家定制中<br/>（运营线下联系厂家制作）"]
    InProd -->|"厂家制作完成，后台点击完工"| Completed["4 制作完成"]

    Completed --> CheckAll{"订单全部有效定制项均已完成?"}
    CheckAll -->|"否"| BlockShip["禁止发货（页面置灰 + 后端强拦截）"]
    CheckAll -->|"是"| UnlockShip["解锁订单发货 -> 已发货 / 收货 / 评价"]
```

### 3.2 定制履约状态机（`ShopOrderCustomizationStatusEnum`）

```mermaid
stateDiagram-v2
    [*] --> PENDING_PAYMENT : 创建含定制SKU订单(0)
    PENDING_PAYMENT --> PENDING_AUDIT : 订单支付成功(1)
    PENDING_PAYMENT --> CANCELLED : 订单超时/取消(5)

    PENDING_AUDIT --> IN_PRODUCTION : 后台审核通过并派发厂家(3)
    PENDING_AUDIT --> REJECTED : 后台审图驳回(2)

    REJECTED --> PENDING_AUDIT : 用户在订单详情重传图案(1)

    IN_PRODUCTION --> COMPLETED : 后台标记厂家制作完成(4)
    COMPLETED --> [*]
    CANCELLED --> [*]
```

| 状态码 | 枚举名 | 中文文案 | 流转触发与业务含义 |
| :---: | :--- | :--- | :--- |
| `0` | `PENDING_PAYMENT` | 待支付 | 下单提交时写入，随主订单 `paid=0` 等待支付；不可审核、不可生产 |
| `1` | `PENDING_AUDIT` | 待审核确认 | 订单支付成功后同事务自动流转，或用户驳回重传后回到此状态，进入运营审图队列 |
| `2` | `REJECTED` | 审核驳回待重传 | 运营审图不通过并填写驳回原因；用户可在商城订单详情页重新上传图片 |
| `3` | `IN_PRODUCTION` | 厂家定制中 | 运营审图通过并登记对接厂家（必填）与生产单号，已安排厂家线下制作 |
| `4` | `COMPLETED` | 制作完成 | 运营确认厂家已完成制作并入库待发，解锁对应订单发货 |
| `5` | `CANCELLED` | 已取消 | 订单未支付超时取消或主动取消后终止 |

### 3.3 混合订单聚合状态与发货门禁规则

一笔订单可能包含 1 个或多个定制商品行，也可能混合普通商品与定制商品。为在订单列表与详情快速表达整体定制进度，定义订单级聚合状态计算规则（仅统计订单下 `is_del = 0` 的定制记录）：

- 若该订单无任何 `is_del = 0` 的定制记录：`hasCustomization = false`，`customizationSummaryStatus = null`。
- 若存在 `is_del = 0` 的定制记录（`hasCustomization = true`），按以下优先级计算 `customizationSummaryStatus`：
  1. 存在任一 `2 (REJECTED)` → 聚合为 `2`（驳回待重传）
  2. 否则存在任一 `0 (PENDING_PAYMENT)` → 聚合为 `0`（待支付）
  3. 否则存在任一 `1 (PENDING_AUDIT)` → 聚合为 `1`（待审核确认）
  4. 否则存在任一 `3 (IN_PRODUCTION)` → 聚合为 `3`（厂家定制中）
  5. 否则全部为 `4 (COMPLETED)` → 聚合为 `4`（制作完成）
  6. 否则全部为 `5 (CANCELLED)` → 聚合为 `5`（已取消）

**发货门禁硬规则**：
- 定义 `allCustomizationsCompleted`：订单下至少存在 1 条有效定制记录且全部状态均为 `4 (COMPLETED)`。
- 管理端订单是否允许发货：`canDeliver = (paid == 1 && status == 0) && (!hasCustomization || allCustomizationsCompleted)`。
- `ShopOrderServiceImpl#deliver` 必须在事务内查询该订单的 `shop_order_customization` 列表，若存在任意 `status != 4` 的有效记录，直接抛出业务异常（提示：“当前订单存在未制作完成的定制键帽，暂不允许发货”）。

### 3.4 取消与售后边界

1. **未支付超时/取消联动**：`ShopOrderServiceImpl` 在订单超时关闭或取消时，同步将关联的 `status = 0 (PENDING_PAYMENT)` 定制记录批量更新为 `5 (CANCELLED)`。
2. **售后边界保持不变**：现有 `ShopOrderAfterSaleServiceImpl` 保持仅限已收货/已评价订单（`order.status == 2 || 3`）申请售后，未发货（`order.status == 0`）订单不开放自助仅退款；待审核或驳回阶段用户如需放弃定制退款，可通过智能客服转人工工单协商处理。收货后发生的售后退款不覆盖已完工（`4 COMPLETED`）定制履约记录的历史状态。

### 3.5 订单状态变更时间线常量（`ShopOrderStatusConstant`）

沿用现有 `shop_order_status` 流水表，在 `ShopOrderStatusConstant` 新增 5 个操作类型常量并在对应业务节点落库：
- `custom_submit`：`"已提交客制化键帽图案，等待支付后确认"`
- `custom_reupload`：`"用户已重新上传客制化图案，等待审核"`
- `custom_approve`：`"客制化图案审核通过，已派发厂家：%s"`
- `custom_reject`：`"客制化图案审核驳回，原因：%s"`
- `custom_complete`：`"定制厂家已完成制作，订单可安排发货"`

---

## 4. 数据库与 Liquibase 变更设计

### 4.1 MySQL 变更脚本（`017_keycap_customization.sql`）

新增 Liquibase 迁移脚本：`sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/017_keycap_customization.sql`（由 `changelog-master.xml` 的 `<includeAll path="/db/changelog/business" />` 自动加载）。

1. **SKU 表扩展（`shop_product_attr_value`）**：
   - 新增字段：`is_customizable tinyint NOT NULL DEFAULT 0 COMMENT '是否支持客制化图案：0-否 1-是'`。

2. **新建定制履约主表（`shop_order_customization`）**：

| 字段名 | 类型与约束 | 说明 |
| :--- | :--- | :--- |
| `id` | `bigint NOT NULL AUTO_INCREMENT` | 主键 ID |
| `custom_no` | `varchar(40) NOT NULL` | 定制单号（唯一，如 `DZ2026...`） |
| `order_id` | `bigint NOT NULL` | 订单 ID（`shop_order.id`） |
| `order_no` | `varchar(40) NOT NULL` | 订单号（`shop_order.order_id`） |
| `cart_id` | `bigint NOT NULL` | 购物车商品行 ID（`shop_product_cart.id`） |
| `uid` | `bigint NOT NULL` | 用户 ID |
| `product_id` | `bigint NOT NULL` | 商品 ID |
| `sku_id` | `bigint NOT NULL` | SKU ID（`shop_product_attr_value.id`） |
| `product_name` | `varchar(255) NOT NULL` | 下单时商品名称快照 |
| `sku_name` | `varchar(255) NOT NULL` | 下单时 SKU 规格快照 |
| `quantity` | `int NOT NULL DEFAULT 1` | 定制数量 |
| `custom_image_url` | `varchar(512) NOT NULL` | 客户上传的定制图案 URL |
| `custom_remark` | `varchar(500) DEFAULT NULL` | 客户定制需求备注 |
| `status` | `tinyint NOT NULL DEFAULT 0` | 状态：0待支付 1待审核确认 2审核驳回 3厂家定制中 4制作完成 5已取消 |
| `reject_reason` | `varchar(500) DEFAULT NULL` | 审核驳回原因（驳回时必填，重传后清空） |
| `audit_remark` | `varchar(500) DEFAULT NULL` | 审核内部备注 |
| `audit_by` | `bigint DEFAULT NULL` | 审核管理员 ID |
| `audit_by_name` | `varchar(64) DEFAULT NULL` | 审核管理员名称 |
| `audit_time` | `datetime DEFAULT NULL` | 最近审核时间 |
| `factory_name` | `varchar(120) DEFAULT NULL` | 对接定制厂家名称 |
| `factory_order_no` | `varchar(80) DEFAULT NULL` | 厂家外部生产单号 |
| `factory_remark` | `varchar(500) DEFAULT NULL` | 厂家对接/生产备注 |
| `production_start_time` | `datetime DEFAULT NULL` | 派发厂家开始生产时间 |
| `production_finish_time` | `datetime DEFAULT NULL` | 厂家制作完成时间 |
| `create_time` | `datetime NOT NULL DEFAULT CURRENT_TIMESTAMP` | 创建时间 |
| `update_time` | `datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP` | 更新时间 |
| `is_del` | `tinyint NOT NULL DEFAULT 0` | 逻辑删除：0正常 1删除 |
| `version` | `int NOT NULL DEFAULT 0` | 乐观锁版本号 |

- **索引设计**：
  - `PRIMARY KEY (id)`
  - `UNIQUE KEY uk_shop_order_custom_no (custom_no)`
  - `UNIQUE KEY uk_shop_order_custom_cart (order_id, cart_id, is_del)`
  - `KEY idx_shop_order_custom_order_no (order_no)`
  - `KEY idx_shop_order_custom_uid (uid)`
  - `KEY idx_shop_order_custom_status (status)`

3. **管理端菜单与权限点初始化（`sys_menu` & `sys_role_menu`）**：
   - 在商城一级菜单（`pid = '6288292f0b0e466382ababe6fefb1ed1'`）下插入二级菜单：
     - 标题：`定制订单管理`
     - 路由 Path：`/shop_system/shopOrderCustomization`
     - 路由 Name：`ShopOrderCustomization`
     - 组件：`/shop_system/shopOrderCustomization/index`
     - Sort：`965`（紧邻订单/售后管理）
   - 插入 3 个按钮权限：
     - `shop.order.customization.query_table`（查询）
     - `shop.order.customization.audit`（审核与驳回）
     - `shop.order.customization.production`（厂家维护与完工）
   - 幂等向超级管理员角色（`role_id = 1`）授予上述菜单与按钮权限。

### 4.2 PostgreSQL 存储设计（`sz-agent`）

- **零新建业务表、零表结构迁移**。
- 聊天上传的图片 URL 随 LangChain `HumanMessage.additional_kwargs["image_urls"]` 与 `CustomerAgentState.uploaded_custom_images` 自动持久化在 LangGraph `AsyncPostgresSaver` 检查点中；刷新会话历史时从消息体解析并透传给前端展示。

---

## 5. 后端接口与核心服务设计（`sz-boot-parent`）

### 5.1 SKU 客制化属性全链路透传

1. `ShopProductAttrValue.java`（PO）新增 `private Integer isCustomizable;`（`0` 否 / `1` 是）。
2. `ShopProductAttrDTO.Value` 新增 `private Boolean isCustomizable;`；`ShopProductServiceImpl` 保存商品规格时同步写入（默认 `0`）。
3. `ShopProductAttrValueVO` 新增 `private Integer isCustomizable;`（确保 `ClientProductController` 商品详情与 `ServerProductController` 后台商品详情均返回）。
4. `ShopProductCartAndSkuVO` 新增 `private Integer isCustomizable;`，并在 `ShopOrderMapper.xml#selectOrderCartWithSku` 增加 `t2.is_customizable AS isCustomizable`。
5. `AgentMallVO.ProductSku` 新增 `private Integer isCustomizable;`；`AgentMallVO.ProductSummary` 新增 `private Integer hasCustomizableSku;`（`1` 表示该商品至少存在 1 个未删除且支持客制化的 SKU）。

### 5.2 客户端定制图案上传与下单接口

#### 1) 定制图案上传：`POST /client/shopOrder/customization/upload`
- **鉴权与注解**：`@SaCheckLogin(type = "shop_user")`、`@DebounceIgnore`
- **入参**：`MultipartFile file`
- **校验逻辑** `【默认决策】`：
  - 文件非空，文件大小 `<= 10MB`；
  - 扩展名与 `Content-Type` 白名单：`jpg` / `jpeg` / `png` / `webp`（拒绝 svg、html、可执行脚本等高风险文件）；
  - 调用现有 `sysFileService.uploadFile(file, "custom_keycap")` 上传至 OSS/MinIO 并记录 `sys_file`，返回 `ApiResult<UploadResult>`。

#### 2) 商城确认下单改造：`POST /client/shopOrder/order/create`
- **请求 DTO 扩展（`ShopOrderDTO.Create`）**：新增 `private List<CustomizationItem> customizations;`，其中 `CustomizationItem` 包含：
  - `Long cartId`
  - `String customImageUrl`
  - `String customRemark`
- **核心校验与落库（`ShopOrderServiceImpl#orderCreate`）**：
  1. 遍历预订单商品行 `detail.getOrderInfoList()`，筛出所有 `isCustomizable != null && isCustomizable == 1` 的购物车行；
  2. 若存在可定制商品行，校验 `dto.getCustomizations()` 中每个定制 `cartId` 均存在对应项（不允许同一 `cartId` 重复传多条），且 `customImageUrl` 非空合法（必须以 `http://`、`https://` 或 `/` 开头，长度 `<= 512`）、`customRemark` 长度 `<= 500`；
  3. 同一数据库事务内为每个定制商品行插入一条 `ShopOrderCustomization` 记录：`customNo` 由 `SerialNumberGenerator.generateCustomNo()`（新增方法，前缀 `DZ`）生成，`status = 0 (PENDING_PAYMENT)`，记录商品/SKU/数量快照与图案/备注；
  4. 若包含至少 1 条定制记录，写入一条 `ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT` 订单状态记录。

#### 3) 支付成功与取消联动（`ShopOrderServiceImpl`）
- `persistPaymentSettlement(...)` 事务内：支付成功后调用定制服务将订单下 `status = 0` 的记录批量流转为 `status = 1 (PENDING_AUDIT)`（使用 `version` 或条件 `status = 0` 幂等更新）。
- 超时未支付取消/自动关闭订单时：同步将关联 `status = 0` 的定制记录置为 `status = 5 (CANCELLED)`。
- `reserveFlashSale(...)` `【默认决策】`：校验目标 SKU 若 `isCustomizable == 1`，直接抛出业务异常提示“客制化键盘不支持秒杀抢购，请通过商品详情页常规下单并上传图案”。

#### 4) 客户驳回重传图案：`POST /client/shopOrder/customization/{id}/reupload`
- **鉴权**：`@SaCheckLogin(type = "shop_user")`
- **请求 DTO**：`{ customImageUrl (必填，合法图片 URL), customRemark (选填，<= 500 字) }`
- **校验与更新**：
  - 校验定制记录存在、逻辑未删除，且 `record.getUid().equals(userId)`；
  - 校验定制记录当前 `status == 2 (REJECTED)`，且主订单 `paid == 1 && status == 0`；
  - 使用乐观锁更新 `customImageUrl`、`customRemark`、`rejectReason = null`、`status = 1 (PENDING_AUDIT)`；
  - 写入 `ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REUPLOAD` 订单日志。

### 5.3 管理端定制审核与厂家生产接口（`ServerOrderCustomizationController`）

基础路径：`/server/shopOrderCustomization`

| 方法与路径 | 权限标识 | 入参 / 查询条件 | 核心校验与状态变更 |
| :--- | :--- | :--- | :--- |
| `GET /server/shopOrderCustomization` | `shop.order.customization.query_table` | `status`, `orderNo`, `customNo`, `factoryName`, `keyword`, 分页参数 | 分页返回定制单列表，附带订单状态、支付时间、商品快照与图片 URL |
| `GET /server/shopOrderCustomization/{id}` | `shop.order.customization.query_table` | 路径 `id` | 返回定制单详情及关联订单收货摘要 |
| `POST /server/shopOrderCustomization/{id}/approve` | `shop.order.customization.audit` | `factoryName`(必填), `factoryOrderNo`, `auditRemark`, `factoryRemark` | 仅允许 `status == 1` 且所属订单 `paid == 1 && status == 0`；记录 `auditBy`/`auditByName`/`auditTime`/`productionStartTime`，状态转 `3 (IN_PRODUCTION)`，写 `custom_approve` 日志 |
| `POST /server/shopOrderCustomization/{id}/reject` | `shop.order.customization.audit` | `rejectReason`(必填, <= 500), `auditRemark` | 仅允许 `status == 1`；记录 `rejectReason`/`auditBy`/`auditByName`/`auditTime`，状态转 `2 (REJECTED)`，写 `custom_reject` 日志 |
| `PUT /server/shopOrderCustomization/{id}/factory` | `shop.order.customization.production` | `factoryName`(必填), `factoryOrderNo`, `factoryRemark` | 仅允许 `status == 3`；更新厂家与生产进度备注 |
| `POST /server/shopOrderCustomization/{id}/complete` | `shop.order.customization.production` | `factoryRemark`(选填) | 仅允许 `status == 3`；记录 `productionFinishTime`，状态转 `4 (COMPLETED)`，写 `custom_complete` 日志 |

### 5.4 订单查询 VO 与发货门禁改造

1. **发货门禁（`ShopOrderServiceImpl#deliver`）**：
   - 在 `paid == 1 && status == 0` 校验之后，查询订单关联的全部 `is_del = 0` 定制记录；
   - 若列表非空且存在任意记录 `status != 4`，抛出 `CommonResponseEnum.INVALID.message("当前订单包含未制作完成的客制化商品，请先在定制订单管理中完成审核与制作后再发货")`。
2. **VO 字段扩展**：
   - `ShopFrontOrderVO`（列表与详情共用基类）与 `ShopOrderVO`（管理端列表）新增：`Boolean hasCustomization`、`Integer customizationSummaryStatus`、`String customizationSummaryText`；`ShopOrderVO` 额外新增 `Boolean canDeliver`。
   - `ShopFrontOrderDetailVO` 与 `ShopOrderAdminDetailVO` 新增 `List<ShopOrderCustomizationVO> customizationList`（含 `id`, `customNo`, `cartId`, `productId`, `skuId`, `productName`, `skuName`, `quantity`, `customImageUrl`, `customRemark`, `status`, `statusText`, `rejectReason`, `auditRemark`, `auditTime`, `factoryName`, `factoryOrderNo`, `factoryRemark`, `productionStartTime`, `productionFinishTime`）。

### 5.5 Agent 内网商城接口扩展（`AgentInternalController`）

1. **新增 `GET /internal/agent/products/customizable`**：
   - 入参：`keyword`（可选）、`limit`（默认 6）；
   - 查询在售（`is_show = 1 AND is_del = 0`）且在 `shop_product_attr_value` 中存在 `is_customizable = 1 AND is_del = 0` SKU 的商品列表，返回 `List<AgentMallVO.ProductSummary>`。
2. **扩展 `GET /internal/agent/products/{productId}`**：
   - `AgentMallVO.ProductSku` 增加 `isCustomizable`，`ProductSummary` / `ProductDetail` 增加 `hasCustomizableSku`。
3. **扩展 `POST /internal/agent/users/{userId}/orders/direct-create`**：
   - `AgentMallDTO.DirectCreateOrder` 新增 `String customImageUrl`、`String customRemark`；
   - `buildDirectOrderFingerprint(dto)` 纳入 `customImageUrl` 与 `customRemark`，确保带不同图案的幂等校验严谨；
   - 在 `ShopOrderServiceImpl#directCreateForAgent` 校验目标 SKU 时：若 `sku.getIsCustomizable() == 1`，强校验 `customImageUrl` 非空合法，并在同一事务创建 `ShopOrderCustomization`（`status = 0`）与 `custom_submit` 日志；若 `sku.getIsCustomizable() != 1` 但传入了图片则忽略或仅作为非定制单正常下单（不写定制表）。

---

## 6. 智能客服编排设计（`sz-agent`）

### 6.1 主图状态、意图路由与图像消息上下文

```mermaid
flowchart LR
    start(("START")) --> route["route 意图路由<br/>(感知 image_urls + 上一轮工作流)"]

    route -->|"正则寒暄快路径"| endNode(("END"))
    route -->|"chitchat"| chitchat["chitchat 闲聊"]
    route -->|"recommend_order"| rec["recommend_order 常规导购下单"]
    route -->|"custom_keycap_order"| custom["custom_keycap_order 定制下单子图"]
    route -->|"after_sales"| rag["after_sales 售后规则咨询"]
    route -->|"human_handoff"| handoff["human_handoff 转人工工单"]
    route -->|"fallback"| fallback["fallback 兜底"]

    custom -->|"custom_advisor 选品+绑图"| hasDraft{"生成定制草稿?"}
    hasDraft -->|"否"| endNode
    hasDraft -->|"是"| intr["confirm_custom_order_interrupt<br/>interrupt 预览图案/支持补传或替换"]
    intr -->|"confirm 且图片合法"| create["execute_create_custom_order<br/>调用 direct-create -> 收银台卡"]
    intr -->|"cancel"| cancelNode["取消草稿"]

    create --> endNode
    cancelNode --> endNode
```

1. **状态与意图定义（`app/agents/schemas.py`）**：
   - `Intent` 扩展为：`Literal["chitchat", "recommend_order", "custom_keycap_order", "after_sales", "human_handoff", "fallback"]`。
   - `CustomerAgentState` 新增：`uploaded_custom_images: NotRequired[list[str]]`（保存当前会话历史用户上传的定制图片 URL 列表，有序追加去重）。
2. **意图识别节点（`app/agents/intent_router.py`）**：
   - `SYSTEM_PROMPT` 明确增加 `custom_keycap_order` 定义：用户询问键盘/键帽图案定制、查询哪些商品/SKU 支持客制化、上传图案图片进行定制下单、或在定制流程中继续选择定制规格/提交图片/修改定制备注。
   - **纯发图与上下文路由保护（`app/agents/orchestrator.py`）**：
     - 当 `latest_msg.additional_kwargs.get("image_urls")` 非空时，向路由模型上下文注入 `[用户本轮上传了 N 张定制图案图片]`；
     - 若用户本轮携带图片且未命中明确的售后退款/投诉/转人工表达（或上一轮就是 `custom_keycap_order`），路由引导优先归入 `custom_keycap_order`，避免纯发图无文字被误判为 `fallback`。
   - `orchestrator.py` 注册 `"custom_keycap_order"` 节点及边 `custom_keycap_order -> END`。

### 6.2 聊天消息接口与历史还原

1. **请求模型扩展（`app/modules/chat/schema.py` & `app/modules/client_compat/router.py`）**：
   - `ChatRequest` / `ClientChatBody`：`message: str = ""`，`image_urls: list[str] = Field(default_factory=list, max_length=3)`；使用 `@model_validator(mode="after")` 校验至少满足 `bool(message.strip())` 或 `len(image_urls) > 0`，并校验每个 `url` 非空且符合合法格式（`http(s)://...` 或 `/...`）。
   - `ChatResumeRequest` / `ClientResumeBody`：新增 `custom_image_url: str | None = None`、`custom_remark: str | None = None`。
2. **流式消息装配（`app/modules/chat/service.py` & `app/modules/guest_chat/service.py`）**：
   - 登录态 `ChatService#chat_stream`：若仅传图片无文字，设置 `effective_text = "我已上传定制图案，请帮我确认"`；构建 `HumanMessage(content=effective_text, additional_kwargs={"image_urls": valid_urls})`，同时将 `valid_urls` 合并更新到图输入的 `uploaded_custom_images` 状态中（`list` 去重追加）。
   - 访客态 `GuestChatService`：未登录访客若试图带图发消息或触发定制下单，不调用建单，直接按访客限制提示登录并返回 `login_required` 卡片。
3. **历史消息反序列化**：
   - `ChatThreadService#get_chat_history` 与 `client_compat/router.py#list_session_messages_compat` 从 `HumanMessage.additional_kwargs.get("image_urls")` 提取图片列表，在每条消息对象新增 `image_urls: list[str]` 字段返回给前端，保证刷新页面或切换会话后历史图片正常回显。

### 6.3 定制下单子图与工具设计（`app/agents/custom_keycap_order.py`）

1. **定制工具集（`app/agents/shopping_tools.py`）**：
   - `list_customizable_products(keyword: str | None = None, limit: int = 6)`：调用 `/internal/agent/products/customizable`，返回支持客制化 SKU 的商品列表，卡片输出携带可定制标识。
   - 复用 `get_product_detail_and_skus(product_id)`（工具结果内含每条 SKU 的 `is_customizable` 字段，严禁猜规格）和 `list_user_addresses()`。
   - `prepare_custom_order_draft(product_id: int, sku_id: int, quantity: int = 1, address_id: int | None = None, custom_remark: str = "")`：
     - 校验商品在售且非秒杀；
     - 校验 `sku_id` 存在、有库存且 `is_customizable == 1`（若所选 SKU 不支持定制，返回错误提示并列出该商品支持定制的其他 SKU）；
     - 校验收货地址（无地址时返回 `no_address`，与现有逻辑一致触发 `address_required` 引导卡）；
     - 返回 `draft` 结构（含 `is_customizable: True`、`custom_remark`、以及待注入的 `custom_image_url` 字段）。
   - **图像自动绑定机制**：在 `custom_advisor` 节点提取 `pending_draft` 时，若 `state.get("uploaded_custom_images")` 非空且草稿尚未指定图片，自动将最新一张用户上传的图片 URL 注入 `draft["custom_image_url"]`；若用户尚未在聊天中传图，则 `draft["custom_image_url"] = None`，依然允许进入 `confirm_custom_order_interrupt` 弹出确认卡片，由用户在卡片内直接上传图片后再确认提交（双兜底）。
2. **确认与建单节点（`confirm_custom_order_interrupt` & `execute_create_custom_order`）**：
   - `confirm_custom_order_interrupt` 复用 `interrupt({"type": "order_confirm", "draft": draft})`，保持前端中断协议兼容；
   - `execute_create_custom_order` 恢复执行时：
     - 从 `resume_payload.get("custom_image_url") or draft.get("custom_image_url")` 解析最终图片 URL；
     - **强制图片校验**：若最终图片 URL 为空或格式非法，绝不调 Java 建单，清理待确认草稿并返回提示请重新上传图案后下单；
     - 解析 `custom_remark = (resume_payload.get("custom_remark") if resume_payload.get("custom_remark") is not None else draft.get("custom_remark") or "").strip()[:500]`；
     - 调用 `get_mall_client().direct_create_order(..., custom_image_url=..., custom_remark=...)` 幂等创建待支付订单；
     - 返回 `order_created` 卡片（附带 `custom_image_url`、`custom_remark`、`is_customizable: True`）及跳转收银台提示，提示用户付款后将进入定制审图与厂家制作队列。
3. **已有子图兼容性改造**：
   - `recommend_order` 中的 `prepare_order_draft`：若发现用户选中的 SKU 恰好是 `is_customizable == 1` 的定制款，拒绝以普通无图订单建单，返回引导文案提示“该规格为键帽客制化款，请先上传您的定制图案（或告知定制需求），我为您按定制流程创建订单”。

---

## 7. 前端交互设计（`sz-pc` & `sz-admin`）

### 7.1 C 端商城前台（`sz-pc`）

1. **商品详情页（`views/product/detail.vue`）**：
   - 规格选项与详情价格区针对 `selectedSku.isCustomizable === 1` 展示「支持图案客制化」标识及简短提示：“此规格支持自定义键帽图案，请在确认下单页上传设计图片”。
2. **确认下单页（`views/orderConfirm.vue`）**：
   - 在商品清单中，针对 `item.isCustomizable === 1` 的每一行商品展示独立的「客制化图案配置」面板：
     - 支持点击上传图片（调用 `POST /client/shopOrder/customization/upload`，限制 jpg/jpeg/png/webp 且 `<= 10MB`）；
     - 展示已上传图片缩略图（支持点击放大预览、替换图片、删除）；
     - 提供「定制备注」输入框（选填，最多 500 字，如键位排版偏好说明）。
   - **提交拦截**：若清单内存在定制商品且对应行尚未上传图片，禁用「提交订单」按钮并高亮提示“请先为定制键盘上传客制化图案”；提交时按 `{ cartId, customImageUrl, customRemark }` 数组随 `createOrderApi` 提交。
3. **订单列表与订单详情（`views/userOrderList.vue` & `views/userOrderDetail.vue`）**：
   - 订单列表卡片：当 `hasCustomization === true` 时展示「客制化」标识及 `customizationSummaryText`（如“定制待审核”“审核驳回待重传”“厂家定制中”“制作完成”）。
   - 订单详情页：新增「客制化图案与制作进度」独立区块，按定制项展示商品/SKU、已上传图案（支持点击放大）、定制备注、当前状态进度、对接厂家名称（如有）。当某定制项处于 `2 (REJECTED)` 时，突出显示红色驳回原因，并在该项卡片内嵌「重新上传图案」表单（上传新图 + 修改备注 → 调用 `POST /client/shopOrder/customization/{id}/reupload` → 刷新详情）。
4. **智能客服浮窗（`CustomerServiceWidget.vue` & `ChatMessageCards.vue`）**：
   - **图片上传入口（`CustomerServiceWidget.vue`）**：
     - 输入框旁新增图片选择按钮（支持 jpg/jpeg/png/webp `<= 10MB`），未登录访客点击时弹窗提示并引导跳转登录；
     - 选图后自动调 `POST /client/shopOrder/customization/upload` 上传，输入框上方出现待发图片缩略图条（支持点击移除），发送消息时将 `image_urls` 随 `streamCsChat` 一并发送；
     - 聊天记录消息气泡支持渲染用户发送的 `image_urls` 缩略图并支持点击放大预览；
     - 快捷提问新增“我想定制键盘键帽图案”。
   - **定制下单确认卡（`ChatMessageCards.vue`）**：
     - 当 `orderDraft.is_customizable === true` 时，卡片内渲染「键帽定制图案」区域：
       - 若 `orderDraft.custom_image_url` 已由聊天上传自动带入，则直接展示图案预览 + 「更换图片」按钮；
       - 若 `orderDraft.custom_image_url` 为空，则展示红色必传提示与内联上传组件；
       - 提供定制备注输入框（绑定/初始化自 `orderDraft.custom_remark`）；
     - 当 `orderDraft.is_customizable === true` 且未上传有效图片时，「确认创建订单」按钮置灰不可点击；点击确认时向 `streamCsResume` 传出 `{ action: 'confirm', address_id, custom_image_url, custom_remark }`。

### 7.2 中后台运营系统（`sz-admin`）

1. **商品规格管理（`views/shop_system/shopProduct/components/SpecInventory.vue`）**：
   - SKU 表格增加「支持客制化」开关列（绑定 `row.isCustomizable` boolean/0-1 映射，同步到保存 DTO）；
   - 「批量修改」弹窗同步增加「支持客制化」批量设置项。
2. **定制订单管理工作台（新建 `views/shop_system/shopOrderCustomization/`）**：
   - 视图文件：`index.vue`（列表页）、`components/CustomizationDetailDrawer.vue`（详情抽屉）、`components/CustomizationAuditDialog.vue`（审核通过派厂 / 驳回弹窗 / 厂家信息维护弹窗）。
   - 顶部状态筛选 Tab：`全部`、`待审核确认 (1)`、`审核驳回 (2)`、`厂家定制中 (3)`、`制作完成 (4)`、`待支付 (0)`、`已取消 (5)`。
   - 列表展示字段：定制单号、订单号（点击可看关联信息）、客户姓名/ID、商品与规格、定制图案缩略图（支持点击放大预览 + 一键下载原图）、客户备注、定制状态 Tag、对接厂家、厂家单号、更新时间、操作列。
   - 按钮权限控制（`v-auth`）：
     - `status === 1`：显示「审核通过」与「驳回」（`shop.order.customization.audit`）；
     - `status === 3`：显示「更新厂家」「标记完工」（`shop.order.customization.production`）；
     - 始终显示「详情」（`shop.order.customization.query_table`）。
3. **订单管理页与详情抽屉联动（`shopOrder/index.vue` & `ShopOrderDetailDrawer.vue`）**：
   - `shopOrder/index.vue` 列表新增「定制进度」列（非定制显示“-”，定制订单显示状态 Tag）。
   - 「发货」按钮显示/禁用逻辑：当订单已支付且待发货时，若 `row.hasCustomization && !row.canDeliver`，按钮置灰禁用并带有 Tooltip 提示：“订单含客制化键盘，需在「定制订单管理」完成制作后才可发货”。
   - `ShopOrderDetailDrawer.vue` 新增第 5 个 Tab「定制信息」，当订单存在定制记录时展示每条定制项的原图预览与下载、客户备注、审核结果与驳回原因、对接厂家、生产单号与各节点时间。

---

## 8. 安全边界、默认决策汇总与留给实施者的事项

### 8.1 跨端安全与数据一致性边界

1. **文件与 URL 安全**：定制图片上传严格复用 `SysFileService`（OSS/MinIO）并限制 `jpg/jpeg/png/webp`、`<= 10MB`；下单/重传接口拒绝空串或非 `http(s)://` / `/` 开头路径，防止任意协议注入。
2. **严格归属隔离与防绕过**：
   - 客户重传、商城建单、Agent 直购建单均由服务端解析 `StpUserUtil` 或内网受信任 `userId` 并校验订单/购物车行/地址归属；
   - `ShopOrderServiceImpl#deliver` 发货前在事务内复核数据库真实定制记录状态，不信任前端状态。
3. **并发控制**：`shop_order_customization` 引入 `version` 乐观锁字段；审核通过、驳回、用户重传及完工均校验前置状态与更新行数，防止后台双人同时审图或用户在审核瞬间重传引发状态覆盖。
4. **访客边界**：访客会话无真实 `user_id`，禁止上传图片及进入定制下单中断确认。

### 8.2 默认决策汇总（`【默认决策】`）

| 序号 | 决策项 | 当前默认方案 | 说明 |
| :---: | :--- | :--- | :--- |
| 1 | 定制图案文件限制 | 格式 `jpg/jpeg/png/webp`，单张大小 `<= 10MB`，客服单条消息最多附带 `3` 张图片 | 兼顾高清键帽印刷图要求与存储安全 |
| 2 | 定制数量与合单模型 | 按订单内每个定制 `cart_id` 建一条 `shop_order_customization`；同一商品行若买多把（`cartNum > 1`）默认共用该行上传的图案与备注 | 若用户同一键盘需要两套不同图案，可在商城分两次加入购物车或分开下单 |
| 3 | 客户定制备注 | 选填文本，上限 `500` 字 | 满足特殊键位排版或色差说明需求 |
| 4 | 驳回重传限制 | 不限重传次数，仅当 `status == 2` 且主订单仍处于已支付未发货（`paid == 1 && status == 0`）时允许重传 | 避免无限阻塞之外的正常修改需求 |
| 5 | 秒杀与访客限制 | 可定制 SKU 禁止走秒杀抢购（`reserveFlashSale` 拦截提示走常规购买）；未登录访客仅支持咨询可定制键盘，传图与下单引导登录 | 保护秒杀并发与客制化传图归属安全 |

### 8.3 留给实施者（Builder）的决策

- `sz-boot-parent` 中定制模块的包内代码拆分（如 Controller/Service/Mapper 方法命名与内部 helper 抽取）、自定义单号前缀校验细节及 MyBatis-Flex `QueryWrapper` / XML 写法；
- `sz-agent` 中 `custom_keycap_order.py` 子图提示词微调、单元测试 Mock 构造与 SSE 卡片序列化测试；
- `sz-pc` 与 `sz-admin` 页面组件的视觉布局细节、表格列宽与图片预览组件封装形式；
- 全链路单元测试与构建校验用例编写（Java JUnit、Python Pytest、`sz-pc` type-check/build、`sz-admin` build-only）。
