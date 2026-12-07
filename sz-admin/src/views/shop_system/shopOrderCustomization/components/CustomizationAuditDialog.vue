<template>
  <el-dialog v-model="visible" :title="dialogTitle" width="620px" destroy-on-close>
    <div v-if="currentRecord" class="record-summary">
      <el-image
        v-if="currentRecord.customImageUrl"
        class="summary-thumb"
        :src="currentRecord.customImageUrl"
        :preview-src-list="[currentRecord.customImageUrl]"
        fit="cover"
        preview-teleported
      />
      <div class="summary-meta">
        <div class="summary-row">
          <span class="meta-label">定制单号：</span>
          <strong>{{ currentRecord.customNo }}</strong>
          <template v-if="currentRecord.workOrderNo">
            <span class="meta-sep">|</span>
            <span class="meta-label">工单号：</span>
            <strong>{{ currentRecord.workOrderNo }}</strong>
          </template>
          <span class="meta-sep">|</span>
          <span class="meta-label">订单号：</span>
          <span>{{ currentRecord.orderNo }}</span>
        </div>
        <div class="summary-row">
          {{ currentRecord.productName }}（{{ currentRecord.skuName }} × {{ currentRecord.quantity || 1 }}）
        </div>
        <div v-if="currentRecord.customRemark" class="summary-remark">客户备注：{{ currentRecord.customRemark }}</div>
        <div
          v-if="
            (mode === 'complete' || mode === 'rework') && (currentRecord.returnExpressCompany || currentRecord.returnTrackingNo)
          "
          class="summary-remark"
        >
          回寄物流：{{ currentRecord.returnExpressCompany || '-' }}
          <template v-if="currentRecord.returnTrackingNo">（{{ currentRecord.returnTrackingNo }}）</template>
        </div>
      </div>
    </div>

    <el-alert
      v-if="mode === 'complete'"
      type="info"
      :closable="false"
      show-icon
      class="complete-alert"
      title="确认已收到定制键帽并完成键盘组装后，若整单所有定制项均已完成，订单将解锁整机发货。"
    >
      <div v-if="currentRecord?.warehouseRemark" class="complete-alert-hint">
        上次验收退回记录：{{ currentRecord.warehouseRemark }}
      </div>
    </el-alert>

    <el-alert
      v-if="mode === 'rework'"
      type="warning"
      :closable="false"
      show-icon
      class="complete-alert"
      title="退回重做后，状态将回到「键帽工单生产中」，保留原工单号并清空本轮回寄物流单号。"
    />

    <el-form ref="formRef" :model="form" :rules="rules" label-width="120px">
      <template v-if="mode === 'approve' || mode === 'factory'">
        <el-form-item label="对接厂家名称" prop="factoryName">
          <el-input
            v-model="form.factoryName"
            :maxlength="CUSTOMIZATION_MAX_FACTORY_NAME_LENGTH"
            show-word-limit
            placeholder="请输入对接定制厂家名称"
          />
        </el-form-item>
        <el-form-item label="厂家联系人" prop="factoryContact">
          <el-input
            v-model="form.factoryContact"
            :maxlength="CUSTOMIZATION_MAX_FACTORY_CONTACT_LENGTH"
            show-word-limit
            placeholder="选填，填写厂家联系人及联系电话"
          />
        </el-form-item>
        <el-form-item label="仓库回寄地址" prop="warehouseReturnAddress">
          <el-input
            v-model="form.warehouseReturnAddress"
            type="textarea"
            :rows="2"
            :maxlength="CUSTOMIZATION_MAX_WAREHOUSE_ADDRESS_LENGTH"
            show-word-limit
            placeholder="选填，填写我方仓库键帽回寄收件人、电话及详细地址"
          />
        </el-form-item>
        <el-form-item label="厂家生产单号" prop="factoryOrderNo">
          <el-input
            v-model="form.factoryOrderNo"
            :maxlength="CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH"
            show-word-limit
            placeholder="选填，填写厂家外部生产单号"
          />
        </el-form-item>
      </template>

      <template v-if="mode === 'shipKeycaps'">
        <el-form-item label="回寄物流公司" prop="returnExpressCompany">
          <div class="express-field">
            <el-input
              v-model="form.returnExpressCompany"
              :maxlength="CUSTOMIZATION_MAX_RETURN_EXPRESS_LENGTH"
              show-word-limit
              placeholder="请选择或输入厂家寄回键帽的快递公司"
            />
            <div class="express-presets">
              <span class="presets-label">快捷选择：</span>
              <el-button
                v-for="company in RETURN_EXPRESS_PRESETS"
                :key="company"
                size="small"
                :type="form.returnExpressCompany === company ? 'primary' : 'default'"
                plain
                @click="selectExpressPreset(company)"
              >
                {{ company }}
              </el-button>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="回寄运单号" prop="returnTrackingNo">
          <el-input
            v-model="form.returnTrackingNo"
            :maxlength="CUSTOMIZATION_MAX_RETURN_TRACKING_LENGTH"
            show-word-limit
            placeholder="选填，快递寄回时填写运单号，同城自送可留空"
          />
        </el-form-item>
        <el-form-item label="厂家生产单号" prop="factoryOrderNo">
          <el-input
            v-model="form.factoryOrderNo"
            :maxlength="CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH"
            show-word-limit
            placeholder="选填，可同步补充或更新厂家外部单号"
          />
        </el-form-item>
      </template>

      <template v-if="mode === 'reject'">
        <el-form-item label="审核驳回原因" prop="rejectReason">
          <el-input
            v-model="form.rejectReason"
            type="textarea"
            :rows="4"
            :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
            show-word-limit
            placeholder="请详细说明驳回原因，买家将根据该提示重新上传图案"
          />
        </el-form-item>
      </template>

      <template v-if="mode === 'rework'">
        <el-form-item label="退回重做原因" prop="reworkReason">
          <el-input
            v-model="form.reworkReason"
            type="textarea"
            :rows="3"
            :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
            show-word-limit
            placeholder="请详细说明仓库验货不合格原因或厂家重做要求"
          />
        </el-form-item>
      </template>

      <template v-if="mode === 'complete'">
        <el-form-item label="仓库签收备注" prop="warehouseRemark">
          <el-input
            v-model="form.warehouseRemark"
            type="textarea"
            :rows="3"
            :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
            show-word-limit
            placeholder="选填，记录键帽开箱验收及键盘组装情况"
          />
        </el-form-item>
      </template>

      <template v-if="mode === 'approve' || mode === 'reject'">
        <el-form-item label="审核内部备注" prop="auditRemark">
          <el-input
            v-model="form.auditRemark"
            type="textarea"
            :rows="3"
            :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
            show-word-limit
            placeholder="选填，仅运营内部留存查看"
          />
        </el-form-item>
      </template>

      <template
        v-if="mode === 'approve' || mode === 'factory' || mode === 'shipKeycaps' || mode === 'rework' || mode === 'complete'"
      >
        <el-form-item label="生产备注" prop="factoryRemark">
          <el-input
            v-model="form.factoryRemark"
            type="textarea"
            :rows="mode === 'complete' ? 2 : 3"
            :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
            show-word-limit
            :placeholder="factoryRemarkPlaceholder"
          />
        </el-form-item>
      </template>
    </el-form>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button :type="confirmButtonType" :loading="submitting" @click="submit">
        {{ confirmText }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, ref } from 'vue';
