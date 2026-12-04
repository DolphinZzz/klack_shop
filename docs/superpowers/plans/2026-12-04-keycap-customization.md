# Keycap Pattern Customization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement end-to-end keycap pattern customization (SKU toggle, pre-order image upload in mall and `sz-agent`, admin audit & offline factory production workflow, and strict shipping gate) across `sz-boot-parent`, `sz-agent`, `sz-pc`, and `sz-admin`.

**Architecture:** Add `is_customizable` on `shop_product_attr_value` and a dedicated `shop_order_customization` table in MySQL (mirroring `shop_order_after_sale`), gating `ShopOrderServiceImpl#deliver` until all active customization rows of an order reach `COMPLETED (4)`. Add a `custom_keycap_order` intent and subgraph in `sz-agent` persisting uploaded `image_urls` inside LangGraph `AsyncPostgresSaver` checkpoints (zero new PG tables), paired with native chat/card image uploads in `sz-pc` and a dedicated customization review workbench in `sz-admin`.

**Tech Stack:** Java 21 / Spring Boot 3.5.5 / MyBatis-Flex / Liquibase / Sa-Token / JUnit 5 + Mockito (`sz-boot-parent`); Python 3.12 / FastAPI / LangGraph 1.0 / Pytest (`sz-agent`); Vue 3.5 / TypeScript / Element Plus / Vite 6 (`sz-pc`, `sz-admin`).

**Spec:** `docs/superpowers/specs/2026-12-04-keycap-customization-design.md`

---

## Global Constraints

- Image upload rules: `jpg`/`jpeg`/`png`/`webp` only (checked by both extension and MIME type), max size `10MB` (`10 * 1024 * 1024` bytes), OSS `dirTag = "custom_keycap"`, max `3` images per chat message.
- URL & text limits: `custom_image_url` non-blank, `<= 512` chars, must start with `http://`, `https://`, or `/`; `custom_remark`, `reject_reason`, `audit_remark`, `factory_remark` `<= 500` chars; `factory_name` `<= 120` chars; `factory_order_no` `<= 80` chars.
- Status codes (`shop_order_customization.status`): `0=PENDING_PAYMENT`, `1=PENDING_AUDIT`, `2=REJECTED`, `3=IN_PRODUCTION`, `4=COMPLETED`, `5=CANCELLED`.
- Shipping gate: `ShopOrderServiceImpl#deliver` MUST reject if any active (`is_del=0`) customization row for the order has `status != 4`.
- Flash sale & guest boundaries: `reserveFlashSale` rejects customizable SKUs (`is_customizable == 1`); unauthenticated guests in `sz-agent` can browse customizable products but cannot upload images or create custom orders (return `login_required` card).
- Existing boundaries preserved: Do NOT modify `ShopOrderAfterSaleServiceImpl` eligibility (`order.status == 2 || 3` only); do NOT add order/progress lookup tools to `after_sales_advisor`; do NOT expose `user_id` as an LLM tool parameter; do NOT touch `ShopOrderStatusEnum` codes.
- Client upload method in `sz-pc`: use `http.upload<UploadResult>(...)` matching `sz-pc/src/api/modules/user.ts`.
- Verification commands (repo root `/Users/car/Project/KlackShop`):
  - Java: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dsurefire.failIfNoSpecifiedTests=false -Dtest='!*LiveVerificationTest,!*BatchGenerateTest'`
  - Python: `cd sz-agent && uv run --frozen --extra dev pytest -v`
  - `sz-pc`: `cd sz-pc && npm run type-check && npm run build`
  - `sz-admin`: `cd sz-admin && npm run build-only`

## Review Focus

1. **Duplicate / foreign `cartId` or unsafe `customImageUrl` (`javascript:` / `data:` / >512 chars) on `orderCreate`**: Backend must reject duplicate `cartId`s, unknown `cartId`s not in the pre-order, missing customizable `cartId`s, and non-`http(s)://`/`/` URLs → pinned in **Task 3**.
2. **Concurrent audit/re-upload race (`version` optimistic lock conflict)**: Simultaneous admin approve/reject or concurrent user re-upload when `version` mismatches must fail cleanly (`0` rows affected) without silently overwriting status → pinned in **Task 2**.
3. **Mixed-order partial completion shipping attempt (e.g., 1 `COMPLETED` + 1 `IN_PRODUCTION` or `REJECTED`)**: `ShopOrderServiceImpl#deliver` must throw and `ShopOrderVO.canDeliver` must be `false` until ALL active customization rows equal `4 (COMPLETED)` → pinned in **Task 3**.
4. **Image-only chat message (`message=""`, `image_urls=[...]`) & guest image submission in `sz-agent`**: `ChatRequest`/`ClientChatBody` must accept image-only input (synthesizing fallback text), route to `custom_keycap_order` rather than `fallback`, replay `image_urls` in message history, and reject guest image/custom-order attempts with `login_required` → pinned in **Task 5 & Task 6**.
5. **Bypassing frontend disabled confirm button via tampered `resume/stream` (`custom_image_url=""` or `"javascript:alert(1)"`)**: `execute_create_custom_order` must reject missing/invalid image URL before calling `direct_create_order` and instruct the user to upload a valid image → pinned in **Task 6**.

## File Structure

