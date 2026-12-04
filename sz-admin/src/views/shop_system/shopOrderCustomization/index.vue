<template>
  <div class="table-box">
    <ProTable
      ref="proTableRef"
      title="定制订单管理"
      :indent="20"
      :columns="columns"
      :search-columns="searchColumns"
      :request-api="getTableList"
      row-key="id"
      @search="handleTableSearch"
      @reset="handleTableReset"
    >
      <template #tableHeader>
        <div class="custom-header">
          <el-tabs v-model="activeStatusTab" class="custom-status-tabs" @tab-change="handleStatusTabChange">
            <el-tab-pane v-for="item in CUSTOMIZATION_STATUS_TABS" :key="item.name" :name="item.name" :label="item.label" />
          </el-tabs>
        </div>
      </template>

      <template #orderNo="{ row }">
        <el-button v-if="row.orderNo" type="primary" link @click="openOrderDetail(row.orderNo)">
          {{ row.orderNo }}
        </el-button>
        <span v-else>-</span>
      </template>

      <template #realName="{ row }">
        <div class="customer-cell">
          <div>{{ row.realName || '-' }}</div>
          <div v-if="row.uid !== undefined && row.uid !== null" class="customer-uid">ID: {{ row.uid }}</div>
        </div>
      </template>

      <template #productName="{ row }">
        <div class="goods-cell">
          <div class="goods-title">{{ row.productName || '-' }}</div>
          <div class="goods-sku">{{ row.skuName || '-' }} × {{ row.quantity ?? 1 }}</div>
        </div>
      </template>

      <template #customImageUrl="{ row }">
        <div v-if="row.customImageUrl" class="artwork-cell">
          <el-image
            class="artwork-thumb"
            :src="row.customImageUrl"
            :preview-src-list="[row.customImageUrl]"
            fit="cover"
            preview-teleported
          />
          <el-button type="primary" link :icon="Download" @click="downloadCustomizationImage(row.customImageUrl, row.customNo)">
            下载原图
          </el-button>
        </div>
        <span v-else>-</span>
      </template>

      <template #customRemark="{ row }">
        <span>{{ row.customRemark || '-' }}</span>
      </template>

      <template #status="{ row }">
        <el-tag :type="getCustomizationStatusTagType(row.status)" effect="light">
          {{ getCustomizationStatusLabel(row.status, row.statusText) }}
        </el-tag>
      </template>

      <template #factoryName="{ row }">
        <span>{{ row.factoryName || '-' }}</span>
      </template>

      <template #factoryOrderNo="{ row }">
        <span>{{ row.factoryOrderNo || '-' }}</span>
      </template>

      <template #updateTime="{ row }">
        <span>{{ formatCustomizationDateTime(row.updateTime) }}</span>
      </template>

      <template #operation="{ row }">
        <el-button v-auth="'shop.order.customization.query_table'" type="primary" link :icon="View" @click="openDetail(row)">
          详情
        </el-button>
        <template v-if="Number(row.status) === CUSTOMIZATION_STATUS.PENDING_AUDIT">
          <el-button
            v-auth="'shop.order.customization.audit'"
            type="primary"
            link
            :icon="Select"
            @click="openDialog('approve', row)"
          >
            审核通过
          </el-button>
          <el-button
            v-auth="'shop.order.customization.audit'"
            type="danger"
            link
            :icon="CloseBold"
            @click="openDialog('reject', row)"
          >
            驳回
          </el-button>
        </template>
        <template v-if="Number(row.status) === CUSTOMIZATION_STATUS.IN_PRODUCTION">
          <el-button
            v-auth="'shop.order.customization.production'"
            type="primary"
            link
            :icon="EditPen"
            @click="openDialog('factory', row)"
          >
            更新厂家
          </el-button>
          <el-button
            v-auth="'shop.order.customization.production'"
            type="success"
            link
            :icon="Finished"
            @click="openDialog('complete', row)"
          >
            标记完工
          </el-button>
        </template>
      </template>
    </ProTable>

    <CustomizationDetailDrawer ref="detailDrawerRef" @view-order="openOrderDetail" />
    <CustomizationAuditDialog ref="auditDialogRef" @success="handleDialogSuccess" />
    <ShopOrderDetailDrawer ref="orderDetailDrawerRef" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { CloseBold, Download, EditPen, Finished, Select, View } from '@element-plus/icons-vue';
import ProTable from '@/components/ProTable/index.vue';
import { getShopOrderCustomizationListApi } from '@/api/modules/shop_system/shopOrderCustomization';
import {
  CUSTOMIZATION_STATUS,
  CUSTOMIZATION_STATUS_OPTIONS,
  CUSTOMIZATION_STATUS_TABS,
  formatCustomizationDateTime,
  getCustomizationStatusLabel,
  getCustomizationStatusTagType,
  type ShopOrderCustomizationQuery,
  type ShopOrderCustomizationRow
} from '@/api/types/shop_system/shopOrderCustomization';
import type { ColumnProps, ProTableInstance, SearchProps } from '@/components/ProTable/interface';
import { downloadCustomizationImage } from '@/utils/customization';
import CustomizationDetailDrawer from '@/views/shop_system/shopOrderCustomization/components/CustomizationDetailDrawer.vue';
import CustomizationAuditDialog, {
  type CustomizationDialogMode
} from '@/views/shop_system/shopOrderCustomization/components/CustomizationAuditDialog.vue';
import ShopOrderDetailDrawer from '@/views/shop_system/shopOrder/components/ShopOrderDetailDrawer.vue';