import { ElMessage, type FormInstance, type FormRules } from 'element-plus';
import {
  approveShopOrderCustomizationApi,
  completeShopOrderCustomizationApi,
  rejectShopOrderCustomizationApi,
  reworkShopOrderCustomizationApi,
  shipShopOrderCustomizationKeycapsApi,
  updateShopOrderCustomizationFactoryApi
} from '@/api/modules/shop_system/shopOrderCustomization';
import {
  CUSTOMIZATION_MAX_FACTORY_CONTACT_LENGTH,
  CUSTOMIZATION_MAX_FACTORY_NAME_LENGTH,
  CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH,
  CUSTOMIZATION_MAX_REMARK_LENGTH,
  CUSTOMIZATION_MAX_RETURN_EXPRESS_LENGTH,
  CUSTOMIZATION_MAX_RETURN_TRACKING_LENGTH,
  CUSTOMIZATION_MAX_WAREHOUSE_ADDRESS_LENGTH,
  normalizeCustomizationText,
  type ShopOrderCustomizationRow
} from '@/api/types/shop_system/shopOrderCustomization';

export type CustomizationDialogMode = 'approve' | 'reject' | 'factory' | 'shipKeycaps' | 'rework' | 'complete';

const WAREHOUSE_RETURN_ADDRESS_STORAGE_KEY = 'klackshop_customization_warehouse_return_address';
const RETURN_EXPRESS_PRESETS = ['顺丰速运', '中通快递', '圆通速递', '韵达快递', '同城闪送/自提'] as const;

