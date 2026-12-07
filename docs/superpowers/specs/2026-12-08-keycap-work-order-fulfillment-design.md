# 客制化键帽工单生产与仓库签收组装履约重构设计文档

> **文档状态：** 待确认（基于既有设计 [2026-12-04-keycap-customization-design.md](./2026-12-04-keycap-customization-design.md) 的业务闭环升级）  
> **所属分支：** `feat/keycap-customization`  
> **涉及工程：** `sz-boot-parent`（Liquibase + Java 业务层）、`sz-admin`（定制工单工作台与订单视图）、`sz-pc`（买家端进度展示文案对齐）

---

## 1. 背景与业务纠正

### 1.1 原流程问题
在原设计中，客服审核通过客制化图案后，流程表述与管理字段偏向"联系厂家对整把键盘进行定制，完工后即可发货"，现实履约场景中存在明显不合理之处：
- 我方仓库已有键盘本体（套件/轴体）库存，**不需要把整把键盘寄给定制厂家**；
- 真实业务闭环应为：
  1. 买家下单支付并上传键帽定制图案；
  2. 运营审核通过后，向外部键帽厂**下发键帽定制生产工单**（含定制单号、工单号、高清图案原图、规格与数量、定制要求、我方仓库回寄地址）；
  3. 厂家仅根据图案**生产定制键帽**，完成后通过快递**寄回我方仓库**，运营在后台登记回寄快递信息；
  4. 我方仓库收到定制键帽后完成**开箱验收（不合格可退回厂家重做）并在仓库端将定制键帽组装到对应键盘上**；
  5. 确认**签收并组装完成**后，该订单才解锁向买家发整机。

### 1.2 选定方案
采用 **方案 A（扩展 `shop_order_customization` 单表融入工单与回寄全流程，后台运营单方维护）**：
- 不新增独立 `shop_customization_work_order` 表，也不增设外部厂家登录端账号，保持单工作台低认知负担与与现有订单/发货门禁的直接兼容；
- 新增工单编号（`GD` 前缀）、厂家联系人、我方仓库回寄地址、键帽回寄快递信息、仓库签收组装人与备注字段，以及 `6 = 键帽已寄回待签收` 状态节点；
- 保留「验收退回厂家重做（`6 -> 3`）」兜底路径，并保持所有流转写入 `shop_order_status` 订单时间轴日志。

### 1.3 范围与非目标
- **本轮实现：**
  1. Liquibase 增量迁移脚本 `018_keycap_work_order.sql`（扩展 `shop_order_customization` 字段与索引，不破坏 `017` 已有菜单权限）；
  2. 后端状态机从 `3 -> 4` 升级为 `3（键帽工单生产中） -> 6（键帽已寄回待签收） -> 4（已签收并组装完成）`，并支持 `6 -> 3`（验收退回重做）；
  3. `approve` 审核通过自动生成 `workOrderNo`（`GD` 前缀）；新增「登记键帽寄回物流」「仓库验收退回重做」接口；原 `complete` 升级为「仓库签收并组装完成」（仅 `6` 可执行）；
  4. `sz-admin` 定制工作台新增 **「键帽生产工单」预览/复制/打印 PDF 弹窗**、**「登记寄回」弹窗**、**「签收并组装完成」** 与 **「退回重做」** 弹窗，详情抽屉与订单抽屉「定制信息」Tab 完整展示工单与回寄/签收时间线；
  5. `sz-pc` 买家订单列表与详情对齐新状态文案（含 `6: 键帽已寄回待组装`），并对买家脱敏隐藏内部厂家联系方式、仓库回寄地址与厂→仓回寄运单号，避免与买家整机收货快递单号混淆。
- **明确非目标：**
  - 不拆出外部厂家独立登录端或第三方工厂 ERP Webhook 对接；
  - 不将「仓库签收」与「仓库组装」拆分为两个独立人工点击状态；
  - 不改动买家下单前上传、智能客服 `sz-agent` 定制下单与支付后审图驳回重传（`0 -> 1 -> 2 -> 1`）机制。

---

## 2. 数据库变更设计（`018_keycap_work_order.sql`）

在 `shop_order_customization` 表中按幂等前置校验（`information_schema.columns` / `statistics`）新增如下字段与索引：

