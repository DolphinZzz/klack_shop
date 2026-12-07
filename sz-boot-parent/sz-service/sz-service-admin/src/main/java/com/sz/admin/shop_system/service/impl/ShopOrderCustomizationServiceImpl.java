package com.sz.admin.shop_system.service.impl;

import cn.dev33.satoken.exception.SaTokenException;
import com.github.pagehelper.PageHelper;
import com.mybatisflex.spring.service.impl.ServiceImpl;
import com.sz.admin.shop_system.constants.ShopOrderStatusConstant;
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
import com.sz.admin.shop_system.util.SerialNumberGenerator;
import com.sz.admin.system.service.SysFileService;
import com.sz.core.common.entity.BaseUserInfo;
import com.sz.core.common.entity.LoginUser;
import com.sz.core.common.entity.PageResult;
import com.sz.core.common.entity.UploadResult;
import com.sz.core.common.enums.CommonResponseEnum;
import com.sz.core.util.PageUtils;
import com.sz.security.core.util.LoginUtils;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

import java.net.URI;
import java.time.LocalDateTime;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.stream.Collectors;

/**
 * 订单键帽定制履约 服务实现类
 */
@Service
@RequiredArgsConstructor
public class ShopOrderCustomizationServiceImpl extends ServiceImpl<ShopOrderCustomizationMapper, ShopOrderCustomization>
        implements ShopOrderCustomizationService {

    private static final long MAX_IMAGE_SIZE_BYTES = 10L * 1024L * 1024L;
    private static final int MAX_IMAGE_URL_LENGTH = 512;
    private static final int MAX_REMARK_LENGTH = 500;
    private static final int MAX_FACTORY_NAME_LENGTH = 120;
    private static final int MAX_FACTORY_CONTACT_LENGTH = 120;
    private static final int MAX_WAREHOUSE_RETURN_ADDRESS_LENGTH = 300;
    private static final int MAX_FACTORY_ORDER_NO_LENGTH = 80;
    private static final int MAX_RETURN_EXPRESS_COMPANY_LENGTH = 80;
    private static final int MAX_RETURN_TRACKING_NO_LENGTH = 80;
    private static final int MAX_AUDIT_BY_NAME_LENGTH = 64;
    private static final String CUSTOM_KEYCAP_DIR_TAG = "custom_keycap";
    private static final int ORDER_PAID_SUCCESS = 1;
    private static final int ORDER_STATUS_PENDING_SHIPMENT = 0;

    private static final Set<String> ALLOWED_IMAGE_EXTENSIONS = Set.of("jpg", "jpeg", "png", "webp");
    private static final Set<String> ALLOWED_IMAGE_MIME_TYPES = Set.of("image/jpeg", "image/jpg", "image/png", "image/webp");

    private final ShopOrderCustomizationMapper shopOrderCustomizationMapper;
    private final ShopOrderMapper shopOrderMapper;
    private final ShopOrderStatusService shopOrderStatusService;
    private final SysFileService sysFileService;

    @Override
    public UploadResult uploadImage(MultipartFile file) {
        CommonResponseEnum.FILE_NOT_EXISTS.message("请选择需要上传的定制图案图片")
                .assertTrue(file == null || file.isEmpty());
        CommonResponseEnum.FILE_UPLOAD_SIZE_ERROR.message("定制图案图片大小不能超过10MB")
                .assertTrue(file.getSize() > MAX_IMAGE_SIZE_BYTES);

        String extension = extractLowerExtension(file.getOriginalFilename());
        CommonResponseEnum.FILE_UPLOAD_EXT_ERROR.message("仅支持上传 jpg、jpeg、png、webp 格式的图片")
                .assertTrue(extension == null || !ALLOWED_IMAGE_EXTENSIONS.contains(extension));

        String mimeType = normalizeMimeType(file.getContentType());
        CommonResponseEnum.FILE_UPLOAD_EXT_ERROR.message("不支持的图片文件类型，仅支持 jpg、jpeg、png、webp")
                .assertTrue(mimeType == null || !ALLOWED_IMAGE_MIME_TYPES.contains(mimeType));

        return sysFileService.uploadFile(file, CUSTOM_KEYCAP_DIR_TAG);
    }

    @Override
    public void validateImageUrlAndRemark(String customImageUrl, String customRemark) {
        CommonResponseEnum.INVALID.message("请上传客制化图案图片")
                .assertTrue(customImageUrl == null || customImageUrl.trim().isEmpty());

        String trimmedUrl = customImageUrl.trim();
        CommonResponseEnum.INVALID.message("定制图案图片地址不能超过512个字符")
                .assertTrue(trimmedUrl.length() > MAX_IMAGE_URL_LENGTH);
        CommonResponseEnum.INVALID.message("定制图案图片地址格式非法")
                .assertTrue(!isSafeImageUrl(trimmedUrl));

        if (customRemark != null) {
            CommonResponseEnum.INVALID.message("定制备注不能超过500个字符")
                    .assertTrue(customRemark.trim().length() > MAX_REMARK_LENGTH);
        }
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void createPendingRecords(ShopOrder order, List<ShopOrderCustomization> records) {
        if (records == null || records.isEmpty()) {
            return;
        }
        CommonResponseEnum.INVALID.message("订单不存在").assertTrue(order == null || order.getId() == null);

        for (ShopOrderCustomization item : records) {
            CommonResponseEnum.INVALID.message("定制履约记录不能为空").assertNull(item);
            validateImageUrlAndRemark(item.getCustomImageUrl(), item.getCustomRemark());

            if (item.getCustomNo() == null || item.getCustomNo().isBlank()) {
                item.setCustomNo(SerialNumberGenerator.generateCustomNo());
            }
            item.setOrderId(order.getId());
            if (item.getOrderNo() == null || item.getOrderNo().isBlank()) {
                item.setOrderNo(order.getOrderId());
            }
            if (item.getUid() == null) {
                item.setUid(order.getUid());
            }
            item.setCustomImageUrl(item.getCustomImageUrl().trim());
            item.setCustomRemark(normalizeOptionalText(item.getCustomRemark()));
            item.setQuantity(item.getQuantity() == null || item.getQuantity() <= 0 ? 1 : item.getQuantity());
            item.setStatus(ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode());
            item.setIsDel(0);
            item.setVersion(0);

            int rows = shopOrderCustomizationMapper.insert(item);
            CommonResponseEnum.INVALID.message("保存定制履约记录失败，请稍后重试").assertTrue(rows != 1);
        }

        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_SUBMIT,
                ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_SUBMIT);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void activateByOrderId(Long orderId) {
        if (orderId == null) {
            return;
        }
        shopOrderCustomizationMapper.activateByOrderId(orderId);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void cancelPendingByOrderId(Long orderId) {
        if (orderId == null) {
            return;
        }
        shopOrderCustomizationMapper.cancelPendingByOrderId(orderId);
    }

    @Override
    public List<ShopOrderCustomizationVO> listByOrderId(Long orderId) {
        if (orderId == null) {
            return Collections.emptyList();
        }
        List<ShopOrderCustomization> records = shopOrderCustomizationMapper.selectActiveByOrderId(orderId);
        if (records == null || records.isEmpty()) {
            return Collections.emptyList();
        }
        return records.stream().map(record -> toVO(record, null)).collect(Collectors.toList());
    }

    @Override
    public Map<Long, OrderCustomizationSummary> summarizeByOrderIds(Collection<Long> orderIds) {
        if (orderIds == null || orderIds.isEmpty()) {
            return Collections.emptyMap();
        }
        Set<Long> distinctIds = orderIds.stream()
                .filter(Objects::nonNull)
                .collect(Collectors.toCollection(LinkedHashSet::new));
        if (distinctIds.isEmpty()) {
            return Collections.emptyMap();
        }

        List<ShopOrderCustomization> records = shopOrderCustomizationMapper.selectActiveByOrderIds(distinctIds);
        Map<Long, List<ShopOrderCustomization>> grouped = records == null
                ? Collections.emptyMap()
                : records.stream()
                        .filter(r -> r.getOrderId() != null)
                        .collect(Collectors.groupingBy(ShopOrderCustomization::getOrderId));

        Map<Long, OrderCustomizationSummary> result = new LinkedHashMap<>(distinctIds.size());
        for (Long orderId : distinctIds) {
            result.put(orderId, computeSummary(grouped.get(orderId)));
        }
        return result;
    }

    @Override
    public OrderCustomizationSummary summarizeOrder(Long orderId) {
        if (orderId == null) {
            return OrderCustomizationSummary.empty();
        }
        List<ShopOrderCustomization> records = shopOrderCustomizationMapper.selectActiveByOrderId(orderId);
        return computeSummary(records);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void reupload(Long id, Long userId, ShopOrderCustomizationDTO.Reupload dto) {
        CommonResponseEnum.INVALID_TOKEN.assertNull(userId);
        CommonResponseEnum.INVALID_ID.assertNull(id);
        CommonResponseEnum.INVALID.message("重传参数不能为空").assertNull(dto);
        validateImageUrlAndRemark(dto.getCustomImageUrl(), dto.getCustomRemark());

        ShopOrderCustomization record = requireActiveByIdAndUid(id, userId);
        CommonResponseEnum.INVALID.message("当前定制状态不允许重传图案")
                .assertTrue(!Objects.equals(record.getStatus(), ShopOrderCustomizationStatusEnum.REJECTED.getCode()));

        ShopOrder order = requirePaidUnshippedOrder(
                record.getOrderId(), userId, "仅已支付未发货订单允许重传定制图案");

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setCustomImageUrl(dto.getCustomImageUrl().trim());
        updateEntity.setCustomRemark(normalizeOptionalText(dto.getCustomRemark()));
        updateEntity.setRejectReason(null);
        updateEntity.setStatus(ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode());

        executeOptimisticTransition(record, ShopOrderCustomizationStatusEnum.REJECTED.getCode(), updateEntity,
                "定制单状态已变更，请刷新后重试");

        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REUPLOAD,
                ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_REUPLOAD);
    }

    @Override
    public PageResult<ShopOrderCustomizationVO> page(ShopOrderCustomizationDTO.ListQuery dto) {
        ShopOrderCustomizationDTO.ListQuery query = normalizeQuery(dto);
        PageResult<ShopOrderCustomizationVO> pageResult;
        try {
            PageUtils.toPage(query);
            List<ShopOrderCustomizationVO> rows = shopOrderCustomizationMapper.selectAdminPageList(query);
            pageResult = PageUtils.getPageResult(rows);
        } finally {
            PageHelper.clearPage();
        }
        if (pageResult.getRows() != null) {
            pageResult.getRows().forEach(vo -> vo.setStatusText(ShopOrderCustomizationStatusEnum.getDesc(vo.getStatus())));
        }
        return pageResult;
    }

    @Override
    public ShopOrderCustomizationVO detail(Long id) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        ShopOrderCustomization record = requireActiveById(id);
        ShopOrder order = record.getOrderId() == null ? null : shopOrderMapper.selectOneById(record.getOrderId());
        return toVO(record, order);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void approve(Long id, ShopOrderCustomizationDTO.Approve dto) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        CommonResponseEnum.INVALID.message("审核参数不能为空").assertNull(dto);

        String factoryName = validateRequiredText(dto.getFactoryName(), MAX_FACTORY_NAME_LENGTH,
                "请填写对接定制厂家名称", "对接厂家名称不能超过120个字符");
        String factoryContact = validateOptionalText(dto.getFactoryContact(), MAX_FACTORY_CONTACT_LENGTH,
                "定制厂家联系方式不能超过120个字符");
        String warehouseReturnAddress = validateOptionalText(dto.getWarehouseReturnAddress(), MAX_WAREHOUSE_RETURN_ADDRESS_LENGTH,
                "仓库回寄收件地址不能超过300个字符");
        String factoryOrderNo = validateOptionalText(dto.getFactoryOrderNo(), MAX_FACTORY_ORDER_NO_LENGTH,
                "厂家外部生产单号不能超过80个字符");
        String auditRemark = validateOptionalText(dto.getAuditRemark(), MAX_REMARK_LENGTH,
                "审核内部备注不能超过500个字符");
        String factoryRemark = validateOptionalText(dto.getFactoryRemark(), MAX_REMARK_LENGTH,
                "厂家生产备注不能超过500个字符");

        ShopOrderCustomization record = requireActiveById(id);
        CommonResponseEnum.INVALID.message("仅待审核确认状态的定制单可执行审核通过")
                .assertTrue(!Objects.equals(record.getStatus(), ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode()));

        ShopOrder order = requirePaidUnshippedOrder(record.getOrderId(), "仅已支付未发货订单允许审核定制图案");

        AdminIdentity admin = resolveCurrentAdmin();
        LocalDateTime now = LocalDateTime.now();
        String workOrderNo = normalizeOptionalText(record.getWorkOrderNo());
        if (workOrderNo == null) {
            workOrderNo = SerialNumberGenerator.generateWorkOrderNo();
        }

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setStatus(ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode());
        updateEntity.setWorkOrderNo(workOrderNo);
        updateEntity.setFactoryName(factoryName);
        updateEntity.setFactoryContact(factoryContact);
        updateEntity.setWarehouseReturnAddress(warehouseReturnAddress);
        updateEntity.setFactoryOrderNo(factoryOrderNo);
        updateEntity.setAuditRemark(auditRemark);
        updateEntity.setFactoryRemark(factoryRemark);
        updateEntity.setAuditBy(admin.id());
        updateEntity.setAuditByName(admin.name());
        updateEntity.setAuditTime(now);
        updateEntity.setProductionStartTime(now);

        executeOptimisticTransition(record, ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), updateEntity,
                "当前定制单状态已变更，请刷新后重试");

        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_APPROVE,
                String.format(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_APPROVE, workOrderNo, factoryName));
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void reject(Long id, ShopOrderCustomizationDTO.Reject dto) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        CommonResponseEnum.INVALID.message("驳回参数不能为空").assertNull(dto);

        String rejectReason = validateRequiredText(dto.getRejectReason(), MAX_REMARK_LENGTH,
                "请填写审核驳回原因", "审核驳回原因不能超过500个字符");
        String auditRemark = validateOptionalText(dto.getAuditRemark(), MAX_REMARK_LENGTH,
                "审核内部备注不能超过500个字符");

        ShopOrderCustomization record = requireActiveById(id);
        CommonResponseEnum.INVALID.message("仅待审核确认状态的定制单可执行驳回")
                .assertTrue(!Objects.equals(record.getStatus(), ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode()));

        ShopOrder order = requirePaidUnshippedOrder(record.getOrderId(), "仅已支付未发货订单允许驳回定制图案");

        AdminIdentity admin = resolveCurrentAdmin();
        LocalDateTime now = LocalDateTime.now();

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setStatus(ShopOrderCustomizationStatusEnum.REJECTED.getCode());
        updateEntity.setRejectReason(rejectReason);
        updateEntity.setAuditRemark(auditRemark);
        updateEntity.setAuditBy(admin.id());
        updateEntity.setAuditByName(admin.name());
        updateEntity.setAuditTime(now);

        executeOptimisticTransition(record, ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode(), updateEntity,
                "当前定制单状态已变更，请刷新后重试");

        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REJECT,
                String.format(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_REJECT, rejectReason));
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void updateFactory(Long id, ShopOrderCustomizationDTO.UpdateFactory dto) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        CommonResponseEnum.INVALID.message("工单与厂家参数不能为空").assertNull(dto);

        String factoryName = validateRequiredText(dto.getFactoryName(), MAX_FACTORY_NAME_LENGTH,
                "请填写对接定制厂家名称", "对接厂家名称不能超过120个字符");
        String factoryContact = validateOptionalText(dto.getFactoryContact(), MAX_FACTORY_CONTACT_LENGTH,
                "定制厂家联系方式不能超过120个字符");
        String warehouseReturnAddress = validateOptionalText(dto.getWarehouseReturnAddress(), MAX_WAREHOUSE_RETURN_ADDRESS_LENGTH,
                "仓库回寄收件地址不能超过300个字符");
        String factoryOrderNo = validateOptionalText(dto.getFactoryOrderNo(), MAX_FACTORY_ORDER_NO_LENGTH,
                "厂家外部生产单号不能超过80个字符");
        String factoryRemark = validateOptionalText(dto.getFactoryRemark(), MAX_REMARK_LENGTH,
                "厂家生产备注不能超过500个字符");

        ShopOrderCustomization record = requireActiveById(id);
        Integer currentStatus = record.getStatus();
        boolean editableStatus = Objects.equals(currentStatus, ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode())
                || Objects.equals(currentStatus, ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode());
        CommonResponseEnum.INVALID.message("仅键帽工单生产中或键帽已寄回待签收状态的定制单允许更新工单信息")
                .assertTrue(!editableStatus);

        requirePaidUnshippedOrder(record.getOrderId(), "仅已支付未发货订单允许更新工单信息");

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setFactoryName(factoryName);
        updateEntity.setFactoryContact(factoryContact);
        updateEntity.setWarehouseReturnAddress(warehouseReturnAddress);
        updateEntity.setFactoryOrderNo(factoryOrderNo);
        updateEntity.setFactoryRemark(factoryRemark);

        executeOptimisticTransition(record, currentStatus, updateEntity,
                "当前定制单状态已变更，请刷新后重试");
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void shipKeycaps(Long id, ShopOrderCustomizationDTO.ShipKeycaps dto) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        CommonResponseEnum.INVALID.message("键帽寄回物流参数不能为空").assertNull(dto);

        String returnExpressCompany = validateRequiredText(dto.getReturnExpressCompany(), MAX_RETURN_EXPRESS_COMPANY_LENGTH,
                "请填写厂家寄回物流公司", "厂家寄回物流公司不能超过80个字符");
        String returnTrackingNo = validateOptionalText(dto.getReturnTrackingNo(), MAX_RETURN_TRACKING_NO_LENGTH,
                "厂家寄回运单号不能超过80个字符");
        String factoryOrderNo = validateOptionalText(dto.getFactoryOrderNo(), MAX_FACTORY_ORDER_NO_LENGTH,
                "厂家外部生产单号不能超过80个字符");
        String factoryRemark = validateOptionalText(dto.getFactoryRemark(), MAX_REMARK_LENGTH,
                "厂家生产备注不能超过500个字符");

        ShopOrderCustomization record = requireActiveById(id);
        CommonResponseEnum.INVALID.message("仅键帽工单生产中状态的定制单可登记键帽寄回")
                .assertTrue(!Objects.equals(record.getStatus(), ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode()));

        ShopOrder order = requirePaidUnshippedOrder(record.getOrderId(), "仅已支付未发货订单允许登记键帽寄回");

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setStatus(ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode());
        updateEntity.setReturnExpressCompany(returnExpressCompany);
        updateEntity.setReturnTrackingNo(returnTrackingNo);
        updateEntity.setReturnShipTime(LocalDateTime.now());
        if (factoryOrderNo != null) {
            updateEntity.setFactoryOrderNo(factoryOrderNo);
        }
        if (factoryRemark != null) {
            updateEntity.setFactoryRemark(factoryRemark);
        }

        executeOptimisticTransition(record, ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode(), updateEntity,
                "当前定制单状态已变更，请刷新后重试");

        String logisticsSummary = returnTrackingNo == null
                ? returnExpressCompany
                : returnExpressCompany + " " + returnTrackingNo;
        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_KEYCAP_SHIPPED,
                String.format(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_KEYCAP_SHIPPED, logisticsSummary));
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void rework(Long id, ShopOrderCustomizationDTO.Rework dto) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        CommonResponseEnum.INVALID.message("退回重做参数不能为空").assertNull(dto);

        String reworkReason = validateRequiredText(dto.getReworkReason(), MAX_REMARK_LENGTH,
                "请填写退回重做原因", "退回重做原因不能超过500个字符");
        String factoryRemark = validateOptionalText(dto.getFactoryRemark(), MAX_REMARK_LENGTH,
                "厂家生产备注不能超过500个字符");

        ShopOrderCustomization record = requireActiveById(id);
        CommonResponseEnum.INVALID.message("仅键帽已寄回待签收状态的定制单可执行退回重做")
                .assertTrue(!Objects.equals(record.getStatus(), ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode()));

        ShopOrder order = requirePaidUnshippedOrder(record.getOrderId(), "仅已支付未发货订单允许退回厂家重做");

        AdminIdentity admin = resolveCurrentAdmin();

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setStatus(ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode());
        updateEntity.setReturnExpressCompany(null);
        updateEntity.setReturnTrackingNo(null);
        updateEntity.setReturnShipTime(null);
        updateEntity.setWarehouseReceiveBy(admin.id());
        updateEntity.setWarehouseReceiveByName(admin.name());
        updateEntity.setWarehouseRemark(reworkReason);
        if (factoryRemark != null) {
            updateEntity.setFactoryRemark(factoryRemark);
        }

        executeOptimisticTransition(record, ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode(), updateEntity,
                "当前定制单状态已变更，请刷新后重试");

        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_REWORK,
                String.format(ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_REWORK, reworkReason));
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void complete(Long id, ShopOrderCustomizationDTO.Complete dto) {
        CommonResponseEnum.INVALID_ID.assertNull(id);
        String warehouseRemark = dto == null ? null : validateOptionalText(dto.getWarehouseRemark(), MAX_REMARK_LENGTH,
                "仓库签收组装备注不能超过500个字符");
        String factoryRemark = dto == null ? null : validateOptionalText(dto.getFactoryRemark(), MAX_REMARK_LENGTH,
                "厂家生产备注不能超过500个字符");

        ShopOrderCustomization record = requireActiveById(id);
        CommonResponseEnum.INVALID.message("仅键帽已寄回待签收状态的定制单可签收并组装完成")
                .assertTrue(!Objects.equals(record.getStatus(), ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode()));

        ShopOrder order = requirePaidUnshippedOrder(record.getOrderId(), "仅已支付未发货订单允许签收并组装完成");

        AdminIdentity admin = resolveCurrentAdmin();
        LocalDateTime now = LocalDateTime.now();

        ShopOrderCustomization updateEntity = copyRecordForUpdate(record);
        updateEntity.setStatus(ShopOrderCustomizationStatusEnum.COMPLETED.getCode());
        updateEntity.setWarehouseReceiveBy(admin.id());
        updateEntity.setWarehouseReceiveByName(admin.name());
        updateEntity.setWarehouseReceiveTime(now);
        updateEntity.setProductionFinishTime(now);
        updateEntity.setWarehouseRemark(warehouseRemark);
        if (factoryRemark != null) {
            updateEntity.setFactoryRemark(factoryRemark);
        }

        executeOptimisticTransition(record, ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode(), updateEntity,
                "当前定制单状态已变更，请刷新后重试");

        saveOrderStatusLog(order.getId(), ShopOrderStatusConstant.CHANGE_TYPE_CUSTOM_COMPLETE,
                ShopOrderStatusConstant.CHANGE_MESSAGE_CUSTOM_COMPLETE);
    }

    // ==================== 内部辅助方法 ====================

    private ShopOrderCustomization requireActiveById(Long id) {
        ShopOrderCustomization record = shopOrderCustomizationMapper.selectActiveById(id);
        CommonResponseEnum.INVALID.message("定制记录不存在").assertNull(record);
        return record;
    }

    private ShopOrderCustomization requireActiveByIdAndUid(Long id, Long uid) {
        ShopOrderCustomization record = shopOrderCustomizationMapper.selectActiveByIdAndUid(id, uid);
        CommonResponseEnum.INVALID.message("定制记录不存在").assertNull(record);
        CommonResponseEnum.INVALID.message("无权操作该定制记录").assertTrue(!Objects.equals(record.getUid(), uid));
        return record;
    }

    private ShopOrder loadOrder(Long orderId) {
        CommonResponseEnum.INVALID_ID.assertNull(orderId);
        ShopOrder order = shopOrderMapper.selectOneById(orderId);
        CommonResponseEnum.INVALID.message("订单不存在")
                .assertTrue(order == null || Integer.valueOf(1).equals(order.getIsDel()));
        return order;
    }

    private ShopOrder requirePaidUnshippedOrder(Long orderId, String message) {
        return requirePaidUnshippedOrder(orderId, null, message);
    }

    private ShopOrder requirePaidUnshippedOrder(Long orderId, Long expectedUid, String message) {
        ShopOrder order = loadOrder(orderId);
        if (expectedUid != null) {
            CommonResponseEnum.INVALID.message("订单不存在").assertTrue(!Objects.equals(order.getUid(), expectedUid));
        }
        CommonResponseEnum.INVALID.message(message)
                .assertTrue(!Objects.equals(order.getPaid(), ORDER_PAID_SUCCESS)
                        || !Objects.equals(order.getStatus(), ORDER_STATUS_PENDING_SHIPMENT));
        return order;
    }

    private void executeOptimisticTransition(ShopOrderCustomization existing,
                                             Integer expectedStatus,
                                             ShopOrderCustomization updateEntity,
                                             String conflictMessage) {
        int affectedRows = shopOrderCustomizationMapper.updateByIdAndVersion(
                updateEntity, existing.getVersion(), expectedStatus);
        CommonResponseEnum.INVALID.message(conflictMessage).assertTrue(affectedRows != 1);
    }

    private void saveOrderStatusLog(Long orderId, String changeType, String changeMessage) {
        if (orderId == null || changeType == null || changeType.isBlank() || changeMessage == null || changeMessage.isBlank()) {
            return;
        }
        ShopOrderStatus orderStatus = new ShopOrderStatus();
        orderStatus.setOid(orderId);
        orderStatus.setChangeType(changeType);
        orderStatus.setChangeMessage(changeMessage);
        shopOrderStatusService.save(orderStatus);
    }

    private OrderCustomizationSummary computeSummary(List<ShopOrderCustomization> records) {
        if (records == null || records.isEmpty()) {
            return OrderCustomizationSummary.empty();
        }
        Set<Integer> statuses = records.stream()
                .map(ShopOrderCustomization::getStatus)
                .filter(Objects::nonNull)
                .collect(Collectors.toSet());

        boolean allCompleted = !records.isEmpty() && records.stream()
                .allMatch(r -> Objects.equals(r.getStatus(), ShopOrderCustomizationStatusEnum.COMPLETED.getCode()));

        Integer summaryStatus;
        if (statuses.contains(ShopOrderCustomizationStatusEnum.REJECTED.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.REJECTED.getCode();
        } else if (statuses.contains(ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.PENDING_PAYMENT.getCode();
        } else if (statuses.contains(ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.PENDING_AUDIT.getCode();
        } else if (statuses.contains(ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.IN_PRODUCTION.getCode();
        } else if (statuses.contains(ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.KEYCAPS_SHIPPED.getCode();
        } else if (allCompleted || statuses.contains(ShopOrderCustomizationStatusEnum.COMPLETED.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.COMPLETED.getCode();
        } else if (statuses.contains(ShopOrderCustomizationStatusEnum.CANCELLED.getCode())) {
            summaryStatus = ShopOrderCustomizationStatusEnum.CANCELLED.getCode();
        } else {
            summaryStatus = records.get(0).getStatus();
        }

        return new OrderCustomizationSummary(
                true,
                summaryStatus,
                ShopOrderCustomizationStatusEnum.getDesc(summaryStatus),
                allCompleted
        );
    }

    private ShopOrderCustomizationDTO.ListQuery normalizeQuery(ShopOrderCustomizationDTO.ListQuery dto) {
        ShopOrderCustomizationDTO.ListQuery query = dto == null ? new ShopOrderCustomizationDTO.ListQuery() : dto;
        query.setOrderNo(normalizeOptionalText(query.getOrderNo()));
        query.setCustomNo(normalizeOptionalText(query.getCustomNo()));
        query.setWorkOrderNo(normalizeOptionalText(query.getWorkOrderNo()));
        query.setFactoryName(normalizeOptionalText(query.getFactoryName()));
        query.setReturnTrackingNo(normalizeOptionalText(query.getReturnTrackingNo()));
        query.setKeyword(normalizeOptionalText(query.getKeyword()));
        return query;
    }

    private ShopOrderCustomization copyRecordForUpdate(ShopOrderCustomization source) {
        ShopOrderCustomization target = new ShopOrderCustomization();
        target.setId(source.getId());
        target.setCustomNo(source.getCustomNo());
        target.setWorkOrderNo(source.getWorkOrderNo());
        target.setOrderId(source.getOrderId());
        target.setOrderNo(source.getOrderNo());
        target.setCartId(source.getCartId());
        target.setUid(source.getUid());
        target.setProductId(source.getProductId());
        target.setSkuId(source.getSkuId());
        target.setProductName(source.getProductName());
        target.setSkuName(source.getSkuName());
        target.setQuantity(source.getQuantity());
        target.setCustomImageUrl(source.getCustomImageUrl());
        target.setCustomRemark(source.getCustomRemark());
        target.setStatus(source.getStatus());
        target.setRejectReason(source.getRejectReason());
        target.setAuditRemark(source.getAuditRemark());
        target.setAuditBy(source.getAuditBy());
        target.setAuditByName(source.getAuditByName());
        target.setAuditTime(source.getAuditTime());
        target.setFactoryName(source.getFactoryName());
        target.setFactoryContact(source.getFactoryContact());
        target.setFactoryOrderNo(source.getFactoryOrderNo());
        target.setFactoryRemark(source.getFactoryRemark());
        target.setWarehouseReturnAddress(source.getWarehouseReturnAddress());
        target.setReturnExpressCompany(source.getReturnExpressCompany());
        target.setReturnTrackingNo(source.getReturnTrackingNo());
        target.setReturnShipTime(source.getReturnShipTime());
        target.setWarehouseReceiveBy(source.getWarehouseReceiveBy());
        target.setWarehouseReceiveByName(source.getWarehouseReceiveByName());
        target.setWarehouseReceiveTime(source.getWarehouseReceiveTime());
        target.setWarehouseRemark(source.getWarehouseRemark());
        target.setProductionStartTime(source.getProductionStartTime());
        target.setProductionFinishTime(source.getProductionFinishTime());
        target.setIsDel(source.getIsDel());
        target.setVersion(source.getVersion());
        return target;
    }

    private ShopOrderCustomizationVO toVO(ShopOrderCustomization record, ShopOrder order) {
        ShopOrderCustomizationVO vo = new ShopOrderCustomizationVO();
        vo.setId(record.getId());
        vo.setCustomNo(record.getCustomNo());
        vo.setWorkOrderNo(record.getWorkOrderNo());
        vo.setOrderId(record.getOrderId());
        vo.setOrderNo(record.getOrderNo());
        vo.setCartId(record.getCartId());
        vo.setUid(record.getUid());
        vo.setProductId(record.getProductId());
        vo.setSkuId(record.getSkuId());
        vo.setProductName(record.getProductName());
        vo.setSkuName(record.getSkuName());
        vo.setQuantity(record.getQuantity());
        vo.setCustomImageUrl(record.getCustomImageUrl());
        vo.setCustomRemark(record.getCustomRemark());
        vo.setStatus(record.getStatus());
        vo.setStatusText(ShopOrderCustomizationStatusEnum.getDesc(record.getStatus()));
        vo.setRejectReason(record.getRejectReason());
        vo.setAuditRemark(record.getAuditRemark());
        vo.setAuditBy(record.getAuditBy());
        vo.setAuditByName(record.getAuditByName());
        vo.setAuditTime(record.getAuditTime());
        vo.setFactoryName(record.getFactoryName());
        vo.setFactoryContact(record.getFactoryContact());
        vo.setFactoryOrderNo(record.getFactoryOrderNo());
        vo.setFactoryRemark(record.getFactoryRemark());
        vo.setWarehouseReturnAddress(record.getWarehouseReturnAddress());
        vo.setReturnExpressCompany(record.getReturnExpressCompany());
        vo.setReturnTrackingNo(record.getReturnTrackingNo());
        vo.setReturnShipTime(record.getReturnShipTime());
        vo.setWarehouseReceiveBy(record.getWarehouseReceiveBy());
        vo.setWarehouseReceiveByName(record.getWarehouseReceiveByName());
        vo.setWarehouseReceiveTime(record.getWarehouseReceiveTime());
        vo.setWarehouseRemark(record.getWarehouseRemark());
        vo.setProductionStartTime(record.getProductionStartTime());
        vo.setProductionFinishTime(record.getProductionFinishTime());
        vo.setCreateTime(record.getCreateTime());
        vo.setUpdateTime(record.getUpdateTime());
        if (order != null) {
            vo.setOrderStatus(order.getStatus());
            vo.setPaid(order.getPaid());
            vo.setPayTime(order.getPayTime());
            vo.setRealName(order.getRealName());
            vo.setUserPhone(order.getUserPhone());
            vo.setUserAddress(order.getUserAddress());
        }
        return vo;
    }

    private AdminIdentity resolveCurrentAdmin() {
        try {
            LoginUser loginUser = LoginUtils.getLoginUser();
            if (loginUser == null || loginUser.getUserInfo() == null) {
                return new AdminIdentity(null, null);
            }
            BaseUserInfo userInfo = loginUser.getUserInfo();
            Long adminId = userInfo.getId();
            String adminName = normalizeOptionalText(userInfo.getNickname());
            if (adminName == null) {
                adminName = normalizeOptionalText(userInfo.getUsername());
            }
            if (adminName == null && adminId != null) {
                adminName = "admin-" + adminId;
            }
            if (adminName != null && adminName.length() > MAX_AUDIT_BY_NAME_LENGTH) {
                adminName = adminName.substring(0, MAX_AUDIT_BY_NAME_LENGTH);
            }
            return new AdminIdentity(adminId, adminName);
        } catch (SaTokenException ignored) {
            return new AdminIdentity(null, null);
        }
    }

    private static String extractLowerExtension(String originalFilename) {
        if (originalFilename == null || originalFilename.isBlank()) {
            return null;
        }
        String cleanName = originalFilename.trim();
        int slashIdx = Math.max(cleanName.lastIndexOf('/'), cleanName.lastIndexOf('\\'));
        if (slashIdx >= 0) {
            cleanName = cleanName.substring(slashIdx + 1);
        }
        int dotIdx = cleanName.lastIndexOf('.');
        if (dotIdx < 0 || dotIdx == cleanName.length() - 1) {
            return null;
        }
        return cleanName.substring(dotIdx + 1).toLowerCase(Locale.ROOT);
    }

    private static String normalizeMimeType(String contentType) {
        if (contentType == null || contentType.isBlank()) {
            return null;
        }
        int semicolonIdx = contentType.indexOf(';');
        String baseType = semicolonIdx >= 0 ? contentType.substring(0, semicolonIdx) : contentType;
        String normalized = baseType.trim().toLowerCase(Locale.ROOT);
        return normalized.isEmpty() ? null : normalized;
    }

    private static boolean isSafeImageUrl(String trimmedUrl) {
        if (trimmedUrl == null || trimmedUrl.isEmpty()) {
            return false;
        }
        for (int i = 0; i < trimmedUrl.length(); i++) {
            char ch = trimmedUrl.charAt(i);
            if (ch <= 0x20 || ch == 0x7F || Character.isWhitespace(ch)) {
                return false;
            }
        }
        if (trimmedUrl.startsWith("/")) {
            return trimmedUrl.length() > 1
                    && !trimmedUrl.startsWith("//")
                    && !trimmedUrl.startsWith("/\\");
        }
        try {
            URI uri = URI.create(trimmedUrl);
            String scheme = uri.getScheme();
            if (scheme == null
                    || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))) {
                return false;
            }
            String host = uri.getHost();
            return host != null && !host.isBlank();
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    private static String validateRequiredText(String raw, int maxLen, String blankMsg, String tooLongMsg) {
        String text = normalizeOptionalText(raw);
        CommonResponseEnum.INVALID.message(blankMsg).assertTrue(text == null);
        CommonResponseEnum.INVALID.message(tooLongMsg).assertTrue(text.length() > maxLen);
        return text;
    }

    private static String validateOptionalText(String raw, int maxLen, String tooLongMsg) {
        String text = normalizeOptionalText(raw);
        if (text != null) {
            CommonResponseEnum.INVALID.message(tooLongMsg).assertTrue(text.length() > maxLen);
        }
        return text;
    }

    private static String normalizeOptionalText(String raw) {
        if (raw == null) {
            return null;
        }
        String trimmed = raw.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private record AdminIdentity(Long id, String name) {
    }
}
