--liquibase formatted sql

--changeset car:20261204_017_01
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_product_attr_value' AND column_name = 'is_customizable'
--comment: 商品属性值表新增是否支持客制化图案字段
ALTER TABLE `shop_product_attr_value`
    ADD COLUMN `is_customizable` tinyint NOT NULL DEFAULT '0' COMMENT '是否支持客制化图案：0-否 1-是';

--changeset car:20261204_017_02
--comment: 新增订单键帽定制履约表
CREATE TABLE IF NOT EXISTS `shop_order_customization` (
    `id` bigint NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    `custom_no` varchar(40) NOT NULL COMMENT '定制单号（唯一，如 DZ2026...）',
    `order_id` bigint NOT NULL COMMENT '订单ID（shop_order.id）',
    `order_no` varchar(40) NOT NULL COMMENT '订单号（shop_order.order_id）',
    `cart_id` bigint NOT NULL COMMENT '购物车商品行ID（shop_product_cart.id）',
    `uid` bigint NOT NULL COMMENT '用户ID',
    `product_id` bigint NOT NULL COMMENT '商品ID',
    `sku_id` bigint NOT NULL COMMENT 'SKU ID（shop_product_attr_value.id）',
    `product_name` varchar(255) NOT NULL COMMENT '下单时商品名称快照',
    `sku_name` varchar(255) NOT NULL COMMENT '下单时SKU规格快照',
    `quantity` int NOT NULL DEFAULT '1' COMMENT '定制数量',
    `custom_image_url` varchar(512) NOT NULL COMMENT '客户上传的定制图案URL',
    `custom_remark` varchar(500) DEFAULT NULL COMMENT '客户定制需求备注',
    `status` tinyint NOT NULL DEFAULT '0' COMMENT '状态：0待支付 1待审核确认 2审核驳回 3厂家定制中 4制作完成 5已取消',
    `reject_reason` varchar(500) DEFAULT NULL COMMENT '审核驳回原因（驳回时必填，重传后清空）',
    `audit_remark` varchar(500) DEFAULT NULL COMMENT '审核内部备注',
    `audit_by` bigint DEFAULT NULL COMMENT '审核管理员ID',
    `audit_by_name` varchar(64) DEFAULT NULL COMMENT '审核管理员名称',
    `audit_time` datetime DEFAULT NULL COMMENT '最近审核时间',
    `factory_name` varchar(120) DEFAULT NULL COMMENT '对接定制厂家名称',
    `factory_order_no` varchar(80) DEFAULT NULL COMMENT '厂家外部生产单号',
    `factory_remark` varchar(500) DEFAULT NULL COMMENT '厂家对接/生产备注',
    `production_start_time` datetime DEFAULT NULL COMMENT '派发厂家开始生产时间',
    `production_finish_time` datetime DEFAULT NULL COMMENT '厂家制作完成时间',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    `is_del` tinyint NOT NULL DEFAULT '0' COMMENT '逻辑删除：0正常 1删除',
    `version` int NOT NULL DEFAULT '0' COMMENT '乐观锁版本号',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_shop_order_custom_no` (`custom_no`),
    UNIQUE KEY `uk_shop_order_custom_cart` (`order_id`, `cart_id`, `is_del`),
    KEY `idx_shop_order_custom_order_no` (`order_no`),
    KEY `idx_shop_order_custom_uid` (`uid`),
    KEY `idx_shop_order_custom_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='订单键帽定制履约表';

--changeset car:20261204_017_03
--comment: 初始化定制订单管理菜单与按钮权限
INSERT INTO `sys_menu` (`id`, `pid`, `path`, `name`, `title`, `icon`, `component`, `redirect`, `sort`, `deep`, `menu_type_cd`, `permissions`, `is_hidden`, `has_children`, `is_link`, `is_full`, `is_affix`, `is_keep_alive`, `create_time`, `update_time`, `create_id`, `update_id`, `del_flag`, `delete_id`, `delete_time`, `use_data_scope`)
SELECT '7b1a9e4c8d204f11a000000000000021', '6288292f0b0e466382ababe6fefb1ed1', '/shop_system/shopOrderCustomization', 'ShopOrderCustomization', '定制订单管理', 'Brush', '/shop_system/shopOrderCustomization/index', '', 965, 2, '1002002', '', 'F', 'T', 'F', 'F', 'F', 'T', NOW(), NOW(), 1, 1, 'F', NULL, NULL, 'F'
FROM dual
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_menu` WHERE `id` = '7b1a9e4c8d204f11a000000000000021'
);

INSERT INTO `sys_menu` (`id`, `pid`, `path`, `name`, `title`, `icon`, `component`, `redirect`, `sort`, `deep`, `menu_type_cd`, `permissions`, `is_hidden`, `has_children`, `is_link`, `is_full`, `is_affix`, `is_keep_alive`, `create_time`, `update_time`, `create_id`, `update_id`, `del_flag`, `delete_id`, `delete_time`, `use_data_scope`)
SELECT '7b1a9e4c8d204f11a000000000000022', '7b1a9e4c8d204f11a000000000000021', '', 'ShopOrderCustomizationQuery', '查询', '', '', '', 100, 3, '1002003', 'shop.order.customization.query_table', 'F', 'F', 'F', 'F', 'F', 'F', NOW(), NOW(), 1, 1, 'F', NULL, NULL, 'F'
FROM dual
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_menu` WHERE `id` = '7b1a9e4c8d204f11a000000000000022'
);

