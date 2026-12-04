package com.sz.admin.shop_system.mapper;

import com.mybatisflex.core.BaseMapper;
import com.sz.admin.shop_system.pojo.dto.ShopOrderCustomizationDTO;
import com.sz.admin.shop_system.pojo.po.ShopOrderCustomization;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO;
import org.apache.ibatis.annotations.Param;

import java.util.Collection;
import java.util.List;

/**
 * 订单键帽定制履约 Mapper 接口
 */
public interface ShopOrderCustomizationMapper extends BaseMapper<ShopOrderCustomization> {

    /**
     * 管理端定制订单分页查询（配合 PageHelper）
     */
    List<ShopOrderCustomizationVO> selectAdminPageList(@Param("dto") ShopOrderCustomizationDTO.ListQuery dto);

    /**
     * 按订单ID查询有效定制履约记录
     */
    List<ShopOrderCustomization> selectActiveByOrderId(@Param("orderId") Long orderId);

    /**
     * 按订单ID集合批量查询有效定制履约记录
     */
    List<ShopOrderCustomization> selectActiveByOrderIds(@Param("orderIds") Collection<Long> orderIds);

    /**
     * 按ID查询有效定制履约记录
     */
    ShopOrderCustomization selectActiveById(@Param("id") Long id);

    /**
     * 按ID和用户ID查询有效定制履约记录
     */
    ShopOrderCustomization selectActiveByIdAndUid(@Param("id") Long id, @Param("uid") Long uid);

    /**
     * 支付成功后批量流转为待审核确认
     */
    int activateByOrderId(@Param("orderId") Long orderId);

    /**
     * 订单取消或超时关闭时批量取消待支付定制记录
     */
    int cancelPendingByOrderId(@Param("orderId") Long orderId);

    /**
     * 基于版本号和前置状态的乐观锁更新
     */
    int updateByIdAndVersion(@Param("record") ShopOrderCustomization record,
                             @Param("expectedVersion") Integer expectedVersion,
                             @Param("expectedStatus") Integer expectedStatus);
}
