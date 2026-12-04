package com.sz.admin.shop_system.service.impl;

import cn.dev33.satoken.annotation.SaCheckLogin;
import cn.dev33.satoken.annotation.SaCheckPermission;
import com.sz.admin.shop_system.constants.ShopOrderStatusConstant;
import com.sz.admin.shop_system.controller.client.ClientOrderCustomizationController;
import com.sz.admin.shop_system.controller.server.ServerOrderCustomizationController;
import com.sz.admin.shop_system.enums.ShopOrderCustomizationStatusEnum;
import com.sz.admin.shop_system.mapper.ShopOrderCustomizationMapper;
import com.sz.admin.shop_system.mapper.ShopOrderMapper;
import com.sz.admin.shop_system.pojo.dto.ShopOrderCustomizationDTO;
import com.sz.admin.shop_system.pojo.po.ShopOrder;
import com.sz.admin.shop_system.pojo.po.ShopOrderCustomization;
import com.sz.admin.shop_system.pojo.po.ShopOrderStatus;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO;
import com.sz.admin.shop_system.pojo.vo.ShopOrderCustomizationVO.OrderCustomizationSummary;
import com.sz.admin.shop_system.service.ShopOrderCustomizationService;
import com.sz.admin.shop_system.service.ShopOrderStatusService;
import com.sz.admin.system.service.SysFileService;
import com.sz.core.common.annotation.DebounceIgnore;
import com.sz.core.common.entity.ApiResult;
import com.sz.core.common.entity.BaseUserInfo;
import com.sz.core.common.entity.LoginUser;
import com.sz.core.common.entity.PageResult;
import com.sz.core.common.entity.UploadResult;
import com.sz.core.common.exception.common.BusinessException;
import com.sz.security.core.util.LoginUtils;
import com.sz.security.util.StpUserUtil;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;