INSERT INTO `sys_menu` (`id`, `pid`, `path`, `name`, `title`, `icon`, `component`, `redirect`, `sort`, `deep`, `menu_type_cd`, `permissions`, `is_hidden`, `has_children`, `is_link`, `is_full`, `is_affix`, `is_keep_alive`, `create_time`, `update_time`, `create_id`, `update_id`, `del_flag`, `delete_id`, `delete_time`, `use_data_scope`)
SELECT '7b1a9e4c8d204f11a000000000000023', '7b1a9e4c8d204f11a000000000000021', '', 'ShopOrderCustomizationAudit', '审核与驳回', '', '', '', 200, 3, '1002003', 'shop.order.customization.audit', 'F', 'F', 'F', 'F', 'F', 'F', NOW(), NOW(), 1, 1, 'F', NULL, NULL, 'F'
FROM dual
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_menu` WHERE `id` = '7b1a9e4c8d204f11a000000000000023'
);

INSERT INTO `sys_menu` (`id`, `pid`, `path`, `name`, `title`, `icon`, `component`, `redirect`, `sort`, `deep`, `menu_type_cd`, `permissions`, `is_hidden`, `has_children`, `is_link`, `is_full`, `is_affix`, `is_keep_alive`, `create_time`, `update_time`, `create_id`, `update_id`, `del_flag`, `delete_id`, `delete_time`, `use_data_scope`)
SELECT '7b1a9e4c8d204f11a000000000000024', '7b1a9e4c8d204f11a000000000000021', '', 'ShopOrderCustomizationProduction', '厂家维护与完工', '', '', '', 300, 3, '1002003', 'shop.order.customization.production', 'F', 'F', 'F', 'F', 'F', 'F', NOW(), NOW(), 1, 1, 'F', NULL, NULL, 'F'
FROM dual
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_menu` WHERE `id` = '7b1a9e4c8d204f11a000000000000024'
);

--changeset car:20261204_017_04
--comment: 为超级管理员角色幂等授权定制订单管理菜单与按钮权限
INSERT INTO `sys_role_menu` (`menu_id`, `role_id`)
SELECT m.`id`, 1
FROM `sys_menu` m
WHERE m.`id` IN (
    '7b1a9e4c8d204f11a000000000000021',
    '7b1a9e4c8d204f11a000000000000022',
    '7b1a9e4c8d204f11a000000000000023',
    '7b1a9e4c8d204f11a000000000000024'
)
  AND EXISTS (SELECT 1 FROM `sys_role` r WHERE r.`id` = 1)
  AND NOT EXISTS (
      SELECT 1 FROM `sys_role_menu` rm
      WHERE rm.`menu_id` = m.`id`
        AND rm.`role_id` = 1
        AND (rm.`permission_type` = 'menu' OR rm.`permission_type` IS NULL)
  );