### `sz-boot-parent/sz-service/sz-service-admin`
- Create: `src/main/resources/db/changelog/business/1.3.0/017_keycap_customization.sql` — Liquibase DDL (`is_customizable` column, `shop_order_customization` table, admin menus/permissions).
- Create: `src/main/java/com/sz/admin/shop_system/enums/ShopOrderCustomizationStatusEnum.java` — Customization status codes `0..5`.
- Create: `src/main/java/com/sz/admin/shop_system/pojo/po/ShopOrderCustomization.java` — MyBatis-Flex entity for `shop_order_customization`.
- Create: `src/main/java/com/sz/admin/shop_system/pojo/dto/ShopOrderCustomizationDTO.java` — Query, approve, reject, factory update, complete, and client reupload DTOs.
- Create: `src/main/java/com/sz/admin/shop_system/pojo/vo/ShopOrderCustomizationVO.java` — Customization item VO and `OrderCustomizationSummary`.
- Create: `src/main/java/com/sz/admin/shop_system/mapper/ShopOrderCustomizationMapper.java` & `src/main/resources/mapper/shop_system/ShopOrderCustomizationMapper.xml` — Queries, batch order summary lookup, and optimistic/status-guarded updates.
- Create: `src/main/java/com/sz/admin/shop_system/service/ShopOrderCustomizationService.java` & `impl/ShopOrderCustomizationServiceImpl.java` — File/URL validation, state transitions, optimistic locking, order summary aggregation.
- Create: `src/main/java/com/sz/admin/shop_system/controller/client/ClientOrderCustomizationController.java` — Client upload & re-upload endpoints.
- Create: `src/main/java/com/sz/admin/shop_system/controller/server/ServerOrderCustomizationController.java` — Admin list, detail, approve, reject, factory update, complete endpoints.
- Modify: `ShopProductAttrValue.java`, `ShopProductAttrDTO.java`, `ShopProductAttrValueVO.java`, `ShopProductCartAndSkuVO.java`, `ShopProductServiceImpl.java`, `ShopOrderMapper.xml`, `SerialNumberGenerator.java`, `ShopOrderStatusConstant.java` — SKU `isCustomizable` propagation, `DZ` serial generator, status constants.
- Modify: `ShopOrderDTO.java`, `ShopFrontOrderVO.java`, `ShopFrontOrderDetailVO.java`, `ShopOrderVO.java`, `ShopOrderAdminDetailVO.java`, `ShopOrderServiceImpl.java` — Order create/pay/expire/flash-sale/deliver integration & VO enrichment.
- Modify: `ShopProductMapper.java`, `ShopProductMapper.xml`, `AgentMallDTO.java`, `AgentMallVO.java`, `AgentInternalController.java`, `AgentMallService.java`, `AgentMallServiceImpl.java` — Agent customizable product endpoint & direct custom order support.
- Create tests: `ShopProductCustomizationPropagationTest.java`, `ShopOrderCustomizationServiceImplTest.java`, `ShopOrderCustomizationOrderFlowTest.java`; Modify test: `AgentMallServiceImplTest.java`.

### `sz-agent`
- Modify: `app/agents/schemas.py`, `app/agents/intent_router.py` — `custom_keycap_order` intent and `uploaded_custom_images` state field.
- Modify: `app/modules/chat/schema.py`, `app/modules/chat/service.py`, `app/modules/chat_thread/schemas.py`, `app/modules/chat_thread/service.py`, `app/modules/guest_chat/service.py`, `app/modules/client_compat/router.py` — `image_urls` request/history contract, image-only synthesis, resume custom fields, guest guard.
- Modify: `app/infra/mall_client.py`, `app/agents/shopping_tools.py`, `app/agents/orchestrator.py` — Customizable product client/tools, `prepare_custom_order_draft`, `prepare_order_draft` guard, image-aware `route_node`, subgraph wiring.
- Create: `app/agents/custom_keycap_order.py` — `custom_keycap_order` LangGraph subgraph with `interrupt` and strict resume URL check.
- Create tests: `tests/test_custom_keycap_chat_contract.py`, `tests/test_custom_keycap_order.py`.

### `sz-pc`
- Modify: `src/api/modules/product.ts`, `src/api/modules/order.ts`, `src/api/types/cs.ts`, `src/api/modules/cs.ts` — Customization API types and upload/reupload/stream methods.
- Modify: `src/views/product/detail.vue`, `src/views/orderConfirm.vue`, `src/views/userOrderList.vue`, `src/views/userOrderDetail.vue` — SKU badge, pre-order upload & remark, order list badge, order detail progress & re-upload.
- Modify: `src/components/CustomerService/CustomerServiceWidget.vue`, `src/components/CustomerService/ChatMessageCards.vue` — Chat native image upload & bubble preview, custom confirm card upload/preview/validation.

### `sz-admin`
- Modify: `src/views/shop_system/shopProduct/components/SpecInventory.vue`, `src/views/shop_system/shopProduct/components/ShopProductCreateDialog.vue` — SKU `isCustomizable` switch & batch edit.
- Create: `src/api/types/shop_system/shopOrderCustomization.ts`, `src/api/modules/shop_system/shopOrderCustomization.ts`, `src/views/shop_system/shopOrderCustomization/index.vue`, `components/CustomizationDetailDrawer.vue`, `components/CustomizationAuditDialog.vue` — Dedicated customization audit & factory production workbench.
- Modify: `src/api/types/shop_system/shopOrder.ts`, `src/views/shop_system/shopOrder/index.vue`, `src/views/shop_system/shopOrder/components/ShopOrderDetailDrawer.vue` — Order list customization column, disabled deliver tooltip, 5th「定制信息」tab.

---

### Task 1: Liquibase Schema, Constants & SKU `isCustomizable` Propagation (`sz-boot-parent`)

**Files:**
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/db/changelog/business/1.3.0/017_keycap_customization.sql`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/po/ShopProductAttrValue.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/dto/ShopProductAttrDTO.java:120-163`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopProductAttrValueVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopProductCartAndSkuVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/mapper/shop_system/ShopOrderMapper.xml:152-187`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/service/impl/ShopProductServiceImpl.java:269-281,322-380`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/util/SerialNumberGenerator.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/constants/ShopOrderStatusConstant.java`
- Test: `sz-boot-parent/sz-service/sz-service-admin/src/test/java/com/sz/admin/shop_system/service/impl/ShopProductCustomizationPropagationTest.java`

**Interfaces:**
- Produces:
  - `ShopProductAttrValue.isCustomizable` (`Integer`, `0`/`1`)
  - `ShopProductAttrDTO.Value.isCustomizable` (`Boolean`)
  - `ShopProductAttrValueVO.isCustomizable` (`Integer`, `0`/`1`)
  - `ShopProductCartAndSkuVO.isCustomizable` (`Integer`, `0`/`1`)
  - `SerialNumberGenerator.generateCustomNo() -> String` (prefix `"DZ"`)
  - `ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_{SUBMIT,REUPLOAD,APPROVE,REJECT,COMPLETE}` & `CHANGE_MESSAGE_CUSTOM_*`

- [ ] **Step 1: Write failing propagation & serial number test**

Create `ShopProductCustomizationPropagationTest.java` verifying:
- `ShopProductServiceImpl#buildProductAttrValues` maps `ShopProductAttrDTO.Value.isCustomizable=true` to `1` and `null`/`false` to `0`.
- `ShopProductServiceImpl#assembleFrontProductDetail` and `assembleProductDetailVO` populate `ShopProductAttrValueVO.isCustomizable`.
- `SerialNumberGenerator.generateCustomNo()` starts with `"DZ"` and has length `>= 28`.