defineOptions({
  name: 'CustomizationAuditDialog'
});

const emit = defineEmits<{
  (e: 'success'): void;
}>();

const visible = ref(false);
const submitting = ref(false);
const mode = ref<CustomizationDialogMode>('approve');
const currentRecord = ref<ShopOrderCustomizationRow | null>(null);
const formRef = ref<FormInstance>();

const form = reactive({
  factoryName: '',
  factoryContact: '',
  warehouseReturnAddress: '',
  factoryOrderNo: '',
  returnExpressCompany: '',
  returnTrackingNo: '',
  rejectReason: '',
  reworkReason: '',
  auditRemark: '',
  factoryRemark: '',
  warehouseRemark: ''
});

const readRememberedWarehouseAddress = (): string => {
  try {
    return (window.localStorage.getItem(WAREHOUSE_RETURN_ADDRESS_STORAGE_KEY) || '').trim();
  } catch {
    return '';
  }
};

const saveRememberedWarehouseAddress = (value?: string | null) => {
  const trimmed = (value || '').trim();
  if (!trimmed) return;
  try {
    window.localStorage.setItem(WAREHOUSE_RETURN_ADDRESS_STORAGE_KEY, trimmed);
  } catch {
    // Ignore storage quota / privacy mode errors
  }
};

const dialogTitle = computed(() => {
  const titleMap: Record<CustomizationDialogMode, string> = {
    approve: '审核通过并派发键帽工单',
    reject: '审核驳回定制图案',
    factory: '更新工单与厂家信息',
    shipKeycaps: '登记键帽寄回物流',
    rework: '仓库验收退回重做',
    complete: '仓库签收并组装完成'
  };
  return titleMap[mode.value];
});

const confirmText = computed(() => {
  const textMap: Record<CustomizationDialogMode, string> = {
    approve: '确认通过并派工单',
    reject: '确认驳回',
    factory: '保存工单信息',
    shipKeycaps: '确认登记寄回',
    rework: '确认退回重做',
    complete: '确认签收组装完成'
  };
  return textMap[mode.value];
});

const confirmButtonType = computed(() => {
  if (mode.value === 'reject') return 'danger';
  if (mode.value === 'rework') return 'warning';
  return 'primary';
});

const factoryRemarkPlaceholder = computed(() => {
  if (mode.value === 'rework') return '选填，补充给厂家的返工说明';
  if (mode.value === 'shipKeycaps') return '选填，可补充寄出批次或包装说明';
  if (mode.value === 'complete') return '选填，历史兼容生产备注';
  return '选填，记录厂家对接或键帽制作要求';
});

