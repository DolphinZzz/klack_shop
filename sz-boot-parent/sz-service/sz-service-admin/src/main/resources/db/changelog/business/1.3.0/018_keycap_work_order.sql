--liquibase formatted sql

--changeset car:20261208_018_01
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'work_order_no'
--comment: 订单键帽定制履约表新增键帽生产工单号字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `work_order_no` varchar(40) DEFAULT NULL COMMENT '键帽生产工单号（GD + 时间戳机器序列，审核通过派单时生成；返工保留原工单号）' AFTER `custom_no`;

--changeset car:20261208_018_02
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'factory_contact'
--comment: 订单键帽定制履约表新增定制厂家联系人及联系电话字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `factory_contact` varchar(120) DEFAULT NULL COMMENT '定制厂家联系人及联系电话' AFTER `factory_name`;

--changeset car:20261208_018_03
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'warehouse_return_address'
--comment: 订单键帽定制履约表新增我方仓库键帽回寄收件地址字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `warehouse_return_address` varchar(300) DEFAULT NULL COMMENT '我方仓库键帽回寄收件地址（含收件人、电话、地址）' AFTER `factory_remark`;

--changeset car:20261208_018_04
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'return_express_company'
--comment: 订单键帽定制履约表新增厂家寄回键帽的物流公司字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `return_express_company` varchar(80) DEFAULT NULL COMMENT '厂家寄回键帽的物流公司（支持快递公司或同城自送/线下自提）' AFTER `warehouse_return_address`;

--changeset car:20261208_018_05
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'return_tracking_no'
--comment: 订单键帽定制履约表新增厂家寄回键帽的运单号字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `return_tracking_no` varchar(80) DEFAULT NULL COMMENT '厂家寄回键帽的运单号（快递回寄时填写，同城自送可留空）' AFTER `return_express_company`;

--changeset car:20261208_018_06
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'return_ship_time'
--comment: 订单键帽定制履约表新增登记厂家寄出键帽时间字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `return_ship_time` datetime DEFAULT NULL COMMENT '登记厂家寄出键帽时间' AFTER `return_tracking_no`;

--changeset car:20261208_018_07
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'warehouse_receive_by'
--comment: 订单键帽定制履约表新增仓库签收验收组装操作管理员ID字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `warehouse_receive_by` bigint DEFAULT NULL COMMENT '仓库签收/验收/组装操作管理员 ID' AFTER `return_ship_time`;

--changeset car:20261208_018_08
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'warehouse_receive_by_name'
--comment: 订单键帽定制履约表新增仓库签收验收组装操作管理员名称字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `warehouse_receive_by_name` varchar(64) DEFAULT NULL COMMENT '仓库签收/验收/组装操作管理员名称' AFTER `warehouse_receive_by`;

--changeset car:20261208_018_09
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'warehouse_receive_time'
--comment: 订单键帽定制履约表新增仓库签收并组装完成时间字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `warehouse_receive_time` datetime DEFAULT NULL COMMENT '仓库签收并组装完成时间（同时同步写入 production_finish_time 兼容旧统计）' AFTER `warehouse_receive_by_name`;

--changeset car:20261208_018_10
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'warehouse_remark'
--comment: 订单键帽定制履约表新增仓库签收验货组装或退回重做说明字段
ALTER TABLE `shop_order_customization`
    ADD COLUMN `warehouse_remark` varchar(500) DEFAULT NULL COMMENT '仓库签收验货、组装或退回重做说明' AFTER `warehouse_receive_time`;

--changeset car:20261208_018_11
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND index_name = 'idx_shop_order_custom_work_order_no'
--comment: 订单键帽定制履约表新增工单号普通索引
CREATE INDEX `idx_shop_order_custom_work_order_no` ON `shop_order_customization` (`work_order_no`);

--changeset car:20261208_018_12
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:0 SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND index_name = 'idx_shop_order_custom_return_tracking'
--comment: 订单键帽定制履约表新增键帽回寄运单号普通索引
CREATE INDEX `idx_shop_order_custom_return_tracking` ON `shop_order_customization` (`return_tracking_no`);

--changeset car:20261208_018_13
--preconditions onFail:MARK_RAN
--precondition-sql-check expectedResult:1 SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'shop_order_customization' AND column_name = 'status'
--comment: 更新订单键帽定制履约表 status 字段注释以涵盖状态6与工单签收组装语义
ALTER TABLE `shop_order_customization`
    MODIFY COLUMN `status` tinyint NOT NULL DEFAULT '0' COMMENT '状态：0待支付 1待审核确认 2审核驳回待重传 3键帽工单生产中 4已签收并组装完成 5已取消 6键帽已寄回待签收';
