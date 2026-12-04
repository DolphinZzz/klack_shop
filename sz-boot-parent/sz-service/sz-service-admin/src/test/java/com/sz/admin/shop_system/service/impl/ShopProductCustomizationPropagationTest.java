package com.sz.admin.shop_system.service.impl;

import com.sz.admin.shop_system.constants.ShopOrderStatusConstant;
import com.sz.admin.shop_system.mapper.ShopProductAttrMapper;
import com.sz.admin.shop_system.mapper.ShopProductAttrValueMapper;
import com.sz.admin.shop_system.mapper.ShopProductMapper;
import com.sz.admin.shop_system.pojo.dto.ShopProductAttrDTO;
import com.sz.admin.shop_system.pojo.dto.ShopProductDTO;
import com.sz.admin.shop_system.pojo.page.ProductDetailResponse;
import com.sz.admin.shop_system.pojo.po.ShopProduct;
import com.sz.admin.shop_system.pojo.po.ShopProductAttr;
import com.sz.admin.shop_system.pojo.po.ShopProductAttrValue;
import com.sz.admin.shop_system.pojo.vo.ShopProductAttrValueVO;
import com.sz.admin.shop_system.pojo.vo.ShopProductCartAndSkuVO;
import com.sz.admin.shop_system.pojo.vo.ShopProductDetailVO;
import com.sz.admin.shop_system.service.ShopCategoryService;
import com.sz.admin.shop_system.service.ShopFlashSaleService;
import com.sz.admin.shop_system.service.ShopProductAttrService;
import com.sz.admin.shop_system.service.ShopProductAttrValueService;
import com.sz.admin.shop_system.util.SerialNumberGenerator;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.test.util.ReflectionTestUtils;