defineOptions({
  name: 'ShopOrderCustomization'
});

const proTableRef = ref<ProTableInstance>();
const detailDrawerRef = ref<InstanceType<typeof CustomizationDetailDrawer>>();
const auditDialogRef = ref<InstanceType<typeof CustomizationAuditDialog>>();
const orderDetailDrawerRef = ref<InstanceType<typeof ShopOrderDetailDrawer>>();
const activeStatusTab = ref('all');

const columns: ColumnProps<ShopOrderCustomizationRow>[] = [
  { prop: 'customNo', label: '定制单号', minWidth: 185 },
  { prop: 'orderNo', label: '订单号', minWidth: 195 },
  { prop: 'realName', label: '客户', minWidth: 130 },
  { prop: 'productName', label: '商品与规格', minWidth: 230, showOverflowTooltip: false },
  { prop: 'customImageUrl', label: '定制图案', minWidth: 150, showOverflowTooltip: false },
  { prop: 'customRemark', label: '客户备注', minWidth: 160, showOverflowTooltip: true },
  {
    prop: 'status',
    label: '定制状态',
    minWidth: 135,
    tag: true,
    enum: CUSTOMIZATION_STATUS_OPTIONS,
    fieldNames: {
      label: 'label',
      value: 'value',
      tagType: 'tagType'
    }
  },
  { prop: 'factoryName', label: '对接厂家', minWidth: 140, showOverflowTooltip: true },
  { prop: 'factoryOrderNo', label: '厂家单号', minWidth: 150, showOverflowTooltip: true },
  { prop: 'updateTime', label: '更新时间', minWidth: 170 },
  { prop: 'operation', label: '操作', width: 250, fixed: 'right' }
];

const searchColumns: SearchProps[] = [
  { prop: 'keyword', label: '关键词', el: 'input', props: { placeholder: '定制单号/订单号/商品/厂家/客户' } },
  { prop: 'customNo', label: '定制单号', el: 'input' },
  { prop: 'orderNo', label: '订单号', el: 'input' },
  { prop: 'factoryName', label: '对接厂家', el: 'input' },
  {
    prop: 'status',
    label: '定制状态',
    el: 'select',
    enum: CUSTOMIZATION_STATUS_OPTIONS,
    fieldNames: {
      label: 'label',
      value: 'value',
      tagType: 'tagType'
    }
  }
];

const getTableList = (params: ShopOrderCustomizationQuery) => {
  return getShopOrderCustomizationListApi(params);
};

const handleStatusTabChange = (name: string | number) => {
  if (!proTableRef.value) return;

  const tabName = String(name);
  activeStatusTab.value = tabName;
  if (tabName === 'all') {
    delete (proTableRef.value.searchParam as ShopOrderCustomizationQuery).status;
  } else {
    (proTableRef.value.searchParam as ShopOrderCustomizationQuery).status = Number(tabName);
  }
  proTableRef.value.search();
};

const handleTableSearch = () => {
  const status = (proTableRef.value?.searchParam as ShopOrderCustomizationQuery | undefined)?.status;
  activeStatusTab.value = status === undefined || status === null || String(status) === '' ? 'all' : String(status);
};

const handleTableReset = () => {
  activeStatusTab.value = 'all';
};

const openDetail = (row: ShopOrderCustomizationRow) => {
  if (!row.id) return;
  detailDrawerRef.value?.open(row.id);
};

const openDialog = (mode: CustomizationDialogMode, row: ShopOrderCustomizationRow) => {
  auditDialogRef.value?.open(mode, row);
};

const openOrderDetail = (orderNo: string) => {
  if (!orderNo) return;
  orderDetailDrawerRef.value?.open(orderNo);
};

const handleDialogSuccess = () => {
  proTableRef.value?.getTableList();
};
</script>

<style scoped lang="scss">
.custom-header {
  width: 100%;
  padding: 0 2px 8px;
}

.custom-status-tabs {
  margin-bottom: 0;
}

:deep(.custom-status-tabs .el-tabs__header) {
  margin: 0;
}

:deep(.custom-status-tabs .el-tabs__nav-wrap::after) {
  height: 1px;
  background-color: var(--el-border-color-lighter);
}

:deep(.custom-status-tabs .el-tabs__item) {
  height: 34px;
  line-height: 34px;
  padding: 0 18px;
  font-size: 14px;
}

.customer-cell,
.goods-cell {
  text-align: left;
  line-height: 1.5;
}

.customer-uid,
.goods-sku {
  color: #909399;
  font-size: 12px;
}

.goods-title {
  color: #303133;
  font-weight: 500;
}

.artwork-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.artwork-thumb {
  width: 52px;
  height: 52px;
  border-radius: 8px;
  flex-shrink: 0;
  background: #f2f3f5;
}
</style>
