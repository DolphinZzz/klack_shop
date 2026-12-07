<template>
  <el-drawer v-model="visible" title="定制订单详情" size="740px" destroy-on-close>
    <div v-loading="loading" class="detail-drawer">
      <template v-if="detailRecord">
        <div class="summary-grid">
          <div class="summary-card">
            <span>定制单号</span>
            <strong>{{ detailRecord.customNo || '-' }}</strong>
          </div>
          <div class="summary-card">
            <span>键帽工单号</span>
            <strong>{{ detailRecord.workOrderNo || '-' }}</strong>
          </div>
          <div class="summary-card">
            <span>关联订单号</span>
            <strong>
              <el-button
                v-if="detailRecord.orderNo"
                type="primary"
                link
                class="order-link-btn"
                @click="emit('view-order', detailRecord.orderNo)"
              >
                {{ detailRecord.orderNo }}
              </el-button>
              <template v-else>-</template>
            </strong>
          </div>
          <div class="summary-card">
            <span>定制状态</span>
            <div class="summary-tag">
              <el-tag :type="getCustomizationStatusTagType(detailRecord.status)" effect="light">
                {{ getCustomizationStatusLabel(detailRecord.status, detailRecord.statusText) }}
              </el-tag>
            </div>
          </div>
          <div class="summary-card">
            <span>订单支付</span>
            <strong>{{ Number(detailRecord.paid) === 1 ? '已支付' : '未支付' }}</strong>
          </div>
        </div>

        <el-alert
          v-if="detailRecord.rejectReason || detailRecord.status === CUSTOMIZATION_STATUS.REJECTED"
          type="error"
          :closable="false"
          show-icon
          class="reject-alert"
          title="审核驳回原因"
          :description="detailRecord.rejectReason || '未填写驳回原因'"
        />

        <section class="detail-section">
          <div class="section-title">定制图案与商品信息</div>
          <div class="artwork-card">
            <div class="artwork-preview">
              <el-image
                v-if="detailRecord.customImageUrl"
                class="artwork-image"
                :src="detailRecord.customImageUrl"
                :preview-src-list="[detailRecord.customImageUrl]"
                fit="cover"
                preview-teleported
              />
              <div v-else class="artwork-image artwork-empty">暂无图片</div>
              <el-button
                v-if="detailRecord.customImageUrl"
                type="primary"
                link
                :icon="Download"
                @click="downloadCustomizationImage(detailRecord.customImageUrl, detailRecord.customNo)"
              >
                下载原图
              </el-button>
            </div>

            <div class="artwork-info">
              <div class="info-line"><span>商品名称：</span>{{ detailRecord.productName || '-' }}</div>
              <div class="info-line"><span>规格 SKU：</span>{{ detailRecord.skuName || '-' }}</div>
              <div class="info-line"><span>定制数量：</span>{{ detailRecord.quantity ?? 1 }}</div>
              <div class="info-line"><span>客户备注：</span>{{ detailRecord.customRemark || '无' }}</div>
            </div>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-title">买家与收货信息</div>
          <div class="info-grid">
            <div><span>客户姓名：</span>{{ detailRecord.realName || '-' }}</div>
            <div><span>用户 ID：</span>{{ detailRecord.uid ?? '-' }}</div>
            <div><span>联系电话：</span>{{ detailRecord.userPhone || '-' }}</div>
            <div><span>支付时间：</span>{{ formatCustomizationDateTime(detailRecord.payTime) }}</div>
            <div class="span-2"><span>收货地址：</span>{{ detailRecord.userAddress || '-' }}</div>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-header">
            <div class="section-title">工单、审核与厂家生产信息</div>
            <el-button
              v-if="canViewWorkOrder(detailRecord)"
              type="primary"
              link
              :icon="Tickets"
              @click="openWorkOrderPreview(detailRecord)"
            >
              查看键帽工单
            </el-button>
          </div>
          <div class="info-grid">
            <div><span>审核管理员：</span>{{ detailRecord.auditByName || '-' }}</div>
            <div><span>审核时间：</span>{{ formatCustomizationDateTime(detailRecord.auditTime) }}</div>
            <div class="span-2"><span>审核内部备注：</span>{{ detailRecord.auditRemark || '-' }}</div>
            <div><span>键帽工单号：</span>{{ detailRecord.workOrderNo || '-' }}</div>
            <div><span>厂家生产单号：</span>{{ detailRecord.factoryOrderNo || '-' }}</div>
            <div><span>对接厂家：</span>{{ detailRecord.factoryName || '-' }}</div>
            <div><span>厂家联系人：</span>{{ detailRecord.factoryContact || '-' }}</div>
            <div class="span-2"><span>我方仓库回寄地址：</span>{{ detailRecord.warehouseReturnAddress || '-' }}</div>
            <div class="span-2"><span>生产备注：</span>{{ detailRecord.factoryRemark || '-' }}</div>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-title">键帽回寄物流与仓库签收组装</div>
          <div class="info-grid">
            <div><span>回寄物流公司：</span>{{ detailRecord.returnExpressCompany || '-' }}</div>
            <div><span>回寄运单号：</span>{{ detailRecord.returnTrackingNo || '-' }}</div>
            <div><span>厂家寄出时间：</span>{{ formatCustomizationDateTime(detailRecord.returnShipTime) }}</div>
            <div><span>仓库签收人：</span>{{ detailRecord.warehouseReceiveByName || '-' }}</div>
            <div class="span-2">
              <span>签收组装时间：</span>{{ formatCustomizationDateTime(detailRecord.warehouseReceiveTime) }}
            </div>
            <div class="span-2"><span>仓库验收/组装备注：</span>{{ detailRecord.warehouseRemark || '-' }}</div>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-title">时间节点</div>
          <div class="timeline-grid">
            <div class="timeline-item">
              <span>提交时间</span>
              <strong>{{ formatCustomizationDateTime(detailRecord.createTime) }}</strong>
            </div>
            <div class="timeline-item">
              <span>审核时间</span>
              <strong>{{ formatCustomizationDateTime(detailRecord.auditTime) }}</strong>
            </div>
            <div class="timeline-item">
              <span>派厂投产时间</span>
              <strong>{{ formatCustomizationDateTime(detailRecord.productionStartTime) }}</strong>
            </div>
            <div class="timeline-item">
              <span>键帽寄回时间</span>
              <strong>{{ formatCustomizationDateTime(detailRecord.returnShipTime) }}</strong>
            </div>
            <div class="timeline-item">
              <span>签收组装时间</span>
              <strong>{{
                formatCustomizationDateTime(detailRecord.warehouseReceiveTime || detailRecord.productionFinishTime)
              }}</strong>
            </div>
          </div>
        </section>
      </template>
    </div>

    <WorkOrderPreviewDialog ref="workOrderDialogRef" />
  </el-drawer>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { ElMessage } from 'element-plus';