| 字段名 | 类型 | 可空 | 说明 |
| :--- | :--- | :--- | :--- |
| `work_order_no` | `varchar(40)` | NULL | 键帽生产工单号（`GD` + 时间戳机器序列，审核通过派单时生成；返工保留原工单号） |
| `factory_contact` | `varchar(120)` | NULL | 定制厂家联系人及联系电话 |
| `warehouse_return_address` | `varchar(300)` | NULL | 我方仓库键帽回寄收件地址（含收件人、电话、地址） |
| `return_express_company` | `varchar(80)` | NULL | 厂家寄回键帽的物流公司（支持快递公司或"同城自送/线下自提"） |
| `return_tracking_no` | `varchar(80)` | NULL | 厂家寄回键帽的运单号（快递回寄时填写，同城自送可留空） |
| `return_ship_time` | `datetime` | NULL | 登记厂家寄出键帽时间 |
| `warehouse_receive_by` | `bigint` | NULL | 仓库签收/验收/组装操作管理员 ID |
| `warehouse_receive_by_name` | `varchar(64)` | NULL | 仓库签收/验收/组装操作管理员名称 |
| `warehouse_receive_time` | `datetime` | NULL | 仓库签收并组装完成时间（同时同步写入 `production_finish_time` 兼容旧统计） |
| `warehouse_remark` | `varchar(500)` | NULL | 仓库签收验货、组装或退回重做说明 |

新增普通索引：
- `idx_shop_order_custom_work_order_no` (`work_order_no`)
- `idx_shop_order_custom_return_tracking` (`return_tracking_no`)

---

## 3. 状态机与领域规则

### 3.1 状态枚举定义（兼容既有编码 `0..5`，新增 `6`）

| Code | Enum 名称 | 后台显示文案 | 买家端（`sz-pc`）显示文案 | 语义说明 |
| :--- | :--- | :--- | :--- | :--- |
| `0` | `PENDING_PAYMENT` | 待支付 | 待支付 | 买家已提交订单和图案，等待付款 |
| `1` | `PENDING_AUDIT` | 待审核确认 | 待审核确认 | 付款成功，待客服/运营审图并派发键帽工单 |
| `2` | `REJECTED` | 审核驳回待重传 | 审核驳回待重传 | 图案不符合印刷要求，待买家重传 |
| `3` | `IN_PRODUCTION` | 键帽工单生产中 | 定制键帽生产中 | 审核通过，已生成键帽工单并派发给厂家生产定制键帽 |
| `6` | `KEYCAPS_SHIPPED` | 键帽已寄回待签收 | 键帽已寄回仓库待组装 | 厂家已寄出定制键帽，待我方仓库收货验收与组装 |
| `4` | `COMPLETED` | 已签收并组装完成 | 定制键帽已组装完成 | 仓库已签收键帽并完成与键盘本体的组装（整机发货前后均适用），允许发整机 |
| `5` | `CANCELLED` | 已取消 | 已取消 | 未支付订单取消或超时关闭 |

> **设计决策（文案统一与下发）：**
> - 在 `ShopOrderCustomizationStatusEnum` 中提供 `getFrontDesc(Integer code)` 买家端语义映射；`ShopOrderServiceImpl` 在 `frontPageForUser` / `frontDetailForUser` 组装返回结果时，统一将 `customizationSummaryText` 与 `customizationList[*].statusText` 转换为买家文案（同时保留管理端 `detail` / `page` / 定制工作台展示后台文案）。
> - `sz-pc/src/utils/customization.ts` 的 `STATUS_LABEL_MAP` 与后端 `getFrontDesc` 保持完全一致作为前端兜底。

### 3.2 状态流转约束与乐观锁
所有后台写操作均通过 `requirePaidUnshippedOrder` 校验关联 `shop_order` 处于 `isDel != 1 && paid == 1 && status == 0`（已支付未发货），并通过 `updateByIdAndVersion(updateEntity, expectedVersion, expectedStatus)` 并发保护：

