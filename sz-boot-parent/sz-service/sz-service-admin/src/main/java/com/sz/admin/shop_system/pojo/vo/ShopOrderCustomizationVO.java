package com.sz.admin.shop_system.pojo.vo;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.AllArgsConstructor;
import lombok.Data;
import lombok.NoArgsConstructor;
import lombok.experimental.Accessors;

import java.time.LocalDateTime;

@Data
@Schema(description = "订单键帽定制履约VO")
public class ShopOrderCustomizationVO {

    private Long id;

    private String customNo;

    private String workOrderNo;

    private Long orderId;

    private String orderNo;

    private Long cartId;

    private Long uid;

    private Long productId;

    private Long skuId;

    private String productName;

    private String skuName;

    private Integer quantity;

    private String customImageUrl;

    private String customRemark;

    private Integer status;

    private String statusText;

    private String rejectReason;

    private String auditRemark;

    private Long auditBy;

    private String auditByName;

    private LocalDateTime auditTime;

    private String factoryName;

    private String factoryContact;

    private String factoryOrderNo;

    private String factoryRemark;

    private String warehouseReturnAddress;

    private String returnExpressCompany;

    private String returnTrackingNo;

    private LocalDateTime returnShipTime;

    private Long warehouseReceiveBy;

    private String warehouseReceiveByName;

    private LocalDateTime warehouseReceiveTime;

    private String warehouseRemark;

    private LocalDateTime productionStartTime;

    private LocalDateTime productionFinishTime;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;

    private Integer orderStatus;

    private Integer paid;

    private LocalDateTime payTime;

    private String realName;

    private String userPhone;

    private String userAddress;

    @Data
    @NoArgsConstructor
    @AllArgsConstructor
    @Accessors(chain = true)
    @Schema(description = "订单维度定制聚合摘要")
    public static class OrderCustomizationSummary {

        private Boolean hasCustomization;

        private Integer summaryStatus;

        private String summaryText;

        private Boolean allCompleted;

        public static OrderCustomizationSummary empty() {
            return new OrderCustomizationSummary(false, null, null, false);
        }
    }
}