const validateRequiredTrimmed = (emptyMessage: string, maxLen: number, tooLongMessage: string) => {
  return (_: any, value: string, callback: (err?: Error) => void) => {
    const trimmed = (value || '').trim();
    if (!trimmed) {
      callback(new Error(emptyMessage));
      return;
    }
    if (trimmed.length > maxLen) {
      callback(new Error(tooLongMessage));
      return;
    }
    callback();
  };
};

const validateOptionalMaxLen = (maxLen: number, tooLongMessage: string) => {
  return (_: any, value: string, callback: (err?: Error) => void) => {
    const trimmed = (value || '').trim();
    if (trimmed.length > maxLen) {
      callback(new Error(tooLongMessage));
      return;
    }
    callback();
  };
};

const rules = computed<FormRules>(() => {
  const nextRules: FormRules = {
    factoryContact: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_FACTORY_CONTACT_LENGTH, '厂家联系人不能超过120个字符'),
        trigger: 'blur'
      }
    ],
    warehouseReturnAddress: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_WAREHOUSE_ADDRESS_LENGTH, '仓库回寄地址不能超过300个字符'),
        trigger: 'blur'
      }
    ],
    factoryOrderNo: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH, '厂家外部生产单号不能超过80个字符'),
        trigger: 'blur'
      }
    ],
    returnTrackingNo: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_RETURN_TRACKING_LENGTH, '回寄运单号不能超过80个字符'),
        trigger: 'blur'
      }
    ],
    auditRemark: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_REMARK_LENGTH, '审核内部备注不能超过500个字符'),
        trigger: 'blur'
      }
    ],
    factoryRemark: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_REMARK_LENGTH, '生产备注不能超过500个字符'),
        trigger: 'blur'
      }
    ],
    warehouseRemark: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_REMARK_LENGTH, '仓库签收备注不能超过500个字符'),
        trigger: 'blur'
      }
    ]
  };

  if (mode.value === 'approve' || mode.value === 'factory') {
    nextRules.factoryName = [
      {
        required: true,
        validator: validateRequiredTrimmed(
          '请填写对接定制厂家名称',
          CUSTOMIZATION_MAX_FACTORY_NAME_LENGTH,
          '对接厂家名称不能超过120个字符'
        ),
        trigger: 'blur'
      }
    ];
  }

  if (mode.value === 'shipKeycaps') {
    nextRules.returnExpressCompany = [
      {
        required: true,
        validator: validateRequiredTrimmed(
          '请选择或填写回寄物流公司',
          CUSTOMIZATION_MAX_RETURN_EXPRESS_LENGTH,
          '回寄物流公司不能超过80个字符'
        ),
        trigger: 'blur'
      }
    ];
  }

  if (mode.value === 'reject') {
    nextRules.rejectReason = [
      {
        required: true,
        validator: validateRequiredTrimmed(
          '请填写审核驳回原因',
          CUSTOMIZATION_MAX_REMARK_LENGTH,
          '审核驳回原因不能超过500个字符'
        ),
        trigger: 'blur'
      }
    ];
  }

  if (mode.value === 'rework') {
    nextRules.reworkReason = [
      {
        required: true,
        validator: validateRequiredTrimmed(
          '请填写退回重做原因',
          CUSTOMIZATION_MAX_REMARK_LENGTH,
          '退回重做原因不能超过500个字符'
        ),
        trigger: 'blur'
      }
    ];
  }

  return nextRules;
});

const selectExpressPreset = (company: string) => {
  form.returnExpressCompany = company;
  formRef.value?.validateField('returnExpressCompany').catch(() => {});
};

const open = (dialogMode: CustomizationDialogMode, row: ShopOrderCustomizationRow) => {
  mode.value = dialogMode;
  currentRecord.value = row;
  form.factoryName = row.factoryName || '';
  form.factoryContact = row.factoryContact || '';
  form.warehouseReturnAddress = row.warehouseReturnAddress || (dialogMode === 'approve' ? readRememberedWarehouseAddress() : '');
  form.factoryOrderNo = row.factoryOrderNo || '';
  form.returnExpressCompany = row.returnExpressCompany || '';
  form.returnTrackingNo = row.returnTrackingNo || '';
  form.rejectReason = '';
  form.reworkReason = '';
  form.auditRemark = row.auditRemark || '';
  form.factoryRemark = row.factoryRemark || '';
  form.warehouseRemark = '';
  visible.value = true;
  nextTick(() => {
    formRef.value?.clearValidate();
  });
};