import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class ShopOrderCustomizationServiceImplTest {

    @Mock
    private ShopOrderCustomizationMapper shopOrderCustomizationMapper;
    @Mock
    private ShopOrderMapper shopOrderMapper;
    @Mock
    private ShopOrderStatusService shopOrderStatusService;
    @Mock
    private SysFileService sysFileService;

    private ShopOrderCustomizationServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new ShopOrderCustomizationServiceImpl(
                shopOrderCustomizationMapper,
                shopOrderMapper,
                shopOrderStatusService,
                sysFileService
        );
        ReflectionTestUtils.setField(service, "mapper", shopOrderCustomizationMapper);
    }

    @Test
    void uploadImage_rejectsInvalidFileTypesAndOversize() {
        MockMultipartFile emptyFile = new MockMultipartFile(
                "file", "empty.png", "image/png", new byte[0]);
        assertThrows(BusinessException.class, () -> service.uploadImage(null));
        assertThrows(BusinessException.class, () -> service.uploadImage(emptyFile));

        byte[] oversized = new byte[10 * 1024 * 1024 + 1];
        MockMultipartFile tooLargeFile = new MockMultipartFile(
                "file", "large.png", "image/png", oversized);
        assertThrows(BusinessException.class, () -> service.uploadImage(tooLargeFile));

        MockMultipartFile svgFile = new MockMultipartFile(
                "file", "vector.svg", "image/svg+xml", "<svg></svg>".getBytes(StandardCharsets.UTF_8));
        assertThrows(BusinessException.class, () -> service.uploadImage(svgFile));

        MockMultipartFile spoofedMimeFile = new MockMultipartFile(
                "file", "bad.png", "image/svg+xml", "<svg></svg>".getBytes(StandardCharsets.UTF_8));
        assertThrows(BusinessException.class, () -> service.uploadImage(spoofedMimeFile));

        verify(sysFileService, never()).uploadFile(any(), any());

        MockMultipartFile validPng = new MockMultipartFile(
                "file", "keycap.png", "image/png", new byte[]{1, 2, 3, 4});
        UploadResult expected = UploadResult.builder()
                .url("/oss/custom_keycap/keycap.png")
                .filename("keycap.png")
                .build();
        when(sysFileService.uploadFile(validPng, "custom_keycap")).thenReturn(expected);

        UploadResult actual = service.uploadImage(validPng);
        assertEquals(expected, actual);
        verify(sysFileService).uploadFile(validPng, "custom_keycap");
    }

    @Test
    void validateImageUrlAndRemark() {
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark(null, null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("   ", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("javascript:alert(1)", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("data:image/png;base64,abc", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("file:///etc/passwd", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("//evil.com/a.png", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("/\\evil.com/a.png", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("/", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("https://", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("https://cdn.example.com/a b.png", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("https://cdn.example.com/a\nb.png", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("https://cdn.example.com/a\u007fb.png", null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("https://cdn/" + "a".repeat(505), null));
        assertThrows(BusinessException.class, () -> service.validateImageUrlAndRemark("https://cdn/a.png", "r".repeat(501)));

        assertDoesNotThrow(() -> service.validateImageUrlAndRemark("https://cdn/a.png", "键位居中印制"));
        assertDoesNotThrow(() -> service.validateImageUrlAndRemark("/oss/a.png", "r".repeat(500)));
        assertDoesNotThrow(() -> service.validateImageUrlAndRemark("http://localhost:9000/bucket/a.webp", null));
    }

    @Test
    void approve_reject_complete_stateTransitions() {
        LoginUser adminUser = buildAdminUser(99L, "审核员小李");
        try (MockedStatic<LoginUtils> loginUtilsMock = mockStatic(LoginUtils.class)) {
            loginUtilsMock.when(LoginUtils::getLoginUser).thenReturn(adminUser);

            // Approve: requires non-blank factoryName and status == 1
            ShopOrderCustomizationDTO.Approve blankFactory = new ShopOrderCustomizationDTO.Approve();
            blankFactory.setFactoryName("   ");
            assertThrows(BusinessException.class, () -> service.approve(1L, blankFactory));

            for (int invalidStatus : List.of(0, 2, 3, 4, 5)) {
                ShopOrderCustomization wrongState = buildRecord(1L, 100L, 10L, invalidStatus, 0);
                when(shopOrderCustomizationMapper.selectActiveById(1L)).thenReturn(wrongState);
                ShopOrderCustomizationDTO.Approve validApprove = new ShopOrderCustomizationDTO.Approve();
                validApprove.setFactoryName("深圳键帽工坊");
                assertThrows(BusinessException.class, () -> service.approve(1L, validApprove));
            }

            // Approve 1 -> 3 success
            ShopOrderCustomization pendingAudit = buildRecord(1L, 100L, 10L,
                    ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 1);
            ShopOrder paidOrder = buildOrder(100L, "ORDER100", 10L, 1, 0);
            when(shopOrderCustomizationMapper.selectActiveById(1L)).thenReturn(pendingAudit);
            when(shopOrderMapper.selectOneById(100L)).thenReturn(paidOrder);
            when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(1), eq(1))).thenReturn(1);

            ShopOrderCustomizationDTO.Approve approveDto = new ShopOrderCustomizationDTO.Approve();
            approveDto.setFactoryName(" 深圳键帽工坊 ");
            approveDto.setFactoryOrderNo("FAC-20261204");
            approveDto.setAuditRemark("清晰度合格");
            approveDto.setFactoryRemark("热升华五面印刷");
            service.approve(1L, approveDto);

            ArgumentCaptor<ShopOrderCustomization> approveCaptor = ArgumentCaptor.forClass(ShopOrderCustomization.class);
            verify(shopOrderCustomizationMapper).updateByIdAndVersion(approveCaptor.capture(), eq(1), eq(1));
            ShopOrderCustomization approvedUpdate = approveCaptor.getValue();
            assertEquals(ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode(), approvedUpdate.getStatus());
            assertEquals("深圳键帽工坊", approvedUpdate.getFactoryName());
            assertEquals("FAC-20261204", approvedUpdate.getFactoryOrderNo());
            assertEquals("清晰度合格", approvedUpdate.getAuditRemark());
            assertEquals("热升华五面印刷", approvedUpdate.getFactoryRemark());
            assertEquals(99L, approvedUpdate.getAuditBy());
            assertEquals("审核员小李", approvedUpdate.getAuditByName());
            assertNotNull(approvedUpdate.getAuditTime());
            assertNotNull(approvedUpdate.getProductionStartTime());

            // Reject: requires non-blank rejectReason and status == 1
            ShopOrderCustomizationDTO.Reject blankReason = new ShopOrderCustomizationDTO.Reject();
            blankReason.setRejectReason(" ");
            assertThrows(BusinessException.class, () -> service.reject(2L, blankReason));

            ShopOrderCustomization pendingForReject = buildRecord(2L, 101L, 10L,
                    ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 2);
            when(shopOrderCustomizationMapper.selectActiveById(2L)).thenReturn(pendingForReject);
            when(shopOrderMapper.selectOneById(101L)).thenReturn(buildOrder(101L, "ORDER101", 10L, 1, 0));
            when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(2), eq(1))).thenReturn(1);

            ShopOrderCustomizationDTO.Reject rejectDto = new ShopOrderCustomizationDTO.Reject();
            rejectDto.setRejectReason("图片分辨率过低，请上传高清原图");
            rejectDto.setAuditRemark("需重新提交");
            service.reject(2L, rejectDto);

            ArgumentCaptor<ShopOrderCustomization> rejectCaptor = ArgumentCaptor.forClass(ShopOrderCustomization.class);
            verify(shopOrderCustomizationMapper).updateByIdAndVersion(rejectCaptor.capture(), eq(2), eq(1));
            assertEquals(ShopOrderCustomizationStatusEnum.REJECTED.getCode(), rejectCaptor.getValue().getStatus());
            assertEquals("图片分辨率过低，请上传高清原图", rejectCaptor.getValue().getRejectReason());
            assertEquals(99L, rejectCaptor.getValue().getAuditBy());

            // Complete: 3 -> 4 records finish time, invalid source status throws
            ShopOrderCustomization wrongComplete = buildRecord(3L, 102L, 10L,
                    ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 0);
            when(shopOrderCustomizationMapper.selectActiveById(3L)).thenReturn(wrongComplete);
            assertThrows(BusinessException.class, () -> service.complete(3L, new ShopOrderCustomizationDTO.Complete()));

            ShopOrderCustomization inProduction = buildRecord(4L, 103L, 10L,
                    ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode(), 3);
            inProduction.setFactoryName("深圳键帽工坊");
            when(shopOrderCustomizationMapper.selectActiveById(4L)).thenReturn(inProduction);
            when(shopOrderMapper.selectOneById(103L)).thenReturn(buildOrder(103L, "ORDER103", 10L, 1, 0));
            when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(3), eq(3))).thenReturn(1);

            ShopOrderCustomizationDTO.Complete completeDto = new ShopOrderCustomizationDTO.Complete();
            completeDto.setFactoryRemark("质检通过已入库");
            service.complete(4L, completeDto);

            ArgumentCaptor<ShopOrderCustomization> completeCaptor = ArgumentCaptor.forClass(ShopOrderCustomization.class);
            verify(shopOrderCustomizationMapper).updateByIdAndVersion(completeCaptor.capture(), eq(3), eq(3));
            assertEquals(ShopOrderCustomizationStatusEnum.COMPLETED.getCode(), completeCaptor.getValue().getStatus());
            assertEquals("质检通过已入库", completeCaptor.getValue().getFactoryRemark());
            assertNotNull(completeCaptor.getValue().getProductionFinishTime());

            ArgumentCaptor<ShopOrderStatus> logCaptor = ArgumentCaptor.forClass(ShopOrderStatus.class);
            verify(shopOrderStatusService, times(3)).save(logCaptor.capture());
            List<ShopOrderStatus> logs = logCaptor.getAllValues();
            assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_APPROVE, logs.get(0).getChangeType());
            assertTrue(logs.get(0).getChangeMessage().contains("深圳键帽工坊"));
            assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REJECT, logs.get(1).getChangeType());
            assertTrue(logs.get(1).getChangeMessage().contains("图片分辨率过低"));
            assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_COMPLETE, logs.get(2).getChangeType());
        }
    }

    @Test
    void concurrentVersionMismatch_throwsOptimisticLockError() {
        LoginUser adminUser = buildAdminUser(99L, "审核员小李");
        try (MockedStatic<LoginUtils> loginUtilsMock = mockStatic(LoginUtils.class)) {
            loginUtilsMock.when(LoginUtils::getLoginUser).thenReturn(adminUser);

            // 1. approve conflict
            ShopOrderCustomization pendingApprove = buildRecord(10L, 200L, 10L,
                    ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 4);
            ShopOrder order = buildOrder(200L, "ORDER200", 10L, 1, 0);
            when(shopOrderCustomizationMapper.selectActiveById(10L)).thenReturn(pendingApprove);
            when(shopOrderMapper.selectOneById(200L)).thenReturn(order);
            when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(4), eq(1))).thenReturn(0);

            ShopOrderCustomizationDTO.Approve approveDto = new ShopOrderCustomizationDTO.Approve();
            approveDto.setFactoryName("东莞工坊");
            assertThrows(BusinessException.class, () -> service.approve(10L, approveDto));

            // 2. reject conflict
            ShopOrderCustomization pendingReject = buildRecord(11L, 201L, 10L,
                    ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 5);
            when(shopOrderCustomizationMapper.selectActiveById(11L)).thenReturn(pendingReject);
            when(shopOrderMapper.selectOneById(201L)).thenReturn(buildOrder(201L, "ORDER201", 10L, 1, 0));
            when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(5), eq(1))).thenReturn(0);

            ShopOrderCustomizationDTO.Reject rejectDto = new ShopOrderCustomizationDTO.Reject();
            rejectDto.setRejectReason("图档模糊");
            assertThrows(BusinessException.class, () -> service.reject(11L, rejectDto));

            // 3. reupload conflict
            ShopOrderCustomization rejected = buildRecord(12L, 202L, 88L,
                    ShopOrderCustomizationStatusEnum.REJECTED.getCode(), 6);
            ShopOrder paidOrder = buildOrder(202L, "ORDER202", 88L, 1, 0);
            when(shopOrderCustomizationMapper.selectActiveByIdAndUid(12L, 88L)).thenReturn(rejected);
            when(shopOrderMapper.selectOneById(202L)).thenReturn(paidOrder);
            when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(6), eq(2))).thenReturn(0);

            ShopOrderCustomizationDTO.Reupload reuploadDto = new ShopOrderCustomizationDTO.Reupload();
            reuploadDto.setCustomImageUrl("/oss/custom_keycap/new.png");
            assertThrows(BusinessException.class, () -> service.reupload(12L, 88L, reuploadDto));

            verify(shopOrderStatusService, never()).save(any());
        }
    }

    @Test
    void reupload_blocksForeignUserAndWrongStatus() {
        ShopOrderCustomizationDTO.Reupload dto = new ShopOrderCustomizationDTO.Reupload();
        dto.setCustomImageUrl("https://cdn.example.com/custom/new.png");
        dto.setCustomRemark("换成高对比配色");

        // Foreign user (mapper returns null for uid=999)
        when(shopOrderCustomizationMapper.selectActiveByIdAndUid(20L, 999L)).thenReturn(null);
        assertThrows(BusinessException.class, () -> service.reupload(20L, 999L, dto));

        // Wrong customization status (status != 2)
        ShopOrderCustomization pendingAudit = buildRecord(20L, 300L, 88L,
                ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 1);
        when(shopOrderCustomizationMapper.selectActiveByIdAndUid(20L, 88L)).thenReturn(pendingAudit);
        assertThrows(BusinessException.class, () -> service.reupload(20L, 88L, dto));

        // Wrong order state (unpaid or shipped)
        ShopOrderCustomization rejectedRecord = buildRecord(20L, 300L, 88L,
                ShopOrderCustomizationStatusEnum.REJECTED.getCode(), 2);
        rejectedRecord.setRejectReason("之前构图偏左");
        when(shopOrderCustomizationMapper.selectActiveByIdAndUid(20L, 88L)).thenReturn(rejectedRecord);

        when(shopOrderMapper.selectOneById(300L)).thenReturn(buildOrder(300L, "ORDER300", 88L, 0, 0));
        assertThrows(BusinessException.class, () -> service.reupload(20L, 88L, dto));

        when(shopOrderMapper.selectOneById(300L)).thenReturn(buildOrder(300L, "ORDER300", 88L, 1, 1));
        assertThrows(BusinessException.class, () -> service.reupload(20L, 88L, dto));

        // Valid owner + status == 2 + order.paid == 1 && order.status == 0
        when(shopOrderMapper.selectOneById(300L)).thenReturn(buildOrder(300L, "ORDER300", 88L, 1, 0));
        when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(2), eq(2))).thenReturn(1);

        service.reupload(20L, 88L, dto);

        ArgumentCaptor<ShopOrderCustomization> captor = ArgumentCaptor.forClass(ShopOrderCustomization.class);
        verify(shopOrderCustomizationMapper).updateByIdAndVersion(captor.capture(), eq(2), eq(2));
        ShopOrderCustomization updated = captor.getValue();
        assertEquals(ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), updated.getStatus());
        assertEquals("https://cdn.example.com/custom/new.png", updated.getCustomImageUrl());
        assertEquals("换成高对比配色", updated.getCustomRemark());
        assertNull(updated.getRejectReason());

        ArgumentCaptor<ShopOrderStatus> statusCaptor = ArgumentCaptor.forClass(ShopOrderStatus.class);
        verify(shopOrderStatusService).save(statusCaptor.capture());
        assertEquals(300L, statusCaptor.getValue().getOid());
        assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REUPLOAD, statusCaptor.getValue().getChangeType());
        assertEquals(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_REUPLOAD, statusCaptor.getValue().getChangeMessage());
    }

    @Test
    void summarizeByOrderIds_priorityOrder() {
        List<ShopOrderCustomization> rows = List.of(
                // Order 1: [4, 2] -> 2 (REJECTED highest priority)
                buildRecord(1L, 1L, 10L, 4, 0),
                buildRecord(2L, 1L, 10L, 2, 0),
                // Order 2: [4, 0, 1, 3] -> 0 (PENDING_PAYMENT > 1 > 3 > 4)
                buildRecord(3L, 2L, 10L, 4, 0),
                buildRecord(4L, 2L, 10L, 0, 0),
                buildRecord(5L, 2L, 10L, 1, 0),
                buildRecord(6L, 2L, 10L, 3, 0),
                // Order 3: [4, 1, 3] -> 1 (PENDING_AUDIT > 3 > 4)
                buildRecord(7L, 3L, 10L, 4, 0),
                buildRecord(8L, 3L, 10L, 1, 0),
                buildRecord(9L, 3L, 10L, 3, 0),
                // Order 4: [4, 3] -> 3 (IN_PRODUCTION > 4)
                buildRecord(10L, 4L, 10L, 4, 0),
                buildRecord(11L, 4L, 10L, 3, 0),
                // Order 5: [4, 4] -> 4, allCompleted == true
                buildRecord(12L, 5L, 10L, 4, 0),
                buildRecord(13L, 5L, 10L, 4, 0),
                // Order 6: [5] -> 5, allCompleted == false
                buildRecord(14L, 6L, 10L, 5, 0)
        );
        // Order 7: no rows -> hasCustomization == false

        when(shopOrderCustomizationMapper.selectActiveByOrderIds(any())).thenReturn(rows);

        Map<Long, OrderCustomizationSummary> summaryMap = service.summarizeByOrderIds(
                List.of(1L, 2L, 3L, 4L, 5L, 6L, 7L));

        assertEquals(2, summaryMap.get(1L).getSummaryStatus());
        assertTrue(summaryMap.get(1L).getHasCustomization());
        assertFalse(summaryMap.get(1L).getAllCompleted());

        assertEquals(0, summaryMap.get(2L).getSummaryStatus());
        assertFalse(summaryMap.get(2L).getAllCompleted());

        assertEquals(1, summaryMap.get(3L).getSummaryStatus());
        assertFalse(summaryMap.get(3L).getAllCompleted());

        assertEquals(3, summaryMap.get(4L).getSummaryStatus());
        assertFalse(summaryMap.get(4L).getAllCompleted());

        assertEquals(4, summaryMap.get(5L).getSummaryStatus());
        assertTrue(summaryMap.get(5L).getHasCustomization());
        assertTrue(summaryMap.get(5L).getAllCompleted());
        assertEquals("制作完成", summaryMap.get(5L).getSummaryText());

        assertEquals(5, summaryMap.get(6L).getSummaryStatus());
        assertTrue(summaryMap.get(6L).getHasCustomization());
        assertFalse(summaryMap.get(6L).getAllCompleted());

        assertFalse(summaryMap.get(7L).getHasCustomization());
        assertNull(summaryMap.get(7L).getSummaryStatus());
        assertFalse(summaryMap.get(7L).getAllCompleted());
    }

    @Test
    void createPendingRecords_activate_cancel_and_listByOrderId() {
        ShopOrder order = buildOrder(500L, "ORDER500", 77L, 0, 0);
        ShopOrderCustomization item = new ShopOrderCustomization();
        item.setCartId(301L);
        item.setProductId(11L);
        item.setSkuId(21L);
        item.setProductName("Klack75");
        item.setSkuName("客制化白");
        item.setQuantity(2);
        item.setCustomImageUrl("/oss/custom_keycap/p1.png");
        item.setCustomRemark("ESC 红色");

        when(shopOrderCustomizationMapper.insert(any(ShopOrderCustomization.class))).thenReturn(1);
        service.createPendingRecords(order, List.of(item));

        ArgumentCaptor<ShopOrderCustomization> insertCaptor = ArgumentCaptor.forClass(ShopOrderCustomization.class);
        verify(shopOrderCustomizationMapper).insert(insertCaptor.capture());
        ShopOrderCustomization inserted = insertCaptor.getValue();
        assertNotNull(inserted.getCustomNo());
        assertTrue(inserted.getCustomNo().startsWith("DZ"));
        assertEquals(500L, inserted.getOrderId());
        assertEquals("ORDER500", inserted.getOrderNo());
        assertEquals(77L, inserted.getUid());
        assertEquals(0, inserted.getStatus());
        assertEquals(0, inserted.getIsDel());
        assertEquals(0, inserted.getVersion());

        ArgumentCaptor<ShopOrderStatus> submitLogCaptor = ArgumentCaptor.forClass(ShopOrderStatus.class);
        verify(shopOrderStatusService).save(submitLogCaptor.capture());
        assertEquals(ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT, submitLogCaptor.getValue().getChangeType());

        service.activateByOrderId(500L);
        verify(shopOrderCustomizationMapper).activateByOrderId(500L);

        service.cancelPendingByOrderId(500L);
        verify(shopOrderCustomizationMapper).cancelPendingByOrderId(500L);

        inserted.setId(888L);
        inserted.setStatus(1);
        inserted.setCreateTime(LocalDateTime.now());
        when(shopOrderCustomizationMapper.selectActiveByOrderId(500L)).thenReturn(List.of(inserted));

        List<ShopOrderCustomizationVO> list = service.listByOrderId(500L);
        assertEquals(1, list.size());
        assertEquals("待审核确认", list.get(0).getStatusText());
        assertEquals(888L, list.get(0).getId());
    }

    @Test
    void uploadImage_acceptsJpgJpegWebpAndRejectsMissingExtOrNullMime() {
        MockMultipartFile noExt = new MockMultipartFile("file", "keycap", "image/png", new byte[]{1});
        assertThrows(BusinessException.class, () -> service.uploadImage(noExt));

        MockMultipartFile nullMime = new MockMultipartFile("file", "keycap.png", null, new byte[]{1});
        assertThrows(BusinessException.class, () -> service.uploadImage(nullMime));

        MockMultipartFile htmlMime = new MockMultipartFile("file", "keycap.png", "text/html", new byte[]{1});
        assertThrows(BusinessException.class, () -> service.uploadImage(htmlMime));

        MockMultipartFile jpgFile = new MockMultipartFile("file", "COVER.JPG", "image/jpeg; charset=utf-8", new byte[]{1, 2});
        MockMultipartFile jpegFile = new MockMultipartFile("file", "cover.jpeg", "image/jpeg", new byte[]{1, 2});
        MockMultipartFile webpFile = new MockMultipartFile("file", "cover.webp", "image/webp", new byte[]{1, 2});

        when(sysFileService.uploadFile(any(), eq("custom_keycap")))
                .thenReturn(UploadResult.builder().url("/oss/custom_keycap/ok.jpg").build());

        assertNotNull(service.uploadImage(jpgFile));
        assertNotNull(service.uploadImage(jpegFile));
        assertNotNull(service.uploadImage(webpFile));
        verify(sysFileService, times(3)).uploadFile(any(), eq("custom_keycap"));
    }

    @Test
    void updateFactory_completeConflict_detail_page_and_summarizeOrder() {
        // updateFactory requires status == 3 and non-blank factoryName
        ShopOrderCustomization pendingAudit = buildRecord(30L, 600L, 12L, 1, 0);
        when(shopOrderCustomizationMapper.selectActiveById(30L)).thenReturn(pendingAudit);
        ShopOrderCustomizationDTO.UpdateFactory ufDto = new ShopOrderCustomizationDTO.UpdateFactory();
        ufDto.setFactoryName("苏州精密代工");
        ufDto.setFactoryOrderNo("SZ-888");
        ufDto.setFactoryRemark("打样中");
        assertThrows(BusinessException.class, () -> service.updateFactory(30L, ufDto));

        ShopOrderCustomization inProd = buildRecord(31L, 601L, 12L, 3, 2);
        ShopOrder order = buildOrder(601L, "ORDER601", 12L, 1, 0);
        order.setRealName("王五");
        order.setUserPhone("13900001111");
        order.setUserAddress("上海市浦东新区");
        order.setPayTime(LocalDateTime.now());
        when(shopOrderCustomizationMapper.selectActiveById(31L)).thenReturn(inProd);
        when(shopOrderMapper.selectOneById(601L)).thenReturn(order);
        when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(2), eq(3))).thenReturn(1);
        service.updateFactory(31L, ufDto);

        ArgumentCaptor<ShopOrderCustomization> ufCaptor = ArgumentCaptor.forClass(ShopOrderCustomization.class);
        verify(shopOrderCustomizationMapper).updateByIdAndVersion(ufCaptor.capture(), eq(2), eq(3));
        assertEquals("苏州精密代工", ufCaptor.getValue().getFactoryName());
        assertEquals("SZ-888", ufCaptor.getValue().getFactoryOrderNo());
        assertEquals("打样中", ufCaptor.getValue().getFactoryRemark());

        // complete optimistic lock failure writes no status log
        when(shopOrderCustomizationMapper.updateByIdAndVersion(any(), eq(2), eq(3))).thenReturn(0);
        assertThrows(BusinessException.class, () -> service.complete(31L, null));
        verify(shopOrderStatusService, never()).save(any());

        // detail enriches order fields and statusText
        ShopOrderCustomizationVO detail = service.detail(31L);
        assertEquals("厂家定制中", detail.getStatusText());
        assertEquals("王五", detail.getRealName());
        assertEquals(1, detail.getPaid());
        assertEquals(0, detail.getOrderStatus());

        // page fills statusText
        ShopOrderCustomizationVO pageRow = new ShopOrderCustomizationVO();
        pageRow.setId(31L);
        pageRow.setStatus(3);
        when(shopOrderCustomizationMapper.selectAdminPageList(any())).thenReturn(List.of(pageRow));
        ShopOrderCustomizationDTO.ListQuery query = new ShopOrderCustomizationDTO.ListQuery();
        query.setKeyword(" ORDER601 ");
        PageResult<ShopOrderCustomizationVO> pageResult = service.page(query);
        assertEquals(1, pageResult.getRows().size());
        assertEquals("厂家定制中", pageResult.getRows().get(0).getStatusText());
        assertEquals("ORDER601", query.getKeyword());

        // summarizeOrder
        when(shopOrderCustomizationMapper.selectActiveByOrderId(999L)).thenReturn(List.of());
        OrderCustomizationSummary emptySummary = service.summarizeOrder(999L);
        assertFalse(emptySummary.getHasCustomization());
        assertFalse(emptySummary.getAllCompleted());

        when(shopOrderCustomizationMapper.selectActiveByOrderId(601L)).thenReturn(
                List.of(buildRecord(31L, 601L, 12L, 4, 3)));
        OrderCustomizationSummary completedSummary = service.summarizeOrder(601L);
        assertTrue(completedSummary.getHasCustomization());
        assertTrue(completedSummary.getAllCompleted());
        assertEquals(4, completedSummary.getSummaryStatus());
    }

    @Test
    void reject_updateFactory_complete_requirePaidUnshippedParentOrder() {
        ShopOrderCustomization pendingAudit = buildRecord(40L, 700L, 15L,
                ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), 1);
        ShopOrderCustomization inProd = buildRecord(41L, 701L, 15L,
                ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode(), 2);

        ShopOrderCustomizationDTO.Reject rejectDto = new ShopOrderCustomizationDTO.Reject();
        rejectDto.setRejectReason("分辨率过低");

        ShopOrderCustomizationDTO.UpdateFactory ufDto = new ShopOrderCustomizationDTO.UpdateFactory();
        ufDto.setFactoryName("深圳键帽工坊");

        ShopOrderCustomizationDTO.Complete completeDto = new ShopOrderCustomizationDTO.Complete();
        completeDto.setFactoryRemark("已完成");

        when(shopOrderCustomizationMapper.selectActiveById(40L)).thenReturn(pendingAudit);
        when(shopOrderCustomizationMapper.selectActiveById(41L)).thenReturn(inProd);

        List<ShopOrder> invalidParentOrders = java.util.Arrays.asList(
                null,
                buildOrder(700L, "ORDER700", 15L, 1, 5), // cancelled
                buildOrder(700L, "ORDER700", 15L, 1, 1), // delivered
                buildOrder(700L, "ORDER700", 15L, 0, 0), // unpaid
                buildOrder(700L, "ORDER700", 15L, 1, 0).setIsDel(1) // soft deleted
        );

        for (ShopOrder invalidOrder : invalidParentOrders) {
            when(shopOrderMapper.selectOneById(700L)).thenReturn(invalidOrder);
            assertThrows(BusinessException.class, () -> service.reject(40L, rejectDto));

            when(shopOrderMapper.selectOneById(701L)).thenReturn(invalidOrder);
            assertThrows(BusinessException.class, () -> service.updateFactory(41L, ufDto));
            assertThrows(BusinessException.class, () -> service.complete(41L, completeDto));
        }

        verify(shopOrderCustomizationMapper, never()).updateByIdAndVersion(any(), any(), any());
        verify(shopOrderStatusService, never()).save(any());
    }

    @Test
    void controllers_enforceAuthPermissionsAndDelegate() throws NoSuchMethodException {
        // Client controller annotations & delegation
        Method uploadMethod = ClientOrderCustomizationController.class.getDeclaredMethod("upload", org.springframework.web.multipart.MultipartFile.class);
        assertTrue(uploadMethod.isAnnotationPresent(DebounceIgnore.class));
        assertEquals("shop_user", uploadMethod.getAnnotation(SaCheckLogin.class).type());
        assertTrue(uploadMethod.isAnnotationPresent(PostMapping.class));

        Method reuploadMethod = ClientOrderCustomizationController.class.getDeclaredMethod(
                "reupload", Long.class, ShopOrderCustomizationDTO.Reupload.class);
        assertEquals("shop_user", reuploadMethod.getAnnotation(SaCheckLogin.class).type());
        assertTrue(reuploadMethod.isAnnotationPresent(PostMapping.class));

        ShopOrderCustomizationService mockService = mock(ShopOrderCustomizationService.class);
        ClientOrderCustomizationController clientController = new ClientOrderCustomizationController(mockService);
        MockMultipartFile file = new MockMultipartFile("file", "a.png", "image/png", new byte[]{1});
        UploadResult uploadResult = UploadResult.builder().url("/oss/a.png").build();
        when(mockService.uploadImage(file)).thenReturn(uploadResult);
        ApiResult<UploadResult> uploadResp = clientController.upload(file);
        assertEquals("/oss/a.png", uploadResp.getData().getUrl());

        ShopOrderCustomizationDTO.Reupload reuploadDto = new ShopOrderCustomizationDTO.Reupload();
        reuploadDto.setCustomImageUrl("/oss/b.png");
        try (MockedStatic<StpUserUtil> stpMock = mockStatic(StpUserUtil.class)) {
            stpMock.when(StpUserUtil::getLoginIdAsLong).thenReturn(2026L);
            clientController.reupload(55L, reuploadDto);
            verify(mockService).reupload(55L, 2026L, reuploadDto);
        }

        // Server controller permissions & HTTP mappings
        assertArrayEquals(new String[]{"shop.order.customization.query_table"},
                ServerOrderCustomizationController.class
                        .getDeclaredMethod("page", ShopOrderCustomizationDTO.ListQuery.class)
                        .getAnnotation(SaCheckPermission.class).value());
        assertTrue(ServerOrderCustomizationController.class
                .getDeclaredMethod("page", ShopOrderCustomizationDTO.ListQuery.class)
                .isAnnotationPresent(GetMapping.class));

        assertArrayEquals(new String[]{"shop.order.customization.query_table"},
                ServerOrderCustomizationController.class
                        .getDeclaredMethod("detail", Long.class)
                        .getAnnotation(SaCheckPermission.class).value());
        assertTrue(ServerOrderCustomizationController.class
                .getDeclaredMethod("detail", Long.class)
                .isAnnotationPresent(GetMapping.class));

        assertArrayEquals(new String[]{"shop.order.customization.audit"},
                ServerOrderCustomizationController.class
                        .getDeclaredMethod("approve", Long.class, ShopOrderCustomizationDTO.Approve.class)
                        .getAnnotation(SaCheckPermission.class).value());
        assertTrue(ServerOrderCustomizationController.class
                .getDeclaredMethod("approve", Long.class, ShopOrderCustomizationDTO.Approve.class)
                .isAnnotationPresent(PostMapping.class));

        assertArrayEquals(new String[]{"shop.order.customization.audit"},
                ServerOrderCustomizationController.class
                        .getDeclaredMethod("reject", Long.class, ShopOrderCustomizationDTO.Reject.class)
                        .getAnnotation(SaCheckPermission.class).value());
        assertTrue(ServerOrderCustomizationController.class
                .getDeclaredMethod("reject", Long.class, ShopOrderCustomizationDTO.Reject.class)
                .isAnnotationPresent(PostMapping.class));

        assertArrayEquals(new String[]{"shop.order.customization.production"},
                ServerOrderCustomizationController.class
                        .getDeclaredMethod("updateFactory", Long.class, ShopOrderCustomizationDTO.UpdateFactory.class)
                        .getAnnotation(SaCheckPermission.class).value());
        assertTrue(ServerOrderCustomizationController.class
                .getDeclaredMethod("updateFactory", Long.class, ShopOrderCustomizationDTO.UpdateFactory.class)
                .isAnnotationPresent(PutMapping.class));

        assertArrayEquals(new String[]{"shop.order.customization.production"},
                ServerOrderCustomizationController.class
                        .getDeclaredMethod("complete", Long.class, ShopOrderCustomizationDTO.Complete.class)
                        .getAnnotation(SaCheckPermission.class).value());
        assertTrue(ServerOrderCustomizationController.class
                .getDeclaredMethod("complete", Long.class, ShopOrderCustomizationDTO.Complete.class)
                .isAnnotationPresent(PostMapping.class));
    }

    private LoginUser buildAdminUser(Long id, String nickname) {
        BaseUserInfo userInfo = new BaseUserInfo();
        userInfo.setId(id);
        userInfo.setUsername("admin_" + id);
        userInfo.setNickname(nickname);
        LoginUser loginUser = new LoginUser();
        loginUser.setUserInfo(userInfo);
        return loginUser;
    }

    private ShopOrderCustomization buildRecord(Long id, Long orderId, Long uid, int status, int version) {
        ShopOrderCustomization record = new ShopOrderCustomization();
        record.setId(id);
        record.setCustomNo("DZ20261204000" + id);
        record.setOrderId(orderId);
        record.setOrderNo("ORDER" + orderId);
        record.setCartId(1000L + id);
        record.setUid(uid);
        record.setProductId(10L);
        record.setSkuId(20L);
        record.setProductName("KlackCraft 75");
        record.setSkuName("客制化键帽版");
        record.setQuantity(1);
        record.setCustomImageUrl("/oss/custom_keycap/sample.png");
        record.setStatus(status);
        record.setIsDel(0);
        record.setVersion(version);
        return record;
    }

    private ShopOrder buildOrder(Long id, String orderNo, Long uid, int paid, int status) {
        ShopOrder order = new ShopOrder();
        order.setId(id);
        order.setOrderId(orderNo);
        order.setUid(uid);
        order.setPaid(paid);
        order.setStatus(status);
        order.setIsDel(0);
        return order;
    }
}