1. **审核通过并生成键帽工单 `approve(id, ApproveDTO)`：`1 -> 3`**
   - 必填：`factoryName`（≤120）；选填：`factoryContact`（≤120）、`warehouseReturnAddress`（≤300）、`factoryOrderNo`（≤80）、`auditRemark`（≤500）、`factoryRemark`（≤500）。
   - 若记录尚未有 `workOrderNo`，自动调用 `SerialNumberGenerator.generateWorkOrderNo()`（`GD` 前缀）生成并持久化。
   - 写入 `auditBy` / `auditByName` / `auditTime`、`productionStartTime = now`。
   - 记录订单状态日志：`CHANGE_TYPE_CUSTOM_APPROVE`，消息示例：`"客制化图案审核通过，已生成键帽工单[%s]派发厂家：%s"`。

2. **更新工单/厂家信息 `updateFactory(id, UpdateFactoryDTO)`：`3 -> 3` 或 `6 -> 6`**
   - 处于 `IN_PRODUCTION (3)` 或 `KEYCAPS_SHIPPED (6)` 期间均允许补充修正厂家联系人、厂家外部单号、我方仓库回寄地址、生产备注（`3` 与 `6` 共用同一份工单载体信息）。

3. **登记键帽寄回物流 `shipKeycaps(id, ShipKeycapsDTO)`：`3 -> 6`**
   - 前置状态必须为 `IN_PRODUCTION (3)`。
   - 必填：`returnExpressCompany`（≤80）；选填：`returnTrackingNo`（≤80）、`factoryOrderNo`（≤80，若传入则同步更新，未传保留原值）、`factoryRemark`（≤500，传入时覆盖更新）。
   - 写入 `returnShipTime = now`（暂不传自定义时间时由服务端统一取当前时间）。
   - 记录订单状态日志：`CHANGE_TYPE_CUSTOM_KEYCAP_SHIPPED`，消息示例：`"定制键帽已由厂家寄回仓库（物流：%s %s）"`。

4. **仓库验收退回厂家重做 `rework(id, ReworkDTO)`：`6 -> 3`**
   - 前置状态必须为 `KEYCAPS_SHIPPED (6)`。
   - 必填：`reworkReason`（≤500，写入 `warehouseRemark`）；选填：`factoryRemark`（≤500）。
   - 记录当前操作人为 `warehouseReceiveBy` / `warehouseReceiveByName`，状态回退为 `IN_PRODUCTION (3)`，保留原 `workOrderNo` 便于厂家继续沿用并覆盖后续新一轮回寄单号（清空上轮 `returnExpressCompany` / `returnTrackingNo` / `returnShipTime` 避免新旧运单混淆）。
   - 记录订单状态日志：`CHANGE_TYPE_CUSTOM_REWORK`，消息示例：`"仓库验收定制键帽不合格，已退回厂家重做：%s"`。

5. **仓库签收并组装完成 `complete(id, CompleteDTO)`：`6 -> 4`**
   - 前置状态强制为 `KEYCAPS_SHIPPED (6)`（只有厂家寄回键帽后，仓库才能签收并组装整机；不可跳过 `6` 直接从 `3 -> 4`）。
   - 选填：`warehouseRemark`（≤500，记录验收与组装备注；如同时传入历史兼容字段 `factoryRemark`，保留可选更新）。
   - 写入 `warehouseReceiveBy` / `warehouseReceiveByName`、`warehouseReceiveTime = now`、`productionFinishTime = now`。
   - 记录订单状态日志：`CHANGE_TYPE_CUSTOM_COMPLETE`，消息：`"仓库已签收定制键帽并完成键盘组装，订单可安排整机发货"`。

### 3.3 订单汇总与发货门禁
- `computeSummary` 状态聚合优先级：`REJECTED (2)` > `PENDING_PAYMENT (0)` > `PENDING_AUDIT (1)` > `IN_PRODUCTION (3)` > `KEYCAPS_SHIPPED (6)` > `COMPLETED (4)` > `CANCELLED (5)`。
- `allCompleted` 严格要求订单下全部未删除定制记录均为 `COMPLETED (4)`。
- `ShopOrderServiceImpl#deliver` 继续校验 `Boolean.TRUE.equals(hasCustomization) && !Boolean.TRUE.equals(allCompleted)`，提示文案调整为：`"当前订单包含尚未签收并组装完成的定制键帽商品，请在定制订单管理中完成签收组装后再发货"`。