const submit = async () => {
  if (!currentRecord.value?.id) {
    ElMessage.warning('定制记录不存在');
    return;
  }

  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid) return;

  const id = currentRecord.value.id;
  submitting.value = true;
  try {
    if (mode.value === 'approve') {
      const address = normalizeCustomizationText(form.warehouseReturnAddress);
      await approveShopOrderCustomizationApi(id, {
        factoryName: form.factoryName.trim(),
        factoryContact: normalizeCustomizationText(form.factoryContact),
        warehouseReturnAddress: address,
        factoryOrderNo: normalizeCustomizationText(form.factoryOrderNo),
        auditRemark: normalizeCustomizationText(form.auditRemark),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      saveRememberedWarehouseAddress(address);
      ElMessage.success('审核通过，已生成键帽工单并派发厂家');
    } else if (mode.value === 'reject') {
      await rejectShopOrderCustomizationApi(id, {
        rejectReason: form.rejectReason.trim(),
        auditRemark: normalizeCustomizationText(form.auditRemark)
      });
      ElMessage.success('已驳回定制图案');
    } else if (mode.value === 'factory') {
      const address = normalizeCustomizationText(form.warehouseReturnAddress);
      await updateShopOrderCustomizationFactoryApi(id, {
        factoryName: form.factoryName.trim(),
        factoryContact: normalizeCustomizationText(form.factoryContact),
        warehouseReturnAddress: address,
        factoryOrderNo: normalizeCustomizationText(form.factoryOrderNo),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      saveRememberedWarehouseAddress(address);
      ElMessage.success('工单与厂家信息已更新');
    } else if (mode.value === 'shipKeycaps') {
      await shipShopOrderCustomizationKeycapsApi(id, {
        returnExpressCompany: form.returnExpressCompany.trim(),
        returnTrackingNo: normalizeCustomizationText(form.returnTrackingNo),
        factoryOrderNo: normalizeCustomizationText(form.factoryOrderNo),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      ElMessage.success('已登记键帽寄回物流，等待仓库签收');
    } else if (mode.value === 'rework') {
      await reworkShopOrderCustomizationApi(id, {
        reworkReason: form.reworkReason.trim(),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      ElMessage.success('已退回厂家重做');
    } else {
      await completeShopOrderCustomizationApi(id, {
        warehouseRemark: normalizeCustomizationText(form.warehouseRemark),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      ElMessage.success('已确认签收并完成键盘组装');
    }

    visible.value = false;
    emit('success');
  } finally {
    submitting.value = false;
  }
};

defineExpose({
  open
});
</script>

<style scoped lang="scss">
.record-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  margin-bottom: 16px;
  border-radius: 10px;
  background: #f6f8fb;
}

.summary-thumb {
  width: 60px;
  height: 60px;
  border-radius: 8px;
  flex-shrink: 0;
  background: #ebeef5;
}

.summary-meta {
  min-width: 0;
  flex: 1;
  color: #303133;
  font-size: 13px;
  line-height: 1.7;
}

.summary-row {
  word-break: break-word;
}

.meta-label {
  color: #909399;
}

.meta-sep {
  margin: 0 8px;
  color: #dcdfe6;
}

.summary-remark {
  color: #606266;
  margin-top: 2px;
  word-break: break-word;
}

.complete-alert {
  margin-bottom: 16px;
}

.complete-alert-hint {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.express-field {
  width: 100%;
}

.express-presets {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.presets-label {
  font-size: 12px;
  color: #909399;
}
</style>