import { Download, Tickets } from '@element-plus/icons-vue';
import { getShopOrderCustomizationDetailApi } from '@/api/modules/shop_system/shopOrderCustomization';
import {
  CUSTOMIZATION_STATUS,
  formatCustomizationDateTime,
  getCustomizationStatusLabel,
  getCustomizationStatusTagType,
  type ShopOrderCustomizationRow
} from '@/api/types/shop_system/shopOrderCustomization';
import { downloadCustomizationImage } from '@/utils/customization';
import WorkOrderPreviewDialog from '@/views/shop_system/shopOrderCustomization/components/WorkOrderPreviewDialog.vue';

defineOptions({
  name: 'CustomizationDetailDrawer'
});

const emit = defineEmits<{
  (e: 'view-order', orderNo: string): void;
}>();

const visible = ref(false);
const loading = ref(false);
const detailRecord = ref<ShopOrderCustomizationRow | null>(null);
const workOrderDialogRef = ref<InstanceType<typeof WorkOrderPreviewDialog>>();
let openReqSeq = 0;

const canViewWorkOrder = (row: ShopOrderCustomizationRow) => {
  return Boolean(
    row.workOrderNo ||
      row.status === CUSTOMIZATION_STATUS.IN_PRODUCTION ||
      row.status === CUSTOMIZATION_STATUS.KEYCAPS_SHIPPED ||
      row.status === CUSTOMIZATION_STATUS.COMPLETED
  );
};

const openWorkOrderPreview = (row: ShopOrderCustomizationRow) => {
  workOrderDialogRef.value?.open(row);
};

const open = async (id: number) => {
  if (!id) return;
  const seq = ++openReqSeq;
  visible.value = true;
  loading.value = true;
  detailRecord.value = null;
  try {
    const res = await getShopOrderCustomizationDetailApi(id);
    if (seq !== openReqSeq) return;
    detailRecord.value = res.data || null;
  } catch {
    if (seq !== openReqSeq) return;
    ElMessage.error('获取定制订单详情失败');
  } finally {
    if (seq === openReqSeq) {
      loading.value = false;
    }
  }
};

defineExpose({
  open
});
</script>

<style scoped lang="scss">
.detail-drawer {
  padding-right: 8px;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.summary-card,
.timeline-item {
  padding: 14px 16px;
  border-radius: 12px;
  background: #f6f8fb;
}

.summary-card span,
.timeline-item span {
  display: block;
  color: #909399;
  font-size: 12px;
}

.summary-card strong,
.timeline-item strong {
  display: block;
  margin-top: 8px;
  color: #303133;
  font-size: 14px;
  word-break: break-all;
}

.summary-tag {
  margin-top: 8px;
}

.order-link-btn {
  padding: 0;
  height: auto;
  font-size: 14px;
  font-weight: 600;
}

.reject-alert {
  margin-top: 16px;
}

.detail-section {
  margin-top: 18px;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.section-header .section-title {
  margin-bottom: 0;
}

.section-title {
  margin-bottom: 12px;
  color: #303133;
  font-size: 15px;
  font-weight: 600;
}

.artwork-card {
  display: flex;
  align-items: flex-start;
  gap: 18px;
  padding: 16px;
  border-radius: 12px;
  background: #f6f8fb;
}

.artwork-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.artwork-image {
  width: 112px;
  height: 112px;
  border-radius: 10px;
  background: #ebeef5;
}

.artwork-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #909399;
  font-size: 12px;
}

.artwork-info {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 8px;
  color: #303133;
  font-size: 14px;
  line-height: 1.6;
}

.info-line span {
  color: #909399;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.timeline-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.info-grid > div {
  padding: 12px 16px;
  border-radius: 12px;
  background: #f6f8fb;
  color: #606266;
  line-height: 1.7;
  word-break: break-word;
}

.info-grid span {
  color: #909399;
}

.span-2 {
  grid-column: span 2;
}

@media (max-width: 768px) {
  .summary-grid,
  .info-grid,
  .timeline-grid {
    grid-template-columns: 1fr;
  }

  .span-2 {
    grid-column: span 1;
  }

  .artwork-card {
    flex-direction: column;
  }
}
</style>
