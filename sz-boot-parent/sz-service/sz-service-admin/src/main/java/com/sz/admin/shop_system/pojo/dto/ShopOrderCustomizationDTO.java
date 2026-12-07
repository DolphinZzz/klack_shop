package com.sz.admin.shop_system.pojo.dto;

import com.sz.core.common.entity.PageQuery;
import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;
import lombok.EqualsAndHashCode;

/**
 * 订单键帽定制履约请求 DTO
 */
public class ShopOrderCustomizationDTO {

    @Data
    @EqualsAndHashCode(callSuper = true)
    @Schema(description = "管理端定制订单分页查询DTO")
    public static class ListQuery extends PageQuery {

        @Schema(description = "定制状态")
        private Integer status;

        @Schema(description = "订单号")
        private String orderNo;

        @Schema(description = "定制单号")
        private String customNo;

        @Schema(description = "键帽生产工单号")
        private String workOrderNo;

        @Schema(description = "对接厂家名称")
        private String factoryName;

        @Schema(description = "厂家寄回运单号")
        private String returnTrackingNo;

        @Schema(description = "综合关键词")
        private String keyword;
    }

    @Data
    @Schema(description = "审核通过并生成键帽工单DTO")
    public static class Approve {

        @Schema(description = "对接定制厂家名称")
        private String factoryName;

        @Schema(description = "定制厂家联系人及联系电话")
        private String factoryContact;

        @Schema(description = "我方仓库键帽回寄收件地址")
        private String warehouseReturnAddress;

        @Schema(description = "厂家外部生产单号")
        private String factoryOrderNo;

        @Schema(description = "审核内部备注")
        private String auditRemark;

        @Schema(description = "厂家对接/生产备注")
        private String factoryRemark;
    }

    @Data
    @Schema(description = "审核驳回DTO")
    public static class Reject {

        @Schema(description = "审核驳回原因")
        private String rejectReason;

        @Schema(description = "审核内部备注")
        private String auditRemark;
    }

    @Data
    @Schema(description = "更新工单与厂家信息DTO")
    public static class UpdateFactory {

        @Schema(description = "对接定制厂家名称")
        private String factoryName;

        @Schema(description = "定制厂家联系人及联系电话")
        private String factoryContact;

        @Schema(description = "我方仓库键帽回寄收件地址")
        private String warehouseReturnAddress;

        @Schema(description = "厂家外部生产单号")
        private String factoryOrderNo;

        @Schema(description = "厂家对接/生产备注")
        private String factoryRemark;
    }

    @Data
    @Schema(description = "登记键帽寄回物流DTO")
    public static class ShipKeycaps {

        @Schema(description = "厂家寄回键帽的物流公司")
        private String returnExpressCompany;

        @Schema(description = "厂家寄回键帽的运单号")
        private String returnTrackingNo;

        @Schema(description = "厂家外部生产单号")
        private String factoryOrderNo;

        @Schema(description = "厂家对接/生产备注")
        private String factoryRemark;
    }

    @Data
    @Schema(description = "仓库验收退回重做DTO")
    public static class Rework {

        @Schema(description = "退回重做原因")
        private String reworkReason;

        @Schema(description = "厂家对接/生产备注")
        private String factoryRemark;
    }

    @Data
    @Schema(description = "仓库签收并组装完成DTO")
    public static class Complete {

        @Schema(description = "仓库签收验货与组装备注")
        private String warehouseRemark;

        @Schema(description = "厂家生产完成备注")
        private String factoryRemark;
    }

    @Data
    @Schema(description = "客户端驳回重传图案DTO")
    public static class Reupload {

        @Schema(description = "定制图案URL")
        private String customImageUrl;

        @Schema(description = "客户定制需求备注")
        private String customRemark;
    }
}
