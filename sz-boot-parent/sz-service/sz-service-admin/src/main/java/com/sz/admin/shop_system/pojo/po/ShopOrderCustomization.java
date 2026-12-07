package com.sz.admin.shop_system.pojo.po;

import com.mybatisflex.annotation.Id;
import com.mybatisflex.annotation.KeyType;
import com.mybatisflex.annotation.Table;
import com.sz.mysql.EntityChangeListener;
import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;
import lombok.experimental.Accessors;

import java.io.Serial;
import java.io.Serializable;
import java.time.LocalDateTime;

@Data
@Accessors(chain = true)
@Table(value = "shop_order_customization", onInsert = EntityChangeListener.class, onUpdate = EntityChangeListener.class)
@Schema(description = "订单键帽定制履约表")
public class ShopOrderCustomization implements Serializable {

    @Serial
    private static final long serialVersionUID = 1L;

    @Id(keyType = KeyType.Auto)
    @Schema(description = "主键ID")
    private Long id;

    @Schema(description = "定制单号")
    private String customNo;

    @Schema(description = "键帽生产工单号")
    private String workOrderNo;

    @Schema(description = "订单ID")
    private Long orderId;

    @Schema(description = "订单号")
    private String orderNo;

    @Schema(description = "购物车商品行ID")
    private Long cartId;

    @Schema(description = "用户ID")
    private Long uid;

    @Schema(description = "商品ID")
    private Long productId;

    @Schema(description = "SKU ID")
    private Long skuId;

    @Schema(description = "商品名称快照")
    private String productName;

    @Schema(description = "SKU规格快照")
    private String skuName;

    @Schema(description = "定制数量")
    private Integer quantity;

    @Schema(description = "定制图案URL")
    private String customImageUrl;

    @Schema(description = "客户定制需求备注")
    private String customRemark;

    @Schema(description = "状态：0待支付 1待审核确认 2审核驳回待重传 3键帽工单生产中 4已签收并组装完成 5已取消 6键帽已寄回待签收")
    private Integer status;

    @Schema(description = "审核驳回原因")
    private String rejectReason;

    @Schema(description = "审核内部备注")
    private String auditRemark;

    @Schema(description = "审核管理员ID")
    private Long auditBy;

    @Schema(description = "审核管理员名称")
    private String auditByName;

    @Schema(description = "最近审核时间")
    private LocalDateTime auditTime;

    @Schema(description = "对接定制厂家名称")
    private String factoryName;

    @Schema(description = "定制厂家联系人及联系电话")
    private String factoryContact;

    @Schema(description = "厂家外部生产单号")
    private String factoryOrderNo;

    @Schema(description = "厂家对接/生产备注")
    private String factoryRemark;

    @Schema(description = "我方仓库键帽回寄收件地址")
    private String warehouseReturnAddress;

    @Schema(description = "厂家寄回键帽的物流公司")
    private String returnExpressCompany;

    @Schema(description = "厂家寄回键帽的运单号")
    private String returnTrackingNo;

    @Schema(description = "登记厂家寄出键帽时间")
    private LocalDateTime returnShipTime;

    @Schema(description = "仓库签收/验收/组装操作管理员ID")
    private Long warehouseReceiveBy;

    @Schema(description = "仓库签收/验收/组装操作管理员名称")
    private String warehouseReceiveByName;

    @Schema(description = "仓库签收并组装完成时间")
    private LocalDateTime warehouseReceiveTime;

    @Schema(description = "仓库签收验货、组装或退回重做说明")
    private String warehouseRemark;

    @Schema(description = "派发厂家开始生产时间")
    private LocalDateTime productionStartTime;

    @Schema(description = "厂家制作完成时间")
    private LocalDateTime productionFinishTime;

    @Schema(description = "创建时间")
    private LocalDateTime createTime;

    @Schema(description = "更新时间")
    private LocalDateTime updateTime;

    @Schema(description = "逻辑删除：0正常 1删除")
    private Integer isDel;

    @Schema(description = "乐观锁版本号")
    private Integer version;
}
