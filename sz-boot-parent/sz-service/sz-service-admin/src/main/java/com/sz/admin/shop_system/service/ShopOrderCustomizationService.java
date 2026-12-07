package com.sz.admin.shop_system.service;

import com.mybatisflex.core.service.IService;
import com.sz.admin.shop_system.pojo.dto.ShopOrderCustomizationDTO;
import com.sz.admin.shop_system.pojo.po.ShopOrder;
import com.sz.admin.shop_system.pojo.po.ShopOrderCustomization;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO.OrderCustomizationSummary;
import com.sz.core.common.entity.PageResult;
import com.sz.core.common.entity.UploadResult;
import org.springframework.web.multipart.MultipartFile;

import java.util.Collection;
import java.util.List;
import java.util.Map;

/**
 * 订单键帽定制履约 服务接口
 */
public interface ShopOrderCustomizationService extends IService<ShopOrderCustomization> {

    /**
     * 校验并上传定制图案图片
     */
    UploadResult uploadImage(MultipartFile file);

    /**
     * 校验定制图案 URL 合法性与定制备注长度
     */
    void validateImageUrlAndRemark(String customImageUrl, String customRemark);

    /**
     * 下单同事务创建待支付定制履约记录，并写入 custom_submit 订单状态日志
     */
    void createPendingRecords(ShopOrder order, List<ShopOrderCustomization> records);

    /**
     * 订单支付成功后批量将待支付定制记录流转为待审核确认
     */
    void activateByOrderId(Long orderId);

    /**
     * 订单取消或超时关闭时批量取消待支付定制记录
     */
    void cancelPendingByOrderId(Long orderId);

    /**
     * 按订单ID查询有效定制履约列表
     */
    List<ShopOrderCustomizationVO> listByOrderId(Long orderId);

    /**
     * 按订单ID集合批量汇总定制状态摘要
     */
    Map<Long, OrderCustomizationSummary> summarizeByOrderIds(Collection<Long> orderIds);

    /**
     * 汇总单笔订单定制状态摘要
     */
    OrderCustomizationSummary summarizeOrder(Long orderId);

    /**
     * 客户端驳回后重新上传定制图案
     */
    void reupload(Long id, Long userId, ShopOrderCustomizationDTO.Reupload dto);

    /**
     * 管理端定制订单分页查询
     */
    PageResult<ShopOrderCustomizationVO> page(ShopOrderCustomizationDTO.ListQuery dto);

    /**
     * 管理端定制订单详情查询
     */
    ShopOrderCustomizationVO detail(Long id);

    /**
     * 管理端审核通过并生成键帽工单
     */
    void approve(Long id, ShopOrderCustomizationDTO.Approve dto);

    /**
     * 管理端审图驳回
     */
    void reject(Long id, ShopOrderCustomizationDTO.Reject dto);

    /**
     * 管理端更新工单与对接厂家信息
     */
    void updateFactory(Long id, ShopOrderCustomizationDTO.UpdateFactory dto);

    /**
     * 管理端登记厂家寄回键帽物流
     */
    void shipKeycaps(Long id, ShopOrderCustomizationDTO.ShipKeycaps dto);

    /**
     * 仓库验收退回厂家重做
     */
    void rework(Long id, ShopOrderCustomizationDTO.Rework dto);

    /**
     * 仓库签收并组装完成
     */
    void complete(Long id, ShopOrderCustomizationDTO.Complete dto);
}
