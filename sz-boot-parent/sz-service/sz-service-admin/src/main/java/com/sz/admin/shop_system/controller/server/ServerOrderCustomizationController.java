package com.sz.admin.shop_system.controller.server;

import cn.dev33.satoken.annotation.SaCheckPermission;
import com.sz.admin.shop_system.pojo.dto.ShopOrderCustomizationDTO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO;
import com.sz.admin.shop_system.service.ShopOrderCustomizationService;
import com.sz.core.common.entity.ApiPageResult;
import com.sz.core.common.entity.ApiResult;
import com.sz.core.common.entity.PageResult;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 管理端定制订单管理 Controller
 */
@Tag(name = "[管理端] 定制订单管理")
@RestController
@RequestMapping("/server/shopOrderCustomization")
@RequiredArgsConstructor
public class ServerOrderCustomizationController {

    private final ShopOrderCustomizationService shopOrderCustomizationService;

    @Operation(summary = "定制订单分页列表")
    @SaCheckPermission(value = "shop.order.customization.query_table")
    @GetMapping
    public ApiResult<PageResult<ShopOrderCustomizationVO>> page(ShopOrderCustomizationDTO.ListQuery dto) {
        return ApiPageResult.success(shopOrderCustomizationService.page(dto));
    }

    @Operation(summary = "定制订单详情")
    @SaCheckPermission(value = "shop.order.customization.query_table")
    @GetMapping("/{id}")
    public ApiResult<ShopOrderCustomizationVO> detail(@PathVariable("id") Long id) {
        return ApiResult.success(shopOrderCustomizationService.detail(id));
    }

    @Operation(summary = "审核通过并生成键帽工单")
    @SaCheckPermission(value = "shop.order.customization.audit")
    @PostMapping("/{id}/approve")
    public ApiResult<Void> approve(@PathVariable("id") Long id,
                                   @RequestBody ShopOrderCustomizationDTO.Approve dto) {
        shopOrderCustomizationService.approve(id, dto);
        return ApiResult.success();
    }

    @Operation(summary = "审核驳回")
    @SaCheckPermission(value = "shop.order.customization.audit")
    @PostMapping("/{id}/reject")
    public ApiResult<Void> reject(@PathVariable("id") Long id,
                                  @RequestBody ShopOrderCustomizationDTO.Reject dto) {
        shopOrderCustomizationService.reject(id, dto);
        return ApiResult.success();
    }

    @Operation(summary = "更新工单与厂家信息")
    @SaCheckPermission(value = "shop.order.customization.production")
    @PutMapping("/{id}/factory")
    public ApiResult<Void> updateFactory(@PathVariable("id") Long id,
                                         @RequestBody ShopOrderCustomizationDTO.UpdateFactory dto) {
        shopOrderCustomizationService.updateFactory(id, dto);
        return ApiResult.success();
    }

    @Operation(summary = "登记键帽寄回物流")
    @SaCheckPermission(value = "shop.order.customization.production")
    @PostMapping("/{id}/ship-keycaps")
    public ApiResult<Void> shipKeycaps(@PathVariable("id") Long id,
                                       @RequestBody ShopOrderCustomizationDTO.ShipKeycaps dto) {
        shopOrderCustomizationService.shipKeycaps(id, dto);
        return ApiResult.success();
    }

    @Operation(summary = "仓库验收退回重做")
    @SaCheckPermission(value = "shop.order.customization.production")
    @PostMapping("/{id}/rework")
    public ApiResult<Void> rework(@PathVariable("id") Long id,
                                  @RequestBody ShopOrderCustomizationDTO.Rework dto) {
        shopOrderCustomizationService.rework(id, dto);
        return ApiResult.success();
    }

    @Operation(summary = "仓库签收并组装完成")
    @SaCheckPermission(value = "shop.order.customization.production")
    @PostMapping("/{id}/complete")
    public ApiResult<Void> complete(@PathVariable("id") Long id,
                                    @RequestBody(required = false) ShopOrderCustomizationDTO.Complete dto) {
        shopOrderCustomizationService.complete(id, dto);
        return ApiResult.success();
    }
}