- [ ] **Step 2: Run test to verify it fails**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest=ShopProductCustomizationPropagationTest`
Expected: FAIL compilation due to missing `isCustomizable` / `generateCustomNo()`.

- [ ] **Step 3: Create Liquibase script `017_keycap_customization.sql`**

Include 4 idempotent `--changeset` blocks following `012_order_after_sale.sql` and `016_customer_service_menus.sql`:
1. `ALTER TABLE shop_product_attr_value ADD COLUMN is_customizable tinyint NOT NULL DEFAULT 0 COMMENT '是否支持客制化图案：0-否 1-是'` (guarded by `INFORMATION_SCHEMA` check or `ADD COLUMN IF NOT EXISTS` compatible with MySQL 8.4 — use `CREATE TABLE IF NOT EXISTS` / procedure-free idempotent check or standard `ADD COLUMN`; note MySQL 8.4 does not support `ADD COLUMN IF NOT EXISTS` natively in all builds, so use Liquibase precondition `--preconditions onFail:MARK_RAN` + `--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_product_attr_value' AND column_name = 'is_customizable'`).
2. `CREATE TABLE IF NOT EXISTS shop_order_customization (...)` with all 28 columns and 5 indexes from Spec Section 4.1.
3. Insert `sys_menu` row `'7b1a9e4c8d204f11a000000000000021'` (`pid='6288292f0b0e466382ababe6fefb1ed1'`, path `'/shop_system/shopOrderCustomization'`, name `'ShopOrderCustomization'`, title `'定制订单管理'`, icon `'Brush'`, component `'/shop_system/shopOrderCustomization/index'`, sort `965`, deep `2`, `menu_type_cd='1002002'`) plus 3 button rows (`'7b1a9e4c8d204f11a000000000000022'`..`24` for `shop.order.customization.query_table`, `shop.order.customization.audit`, `shop.order.customization.production`).
4. Idempotently insert `sys_role_menu` rows for `role_id = 1`.

- [ ] **Step 4: Add `isCustomizable`, `generateCustomNo`, and status constants**

- Add `private Integer isCustomizable;` to `ShopProductAttrValue`, `ShopProductAttrValueVO`, and `ShopProductCartAndSkuVO`; add `private Boolean isCustomizable;` to `ShopProductAttrDTO.Value`.
- In `ShopOrderMapper.xml#selectOrderCartWithSku`, add `t2.is_customizable AS isCustomizable,`.
- In `ShopProductServiceImpl#buildProductAttrValues`, explicitly set `value.setIsCustomizable(Boolean.TRUE.equals(v.getIsCustomizable()) ? 1 : 0);` and ensure `BeanCopyUtils.copy` preserves `isCustomizable` in `buildAttrValueVOList` and `assembleFrontProductDetail` (defaulting `null` to `0`).
- Add `public static String generateCustomNo() { return generateSerialNumber("DZ"); }` in `SerialNumberGenerator.java`.
- Add `CHANGE_TYPE_CUSTOM_{SUBMIT,REUPLOAD,APPROVE,REJECT,COMPLETE}` and `CHANGE_MESSAGE_CUSTOM_*` constants in `ShopOrderStatusConstant.java`.

- [ ] **Step 5: Run test to verify pass and commit**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest=ShopProductCustomizationPropagationTest`
Expected: PASS (all assertions green).
```bash
git -C "/Users/car/Project/KlackShop" add sz-boot-parent/sz-service/sz-service-admin/
git -C "/Users/car/Project/KlackShop" commit -m "feat(backend): add customization schema, constants, and SKU flag propagation"
```

---

### Task 2: `ShopOrderCustomization` Domain, Upload/Reupload & Admin APIs (`sz-boot-parent`)

**Files:**
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/enums/ShopOrderCustomizationStatusEnum.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/po/ShopOrderCustomization.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/dto/ShopOrderCustomizationDTO.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopOrderCustomizationVO.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/mapper/ShopOrderCustomizationMapper.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/mapper/shop_system/ShopOrderCustomizationMapper.xml`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/service/ShopOrderCustomizationService.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/service/impl/ShopOrderCustomizationServiceImpl.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/controller/client/ClientOrderCustomizationController.java`
- Create: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/controller/server/ServerOrderCustomizationController.java`
- Test: `sz-boot-parent/sz-service/sz-service-admin/src/test/java/com/sz/admin/shop_system/service/impl/ShopOrderCustomizationServiceImplTest.java`

**Interfaces:**
- Consumes: `SysFileService#uploadFile(MultipartFile, String)`, `ShopOrderMapper`, `ShopOrderStatusService`, `LoginUtils.getLoginUser()`, `StpUserUtil.getLoginIdAsLong()`
- Produces:
  - `ShopOrderCustomizationService`:
    - `uploadImage(MultipartFile file) -> UploadResult`
    - `validateImageUrlAndRemark(String customImageUrl, String customRemark) -> void`
    - `createPendingRecords(ShopOrder order, List<ShopOrderCustomization> records) -> void`
    - `activateByOrderId(Long orderId) -> void`
    - `cancelPendingByOrderId(Long orderId) -> void`
    - `listByOrderId(Long orderId) -> List<ShopOrderCustomizationVO>`
    - `summarizeByOrderIds(Collection<Long> orderIds) -> Map<Long, OrderCustomizationSummary>`
    - `summarizeOrder(Long orderId) -> OrderCustomizationSummary`
    - `reupload(Long id, Long userId, ShopOrderCustomizationDTO.Reupload dto) -> void`
    - `page(ShopOrderCustomizationDTO.ListQuery dto) -> PageResult<ShopOrderCustomizationVO>`
    - `detail(Long id) -> ShopOrderCustomizationVO`
    - `approve(Long id, ShopOrderCustomizationDTO.Approve dto) -> void`
    - `reject(Long id, ShopOrderCustomizationDTO.Reject dto) -> void`
    - `updateFactory(Long id, ShopOrderCustomizationDTO.UpdateFactory dto) -> void`
    - `complete(Long id, ShopOrderCustomizationDTO.Complete dto) -> void`

