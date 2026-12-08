package com.sz.admin.shop_system.service.impl;

import com.sz.admin.shop_system.constants.ShopOrderStatusConstant;
import com.sz.admin.shop_system.enums.ShopOrderCustomizationStatusEnum;
import com.sz.admin.shop_system.mapper.ShopExpressInfoMapper;
import com.sz.admin.shop_system.mapper.ShopExpressTemplateMapper;
import com.sz.admin.shop_system.mapper.ShopOrderAfterSaleMapper;
import com.sz.admin.shop_system.mapper.ShopOrderCustomizationMapper;
import com.sz.admin.shop_system.mapper.ShopOrderMapper;
import com.sz.admin.shop_system.mapper.ShopProductAttrValueMapper;
import com.sz.admin.shop_system.mapper.ShopProductCartMapper;
import com.sz.admin.shop_system.mapper.ShopProductCommentMapper;
import com.sz.admin.shop_system.mapper.ShopProductCouponMapper;
import com.sz.admin.shop_system.mapper.ShopProductCouponUserMapper;
import com.sz.admin.shop_system.mapper.ShopProductMapper;
import com.sz.admin.shop_system.mapper.ShopUserAddressMapper;
import com.sz.admin.shop_system.pojo.dto.ShopFlashSaleDTO;
import com.sz.admin.shop_system.pojo.dto.ShopOrderDTO;
import com.sz.admin.shop_system.pojo.dto.ShopOrderStatusDTO;
import com.sz.admin.shop_system.pojo.po.ShopExpress;
import com.sz.admin.shop_system.pojo.po.ShopExpressInfo;
import com.sz.admin.shop_system.pojo.po.ShopExpressTemplate;
import com.sz.admin.shop_system.pojo.po.ShopFlashSale;
import com.sz.admin.shop_system.pojo.po.ShopOrder;
import com.sz.admin.shop_system.pojo.po.ShopOrderCustomization;
import com.sz.admin.shop_system.pojo.po.ShopOrderStatus;
import com.sz.admin.shop_system.pojo.po.ShopProduct;
import com.sz.admin.shop_system.pojo.po.ShopProductAttrValue;
import com.sz.admin.shop_system.pojo.po.ShopProductCart;
import com.sz.admin.shop_system.pojo.po.ShopUser;
import com.sz.admin.shop_system.pojo.po.ShopUserAddress;
import com.sz.admin.shop_system.pojo.po.ShopUserBill;
import com.sz.admin.shop_system.pojo.vo.ShopFrontOrderDetailVO;
import com.sz.admin.shop_system.pojo.vo.ShopFrontOrderVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderAdminDetailVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCreateVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderStatusVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderVO;
import com.sz.admin.shop_system.pojo.vo.ShopPaymentVO;
import com.sz.admin.shop_system.pojo.vo.ShopProductCartAndSkuVO;
import com.sz.admin.shop_system.properties.ShopPaymentProperties;
import com.sz.admin.shop_system.service.ShopExpressService;
import com.sz.admin.shop_system.service.ShopFlashSaleService;
import com.sz.admin.shop_system.service.ShopOrderStatusService;
import com.sz.admin.shop_system.service.ShopProductAttrValueService;
import com.sz.admin.shop_system.service.ShopProductService;
import com.sz.admin.shop_system.service.ShopUserBillService;
import com.sz.admin.shop_system.service.ShopUserIntegralBillService;
import com.sz.admin.shop_system.service.ShopUserService;
import com.sz.admin.system.service.SysFileService;
import com.sz.core.common.entity.PageResult;
import com.sz.core.common.exception.common.BusinessException;
import com.sz.security.util.StpUserUtil;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.ValueOperations;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.support.TransactionTemplate;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class ShopOrderCustomizationOrderFlowTest {

    @Mock
    private ShopUserService shopUserService;
    @Mock
    private ShopProductCartMapper shopProductCartMapper;
    @Mock
    private ShopOrderStatusService shopOrderStatusService;
    @Mock
    private ShopProductAttrValueService shopProductAttrValueService;
    @Mock
    private ShopProductService shopProductService;
    @Mock
    private ShopProductMapper shopProductMapper;
    @Mock
    private ShopProductAttrValueMapper shopProductAttrValueMapper;
    @Mock
    private ShopUserBillService shopUserBillService;
    @Mock
    private ShopUserIntegralBillService shopUserIntegralBillService;
    @Mock
    private ShopExpressService shopExpressService;
    @Mock
    private ShopExpressInfoMapper shopExpressInfoMapper;
    @Mock
    private ShopExpressTemplateMapper shopExpressTemplateMapper;
    @Mock
    private ShopUserAddressMapper shopUserAddressMapper;
    @Mock
    private ShopProductCouponMapper shopProductCouponMapper;
    @Mock
    private ShopProductCouponUserMapper shopProductCouponUserMapper;
    @Mock
    private ShopProductCommentMapper shopProductCommentMapper;
    @Mock
    private ShopOrderAfterSaleMapper shopOrderAfterSaleMapper;
    @Mock
    private ShopOrderMapper shopOrderMapper;
    @Mock
    private ShopOrderCustomizationMapper shopOrderCustomizationMapper;
    @Mock
    private SysFileService sysFileService;
    @Mock
    private RedisTemplate<Object, Object> redisTemplate;
    @Mock
    private ValueOperations<Object, Object> valueOperations;
    @Mock
    private ShopPaymentProperties shopPaymentProperties;
    @Mock
    private ShopFlashSaleService shopFlashSaleService;
    @Mock
    private TransactionTemplate transactionTemplate;

    private ShopOrderCustomizationServiceImpl shopOrderCustomizationService;
    private ShopOrderServiceImpl shopOrderService;

    @BeforeEach
    void setUp() {
        shopOrderCustomizationService = spy(new ShopOrderCustomizationServiceImpl(
                shopOrderCustomizationMapper,
                shopOrderMapper,
                shopOrderStatusService,
                sysFileService
        ));
        ReflectionTestUtils.setField(shopOrderCustomizationService, "mapper", shopOrderCustomizationMapper);

        shopOrderService = new ShopOrderServiceImpl(
                shopUserService,
                shopProductCartMapper,
                shopOrderStatusService,
                shopProductAttrValueService,
                shopProductService,
                shopProductMapper,
                shopProductAttrValueMapper,
                shopUserBillService,
                shopUserIntegralBillService,
                shopExpressService,
                shopExpressInfoMapper,
                shopExpressTemplateMapper,
                shopUserAddressMapper,
                shopProductCouponMapper,
                shopProductCouponUserMapper,
                shopProductCommentMapper,
                shopOrderAfterSaleMapper,
                redisTemplate,
                shopPaymentProperties,
                shopFlashSaleService,
                transactionTemplate,
                shopOrderCustomizationService
        );
        ReflectionTestUtils.setField(shopOrderService, "mapper", shopOrderMapper);
    }

    @Test
    @SuppressWarnings("unchecked")
    void orderCreate_rejectsMissingDuplicateForeignCartIdAndUnsafeUrl() {
        String orderNo = "ORD500";
        long userId = 101L;

        ShopOrder preOrder = new ShopOrder()
                .setId(500L)
                .setOrderId(orderNo)
                .setUid(userId)
                .setCartIds("10,11")
                .setPaid(0)
                .setStatus(0)
                .setSeckillId(0);

        ShopUserAddress address = new ShopUserAddress();
        address.setId(55L);
        address.setUid(userId);
        address.setRealName("张三");
        address.setPhone("13800138000");
        address.setProvince("上海市");
        address.setCity("上海市");
        address.setDistrict("浦东新区");
        address.setDetail("张江高科88号");

        ShopProductCartAndSkuVO customCart = new ShopProductCartAndSkuVO();
        customCart.setId(10L);
        customCart.setUid(userId);
        customCart.setProductId(100L);
        customCart.setSkuId(1000L);
        customCart.setProductName("KlackCraft 75");
        customCart.setSku("客制化键帽白");
        customCart.setPrice(new BigDecimal("499.00"));
        customCart.setPostage(BigDecimal.ZERO);
        customCart.setCartNum(2);
        customCart.setIsCustomizable(1);

        ShopProductCartAndSkuVO normalCart = new ShopProductCartAndSkuVO();
        normalCart.setId(11L);
        normalCart.setUid(userId);
        normalCart.setProductId(101L);
        normalCart.setSkuId(1001L);
        normalCart.setProductName("线性红轴");
        normalCart.setSku("标准版");
        normalCart.setPrice(new BigDecimal("99.00"));
        normalCart.setPostage(BigDecimal.ZERO);
        normalCart.setCartNum(1);
        normalCart.setIsCustomizable(0);

        ShopUser user = new ShopUser();
        user.setUid(userId);
        user.setIntegral(0);

        when(shopOrderMapper.selectByOrderNoAndUid(orderNo, userId)).thenReturn(preOrder);
        when(shopUserAddressMapper.selectActiveByIdAndUid(55L, userId)).thenReturn(address);
        when(shopUserAddressMapper.selectDefaultByUid(userId)).thenReturn(address);
        when(shopOrderMapper.selectOrderCartWithSku(eq(List.of(10L, 11L)), eq(userId), eq(null)))
                .thenAnswer(inv -> new ArrayList<>(List.of(customCart, normalCart)));
        when(shopUserService.getById(userId)).thenReturn(user);
        when(shopProductCouponUserMapper.selectByUidOrderByCreateTimeDesc(userId)).thenReturn(List.of());

        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(userId);

            // 1. Missing customizable cartId (null and empty)
            ShopOrderDTO.Create missingDto = baseCreateDto(orderNo, "55", null);
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(missingDto));

            ShopOrderDTO.Create emptyDto = baseCreateDto(orderNo, "55", List.of());
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(emptyDto));

            // 2. Duplicate cartId
            ShopOrderDTO.Create duplicateDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "https://cdn.example.com/a.png", "备注A"),
                    customizationItem(10L, "https://cdn.example.com/b.png", "备注B")
            ));
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(duplicateDto));

            // 3. Foreign cartId not in pre-order
            ShopOrderDTO.Create foreignDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "https://cdn.example.com/a.png", null),
                    customizationItem(999L, "https://cdn.example.com/b.png", null)
            ));
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(foreignDto));

            // 4. Non-customizable cartId in pre-order
            ShopOrderDTO.Create nonCustomDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "https://cdn.example.com/a.png", null),
                    customizationItem(11L, "https://cdn.example.com/b.png", null)
            ));
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(nonCustomDto));

            // 5. Unsafe URL (javascript:, data:, >512 chars)
            ShopOrderDTO.Create jsUrlDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "javascript:alert(1)", null)
            ));
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(jsUrlDto));

            ShopOrderDTO.Create dataUrlDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "data:image/png;base64,abc", null)
            ));
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(dataUrlDto));

            ShopOrderDTO.Create tooLongUrlDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "https://cdn.example.com/" + "a".repeat(500), null)
            ));
            assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(tooLongUrlDto));

            verify(shopOrderMapper, never()).update(any(ShopOrder.class), any(Boolean.class));
            verify(shopOrderCustomizationService, never()).createPendingRecords(any(), any());
            verify(shopOrderCustomizationMapper, never()).insert(any(ShopOrderCustomization.class));

            // 6. Valid customization submission
            when(shopOrderMapper.update(any(ShopOrder.class), eq(true))).thenReturn(1);
            when(shopOrderCustomizationMapper.insert(any(ShopOrderCustomization.class))).thenReturn(1);
            when(redisTemplate.opsForValue()).thenReturn(valueOperations);
            when(shopPaymentProperties.getTimeoutMinutes()).thenReturn(30L);

            ShopOrderDTO.Create validDto = baseCreateDto(orderNo, "55", List.of(
                    customizationItem(10L, "https://cdn.example.com/keycap/art.png", "ESC 键图案居中")
            ));
            ShopOrderCreateVO created = shopOrderService.orderCreate(validDto);
            assertEquals(orderNo, created.getOrderNo());

            ArgumentCaptor<List<ShopOrderCustomization>> recordsCaptor = ArgumentCaptor.forClass(List.class);
            verify(shopOrderCustomizationService, times(1)).createPendingRecords(eq(preOrder), recordsCaptor.capture());
            List<ShopOrderCustomization> persisted = recordsCaptor.getValue();
            assertEquals(1, persisted.size());
            ShopOrderCustomization rec = persisted.get(0);
            assertEquals(500L, rec.getOrderId());
            assertEquals(orderNo, rec.getOrderNo());
            assertEquals(10L, rec.getCartId());
            assertEquals(userId, rec.getUid());
            assertEquals(100L, rec.getProductId());
            assertEquals(1000L, rec.getSkuId());
            assertEquals("KlackCraft 75", rec.getProductName());
            assertEquals("客制化键帽白", rec.getSkuName());
            assertEquals(2, rec.getQuantity());
            assertEquals("https://cdn.example.com/keycap/art.png", rec.getCustomImageUrl());
            assertEquals("ESC 键图案居中", rec.getCustomRemark());
            assertEquals(ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode(), rec.getStatus());

            ArgumentCaptor<ShopOrderStatus> statusCaptor = ArgumentCaptor.forClass(ShopOrderStatus.class);
            verify(shopOrderStatusService, times(1)).save(statusCaptor.capture());
            assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT, statusCaptor.getValue().getChangeType());
        }
    }

    @Test
    void orderCreate_rejectsRepeatSubmissionWhenCustomizationsAlreadyExist() {
        String orderNo = "ORD501";
        long userId = 101L;

        ShopOrder preOrder = new ShopOrder()
                .setId(501L)
                .setOrderId(orderNo)
                .setUid(userId)
                .setCartIds("10")
                .setPaid(0)
                .setStatus(0)
                .setSeckillId(0);

        ShopUserAddress address = new ShopUserAddress();
        address.setId(55L);
        address.setUid(userId);

        ShopProductCartAndSkuVO customCart = new ShopProductCartAndSkuVO();
        customCart.setId(10L);
        customCart.setUid(userId);
        customCart.setProductId(100L);
        customCart.setSkuId(1000L);
        customCart.setProductName("KlackCraft 75");
        customCart.setSku("客制化键帽白");
        customCart.setPrice(new BigDecimal("499.00"));
        customCart.setPostage(BigDecimal.ZERO);
        customCart.setCartNum(1);
        customCart.setIsCustomizable(1);

        ShopUser user = new ShopUser();
        user.setUid(userId);
        user.setIntegral(0);

        ShopOrderCustomization existing = buildCustomizationRow(1L, 501L,
                ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode());

        when(shopOrderMapper.selectByOrderNoAndUid(orderNo, userId)).thenReturn(preOrder);
        when(shopUserAddressMapper.selectActiveByIdAndUid(55L, userId)).thenReturn(address);
        when(shopUserAddressMapper.selectDefaultByUid(userId)).thenReturn(address);
        when(shopOrderMapper.selectOrderCartWithSku(eq(List.of(10L)), eq(userId), eq(null)))
                .thenAnswer(inv -> new ArrayList<>(List.of(customCart)));
        when(shopUserService.getById(userId)).thenReturn(user);
        when(shopProductCouponUserMapper.selectByUidOrderByCreateTimeDesc(userId)).thenReturn(List.of());
        when(shopOrderCustomizationMapper.selectActiveByOrderId(501L)).thenReturn(List.of(existing));

        ShopOrderDTO.Create repeatDto = baseCreateDto(orderNo, "55", List.of(
                customizationItem(10L, "https://cdn.example.com/keycap/art.png", "再次提交")
        ));

        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(userId);

            BusinessException ex = assertThrows(BusinessException.class, () -> shopOrderService.orderCreate(repeatDto));
            assertTrue(ex.getMessage().contains("请勿重复下单"));
        }

        verify(shopOrderMapper, never()).update(any(ShopOrder.class), any(Boolean.class));
        verify(shopProductCouponUserMapper, never()).markUsedByIdAndUid(anyLong(), anyLong(), any());
        verify(shopOrderCustomizationService, never()).createPendingRecords(any(), any());
        verify(shopOrderCustomizationMapper, never()).insert(any(ShopOrderCustomization.class));
    }

    @Test
    void payment_activatesPendingCustomizations() {
        long userId = 101L;
        String orderNo = "ORD600";
        ShopOrder order = new ShopOrder()
                .setId(600L)
                .setOrderId(orderNo)
                .setUid(userId)
                .setCartIds("10")
                .setPayPrice(new BigDecimal("499.00"))
                .setUseIntegral(0)
                .setPaid(0)
                .setStatus(0)
                .setSeckillId(0);

        ShopUser user = new ShopUser();
        user.setUid(userId);
        user.setNowMoney(new BigDecimal("1000.00"));
        user.setIntegral(0);

        ShopProductCart cart = new ShopProductCart();
        cart.setId(10L);
        cart.setUid(userId);
        cart.setProductId(100L);
        cart.setSkuId(1000L);
        cart.setCartNum(1);

        ShopProductAttrValue sku = new ShopProductAttrValue();
        sku.setId(1000L);
        sku.setProductId(100L);
        sku.setStock(5);

        ShopProduct product = new ShopProduct();
        product.setId(100L);
        product.setStock(5);

        when(shopOrderMapper.selectByOrderNoAndUid(orderNo, userId)).thenReturn(order);
        when(redisTemplate.getExpire("shop:order:payment:ttl:" + orderNo, TimeUnit.SECONDS)).thenReturn(600L);
        when(shopUserService.getById(userId)).thenReturn(user);
        when(shopUserService.updateById(any(ShopUser.class))).thenReturn(true);
        when(shopProductCartMapper.selectByUidAndIds(userId, List.of(10L))).thenReturn(List.of(cart));
        when(shopProductAttrValueService.getById(1000L)).thenReturn(sku);
        when(shopProductAttrValueService.updateById(any(ShopProductAttrValue.class))).thenReturn(true);
        when(shopProductService.getById(100L)).thenReturn(product);
        when(shopProductService.updateById(any(ShopProduct.class))).thenReturn(true);
        when(shopUserBillService.save(any(ShopUserBill.class))).thenReturn(true);
        when(shopOrderMapper.update(any(ShopOrder.class), eq(true))).thenReturn(1);

        ShopOrderDTO.Payment paymentDto = new ShopOrderDTO.Payment();
        paymentDto.setOrderNo(orderNo);
        paymentDto.setPayType("yue");

        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(userId);
            ShopPaymentVO result = shopOrderService.payment(paymentDto);
            assertTrue(Boolean.TRUE.equals(result.getStatus()));
        }

        verify(shopOrderCustomizationService, times(1)).activateByOrderId(600L);
        verify(shopOrderCustomizationMapper, times(1)).activateByOrderId(600L);
    }

    @Test
    void payment_rejectsUnconfirmedCustomizablePreOrderAndAllowsOnceCustomizationSubmitted() {
        long userId = 101L;
        String orderNo = "ORD605";
        ShopOrder order = new ShopOrder()
                .setId(605L)
                .setOrderId(orderNo)
                .setUid(userId)
                .setCartIds("10")
                .setPayPrice(new BigDecimal("499.00"))
                .setUseIntegral(0)
                .setPaid(0)
                .setStatus(0)
                .setSeckillId(0);

        ShopProductCartAndSkuVO customCartRow = new ShopProductCartAndSkuVO();
        customCartRow.setId(10L);
        customCartRow.setUid(userId);
        customCartRow.setProductId(100L);
        customCartRow.setSkuId(1000L);
        customCartRow.setIsCustomizable(1);

        when(shopOrderMapper.selectByOrderNoAndUid(orderNo, userId)).thenReturn(order);
        when(redisTemplate.getExpire("shop:order:payment:ttl:" + orderNo, TimeUnit.SECONDS)).thenReturn(600L);
        when(shopOrderMapper.selectOrderCartWithSku(eq(List.of(10L)), eq(null), eq(null)))
                .thenAnswer(inv -> new ArrayList<>(List.of(customCartRow)));

        ShopOrderDTO.Payment paymentDto = new ShopOrderDTO.Payment();
        paymentDto.setOrderNo(orderNo);
        paymentDto.setPayType("yue");

        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(userId);

            // 1. No customization record (abandoned pre-order) -> rejected before settlement
            when(shopOrderCustomizationMapper.selectActiveByOrderId(605L)).thenReturn(List.of());
            BusinessException missingEx = assertThrows(BusinessException.class, () -> shopOrderService.payment(paymentDto));
            assertTrue(missingEx.getMessage().contains("上传定制图案"));

            // 2. Pending record exists but customImageUrl is blank -> still rejected
            ShopOrderCustomization blankImageRecord = buildCustomizationRow(
                    6051L, 605L, ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode());
            blankImageRecord.setCartId(10L);
            blankImageRecord.setCustomImageUrl("   ");
            when(shopOrderCustomizationMapper.selectActiveByOrderId(605L)).thenReturn(List.of(blankImageRecord));
            assertThrows(BusinessException.class, () -> shopOrderService.payment(paymentDto));

            verify(shopUserService, never()).updateById(any(ShopUser.class));
            verify(shopOrderMapper, never()).update(any(ShopOrder.class), any(Boolean.class));
            verify(shopOrderCustomizationService, never()).activateByOrderId(anyLong());

            // 3. Valid pending customization record with matching cartId & image URL -> succeeds and activates
            ShopOrderCustomization readyRecord = buildCustomizationRow(
                    6052L, 605L, ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode());
            readyRecord.setCartId(10L);
            readyRecord.setCustomImageUrl("/oss/custom_keycap/ready.png");
            when(shopOrderCustomizationMapper.selectActiveByOrderId(605L)).thenReturn(List.of(readyRecord));

            ShopUser user = new ShopUser();
            user.setUid(userId);
            user.setNowMoney(new BigDecimal("1000.00"));
            user.setIntegral(0);

            ShopProductCart cart = new ShopProductCart();
            cart.setId(10L);
            cart.setUid(userId);
            cart.setProductId(100L);
            cart.setSkuId(1000L);
            cart.setCartNum(1);

            ShopProductAttrValue sku = new ShopProductAttrValue();
            sku.setId(1000L);
            sku.setProductId(100L);
            sku.setStock(5);

            ShopProduct product = new ShopProduct();
            product.setId(100L);
            product.setStock(5);

            when(shopUserService.getById(userId)).thenReturn(user);
            when(shopUserService.updateById(any(ShopUser.class))).thenReturn(true);
            when(shopProductCartMapper.selectByUidAndIds(userId, List.of(10L))).thenReturn(List.of(cart));
            when(shopProductAttrValueService.getById(1000L)).thenReturn(sku);
            when(shopProductAttrValueService.updateById(any(ShopProductAttrValue.class))).thenReturn(true);
            when(shopProductService.getById(100L)).thenReturn(product);
            when(shopProductService.updateById(any(ShopProduct.class))).thenReturn(true);
            when(shopUserBillService.save(any(ShopUserBill.class))).thenReturn(true);
            when(shopOrderMapper.update(any(ShopOrder.class), eq(true))).thenReturn(1);

            ShopPaymentVO result = shopOrderService.payment(paymentDto);
            assertTrue(Boolean.TRUE.equals(result.getStatus()));
        }

        verify(shopOrderCustomizationService, times(1)).activateByOrderId(605L);
        verify(shopOrderCustomizationMapper, times(1)).activateByOrderId(605L);
    }

    @Test
    void expireOrder_cancelsPendingCustomizations() {
        long userId = 101L;
        String orderNo = "ORD601";
        ShopOrder expiredOrder = new ShopOrder()
                .setId(601L)
                .setOrderId(orderNo)
                .setUid(userId)
                .setPaid(0)
                .setStatus(0)
                .setSeckillId(0)
                .setTotalNum(1)
                .setPayPrice(new BigDecimal("499.00"))
                .setCreateTime(LocalDateTime.now().minusMinutes(60));

        ShopUser user = new ShopUser();
        user.setUid(userId);
        user.setNowMoney(new BigDecimal("1000.00"));

        when(shopOrderMapper.selectByOrderNoAndUid(orderNo, userId)).thenReturn(expiredOrder);
        when(redisTemplate.getExpire("shop:order:payment:ttl:" + orderNo, TimeUnit.SECONDS)).thenReturn(-2L);
        when(shopPaymentProperties.getTimeoutMinutes()).thenReturn(30L);
        when(shopOrderMapper.expirePendingOrder(601L, 2, 5, 0)).thenReturn(1);
        when(shopUserService.getById(userId)).thenReturn(user);

        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(userId);
            shopOrderService.paymentInfo(orderNo);
        }

        verify(shopOrderCustomizationService, times(1)).cancelPendingByOrderId(601L);
        verify(shopOrderCustomizationMapper, times(1)).cancelPendingByOrderId(601L);

        // Concurrent already-paid/already-expired order (expirePendingOrder returns 0) should not cancel again
        ShopOrder concurrentOrder = new ShopOrder()
                .setId(602L)
                .setOrderId("ORD602")
                .setUid(userId)
                .setPaid(0)
                .setStatus(0)
                .setSeckillId(0);
        when(shopOrderMapper.expirePendingOrder(602L, 2, 5, 0)).thenReturn(0);
        ReflectionTestUtils.invokeMethod(shopOrderService, "expireOrder", concurrentOrder);
        verify(shopOrderCustomizationService, never()).cancelPendingByOrderId(602L);
    }

    @Test
    void reserveFlashSale_blocksCustomizableSku() {
        long userId = 101L;
        ShopFlashSaleDTO.Reserve dto = new ShopFlashSaleDTO.Reserve();
        dto.setProductId(10L);
        dto.setSkuId(100L);
        dto.setCartNum(1);

        ShopFlashSale flashSale = new ShopFlashSale();
        flashSale.setId(8L);
        flashSale.setProductId(10L);
        flashSale.setLimitPerUser(1);

        ShopProduct product = new ShopProduct();
        product.setId(10L);
        product.setIsShow(1);
        product.setStock(10);

        ShopProductAttrValue customizableSku = new ShopProductAttrValue();
        customizableSku.setId(100L);
        customizableSku.setProductId(10L);
        customizableSku.setStock(5);
        customizableSku.setIsCustomizable(1);

        when(shopFlashSaleService.getAvailableByProductId(eq(10L), any(LocalDateTime.class))).thenReturn(flashSale);
        when(shopProductService.getById(10L)).thenReturn(product);
        when(shopProductAttrValueService.getById(100L)).thenReturn(customizableSku);

        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(userId);
            BusinessException ex = assertThrows(BusinessException.class, () -> shopOrderService.reserveFlashSale(dto));
            assertTrue(ex.getMessage().contains("客制化"));
        }

        verify(redisTemplate, never()).opsForValue();
        verify(shopProductAttrValueMapper, never()).deductStockOptimistic(anyLong(), anyInt(), anyInt(), anyInt(), any());

        BusinessException lockedEx = assertThrows(BusinessException.class, () ->
                ReflectionTestUtils.invokeMethod(shopOrderService, "executeLockedFlashSaleReserve", userId, dto, 1, flashSale));
        assertTrue(lockedEx.getMessage().contains("客制化"));
        verify(shopProductAttrValueMapper, never()).deductStockOptimistic(anyLong(), anyInt(), anyInt(), anyInt(), any());
    }

    @Test
    void deliver_blocksPartialCustomizationAndAllowsAllCompleted() {
        String orderNo = "ORD700";
        long orderId = 700L;

        ShopOrder paidOrder = new ShopOrder()
                .setId(orderId)
                .setOrderId(orderNo)
                .setRealName("张三")
                .setUserPhone("13800138000")
                .setUserAddress("上海市浦东新区88号")
                .setPaid(1)
                .setStatus(0);

        ShopOrderDTO.Deliver deliverDto = new ShopOrderDTO.Deliver();
        deliverDto.setOrderNo(orderNo);
        deliverDto.setExpressTemplateId(12L);

        when(shopOrderMapper.selectByOrderNo(orderNo)).thenReturn(paidOrder);

        // Mixed order: 1 COMPLETED (4) + 1 IN_PRODUCTION (3)
        ShopOrderCustomization completedRow = buildCustomizationRow(1L, orderId, ShopOrderCustomizationStatusEnum.COMPLETED.getCode());
        ShopOrderCustomization inProdRow = buildCustomizationRow(2L, orderId, ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode());
        when(shopOrderCustomizationMapper.selectActiveByOrderId(orderId)).thenReturn(List.of(completedRow, inProdRow));

        BusinessException partialEx = assertThrows(BusinessException.class, () -> shopOrderService.deliver(deliverDto));
        assertEquals("当前订单包含尚未签收并组装完成的定制键帽商品，请在定制订单管理中完成签收组装后再发货", partialEx.getMessage());
        verify(shopExpressInfoMapper, never()).insert(any(ShopExpressInfo.class));
        verify(shopOrderMapper, never()).update(any(ShopOrder.class), any(Boolean.class));

        // Admin page VO reflects canDeliver = false for mixed order
        ShopOrderVO adminRow = buildAdminOrderVO(orderId, orderNo, 1, 0);
        when(shopOrderMapper.selectAdminOrderList(any())).thenReturn(List.of(adminRow));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(completedRow, inProdRow));

        PageResult<ShopOrderVO> blockedPage = shopOrderService.page(new ShopOrderDTO.ListQuery());
        ShopOrderVO blockedVo = blockedPage.getRows().get(0);
        assertEquals(Boolean.TRUE, blockedVo.getHasCustomization());
        assertEquals(ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode(), blockedVo.getCustomizationSummaryStatus());
        assertEquals("键帽工单生产中", blockedVo.getCustomizationSummaryText());
        assertEquals(Boolean.FALSE, blockedVo.getCanDeliver());

        // Mixed order with 1 COMPLETED + 1 KEYCAPS_SHIPPED (6) -> also blocked and canDeliver = false
        ShopOrderCustomization shippedRow = buildCustomizationRow(2L, orderId, ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode());
        when(shopOrderCustomizationMapper.selectActiveByOrderId(orderId)).thenReturn(List.of(completedRow, shippedRow));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(completedRow, shippedRow));

        BusinessException shippedBlockEx = assertThrows(BusinessException.class, () -> shopOrderService.deliver(deliverDto));
        assertEquals("当前订单包含尚未签收并组装完成的定制键帽商品，请在定制订单管理中完成签收组装后再发货", shippedBlockEx.getMessage());
        PageResult<ShopOrderVO> shippedPage = shopOrderService.page(new ShopOrderDTO.ListQuery());
        assertEquals(Boolean.FALSE, shippedPage.getRows().get(0).getCanDeliver());
        assertEquals(ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode(), shippedPage.getRows().get(0).getCustomizationSummaryStatus());
        assertEquals("键帽已寄回待签收", shippedPage.getRows().get(0).getCustomizationSummaryText());

        // Mixed order with 1 COMPLETED + 1 REJECTED -> also blocked and canDeliver = false
        ShopOrderCustomization rejectedRow = buildCustomizationRow(2L, orderId, ShopOrderCustomizationStatusEnum.REJECTED.getCode());
        when(shopOrderCustomizationMapper.selectActiveByOrderId(orderId)).thenReturn(List.of(completedRow, rejectedRow));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(completedRow, rejectedRow));

        assertThrows(BusinessException.class, () -> shopOrderService.deliver(deliverDto));
        PageResult<ShopOrderVO> rejectedPage = shopOrderService.page(new ShopOrderDTO.ListQuery());
        assertEquals(Boolean.FALSE, rejectedPage.getRows().get(0).getCanDeliver());
        assertEquals(ShopOrderCustomizationStatusEnum.REJECTED.getCode(), rejectedPage.getRows().get(0).getCustomizationSummaryStatus());

        // All completed: 2 COMPLETED (4) -> deliver succeeds and canDeliver = true
        ShopOrderCustomization completedRow2 = buildCustomizationRow(2L, orderId, ShopOrderCustomizationStatusEnum.COMPLETED.getCode());
        when(shopOrderCustomizationMapper.selectActiveByOrderId(orderId)).thenReturn(List.of(completedRow, completedRow2));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(completedRow, completedRow2));

        PageResult<ShopOrderVO> readyPage = shopOrderService.page(new ShopOrderDTO.ListQuery());
        ShopOrderVO readyVo = readyPage.getRows().get(0);
        assertEquals(Boolean.TRUE, readyVo.getHasCustomization());
        assertEquals(ShopOrderCustomizationStatusEnum.COMPLETED.getCode(), readyVo.getCustomizationSummaryStatus());
        assertEquals("已签收并组装完成", readyVo.getCustomizationSummaryText());
        assertEquals(Boolean.TRUE, readyVo.getCanDeliver());

        ShopExpressTemplate expressTemplate = new ShopExpressTemplate();
        expressTemplate.setId(12L);
        expressTemplate.setExpressId(3L);
        when(shopExpressTemplateMapper.selectActiveById(12L)).thenReturn(expressTemplate);

        ShopExpress express = new ShopExpress();
        express.setId(3L);
        express.setExpressName("顺丰速运");
        when(shopExpressService.getById(3L)).thenReturn(express);
        when(shopOrderMapper.update(any(ShopOrder.class), eq(true))).thenReturn(1);

        shopOrderService.deliver(deliverDto);

        verify(shopExpressInfoMapper, times(1)).insert(any(ShopExpressInfo.class));
        verify(shopOrderMapper, times(1)).update(any(ShopOrder.class), eq(true));
        ArgumentCaptor<ShopOrderStatus> deliverStatusCaptor = ArgumentCaptor.forClass(ShopOrderStatus.class);
        verify(shopOrderStatusService, times(1)).save(deliverStatusCaptor.capture());
        assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_DELIVERY, deliverStatusCaptor.getValue().getChangeType());

        // Normal order (no customization records) -> hasCustomization = false, canDeliver = true
        ShopOrderVO normalRow = buildAdminOrderVO(701L, "ORD701", 1, 0);
        when(shopOrderMapper.selectAdminOrderList(any())).thenReturn(List.of(normalRow));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of());
        PageResult<ShopOrderVO> normalPage = shopOrderService.page(new ShopOrderDTO.ListQuery());
        assertEquals(Boolean.FALSE, normalPage.getRows().get(0).getHasCustomization());
        assertNull(normalPage.getRows().get(0).getCustomizationSummaryStatus());
        assertEquals(Boolean.TRUE, normalPage.getRows().get(0).getCanDeliver());
    }

    @Test
    void voEnrichment_populatesAdminDetailFrontPageAndFrontDetail() {
        long userId = 101L;
        long customOrderId = 800L;
        String customOrderNo = "ORD800";
        long normalOrderId = 801L;
        String normalOrderNo = "ORD801";

        ShopOrder customOrder = new ShopOrder()
                .setId(customOrderId)
                .setOrderId(customOrderNo)
                .setUid(userId)
                .setCartIds("")
                .setPaid(1)
                .setStatus(0)
                .setPayPrice(new BigDecimal("499.00"))
                .setFreightPrice(BigDecimal.ZERO)
                .setCreateTime(LocalDateTime.now());

        ShopOrder normalOrder = new ShopOrder()
                .setId(normalOrderId)
                .setOrderId(normalOrderNo)
                .setUid(userId)
                .setCartIds("")
                .setPaid(1)
                .setStatus(0)
                .setPayPrice(new BigDecimal("199.00"))
                .setFreightPrice(BigDecimal.ZERO)
                .setCreateTime(LocalDateTime.now().minusMinutes(5));

        ShopOrderCustomization rejectedRecord = buildCustomizationRow(10L, customOrderId,
                ShopOrderCustomizationStatusEnum.REJECTED.getCode());
        rejectedRecord.setRejectReason("分辨率过低");

        when(shopOrderMapper.selectActiveListByUid(userId)).thenReturn(List.of(customOrder, normalOrder));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(rejectedRecord));
        when(shopOrderMapper.selectByOrderNoAndUid(customOrderNo, userId)).thenReturn(customOrder);
        when(shopOrderMapper.selectByOrderNo(customOrderNo)).thenReturn(customOrder);
        when(shopOrderCustomizationMapper.selectActiveByOrderId(customOrderId)).thenReturn(List.of(rejectedRecord));
        when(shopOrderStatusService.list(any(ShopOrderStatusDTO.ListQuery.class))).thenReturn(new ArrayList<>());
        when(shopOrderAfterSaleMapper.selectActiveByOrderId(anyLong())).thenReturn(null);

        PageResult<ShopFrontOrderVO> frontPage = shopOrderService.frontPageForUser(userId, new ShopOrderDTO.FrontList());
        assertEquals(2, frontPage.getRows().size());
        ShopFrontOrderVO customFrontVo = frontPage.getRows().get(0);
        assertEquals(Boolean.TRUE, customFrontVo.getHasCustomization());
        assertEquals(ShopOrderCustomizationStatusEnum.REJECTED.getCode(), customFrontVo.getCustomizationSummaryStatus());
        assertEquals("审核驳回待重传", customFrontVo.getCustomizationSummaryText());

        ShopFrontOrderVO normalFrontVo = frontPage.getRows().get(1);
        assertEquals(Boolean.FALSE, normalFrontVo.getHasCustomization());
        assertNull(normalFrontVo.getCustomizationSummaryStatus());
        assertNull(normalFrontVo.getCustomizationSummaryText());

        ShopFrontOrderDetailVO frontDetail = shopOrderService.frontDetailForUser(userId, customOrderNo);
        assertEquals(Boolean.TRUE, frontDetail.getHasCustomization());
        assertEquals(ShopOrderCustomizationStatusEnum.REJECTED.getCode(), frontDetail.getCustomizationSummaryStatus());
        assertEquals("审核驳回待重传", frontDetail.getCustomizationSummaryText());
        assertNotNull(frontDetail.getCustomizationList());
        assertEquals(1, frontDetail.getCustomizationList().size());
        assertEquals("分辨率过低", frontDetail.getCustomizationList().get(0).getRejectReason());

        ShopOrderAdminDetailVO adminDetail = shopOrderService.adminDetail(customOrderNo);
        assertNotNull(adminDetail.getCustomizationList());
        assertEquals(1, adminDetail.getCustomizationList().size());
        assertEquals("DZ202612040010", adminDetail.getCustomizationList().get(0).getCustomNo());
    }

    @Test
    void frontPageAndDetail_useFrontDescAndSanitizeBuyerPrivacyFields() {
        long userId = 101L;
        long order3Id = 810L;
        long order6Id = 811L;
        long order4Id = 812L;
        String order6No = "ORD811";

        ShopOrder order3 = new ShopOrder().setId(order3Id).setOrderId("ORD810").setUid(userId)
                .setCartIds("").setPaid(1).setStatus(0).setPayPrice(new BigDecimal("499.00"))
                .setFreightPrice(BigDecimal.ZERO).setCreateTime(LocalDateTime.now());
        ShopOrder order6 = new ShopOrder().setId(order6Id).setOrderId(order6No).setUid(userId)
                .setCartIds("").setPaid(1).setStatus(0).setPayPrice(new BigDecimal("499.00"))
                .setFreightPrice(BigDecimal.ZERO).setCreateTime(LocalDateTime.now().minusMinutes(1));
        ShopOrder order4 = new ShopOrder().setId(order4Id).setOrderId("ORD812").setUid(userId)
                .setCartIds("").setPaid(1).setStatus(0).setPayPrice(new BigDecimal("499.00"))
                .setFreightPrice(BigDecimal.ZERO).setCreateTime(LocalDateTime.now().minusMinutes(2));

        ShopOrderCustomization rec3 = buildCustomizationRow(11L, order3Id,
                ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode());
        ShopOrderCustomization rec6 = buildCustomizationRow(12L, order6Id,
                ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode());
        rec6.setWorkOrderNo("GD202612080012");
        rec6.setCustomRemark("ESC 键图案居中");
        rec6.setRejectReason(null);
        rec6.setAuditRemark("内部审核通过备注");
        rec6.setAuditBy(99L);
        rec6.setAuditByName("审核员小李");
        rec6.setAuditTime(LocalDateTime.now().minusHours(5));
        rec6.setFactoryName("深圳内部机密键帽厂");
        rec6.setFactoryContact("张厂长 13800138000");
        rec6.setFactoryOrderNo("FAC-999");
        rec6.setFactoryRemark("内部工厂备注");
        rec6.setWarehouseReturnAddress("内部仓库回寄地址 18 号");
        rec6.setReturnExpressCompany("顺丰速运");
        rec6.setReturnTrackingNo("SF999888777");
        rec6.setReturnShipTime(LocalDateTime.now().minusHours(1));
        rec6.setWarehouseReceiveBy(108L);
        rec6.setWarehouseReceiveByName("仓管小周");
        rec6.setWarehouseReceiveTime(LocalDateTime.now().minusMinutes(20));
        rec6.setWarehouseRemark("内部仓库验货备注");
        rec6.setProductionStartTime(LocalDateTime.now().minusHours(4));
        rec6.setProductionFinishTime(LocalDateTime.now().minusMinutes(10));

        ShopOrderCustomization rec4 = buildCustomizationRow(13L, order4Id,
                ShopOrderCustomizationStatusEnum.COMPLETED.getCode());

        when(shopOrderMapper.selectActiveListByUid(userId)).thenReturn(List.of(order3, order6, order4));
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(rec3, rec6, rec4));

        PageResult<ShopFrontOrderVO> frontPage = shopOrderService.frontPageForUser(userId, new ShopOrderDTO.FrontList());
        assertEquals(3, frontPage.getRows().size());
        assertEquals("定制键帽生产中", frontPage.getRows().get(0).getCustomizationSummaryText());
        assertEquals("键帽已寄回仓库待组装", frontPage.getRows().get(1).getCustomizationSummaryText());
        assertEquals("定制键帽已组装完成", frontPage.getRows().get(2).getCustomizationSummaryText());

        when(shopOrderMapper.selectByOrderNoAndUid(order6No, userId)).thenReturn(order6);
        when(shopOrderMapper.selectByOrderNo(order6No)).thenReturn(order6);
        when(shopOrderCustomizationMapper.selectActiveByOrderId(order6Id)).thenReturn(List.of(rec6));
        when(shopOrderAfterSaleMapper.selectActiveByOrderId(order6Id)).thenReturn(null);

        List<ShopOrderStatusVO> rawTimeline = List.of(
                buildStatusVO(1L, order6Id, ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT,
                        ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_SUBMIT, LocalDateTime.now().minusHours(6)),
                buildStatusVO(2L, order6Id, ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_APPROVE,
                        "客制化图案审核通过，已生成键帽工单[GD202612080012]派发厂家：深圳内部机密键帽厂", LocalDateTime.now().minusHours(5)),
                buildStatusVO(3L, order6Id, ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_KEYCAP_SHIPPED,
                        "定制键帽已由工厂寄回仓库（物流：顺丰速运 SF999888777）", LocalDateTime.now().minusHours(3)),
                buildStatusVO(4L, order6Id, ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REWORK,
                        "仓库验收定制键帽不合格，已退回厂家重做：内部质检色差", LocalDateTime.now().minusHours(2)),
                buildStatusVO(5L, order6Id, ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_COMPLETE,
                        ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_COMPLETE, LocalDateTime.now().minusHours(1))
        );
        when(shopOrderStatusService.list(any(ShopOrderStatusDTO.ListQuery.class)))
                .thenAnswer(inv -> new ArrayList<>(rawTimeline.stream().map(src -> {
                    ShopOrderStatusVO copy = new ShopOrderStatusVO();
                    copy.setId(src.getId());
                    copy.setOid(src.getOid());
                    copy.setChangeType(src.getChangeType());
                    copy.setChangeMessage(src.getChangeMessage());
                    copy.setCreateTime(src.getCreateTime());
                    return copy;
                }).toList()));

        ShopFrontOrderDetailVO frontDetail = shopOrderService.frontDetailForUser(userId, order6No);
        assertEquals("键帽已寄回仓库待组装", frontDetail.getCustomizationSummaryText());
        assertNotNull(frontDetail.getCustomizationList());
        assertEquals(1, frontDetail.getCustomizationList().size());

        ShopOrderCustomizationVO frontCustom = frontDetail.getCustomizationList().get(0);
        assertEquals("DZ202612040012", frontCustom.getCustomNo());
        assertEquals("GD202612080012", frontCustom.getWorkOrderNo());
        assertEquals("键帽已寄回仓库待组装", frontCustom.getStatusText());
        assertEquals("ESC 键图案居中", frontCustom.getCustomRemark());
        assertNotNull(frontCustom.getReturnShipTime());
        assertNotNull(frontCustom.getWarehouseReceiveTime());
        assertNotNull(frontCustom.getProductionFinishTime());

        // All internal fields must be stripped for buyer
        assertNull(frontCustom.getAuditRemark());
        assertNull(frontCustom.getAuditBy());
        assertNull(frontCustom.getAuditByName());
        assertNull(frontCustom.getFactoryName());
        assertNull(frontCustom.getFactoryContact());
        assertNull(frontCustom.getFactoryOrderNo());
        assertNull(frontCustom.getWarehouseReturnAddress());
        assertNull(frontCustom.getReturnExpressCompany());
        assertNull(frontCustom.getReturnTrackingNo());
        assertNull(frontCustom.getWarehouseReceiveBy());
        assertNull(frontCustom.getWarehouseReceiveByName());
        assertNull(frontCustom.getWarehouseRemark());
        assertNull(frontCustom.getFactoryRemark());

        // Buyer timeline must sanitize custom_approve, custom_keycap_shipped, custom_rework
        Map<String, String> frontMessagesByType = frontDetail.getOrderStatusList().stream()
                .collect(java.util.stream.Collectors.toMap(ShopOrderStatusVO::getChangeType, ShopOrderStatusVO::getChangeMessage));
        assertEquals(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_SUBMIT,
                frontMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT));
        assertEquals("客制化图案审核通过，定制键帽已排产",
                frontMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_APPROVE));
        assertEquals("定制键帽已由工厂寄出，发往组装仓库",
                frontMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_KEYCAP_SHIPPED));
        assertEquals("定制键帽质量复核调整中",
                frontMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REWORK));
        assertEquals(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_COMPLETE,
                frontMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_COMPLETE));

        // Admin detail remains unsanitized with full internal fields and admin statusText
        ShopOrderAdminDetailVO adminDetail = shopOrderService.adminDetail(order6No);
        ShopOrderCustomizationVO adminCustom = adminDetail.getCustomizationList().get(0);
        assertEquals("键帽已寄回待签收", adminCustom.getStatusText());
        assertEquals("深圳内部机密键帽厂", adminCustom.getFactoryName());
        assertEquals("张厂长 13800138000", adminCustom.getFactoryContact());
        assertEquals("SF999888777", adminCustom.getReturnTrackingNo());
        assertEquals("内部仓库回寄地址 18 号", adminCustom.getWarehouseReturnAddress());
        assertEquals("内部仓库验货备注", adminCustom.getWarehouseRemark());
        Map<String, String> adminMessagesByType = adminDetail.getOrderStatusList().stream()
                .collect(java.util.stream.Collectors.toMap(ShopOrderStatusVO::getChangeType, ShopOrderStatusVO::getChangeMessage));
        assertTrue(adminMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_APPROVE).contains("深圳内部机密键帽厂"));
        assertTrue(adminMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_KEYCAP_SHIPPED).contains("SF999888777"));
        assertTrue(adminMessagesByType.get(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REWORK).contains("内部质检色差"));
    }

    @Test
    void updateToCancelled_cancelsPendingCustomizations_andDetailEnrichesCanDeliverFlag() {
        Long cancelOrderId = 910L;
        ShopOrder unpaidOrder = new ShopOrder();
        unpaidOrder.setId(cancelOrderId);
        unpaidOrder.setOrderId("ORD_CANCEL_910");
        unpaidOrder.setPaid(0);
        unpaidOrder.setStatus(0);

        when(shopOrderMapper.selectOneById(cancelOrderId)).thenReturn(unpaidOrder);

        ShopOrderDTO.Update cancelDto = new ShopOrderDTO.Update();
        cancelDto.setId(cancelOrderId);
        cancelDto.setStatus(5);

        shopOrderService.update(cancelDto);

        verify(shopOrderCustomizationMapper).cancelPendingByOrderId(cancelOrderId);

        // Admin detail(id) enriches hasCustomization, summaryStatus, and canDeliver=false when status=6 (KEYCAPS_SHIPPED)
        Long shippedKeycapOrderId = 911L;
        ShopOrder paidPendingShip = new ShopOrder();
        paidPendingShip.setId(shippedKeycapOrderId);
        paidPendingShip.setOrderId("ORD_DETAIL_911");
        paidPendingShip.setPaid(1);
        paidPendingShip.setStatus(0);

        when(shopOrderMapper.selectOneById(shippedKeycapOrderId)).thenReturn(paidPendingShip);
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(
                buildCustomizationRow(91L, shippedKeycapOrderId, ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode())
        ));

        ShopOrderVO detailBlocked = shopOrderService.detail(shippedKeycapOrderId);
        assertEquals(Boolean.TRUE, detailBlocked.getHasCustomization());
        assertEquals(ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode(), detailBlocked.getCustomizationSummaryStatus());
        assertEquals("键帽已寄回待签收", detailBlocked.getCustomizationSummaryText());
        assertEquals(Boolean.FALSE, detailBlocked.getCanDeliver());

        // Once status=4 (COMPLETED), detail(id) flips canDeliver to true
        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(List.of(
                buildCustomizationRow(91L, shippedKeycapOrderId, ShopOrderCustomizationStatusEnum.COMPLETED.getCode())
        ));

        ShopOrderVO detailReady = shopOrderService.detail(shippedKeycapOrderId);
        assertEquals(Boolean.TRUE, detailReady.getHasCustomization());
        assertEquals(ShopOrderCustomizationStatusEnum.COMPLETED.getCode(), detailReady.getCustomizationSummaryStatus());
        assertEquals("已签收并组装完成", detailReady.getCustomizationSummaryText());
        assertEquals(Boolean.TRUE, detailReady.getCanDeliver());
    }

    private static ShopOrderStatusVO buildStatusVO(Long id, Long oid, String type, String message, LocalDateTime createTime) {
        ShopOrderStatusVO vo = new ShopOrderStatusVO();
        vo.setId(id);
        vo.setOid(oid);
        vo.setChangeType(type);
        vo.setChangeMessage(message);
        vo.setCreateTime(createTime);
        return vo;
    }

    private static ShopOrderDTO.Create baseCreateDto(String preOrderNo,
                                                      String addressId,
                                                      List<ShopOrderDTO.CustomizationItem> customizations) {
        ShopOrderDTO.Create dto = new ShopOrderDTO.Create();
        dto.setPreOrderNo(preOrderNo);
        dto.setAddressId(addressId);
        dto.setIsUseIntegral(false);
        dto.setCustomizations(customizations);
        return dto;
    }

    private static ShopOrderDTO.CustomizationItem customizationItem(Long cartId, String imageUrl, String remark) {
        ShopOrderDTO.CustomizationItem item = new ShopOrderDTO.CustomizationItem();
        item.setCartId(cartId);
        item.setCustomImageUrl(imageUrl);
        item.setCustomRemark(remark);
        return item;
    }

    private static ShopOrderCustomization buildCustomizationRow(Long id, Long orderId, int status) {
        ShopOrderCustomization row = new ShopOrderCustomization();
        row.setId(id);
        row.setCustomNo("DZ2026120400" + id);
        row.setOrderId(orderId);
        row.setOrderNo("ORD" + orderId);
        row.setCartId(100L + id);
        row.setUid(101L);
        row.setProductId(10L);
        row.setSkuId(20L);
        row.setProductName("KlackCraft 75");
        row.setSkuName("客制化键帽版");
        row.setQuantity(1);
        row.setCustomImageUrl("/oss/custom_keycap/art.png");
        row.setStatus(status);
        row.setIsDel(0);
        row.setVersion(0);
        return row;
    }

    private static ShopOrderVO buildAdminOrderVO(Long id, String orderNo, int paid, int status) {
        ShopOrderVO vo = new ShopOrderVO();
        vo.setId(id);
        vo.setOrderId(orderNo);
        vo.setPaid(paid);
        vo.setStatus(status);
        return vo;
    }
}