---

## 4. 接口契约（新增与调整）

Base path: `/server/shopOrderCustomization`

| 方法与路径 | 权限码 | 说明 |
| :--- | :--- | :--- |
| `POST /{id}/approve` | `shop.order.customization.audit` | 审核通过并自动生成 `workOrderNo`（请求体新增 `factoryContact`、`warehouseReturnAddress`） |
| `PUT /{id}/factory` | `shop.order.customization.production` | 更新工单与厂家信息（支持状态 `3` 与 `6`，新增 `factoryContact`、`warehouseReturnAddress`） |
| `POST /{id}/ship-keycaps` | `shop.order.customization.production` | **新增**：登记厂家寄回键帽物流（`3 -> 6`），参数 `{ returnExpressCompany, returnTrackingNo?, factoryOrderNo?, factoryRemark? }` |
| `POST /{id}/rework` | `shop.order.customization.production` | **新增**：仓库验收退回重做（`6 -> 3`），参数 `{ reworkReason, factoryRemark? }` |
| `POST /{id}/complete` | `shop.order.customization.production` | 升级语义：仓库签收并组装完成（`6 -> 4`），参数 `{ warehouseRemark?, factoryRemark? }` |
| `GET /client/shopOrder/detail` | 登录买家 | 返回的 `customizationList` 切换为买家状态文案并脱敏清空内部字段（`auditRemark`、`factoryName`、`factoryContact`、`factoryOrderNo`、`warehouseReturnAddress`、`returnExpressCompany`、`returnTrackingNo`、`warehouseReceiveBy`、`warehouseReceiveByName`、`warehouseRemark`、`factoryRemark`）；同时对 `orderStatusList` 中的 `custom_approve` / `custom_keycap_shipped` / `custom_rework` 日志做买家端脱敏文案转换 |

分页查询扩展：
- `ListQuery` 新增 `workOrderNo`（精确/模糊匹配）与 `returnTrackingNo` 查询参数；`keyword` 综合关键词同步支持按 `work_order_no`、`factory_contact`、`return_tracking_no` 模糊搜索。

---

## 5. 前端交互设计

### 5.1 管理端（`sz-admin`）
1. **定制订单管理页（`shopOrderCustomization/index.vue`）**：
   - 顶部状态 Tab 新增 `键帽已寄回`（`6`），状态枚举同步更新 `3`（`键帽工单生产中`）、`6`（`键帽已寄回待签收`）、`4`（`已签收并组装完成`）；
   - 列表列展示：新增「工单号 (`workOrderNo`)」、优化厂家与回寄物流展示（厂家 + 联系人、回寄快递公司 + 单号），支持按工单号 / 回寄运单号检索；
   - 按状态动态显示行操作按钮：
     - 状态 `1（待审核确认）`：`审核通过并派工单`、`驳回`
     - 状态 `3（键帽工单生产中）`：`键帽生产工单`（打开工单预览/复制/打印 PDF 弹窗）、`登记键帽寄回`、`更新工单`
     - 状态 `6（键帽已寄回待签收）`：`签收并组装完成`、`退回重做`、`键帽生产工单`、`更新工单`
     - 状态 `4（已签收并组装完成）`：`键帽生产工单`（只读查看留底）
2. **新组件 `WorkOrderPreviewDialog.vue`（键帽生产工单预览与分发弹窗）**：
   - 展示结构化纸质工单排版：工单号（`GD...`）、定制单号、关联订单号、下发时间、产品名称与 SKU 规格、定制数量、高清图案缩略图与原图下载按钮、买家定制要求备注、对接厂家名称/联系人/外部单号、**我方仓库回寄收货信息（地址/联系人/电话）**；
   - 底部两个直接动作按钮：
     - **「复制工单文本」**：将完整结构化工单信息 + 原图下载链接复制到剪贴板，方便运营直接发给厂家微信/企微/邮件；
     - **「打印 / 导出 PDF」**：在新开干净打印视窗中排版后触发 `window.print()`，可直接打印纸质随货单或另存为 PDF 文件发送给厂家。