- [ ] **Step 1: Write failing service unit tests (including Review Focus #2)**

Create `ShopOrderCustomizationServiceImplTest.java` covering:
- `uploadImage_rejectsInvalidFileTypesAndOversize`: empty file, `> 10MB`, `.svg` (`image/svg+xml`) throw `BusinessException`; `.png`/`image/png` delegates to `sysFileService.uploadFile(file, "custom_keycap")`.
- `validateImageUrlAndRemark`: rejects `""`, `"javascript:alert(1)"`, `"data:image/png;base64,..."`, `>512` chars URL, `>500` chars remark; accepts `https://cdn/a.png` and `/oss/a.png`.
- `approve_reject_complete_stateTransitions`: `1 -> 3` requires non-blank `factoryName`; `1 -> 2` requires non-blank `rejectReason`; `3 -> 4` records finish time; invalid source status (`0`, `2`, `4`, `5`) throws.
- `concurrentVersionMismatch_throwsOptimisticLockError` (**Review Focus #2**): when `updateWithVersion` returns `0` rows during `approve`, `reject`, or `reupload`, throws `BusinessException` and writes no `ShopOrderStatus` log.
- `reupload_blocksForeignUserAndWrongStatus`: non-owner `uid` or `status != 2` or `order.paid != 1 || order.status != 0` throws; valid owner with `status == 2` sets `status = 1`, clears `rejectReason`, writes `custom_reupload` log.
- `summarizeByOrderIds_priorityOrder`: verifies priority `2 > 0 > 1 > 3 > 4 > 5` and `allCompleted == true` only when all active rows are `4`.

- [ ] **Step 2: Run test to verify it fails**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest=ShopOrderCustomizationServiceImplTest`
Expected: FAIL compilation due to missing classes.

- [ ] **Step 3: Implement enum, PO, DTOs, VOs, and Mapper/XML**

- `ShopOrderCustomizationStatusEnum`: `0 PENDING_PAYMENT("待支付")`, `1 PENDING_AUDIT("待审核确认")`, `2 REJECTED("审核驳回待重传")`, `3 IN_PRODUCTION("厂家定制中")`, `4 COMPLETED("制作完成")`, `5 CANCELLED("已取消")`.
- `ShopOrderCustomization` PO mapped to `shop_order_customization` with `EntityChangeListener.class`.
- `ShopOrderCustomizationDTO`: `ListQuery extends PageQuery`, `Approve` (`factoryName`, `factoryOrderNo`, `auditRemark`, `factoryRemark`), `Reject` (`rejectReason`, `auditRemark`), `UpdateFactory` (`factoryName`, `factoryOrderNo`, `factoryRemark`), `Complete` (`factoryRemark`), `Reupload` (`customImageUrl`, `customRemark`).
- `ShopOrderCustomizationVO` + `OrderCustomizationSummary` (`hasCustomization`, `summaryStatus`, `summaryText`, `allCompleted`).
- `ShopOrderCustomizationMapper` + XML: `selectAdminPageList` (joins `shop_order` for `orderStatus`, `paid`, `payTime`, `realName`, `userPhone`, `userAddress`), `selectActiveByOrderId`, `selectActiveByOrderIds`, `selectActiveById`, `selectActiveByIdAndUid`, `activateByOrderId` (`SET status=1, version=version+1 WHERE order_id=#{orderId} AND status=0 AND is_del=0`), `cancelPendingByOrderId` (`SET status=5, version=version+1 WHERE order_id=#{orderId} AND status=0 AND is_del=0`), and `updateByIdAndVersion` (checks `AND version=#{expectedVersion} AND status=#{expectedStatus} AND is_del=0`, increments `version=version+1`).

- [ ] **Step 4: Implement Service and Controllers**

- `ShopOrderCustomizationServiceImpl`: implement upload validation (`jpg/jpeg/png/webp`, extension + MIME whitelist, `<= 10MB`), URL/length checks, optimistic update helper checking `affectedRows == 1`, `ShopOrderStatus` timeline logging via `ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_*`, and `OrderCustomizationSummary` computation.
- `ClientOrderCustomizationController` (`/client/shopOrder/customization`): `@SaCheckLogin(type = "shop_user")` on `POST /upload` (`@DebounceIgnore`) and `POST /{id}/reupload`.
- `ServerOrderCustomizationController` (`/server/shopOrderCustomization`): `@SaCheckPermission` for `shop.order.customization.{query_table,audit,production}` matching Spec Section 5.3.

- [ ] **Step 5: Run tests to verify pass and commit**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest=ShopOrderCustomizationServiceImplTest`
Expected: PASS.
```bash
git -C "/Users/car/Project/KlackShop" add sz-boot-parent/sz-service/sz-service-admin/
git -C "/Users/car/Project/KlackShop" commit -m "feat(backend): implement ShopOrderCustomization domain, client upload/reupload, and admin APIs"
```

---

### Task 3: Order Creation, Payment, Expiry, Flash-Sale Guard & Delivery Gate (`sz-boot-parent`)

**Files:**
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/dto/ShopOrderDTO.java:124-136`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopFrontOrderVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopFrontOrderDetailVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopOrderVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/pojo/vo/ShopOrderAdminDetailVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/service/impl/ShopOrderServiceImpl.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/test/java/com/sz/admin/shop_system/agent/AgentMallServiceImplTest.java:125-160`
- Test: `sz-boot-parent/sz-service/sz-service-admin/src/test/java/com/sz/admin/shop_system/service/impl/ShopOrderCustomizationOrderFlowTest.java`

**Interfaces:**
- Consumes: `ShopOrderCustomizationService` (from Task 2)
- Produces:
  - `ShopOrderDTO.Create.customizations` (`List<CustomizationItem>` with `cartId`, `customImageUrl`, `customRemark`)
  - `ShopFrontOrderVO` & `ShopOrderVO` fields: `hasCustomization`, `customizationSummaryStatus`, `customizationSummaryText`; `ShopOrderVO.canDeliver`
  - `ShopFrontOrderDetailVO` & `ShopOrderAdminDetailVO` field: `customizationList` (`List<ShopOrderCustomizationVO>`)

- [ ] **Step 1: Write failing order-flow & shipping-gate tests (Review Focus #1 & #3)**

Create `ShopOrderCustomizationOrderFlowTest.java` testing:
- `orderCreate_rejectsMissingDuplicateForeignCartIdAndUnsafeUrl` (**Review Focus #1**): throws on missing customizable `cartId`, duplicate `cartId`, foreign `cartId` not in pre-order, and `javascript:alert(1)` URL; succeeds and calls `createPendingRecords` when all customizable `cartId`s have valid URLs.
- `payment_activatesPendingCustomizations`: `persistPaymentSettlement` invokes `shopOrderCustomizationService.activateByOrderId(order.getId())`.
- `expireOrder_cancelsPendingCustomizations`: `expireOrder` invokes `shopOrderCustomizationService.cancelPendingByOrderId(order.getId())`.
- `reserveFlashSale_blocksCustomizableSku`: throws when target `ShopProductAttrValue.getIsCustomizable() == 1`.
- `deliver_blocksPartialCustomizationAndAllowsAllCompleted` (**Review Focus #3**): mixed order with `OrderCustomizationSummary(hasCustomization=true, allCompleted=false)` causes `deliver()` to throw `"当前订单包含未制作完成的客制化商品..."` and sets `ShopOrderVO.canDeliver = false`; when `allCompleted=true` (`4 COMPLETED`), `deliver()` succeeds and `ShopOrderVO.canDeliver = true`.

- [ ] **Step 2: Run test to verify it fails**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest=ShopOrderCustomizationOrderFlowTest`
Expected: FAIL compilation / assertions.

- [ ] **Step 3: Update Order DTO/VOs and `ShopOrderServiceImpl`**

- Add `CustomizationItem` + `List<CustomizationItem> customizations` to `ShopOrderDTO.Create`.
- Add `hasCustomization`, `customizationSummaryStatus`, `customizationSummaryText` to `ShopFrontOrderVO` and `ShopOrderVO` (`canDeliver` on `ShopOrderVO`); add `customizationList` to `ShopFrontOrderDetailVO` and `ShopOrderAdminDetailVO`.
- Inject `ShopOrderCustomizationService` into `ShopOrderServiceImpl` (also update `AgentMallServiceImplTest#setUp` constructor args so existing tests compile).
- Wire `orderCreate` validation + `createPendingRecords`, `persistPaymentSettlement` -> `activateByOrderId`, `expireOrder` -> `cancelPendingByOrderId`, `executeLockedFlashSaleReserve` customizable guard, `deliver` -> `summarizeOrder` gate, and VO enrichment in `page`, `adminDetail`, `frontPageForUser`, `frontDetailForUser`.

- [ ] **Step 4: Run tests to verify pass and commit**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest='ShopOrderCustomizationOrderFlowTest,AgentMallServiceImplTest'`
Expected: PASS.
```bash
git -C "/Users/car/Project/KlackShop" add sz-boot-parent/sz-service/sz-service-admin/
git -C "/Users/car/Project/KlackShop" commit -m "feat(backend): integrate customization lifecycle and delivery gate into ShopOrderService"
```

---

### Task 4: Agent Internal Mall APIs for Customizable Products & Direct Order (`sz-boot-parent`)

**Files:**
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/mapper/ShopProductMapper.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/resources/mapper/shop_system/ShopProductMapper.xml`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/pojo/dto/AgentMallDTO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/pojo/vo/AgentMallVO.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/controller/AgentInternalController.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/service/AgentMallService.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/agent/service/impl/AgentMallServiceImpl.java`
- Modify: `sz-boot-parent/sz-service/sz-service-admin/src/main/java/com/sz/admin/shop_system/service/impl/ShopOrderServiceImpl.java`
- Test: `sz-boot-parent/sz-service/sz-service-admin/src/test/java/com/sz/admin/shop_system/agent/AgentMallServiceImplTest.java`

**Interfaces:**
- Consumes: `ShopOrderCustomizationService` (Task 2), `ShopProductAttrValue.isCustomizable` (Task 1)
- Produces:
  - `GET /internal/agent/products/customizable?keyword=...&limit=6` -> `ApiResult<List<AgentMallVO.ProductSummary>>`
  - `AgentMallVO.ProductSku.isCustomizable`, `ProductSummary.hasCustomizableSku`, `ProductDetail.hasCustomizableSku`
  - `AgentMallDTO.DirectCreateOrder.{customImageUrl, customRemark}`

- [ ] **Step 1: Add failing tests to `AgentMallServiceImplTest.java`**

Add tests asserting:
- `listCustomizableProducts` delegates to `shopProductMapper.selectAgentCustomizableProducts` and sets `hasCustomizableSku = 1`.
- `getProductDetail` maps `sku.getIsCustomizable()` onto `AgentMallVO.ProductSku` and sets `detail.hasCustomizableSku`.
- `directCreateForAgent` rejects a customizable SKU (`isCustomizable=1`) when `customImageUrl` is null/blank/unsafe (`"javascript:..."`), and persists a pending `ShopOrderCustomization` + `custom_submit` log when `customImageUrl` is valid; changing `customImageUrl` changes the idempotency fingerprint.

- [ ] **Step 2: Run test to verify it fails**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dtest=AgentMallServiceImplTest`
Expected: FAIL compilation / assertions.

- [ ] **Step 3: Implement internal customizable product endpoint & direct custom order**

- Add `selectAgentCustomizableProducts` and `selectCustomizableProductIds` (`SELECT DISTINCT product_id FROM shop_product_attr_value WHERE is_del = 0 AND is_customizable = 1 AND product_id IN (...)`) in `ShopProductMapper` / XML.
- Extend `AgentMallVO`, `AgentMallDTO.DirectCreateOrder`, `AgentInternalController`, and `AgentMallServiceImpl`.
- In `ShopOrderServiceImpl#buildDirectOrderFingerprint` and `executeDirectCreateForAgent`, include `customImageUrl` + `customRemark`, enforce `validateImageUrlAndRemark` when `sku.getIsCustomizable() == 1`, create the `ShopOrderCustomization` (`status = 0`) record, and write `CHANGE_TYPE_CUSTOM_SUBMIT` log.

- [ ] **Step 4: Run full Java unit test suite and commit**

Run: `mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dsurefire.failIfNoSpecifiedTests=false -Dtest='!*LiveVerificationTest,!*BatchGenerateTest'`
Expected: PASS across all non-live Java tests.
```bash
git -C "/Users/car/Project/KlackShop" add sz-boot-parent/sz-service/sz-service-admin/
git -C "/Users/car/Project/KlackShop" commit -m "feat(backend): add agent internal customizable products and direct custom order APIs"
```

---

### Task 5: `sz-agent` Image Attachment Contract, State, Intent Router & History Replay (`sz-agent`)

**Files:**
- Modify: `sz-agent/app/agents/schemas.py`
- Modify: `sz-agent/app/agents/intent_router.py`
- Modify: `sz-agent/app/modules/chat/schema.py`
- Modify: `sz-agent/app/modules/chat/service.py`
- Modify: `sz-agent/app/modules/chat_thread/schemas.py`
- Modify: `sz-agent/app/modules/chat_thread/service.py`
- Modify: `sz-agent/app/modules/guest_chat/service.py`
- Modify: `sz-agent/app/modules/client_compat/router.py`
- Test: `sz-agent/tests/test_custom_keycap_chat_contract.py`

**Interfaces:**
- Produces:
  - `Intent` includes `"custom_keycap_order"`; `CustomerAgentState.uploaded_custom_images: NotRequired[list[str]]`
  - `ChatRequest` / `ClientChatBody`: `message: str = ""`, `image_urls: list[str]` (max 3, valid `http://`/`https://`/`/`, at least one of `message.strip()` or `image_urls` non-empty)
  - `ChatResumeRequest` / `ClientResumeBody`: `custom_image_url: str | None = None`, `custom_remark: str | None = None`
  - `ChatMessageResponse.image_urls: list[str]`

- [ ] **Step 1: Write failing chat contract & history replay tests (Review Focus #4)**

Create `sz-agent/tests/test_custom_keycap_chat_contract.py` testing:
- `ChatRequest` / `ClientChatBody` accepts `message=""` with `image_urls=["/oss/custom_keycap/1.png"]`, rejects empty message + empty images, rejects `> 3` images, and rejects `"javascript:alert(1)"` or `"data:image/png;base64,..."`.
- `ChatService.chat_stream` builds `HumanMessage(content="我已上传定制图案，请帮我确认", additional_kwargs={"image_urls": [...]})` and merges URLs into `uploaded_custom_images` input state; `resume_stream` forwards `custom_image_url` and `custom_remark` in `Command(resume=...)`.
- `ChatThreadService.get_chat_history` and `list_session_messages_compat` extract `image_urls` from `HumanMessage.additional_kwargs`.
- `GuestChatService.chat_stream` when given `image_urls` yields a `login_required` card and refuses to run custom upload/order.
- `IntentRouter.route` prompt contains `custom_keycap_order`.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run --frozen --extra dev pytest tests/test_custom_keycap_chat_contract.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement schemas, intent prompt, chat stream/resume, and history serialization**

- Update `app/agents/schemas.py` and `app/agents/intent_router.py`.
- Add shared URL validation helper (`http://`, `https://`, `/`, non-empty, `<= 512` chars) used by `app/modules/chat/schema.py` and `app/modules/client_compat/router.py` (`ClientChatBody` & `ClientResumeBody`).
- Update `ChatService#chat_stream` and `resume_stream` (check lines 155-204 of `app/modules/chat/service.py` while editing) to propagate `image_urls`, merge `uploaded_custom_images` from snapshot + new images (deduped in order), and forward `custom_image_url`/`custom_remark` on resume.
- Update `ChatThreadService#get_chat_history`, `client_compat/router.py#list_session_messages_compat`, and `GuestChatService` (`image_urls` rejection with `login_required` card + history field `image_urls: []`).

- [ ] **Step 4: Run tests to verify pass and commit**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run --frozen --extra dev pytest tests/test_custom_keycap_chat_contract.py -v`
Expected: PASS.
```bash
git -C "/Users/car/Project/KlackShop" add sz-agent/
git -C "/Users/car/Project/KlackShop" commit -m "feat(agent): add image_urls chat contract, intent schema, and history replay"
```

---

### Task 6: `sz-agent` `custom_keycap_order` Subgraph, Tools & Orchestrator Wiring (`sz-agent`)

**Files:**
- Modify: `sz-agent/app/infra/mall_client.py`
- Modify: `sz-agent/app/agents/shopping_tools.py`
- Create: `sz-agent/app/agents/custom_keycap_order.py`
- Modify: `sz-agent/app/agents/orchestrator.py`
- Test: `sz-agent/tests/test_custom_keycap_order.py`

**Interfaces:**
- Consumes: Task 4 Java endpoints (`/internal/agent/products/customizable`, `/direct-create`), Task 5 `CustomerAgentState.uploaded_custom_images` & `Intent`
- Produces:
  - `MallInternalClient.list_customizable_products(keyword, limit)` & `direct_create_order(..., custom_image_url=..., custom_remark=...)`
  - `CUSTOM_ORDER_TOOLS` (`list_customizable_products`, `get_product_detail_and_skus`, `list_user_addresses`, `prepare_custom_order_draft`)
  - `init_custom_keycap_order_agent(guest_mode: bool = False) -> CompiledStateGraph` wired as `"custom_keycap_order"` in `orchestrator.py`

- [ ] **Step 1: Write failing subgraph, routing & security tests (Review Focus #4 & #5)**

Create `sz-agent/tests/test_custom_keycap_order.py` testing:
- `route_node` routes image-only message (`additional_kwargs={"image_urls": ["/oss/a.png"]}`) to `"custom_keycap_order"` rather than `"fallback"`, and passes `[用户本轮上传了 1 张定制图案图片]` in router context when text is also present (**Review Focus #4**).
- `prepare_custom_order_draft` rejects non-customizable SKU (`is_customizable=0`), rejects flash-sale product, returns `no_address` when user has no addresses, and succeeds for customizable SKU.
- `prepare_order_draft` (in `recommend_order`) rejects a customizable SKU (`is_customizable=1`) with `reason="customizable_sku_requires_image"`.
- Full subgraph `custom_keycap_order`:
  - Auto-binds `state["uploaded_custom_images"][-1]` onto `draft["custom_image_url"]` before `interrupt({"type": "order_confirm", "draft": ...})`.
  - When resumed with `action="confirm"` and a card-uploaded/overridden `custom_image_url` + `custom_remark`, calls `direct_create_order` with those values and emits `order_created` card.
  - When resumed with `action="confirm"` and `custom_image_url=""` or `"javascript:alert(1)"` (**Review Focus #5**), does NOT call `direct_create_order` and returns an error `AIMessage` prompting image upload.
  - Guest mode (`guest_mode=True`) allows `list_customizable_products` / `get_product_detail_and_skus` and returns `login_required` card when user tries to place a custom order.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run --frozen --extra dev pytest tests/test_custom_keycap_order.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `mall_client.py`, `shopping_tools.py`, `custom_keycap_order.py`, and `orchestrator.py`**

- Update `MallInternalClient#list_customizable_products` and add optional `custom_image_url`/`custom_remark` params to `direct_create_order`.
- Update `shopping_tools.py`: add `is_customizable` to `_normalize_sku`, `has_customizable_sku` to `normalize_product_summary`, guard `prepare_order_draft` when SKU `is_customizable == 1`, implement `list_customizable_products` and `prepare_custom_order_draft`, export `CUSTOM_ORDER_TOOLS` & `GUEST_CUSTOM_ORDER_TOOLS`.
- Create `app/agents/custom_keycap_order.py` mirroring `recommend_order.py` structure with `custom_advisor` (auto-injecting latest `uploaded_custom_images[-1]`), `confirm_custom_order_interrupt`, `execute_create_custom_order` (validating non-empty safe URL before calling `direct_create_order`), `cancel_custom_order_draft`, and guest `login_required` card extraction.
- Update `app/agents/orchestrator.py` `route_node` (explicit `Literal` return including `"custom_keycap_order"`, image context + prior-workflow protection) and register `"custom_keycap_order"` node + edge to `END`.

- [ ] **Step 4: Run full `sz-agent` test suite and commit**

Run: `cd /Users/car/Project/KlackShop/sz-agent && uv run --frozen --extra dev pytest -v`
Expected: PASS across all tests.
```bash
git -C "/Users/car/Project/KlackShop" add sz-agent/
git -C "/Users/car/Project/KlackShop" commit -m "feat(agent): implement custom_keycap_order subgraph, tools, and orchestrator routing"
```

---

### Task 7: `sz-pc` Product Detail, Order Confirm Upload & Order Detail Progress/Re-upload (`sz-pc`)

**Files:**
- Modify: `sz-pc/src/api/modules/product.ts:34-50`
- Modify: `sz-pc/src/api/modules/order.ts`
- Modify: `sz-pc/src/views/product/detail.vue`
- Modify: `sz-pc/src/views/orderConfirm.vue`
- Modify: `sz-pc/src/views/userOrderList.vue`
- Modify: `sz-pc/src/views/userOrderDetail.vue`

**Interfaces:**
- Consumes: Java endpoints `POST /client/shopOrder/customization/upload`, `POST /client/shopOrder/order/create`, `POST /client/shopOrder/customization/{id}/reupload`, and updated order/product VOs (Tasks 1–3)
- Produces:
  - `uploadCustomizationImageApi(file: File)` -> `Promise<ApiResult<UploadResult>>`
  - `reuploadOrderCustomizationApi(id: number, data: OrderCustomizationReuploadParams)`
  - `OrderCustomizationItem`, `OrderCustomizationInput`, `PreOrderItem.isCustomizable`

- [ ] **Step 1: Update `product.ts` and `order.ts` API modules**

- Add `isCustomizable?: number;` to `ProductDetailSku` (`product.ts`) and `PreOrderItem` (`order.ts`).
- Define `OrderCustomizationItem`, `OrderCustomizationInput`, `OrderCustomizationReuploadParams`; add `customizations?: OrderCustomizationInput[]` to `OrderCreateParams`; add `hasCustomization`, `customizationSummaryStatus`, `customizationSummaryText` to `UserOrderItem` and `customizationList` to `UserOrderDetail`.
- Implement `uploadCustomizationImageApi(file: File)` using `http.upload<UploadResult>('/client/shopOrder/customization/upload', formData)` and `reuploadOrderCustomizationApi`.

- [ ] **Step 2: Update `product/detail.vue` and `orderConfirm.vue`**

- In `views/product/detail.vue`: show 「支持图案客制化」 tag and upload hint when `selectedSku?.isCustomizable === 1`.
- In `views/orderConfirm.vue`: for each `orderItems` entry with `item.isCustomizable === 1`, render an image upload box (`jpg/jpeg/png/webp`, `<= 10MB`), thumbnail preview (`el-image` preview), replace/delete controls, and optional `customRemark` input (`maxlength="500"`). Require all customizable items to have a valid uploaded URL before enabling「提交订单」, and pass `customizations` in `createOrderApi`.

- [ ] **Step 3: Update `userOrderList.vue` and `userOrderDetail.vue`**

- In `views/userOrderList.vue`: display 「客制化」 tag and `customizationSummaryText` on order cards when `order.hasCustomization`.
- In `views/userOrderDetail.vue`: add「客制化图案与制作进度」section listing each `customizationList` item (image preview, remark, status tag, factory name, reject reason alert). When `item.status === 2`, render an inline「重新上传图案」panel calling `uploadCustomizationImageApi` + `reuploadOrderCustomizationApi` and reloading order detail.

- [ ] **Step 4: Run `sz-pc` type-check and build, then commit**

Run: `cd /Users/car/Project/KlackShop/sz-pc && npm run type-check && npm run build`
Expected: Exit code `0` with no TypeScript or Vite errors.
```bash
git -C "/Users/car/Project/KlackShop" add sz-pc/
git -C "/Users/car/Project/KlackShop" commit -m "feat(pc): add customization upload on order confirm and progress/reupload on order detail"
```

---

### Task 8: `sz-pc` AI Customer Service Native Image Upload & Custom Order Confirm Card (`sz-pc`)

**Files:**
- Modify: `sz-pc/src/api/types/cs.ts`
- Modify: `sz-pc/src/api/modules/cs.ts`
- Modify: `sz-pc/src/components/CustomerService/CustomerServiceWidget.vue`
- Modify: `sz-pc/src/components/CustomerService/ChatMessageCards.vue`

**Interfaces:**
- Consumes: `uploadCustomizationImageApi` (Task 7), `sz-agent` `image_urls` / `custom_image_url` / `custom_remark` contract (Tasks 5–6)
- Produces: Updated `CsOrderDraft`, `CsChatStreamRequest`, `CsResumeStreamRequest`, `CsMessage.image_urls`

- [ ] **Step 1: Extend CS TypeScript types and SSE client (`cs.ts`)**

- Update `src/api/types/cs.ts`: add `has_customizable_sku?: number` to `CsProductCardItem`; add `is_customizable?: boolean`, `custom_image_url?: string | null`, `custom_remark?: string | null` to `CsOrderDraft` and `CsOrderCreatedPayload`; add `image_urls?: string[]` to `CsMessage` and `CsChatStreamRequest`; add `custom_image_url?: string | null` and `custom_remark?: string | null` to `CsResumeStreamRequest`.
- Update `src/api/modules/cs.ts`: pass `image_urls` in `streamCsChat` body and `custom_image_url`/`custom_remark` in `streamCsResume` body.

- [ ] **Step 2: Add native image upload & bubble preview in `CustomerServiceWidget.vue`**

- Add quick prompt `"我想定制键盘键帽图案"`.
- Add image picker button next to the input box: if `!authStore.isLogin`, warn and redirect to `/login`; otherwise validate `jpg/jpeg/png/webp` and `<= 10MB`, call `uploadCustomizationImageApi`, and attach up to `3` pending thumbnails above the input (removable).
- Allow sending when `draftInput.trim()` OR `pendingImages.length > 0`, resetting `pendingImages` on send/session switch/logout, and rendering user message `image_urls` thumbnails with zoom preview.
- Forward `{ addressId, customImageUrl, customRemark }` from `confirm-order` event to `streamCsResume`.

- [ ] **Step 3: Add custom image preview/upload & gate in `ChatMessageCards.vue`**

- Update `confirm-order` emit signature to `{ addressId: CsEntityId; customImageUrl?: string | null; customRemark?: string | null }`.
- When `orderDraft.is_customizable === true`: show「键帽定制图案」section with uploaded image preview + replace button (or required inline uploader calling `uploadCustomizationImageApi` when `custom_image_url` is empty) plus `customRemark` input (`maxlength="500"`). Disable「确认创建订单」button unless a valid `customImageUrl` is present; also show custom image thumbnail in `order_created` card.

- [ ] **Step 4: Run `sz-pc` type-check and build, then commit**

Run: `cd /Users/car/Project/KlackShop/sz-pc && npm run type-check && npm run build`
Expected: Exit code `0`.
```bash
git -C "/Users/car/Project/KlackShop" add sz-pc/
git -C "/Users/car/Project/KlackShop" commit -m "feat(pc): add CS native image upload and custom keycap confirmation card"
```

---

### Task 9: `sz-admin` SKU Toggle, Customization Management Workbench & Deliver Gate (`sz-admin`)

**Files:**
- Modify: `sz-admin/src/views/shop_system/shopProduct/components/SpecInventory.vue`
- Modify: `sz-admin/src/views/shop_system/shopProduct/components/ShopProductCreateDialog.vue:199-218,457-485`
- Create: `sz-admin/src/api/types/shop_system/shopOrderCustomization.ts`
- Create: `sz-admin/src/api/modules/shop_system/shopOrderCustomization.ts`
- Create: `sz-admin/src/views/shop_system/shopOrderCustomization/index.vue`
- Create: `sz-admin/src/views/shop_system/shopOrderCustomization/components/CustomizationDetailDrawer.vue`
- Create: `sz-admin/src/views/shop_system/shopOrderCustomization/components/CustomizationAuditDialog.vue`
- Modify: `sz-admin/src/api/types/shop_system/shopOrder.ts`
- Modify: `sz-admin/src/views/shop_system/shopOrder/index.vue`
- Modify: `sz-admin/src/views/shop_system/shopOrder/components/ShopOrderDetailDrawer.vue`

**Interfaces:**
- Consumes: Java endpoints `/server/shopOrderCustomization/**`, `/server/shopOrder/**`, `/server/shopProduct/**` (Tasks 1–3)

- [ ] **Step 1: Add SKU `isCustomizable` toggle in Product Spec editor**

- In `SpecInventory.vue`: add `isCustomizable?: boolean` to `AttrValueRow` and `batch`, add a「支持客制化」`el-switch` column in the SKU table, and add a「支持客制化」switch/select option in `batchFillDialog` + `applyBatch`.
- In `ShopProductCreateDialog.vue`: add `isCustomizable?: boolean` to `AttrValueRow` and hydrate `isCustomizable: Number(v.isCustomizable) === 1 || v.isCustomizable === true`.

- [ ] **Step 2: Create `shopOrderCustomization` API types, module, and workbench views**

- Create `shopOrderCustomization.ts` types & API module wrapping all 6 `/server/shopOrderCustomization` endpoints.
- Create `views/shop_system/shopOrderCustomization/index.vue` using `ProTable` with status tabs (`全部`, `待审核确认`, `审核驳回`, `厂家定制中`, `制作完成`, `待支付`, `已取消`), image thumbnail preview + original download link, and `v-auth` action buttons (`shop.order.customization.query_table`, `audit`, `production`).
- Create `CustomizationAuditDialog.vue` (modes: `approve` with required `factoryName`, `reject` with required `rejectReason`, `factory` edit, `complete` confirm) and `CustomizationDetailDrawer.vue`.

- [ ] **Step 3: Integrate customization status & deliver gate into `shopOrder`**

- Update `types/shop_system/shopOrder.ts` (`hasCustomization`, `customizationSummaryStatus`, `customizationSummaryText`, `canDeliver`, `customizationList`).
- Update `shopOrder/index.vue`: add「定制进度」column; when `row.paid === 1 && row.status === 0 && row.hasCustomization && !row.canDeliver`, render disabled「发货」button with `el-tooltip` `"订单含客制化键盘，需在「定制订单管理」完成制作后才可发货"`.
- Update `ShopOrderDetailDrawer.vue`: add 5th tab「定制信息」(`customizationInfo`) displaying per-item image preview, original download, remark, audit/reject details, and factory production fields.

- [ ] **Step 4: Run `sz-admin` production build and commit**

Run: `cd /Users/car/Project/KlackShop/sz-admin && npm run build-only`
Expected: Exit code `0` (`dist/` built cleanly without errors).
```bash
git -C "/Users/car/Project/KlackShop" add sz-admin/
git -C "/Users/car/Project/KlackShop" commit -m "feat(admin): add SKU customizable switch, customization workbench, and deliver gate"
```

---

## Final Cross-Module Verification

After Task 9 completes, run all four CI verification commands sequentially from `/Users/car/Project/KlackShop`:
```bash
mvn -B -f sz-boot-parent/pom.xml -pl sz-service/sz-service-admin -am test -DskipTests=false -Dsurefire.failIfNoSpecifiedTests=false -Dtest='!*LiveVerificationTest,!*BatchGenerateTest'
cd sz-agent && uv run --frozen --extra dev pytest -v
cd sz-pc && npm run type-check && npm run build
cd sz-admin && npm run build-only
```
