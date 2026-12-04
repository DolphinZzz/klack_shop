package com.sz.admin.shop_system.controller.client;

import cn.dev33.satoken.annotation.SaCheckLogin;
import com.sz.admin.shop_system.pojo.dto.ShopOrderCustomizationDTO;
import com.sz.admin.shop_system.service.ShopOrderCustomizationService;
import com.sz.core.common.annotation.DebounceIgnore;
import com.sz.core.common.entity.ApiResult;
import com.sz.core.common.entity.UploadResult;
import com.sz.security.util.StpUserUtil;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

/**
 * 客户端订单键帽定制 Controller
 */
@Tag(name = "[客户端] 订单键帽定制")
@RestController
@RequestMapping("/client/shopOrder/customization")
@RequiredArgsConstructor
public class ClientOrderCustomizationController {

    private final ShopOrderCustomizationService shopOrderCustomizationService;

    @Operation(summary = "上传键帽定制图案")
    @DebounceIgnore
    @SaCheckLogin(type = "shop_user")
    @PostMapping("/upload")
    public ApiResult<UploadResult> upload(@RequestParam("file") MultipartFile file) {
        return ApiResult.success(shopOrderCustomizationService.uploadImage(file));
    }

    @Operation(summary = "驳回后重新上传键帽定制图案")
    @SaCheckLogin(type = "shop_user")
    @PostMapping("/{id}/reupload")
    public ApiResult<Void> reupload(@PathVariable("id") Long id,
                                    @RequestBody ShopOrderCustomizationDTO.Reupload dto) {
        shopOrderCustomizationService.reupload(id, StpUserUtil.getLoginIdAsLong(), dto);
        return ApiResult.success();
    }
}
