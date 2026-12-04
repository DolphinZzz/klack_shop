package com.sz.admin.shop_system.enums;

/**
 * 订单键帽定制履约状态枚举
 */
public enum ShopOrderCustomizationStatusEnum {
    PENDING_PAYMENT(0, "待支付"),
    PENDING_AUDIT(1, "待审核确认"),
    REJECTED(2, "审核驳回待重传"),
    IN_PRODUCTION(3, "厂家定制中"),
    COMPLETED(4, "制作完成"),
    CANCELLED(5, "已取消");

    private final int code;
    private final String desc;

    ShopOrderCustomizationStatusEnum(int code, String desc) {
        this.code = code;
        this.desc = desc;
    }

    public int getCode() {
        return code;
    }

    public String getDesc() {
        return desc;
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
}
