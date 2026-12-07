package com.sz.admin.shop_system.enums;

/**
 * 订单键帽定制履约状态枚举
 */
public enum ShopOrderCustomizationStatusEnum {
    PENDING_PAYMENT(0, "待支付", "待支付"),
    PENDING_AUDIT(1, "待审核确认", "待审核确认"),
    REJECTED(2, "审核驳回待重传", "审核驳回待重传"),
    IN_PRODUCTION(3, "键帽工单生产中", "定制键帽生产中"),
    KEYCAPS_SHIPPED(6, "键帽已寄回待签收", "键帽已寄回仓库待组装"),
    COMPLETED(4, "已签收并组装完成", "定制键帽已组装完成"),
    CANCELLED(5, "已取消", "已取消");

    private final int code;
    private final String desc;
    private final String frontDesc;

    ShopOrderCustomizationStatusEnum(int code, String desc, String frontDesc) {
        this.code = code;
        this.desc = desc;
        this.frontDesc = frontDesc;
    }

    public int getCode() {
        return code;
    }

    public String getDesc() {
        return desc;
    }

    public String getFrontDesc() {
        return frontDesc;
    }

    public static ShopOrderCustomizationStatusEnum fromCode(Integer code) {
        if (code == null) {
            return null;
        }
        for (ShopOrderCustomizationStatusEnum value : values()) {
            if (value.code == code) {
                return value;
            }
        }
        return null;
    }

    public static String getDesc(Integer code) {
        ShopOrderCustomizationStatusEnum statusEnum = fromCode(code);
        return statusEnum == null ? "-" : statusEnum.desc;
    }

    public static String getFrontDesc(Integer code) {
        ShopOrderCustomizationStatusEnum statusEnum = fromCode(code);
        return statusEnum == null ? "-" : statusEnum.frontDesc;
    }
}
