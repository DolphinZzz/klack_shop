<template>
  <el-dialog v-model="visible" :title="dialogTitle" width="580px" destroy-on-close>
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
          <span class="meta-sep">|</span>
          <span class="meta-label">订单号：</span>
          <span>{{ currentRecord.orderNo }}</span>
        </div>
        <div class="summary-row">
          {{ currentRecord.productName }}（{{ currentRecord.skuName }} × {{ currentRecord.quantity || 1 }}）
        </div>
        <div v-if="currentRecord.customRemark" class="summary-remark">客户备注：{{ currentRecord.customRemark }}</div>
      </div>
    </div>

    <el-alert
      v-if="mode === 'complete'"
      type="info"
      :closable="false"
      show-icon
      class="complete-alert"
      title="确认标记制作完成后，若订单全部定制商品均已完工，订单将解锁发货。"
    />

    <el-form ref="formRef" :model="form" :rules="rules" label-width="110px">
      <template v-if="mode === 'approve' || mode === 'factory'">
        <el-form-item label="对接厂家名称" prop="factoryName">
          <el-input
            v-model="form.factoryName"
            :maxlength="CUSTOMIZATION_MAX_FACTORY_NAME_LENGTH"
            show-word-limit
            placeholder="请输入对接定制厂家名称"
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

      <template v-if="mode === 'approve' || mode === 'factory' || mode === 'complete'">
        <el-form-item label="生产备注" prop="factoryRemark">
          <el-input
            v-model="form.factoryRemark"
            type="textarea"
            :rows="3"
            :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
            show-word-limit
            :placeholder="mode === 'complete' ? '选填，可补充完工质检或入库备注' : '选填，记录厂家对接或制作进度说明'"
          />
        </el-form-item>
      </template>
    </el-form>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button :type="mode === 'reject' ? 'danger' : 'primary'" :loading="submitting" @click="submit">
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
  updateShopOrderCustomizationFactoryApi
} from '@/api/modules/shop_system/shopOrderCustomization';
import {
  CUSTOMIZATION_MAX_FACTORY_NAME_LENGTH,
  CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH,
  CUSTOMIZATION_MAX_REMARK_LENGTH,
  normalizeCustomizationText,
  type ShopOrderCustomizationRow
} from '@/api/types/shop_system/shopOrderCustomization';

export type CustomizationDialogMode = 'approve' | 'reject' | 'factory' | 'complete';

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
  factoryOrderNo: '',
  rejectReason: '',
  auditRemark: '',
  factoryRemark: ''
});

const dialogTitle = computed(() => {
  const titleMap: Record<CustomizationDialogMode, string> = {
    approve: '审核通过并派发厂家',
    reject: '审核驳回定制图案',
    factory: '更新厂家与生产信息',
    complete: '确认厂家制作完成'
  };
  return titleMap[mode.value];
});

const confirmText = computed(() => {
  const textMap: Record<CustomizationDialogMode, string> = {
    approve: '确认通过并派厂',
    reject: '确认驳回',
    factory: '保存厂家信息',
    complete: '确认制作完成'
  };
  return textMap[mode.value];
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
    factoryOrderNo: [
      {
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH, '厂家外部生产单号不能超过80个字符'),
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
        validator: validateOptionalMaxLen(CUSTOMIZATION_MAX_REMARK_LENGTH, '厂家生产备注不能超过500个字符'),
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

  return nextRules;
});

const open = (dialogMode: CustomizationDialogMode, row: ShopOrderCustomizationRow) => {
  mode.value = dialogMode;
  currentRecord.value = row;
  form.factoryName = row.factoryName || '';
  form.factoryOrderNo = row.factoryOrderNo || '';
  form.rejectReason = '';
  form.auditRemark = row.auditRemark || '';
  form.factoryRemark = row.factoryRemark || '';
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
      await approveShopOrderCustomizationApi(id, {
        factoryName: form.factoryName.trim(),
        factoryOrderNo: normalizeCustomizationText(form.factoryOrderNo),
        auditRemark: normalizeCustomizationText(form.auditRemark),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      ElMessage.success('审核通过，已派发厂家制作');
    } else if (mode.value === 'reject') {
      await rejectShopOrderCustomizationApi(id, {
        rejectReason: form.rejectReason.trim(),
        auditRemark: normalizeCustomizationText(form.auditRemark)
      });
      ElMessage.success('已驳回定制图案');
    } else if (mode.value === 'factory') {
      await updateShopOrderCustomizationFactoryApi(id, {
        factoryName: form.factoryName.trim(),
        factoryOrderNo: normalizeCustomizationText(form.factoryOrderNo),
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      ElMessage.success('厂家生产信息已更新');
    } else {
      await completeShopOrderCustomizationApi(id, {
        factoryRemark: normalizeCustomizationText(form.factoryRemark)
      });
      ElMessage.success('已标记厂家制作完成');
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
</style>