import java.math.BigDecimal;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class ShopProductCustomizationPropagationTest {

    @Mock
    private ShopCategoryService categoryService;
    @Mock
    private ShopFlashSaleService shopFlashSaleService;
    @Mock
    private ShopProductAttrService productAttrService;
    @Mock
    private ShopProductAttrValueService productAttrValueService;
    @Mock
    private ShopProductAttrMapper productAttrMapper;
    @Mock
    private ShopProductAttrValueMapper productAttrValueMapper;
    @Mock
    private ShopProductMapper shopProductMapper;

    private ShopProductServiceImpl service;

    @BeforeEach
    void setUp() {
        service = spy(new ShopProductServiceImpl(
                categoryService,
                shopFlashSaleService,
                productAttrService,
                productAttrValueService,
                productAttrMapper,
                productAttrValueMapper
        ));
        ReflectionTestUtils.setField(service, "mapper", shopProductMapper);
    }

    @Test
    @SuppressWarnings("unchecked")
    void createShouldMapIsCustomizableFromDtoToAttrValueEntity() {
        ShopProductAttrDTO.Option optCustom = new ShopProductAttrDTO.Option();
        optCustom.setOptionName("客制化白");
        ShopProductAttrDTO.Option optNormal = new ShopProductAttrDTO.Option();
        optNormal.setOptionName("标准黑");
        ShopProductAttrDTO.Option optDefaultNull = new ShopProductAttrDTO.Option();
        optDefaultNull.setOptionName("经典灰");

        ShopProductAttrDTO.Create attr = new ShopProductAttrDTO.Create();
        attr.setAttrName("配色");
        attr.setOptionList(List.of(optCustom, optNormal, optDefaultNull));

        ShopProductAttrDTO.Value customVal = new ShopProductAttrDTO.Value()
                .setAttrArr(List.of("客制化白"))
                .setStock(10)
                .setPrice(new BigDecimal("499.00"))
                .setIsDefault(true)
                .setIsCustomizable(true);

        ShopProductAttrDTO.Value falseVal = new ShopProductAttrDTO.Value()
                .setAttrArr(List.of("标准黑"))
                .setStock(20)
                .setPrice(new BigDecimal("399.00"))
                .setIsDefault(false)
                .setIsCustomizable(false);

        ShopProductAttrDTO.Value nullVal = new ShopProductAttrDTO.Value()
                .setAttrArr(List.of("经典灰"))
                .setStock(15)
                .setPrice(new BigDecimal("399.00"))
                .setIsDefault(false)
                .setIsCustomizable(null);

        ShopProductDTO.Create dto = new ShopProductDTO.Create();
        dto.setProductName("KlackCraft 客制化机械键盘");
        dto.setSliderImages(List.of("/img/1.png"));
        dto.setAttrList(List.of(attr));
        dto.setAttrValueList(List.of(customVal, falseVal, nullVal));

        when(shopProductMapper.insert(any(ShopProduct.class), eq(true))).thenAnswer(inv -> {
            ShopProduct entity = inv.getArgument(0);
            entity.setId(100L);
            return 1;
        });
        when(shopProductMapper.update(any(ShopProduct.class), eq(true))).thenReturn(1);
        when(productAttrService.saveBatch(any())).thenReturn(true);
        when(productAttrValueService.saveBatch(any())).thenReturn(true);

        service.create(dto);

        ArgumentCaptor<List<ShopProductAttrValue>> captor = ArgumentCaptor.forClass(List.class);
        verify(productAttrValueService).saveBatch(captor.capture());

        List<ShopProductAttrValue> saved = captor.getValue();
        assertEquals(3, saved.size());
        assertEquals(1, saved.get(0).getIsCustomizable());
        assertEquals(0, saved.get(1).getIsCustomizable());
        assertEquals(0, saved.get(2).getIsCustomizable());
    }

    @Test
    void detailAndFrontDetailShouldPropagateAndDefaultIsCustomizable() {
        ShopProduct product = new ShopProduct();
        product.setId(100L);
        product.setProductName("KlackCraft 75");

        ShopProductAttr attr = new ShopProductAttr();
        attr.setId(1L);
        attr.setProductId(100L);
        attr.setAttrName("版本");
        attr.setAttrValues("定制版,标准版,旧版");

        ShopProductAttrValue customSku = new ShopProductAttrValue();
        customSku.setId(10L);
        customSku.setProductId(100L);
        customSku.setSku("定制版");
        customSku.setIsCustomizable(1);

        ShopProductAttrValue normalSku = new ShopProductAttrValue();
        normalSku.setId(11L);
        normalSku.setProductId(100L);
        normalSku.setSku("标准版");
        normalSku.setIsCustomizable(0);

        ShopProductAttrValue legacySku = new ShopProductAttrValue();
        legacySku.setId(12L);
        legacySku.setProductId(100L);
        legacySku.setSku("旧版");
        legacySku.setIsCustomizable(null);

        List<ShopProductAttr> attrs = List.of(attr);
        List<ShopProductAttrValue> skus = List.of(customSku, normalSku, legacySku);

        doReturn(product).when(service).getById(100L);
        doReturn(product).when(service).getById(100);
        when(productAttrMapper.selectByProductId(100L)).thenReturn(attrs);
        when(productAttrValueMapper.selectByProductId(100L)).thenReturn(skus);
        when(productAttrService.getListByProductIdAndType(eq(100L), anyInt())).thenReturn(attrs);
        when(productAttrValueService.getListByProductId(100L)).thenReturn(skus);
        when(shopFlashSaleService.frontDetail(100L)).thenReturn(null);

        ShopProductDetailVO adminDetail = service.detail(100L);
        assertEquals(3, adminDetail.getAttrValueList().size());
        assertEquals(1, adminDetail.getAttrValueList().get(0).getIsCustomizable());
        assertEquals(0, adminDetail.getAttrValueList().get(1).getIsCustomizable());
        assertEquals(0, adminDetail.getAttrValueList().get(2).getIsCustomizable());

        ProductDetailResponse frontDetail = service.getDetail(100, null);
        ShopProductAttrValueVO customVo = (ShopProductAttrValueVO) frontDetail.getProductValue().get("定制版");
        ShopProductAttrValueVO normalVo = (ShopProductAttrValueVO) frontDetail.getProductValue().get("标准版");
        ShopProductAttrValueVO legacyVo = (ShopProductAttrValueVO) frontDetail.getProductValue().get("旧版");
        assertNotNull(customVo);
        assertNotNull(normalVo);
        assertNotNull(legacyVo);
        assertEquals(1, customVo.getIsCustomizable());
        assertEquals(0, normalVo.getIsCustomizable());
        assertEquals(0, legacyVo.getIsCustomizable());
    }

    @Test
    void generateCustomNoAndCartVoAndStatusConstantsShouldMatchSpec() {
        String customNo = SerialNumberGenerator.generateCustomNo();
        assertNotNull(customNo);
        assertTrue(customNo.startsWith("DZ"), "customNo should start with DZ");
        assertTrue(customNo.length() >= 28, "customNo length should be >= 28");

        ShopProductCartAndSkuVO cartAndSkuVO = new ShopProductCartAndSkuVO();
        cartAndSkuVO.setIsCustomizable(1);
        assertEquals(1, cartAndSkuVO.getIsCustomizable());

        assertEquals("custom_submit", ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT);
        assertEquals("custom_reupload", ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REUPLOAD);
        assertEquals("custom_approve", ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_APPROVE);
        assertEquals("custom_reject", ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REJECT);
        assertEquals("custom_complete", ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_COMPLETE);
        assertNotNull(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_SUBMIT);
        assertNotNull(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_REUPLOAD);
        assertNotNull(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_APPROVE);
        assertNotNull(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_REJECT);
        assertNotNull(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_COMPLETE);
    }
}