3. **弹窗改造（`CustomizationAuditDialog.vue`）**：
   - 支持模式扩展为 `'approve' | 'reject' | 'factory' | 'shipKeycaps' | 'rework' | 'complete'`；
   - `approve` / `factory` 模式补充 `factoryContact` 与 `warehouseReturnAddress`（前端提供 `localStorage` 记忆上次填写的我方仓库收件地址，减少重复录入）；
   - `shipKeycaps` 模式采集 `returnExpressCompany`（提供常用快递快捷选择或自由输入，如顺丰速运、中通快递、圆通速递、同城闪送/自提）、`returnTrackingNo`、`factoryOrderNo`、`factoryRemark`；
   - `rework` 模式采集必填 `reworkReason` 与可选 `factoryRemark`；
   - `complete` 模式提示“确认已收到定制键帽并完成键盘组装后，若整单所有定制项均已完成，订单将解锁整机发货”，采集 `warehouseRemark`。
4. **详情抽屉与订单抽屉（`CustomizationDetailDrawer.vue`、`ShopOrderDetailDrawer.vue`）**：
   - 补充展示工单号、厂家联系人、我方仓库回寄地址、厂家回寄快递与运单号、仓库签收人/签收组装备注；
   - 时间节点扩展为 5 段：提交时间 → 审核时间 → 派厂投产时间 → 键帽寄回时间 → 签收组装时间；
   - 保留查看工单快捷按钮。

### 5.2 商城买家端（`sz-pc`）
- 更新 `sz-pc/src/utils/customization.ts` 中的 `STATUS_LABEL_MAP` 与 `STATUS_TAG_TYPE_MAP`，覆盖状态 `6`（`键帽已寄回仓库待组装`，tag 类型 `'primary'`）并更新 `3`/`4` 文案为 `定制键帽生产中`、`定制键帽已组装完成`（与后端 `getFrontDesc` 一致）；
- 更新 `userOrderDetail.vue` 中的时间线展示，增加「工单号 (`workOrderNo`)」「键帽寄回时间 (`returnShipTime`)」「签收组装时间 (`warehouseReceiveTime || productionFinishTime`)」，同时清理不面向买家展示的内部厂家名称/单号/回寄运单号字段，避免与整机发货物流混淆。

### 5.3 买家时间轴与隐私字段脱敏规则（架构决定）
- 数据库 `shop_order_status` 仍写入完整内部履约事件（供管理端订单详情排障审计查看）；
- `ShopOrderServiceImpl#frontDetailForUser` 返回给买家前做两处只读脱敏（不改库）：
  1. `orderStatusList`：`custom_approve` 转为 `"客制化图案审核通过，定制键帽已排产"`；`custom_keycap_shipped` 转为 `"定制键帽已由工厂寄出，发往组装仓库"`；`custom_rework` 转为 `"定制键帽质量复核调整中"`（不暴露内部厂家名、回寄快递单号和内部质检原因）；
  2. `customizationList`：清除内部审核/厂家/回寄物流/仓库签收人字段，仅保留定制单号、工单号（供客服核对）、状态、图文快照、客户备注、驳回原因（状态 `2` 重传所需）及关键时间节点。

---

## 6. 测试与验证规划

- **Java 单测（`ShopOrderCustomizationServiceImplTest`、`ShopOrderCustomizationOrderFlowTest`）：**
  - 验证 `approve` 生成 `GD` 工单号及保存 `factoryContact`/`warehouseReturnAddress`；
  - 验证 `shipKeycaps` (`3 -> 6`)、`rework` (`6 -> 3` 清空旧物流并写 `warehouseRemark`)、`complete` (`6 -> 4` 并拒绝从 `3` 直接完工)；
  - 验证 `summarizeByOrderIds` 与 `ShopOrderServiceImpl#deliver` 对状态 `3` 和 `6` 的发货拦截、状态 `4` 放行；
  - 验证买家端 `frontDetailForUser` 对内部物流/审核隐私字段的脱敏清空；
- **前端与全端回归：**
  - `sz-boot-parent` Maven 全量非 Live 测试通过；
  - `sz-agent` Pytest 全量回归通过（确认无合同破坏）；
  - `sz-pc` `npm run type-check && npm run build` 通过；
  - `sz-admin` `npm run build-only`（及 `npx vue-tsc --noEmit` 若有脚本）通过。
