<template>
  <el-dialog v-model="visible" title="键帽生产工单" width="760px" destroy-on-close>
    <div v-if="record" ref="sheetContainerRef" class="work-order-sheet">
      <div class="sheet-header">
        <div class="sheet-title-wrap">
          <div class="sheet-title">键帽定制生产工单</div>
          <div class="sheet-subtitle">仅生产定制键帽并寄回我方仓库组装，无需整机寄送</div>
        </div>
        <div class="sheet-header-right">
          <div class="work-order-badge">
            <span>工单号</span>
            <strong>{{ record.workOrderNo || '待生成' }}</strong>
          </div>
          <el-tag :type="getCustomizationStatusTagType(record.status)" effect="light">
            {{ getCustomizationStatusLabel(record.status, record.statusText) }}
          </el-tag>
        </div>
      </div>

      <div class="meta-grid">
        <div class="meta-cell">
          <span>定制单号</span>
          <strong>{{ record.customNo || '-' }}</strong>
        </div>
        <div class="meta-cell">
          <span>关联订单号</span>
          <strong>{{ record.orderNo || '-' }}</strong>
        </div>
        <div class="meta-cell">
          <span>工单下发时间</span>
          <strong>{{ dispatchTimeText }}</strong>
        </div>
      </div>

      <div class="sheet-section">
        <div class="section-heading">产品规格与定制图案</div>
        <div class="spec-artwork-box">
          <div class="artwork-col">
            <el-image
              v-if="record.customImageUrl"
              class="artwork-thumb"
              :src="record.customImageUrl"
              :preview-src-list="[record.customImageUrl]"
              fit="cover"
              preview-teleported
            />
            <div v-else class="artwork-thumb artwork-empty">暂无图案</div>
            <el-button
              v-if="record.customImageUrl"
              type="primary"
              link
              :icon="Download"
              @click="downloadCustomizationImage(record.customImageUrl, record.customNo)"
            >
              下载高清原图
            </el-button>
          </div>
          <div class="spec-col">
            <div class="spec-row">
              <span>产品名称：</span><strong>{{ record.productName || '-' }}</strong>
            </div>
            <div class="spec-row"><span>SKU 规格：</span>{{ record.skuName || '-' }}</div>
            <div class="spec-row">
              <span>定制数量：</span><strong>{{ record.quantity ?? 1 }}</strong>
            </div>
            <div class="spec-row"><span>定制要求：</span>{{ record.customRemark || '无特殊要求' }}</div>
          </div>
        </div>
      </div>

      <div class="sheet-section">
        <div class="section-heading">对接厂家与生产信息</div>
        <div class="factory-grid">
          <div class="factory-cell"><span>对接厂家：</span>{{ record.factoryName || '-' }}</div>
          <div class="factory-cell"><span>厂家联系人：</span>{{ record.factoryContact || '-' }}</div>
          <div class="factory-cell"><span>厂家外部单号：</span>{{ record.factoryOrderNo || '-' }}</div>
          <div class="factory-cell factory-span-2"><span>生产备注：</span>{{ record.factoryRemark || '无' }}</div>
        </div>
      </div>

      <div class="return-highlight">
        <div class="return-badge">我方仓库键帽回寄收货信息</div>
        <div class="return-address">
          {{ record.warehouseReturnAddress || '未填写仓库回寄收货信息，请在「更新工单」中补充后同步厂家' }}
        </div>
        <div class="return-tip">
          厂家生产完成后请按上述信息寄回定制键帽，随货请附带工单号（{{
            record.workOrderNo || record.customNo
          }}）便于仓库收货核对。
        </div>
      </div>
    </div>

    <template #footer>
      <div class="dialog-footer">
        <el-button @click="visible = false">关闭</el-button>
        <div class="footer-actions">
          <el-button :icon="DocumentCopy" @click="copyWorkOrderText">复制工单文本</el-button>
          <el-button type="primary" :icon="Printer" @click="printWorkOrder">打印 / 导出 PDF</el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { DocumentCopy, Download, Printer } from '@element-plus/icons-vue';
import {
  formatCustomizationDateTime,
  getCustomizationStatusLabel,
  getCustomizationStatusTagType,
  type ShopOrderCustomizationRow
} from '@/api/types/shop_system/shopOrderCustomization';
import { downloadCustomizationImage } from '@/utils/customization';

defineOptions({
  name: 'WorkOrderPreviewDialog'
});

const visible = ref(false);
const record = ref<ShopOrderCustomizationRow | null>(null);
const sheetContainerRef = ref<HTMLElement | null>(null);

const dispatchTimeText = computed(() => {
  if (!record.value) return '-';
  return formatCustomizationDateTime(record.value.productionStartTime || record.value.auditTime);
});

const escapeHtml = (value?: string | number | null): string => {
  const str = value === 0 ? '0' : String(value || '');
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
};

const sanitizeImageUrl = (url?: string | null): string => {
  const trimmed = (url || '').trim();
  if (!trimmed) return '';
  try {
    const parsed = new URL(trimmed, window.location.origin);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
    return '';
  } catch {
    return '';
  }
};

const buildWorkOrderText = (row: ShopOrderCustomizationRow): string => {
  const imageUrl = row.customImageUrl ? sanitizeImageUrl(row.customImageUrl) || row.customImageUrl : '';
  const lines = [
    '【键帽定制生产工单】',
    `工单号：${row.workOrderNo || '待生成'}`,
    `定制单号：${row.customNo || '-'}`,
    `关联订单号：${row.orderNo || '-'}`,
    `下发时间：${formatCustomizationDateTime(row.productionStartTime || row.auditTime)}`,
    `产品名称：${row.productName || '-'}`,
    `SKU 规格：${row.skuName || '-'}`,
    `定制数量：${row.quantity ?? 1}`,
    `买家定制要求：${row.customRemark || '无'}`,
    imageUrl ? `图案原图链接：${imageUrl}` : '图案原图链接：-',
    `对接厂家：${row.factoryName || '-'}`,
    `厂家联系人：${row.factoryContact || '-'}`,
    `厂家单号：${row.factoryOrderNo || '-'}`,
    `生产备注：${row.factoryRemark || '无'}`,
    `我方仓库回寄收货信息：${row.warehouseReturnAddress || '未填写'}`,
    `随货核对说明：键帽生产完成后请按上述地址寄回我方仓库，并在包裹内/面单注明工单号 ${row.workOrderNo || row.customNo || ''}`
  ];
  return lines.join('\n');
};

const copyWithTextareaFallback = (text: string): boolean => {
  const textarea = document.createElement('textarea');
  textarea.value = text;
  textarea.setAttribute('readonly', 'true');
  textarea.style.position = 'fixed';
  textarea.style.left = '-9999px';
  const container = sheetContainerRef.value || document.body;
  container.appendChild(textarea);
  textarea.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  } finally {
    textarea.remove();
  }
  return ok;
};

const copyWorkOrderText = async () => {
  if (!record.value) return;
  const text = buildWorkOrderText(record.value);
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      ElMessage.success('工单文本已复制到剪贴板');
      return;
    }
  } catch {
    // Fallback below
  }

  if (copyWithTextareaFallback(text)) {
    ElMessage.success('工单文本已复制到剪贴板');
  } else {
    ElMessage.error('复制失败，请手动选中文本复制');
  }
};

const printWorkOrder = () => {
  if (!record.value) return;
  const row = record.value;
  const win = window.open('', '_blank', 'width=920,height=780');
  if (!win) {
    ElMessage.warning('打印窗口被浏览器拦截，请允许弹出窗口后重试');
    return;
  }

  const safeWorkOrderNo = escapeHtml(row.workOrderNo || '待生成');
  const safeCustomNo = escapeHtml(row.customNo || '-');
  const safeOrderNo = escapeHtml(row.orderNo || '-');
  const safeDispatchTime = escapeHtml(formatCustomizationDateTime(row.productionStartTime || row.auditTime));
  const safeStatus = escapeHtml(getCustomizationStatusLabel(row.status, row.statusText));
  const safeProductName = escapeHtml(row.productName || '-');
  const safeSkuName = escapeHtml(row.skuName || '-');
  const safeQty = escapeHtml(row.quantity ?? 1);
  const safeCustomRemark = escapeHtml(row.customRemark || '无特殊要求');
  const safeFactoryName = escapeHtml(row.factoryName || '-');
  const safeFactoryContact = escapeHtml(row.factoryContact || '-');
  const safeFactoryOrderNo = escapeHtml(row.factoryOrderNo || '-');
  const safeFactoryRemark = escapeHtml(row.factoryRemark || '无');
  const safeReturnAddress = escapeHtml(row.warehouseReturnAddress || '未填写仓库回寄收货信息');
  const safeImageUrl = sanitizeImageUrl(row.customImageUrl);
  const safeImageHref = safeImageUrl ? escapeHtml(safeImageUrl) : '';

  const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>键帽生产工单 - ${safeWorkOrderNo}</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 28px;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
      color: #1f2937;
      background: #ffffff;
      line-height: 1.6;
    }
    .sheet {
      max-width: 820px;
      margin: 0 auto;
      border: 1.5px solid #1f2937;
      border-radius: 6px;
      padding: 22px 24px;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      padding-bottom: 14px;
      border-bottom: 2px solid #1f2937;
    }
    .title {
      font-size: 22px;
      font-weight: 700;
      letter-spacing: 0.5px;
    }
    .subtitle {
      font-size: 12px;
      color: #4b5563;
      margin-top: 4px;
    }
    .header-meta {
      text-align: right;
      font-size: 13px;
    }
    .wo-no {
      font-size: 16px;
      font-weight: 700;
    }
    .grid-3 {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      margin: 14px 0;
    }
    .cell {
      border: 1px solid #d1d5db;
      border-radius: 4px;
      padding: 8px 10px;
      font-size: 13px;
      white-space: pre-wrap;
      word-break: break-all;
    }
    .cell .label {
      display: block;
      font-size: 11px;
      color: #6b7280;
    }
    .section {
      margin-top: 16px;
    }
    .section-title {
      font-size: 14px;
      font-weight: 700;
      padding-left: 8px;
      border-left: 3px solid #1f2937;
      margin-bottom: 10px;
    }
    .spec-box {
      display: flex;
      gap: 18px;
      border: 1px solid #d1d5db;
      border-radius: 4px;
      padding: 12px;
    }
    .artwork-box {
      width: 150px;
      flex-shrink: 0;
      text-align: center;
    }
    .artwork-box img {
      width: 140px;
      height: 140px;
      object-fit: contain;
      border: 1px solid #e5e7eb;
      border-radius: 4px;
      background: #f9fafb;
    }
    .artwork-empty {
      width: 140px;
      height: 140px;
      line-height: 140px;
      border: 1px dashed #d1d5db;
      color: #9ca3af;
      font-size: 12px;
      margin: 0 auto;
    }
    .spec-list {
      flex: 1;
      font-size: 13px;
    }
    .spec-list p {
      margin: 0 0 6px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .spec-list .label {
      color: #6b7280;
    }
    .url-line {
      font-size: 11px;
      color: #4b5563;
      word-break: break-all;
      margin-top: 6px;
    }
    .grid-2 {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 10px;
    }
    .span-2 {
      grid-column: span 2;
    }
    .return-box {
      margin-top: 16px;
      border: 2px solid #b45309;
      background: #fffbeb;
      border-radius: 6px;
      padding: 12px 14px;
    }
    .return-title {
      font-size: 13px;
      font-weight: 700;
      color: #92400e;
      margin-bottom: 4px;
    }
    .return-addr {
      font-size: 15px;
      font-weight: 700;
      color: #111827;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .return-note {
      margin-top: 6px;
      font-size: 12px;
      color: #78350f;
    }
    .footer-sign {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 12px;
      margin-top: 18px;
      padding-top: 12px;
      border-top: 1px dashed #9ca3af;
      font-size: 12px;
      color: #4b5563;
    }
    @media print {
      body { padding: 0; }
      .sheet { border-width: 1px; }
    }
  </style>
</head>
<body>
  <div class="sheet">
    <div class="header">
      <div>
        <div class="title">键帽定制生产工单</div>
        <div class="subtitle">仅定制生产键帽并回寄我方仓库组装</div>
      </div>
      <div class="header-meta">
        <div class="wo-no">工单号：${safeWorkOrderNo}</div>
        <div>状态：${safeStatus}</div>
      </div>
    </div>

    <div class="grid-3">
      <div class="cell"><span class="label">定制单号</span><strong>${safeCustomNo}</strong></div>
      <div class="cell"><span class="label">关联订单号</span><strong>${safeOrderNo}</strong></div>
      <div class="cell"><span class="label">下发时间</span><strong>${safeDispatchTime}</strong></div>
    </div>

    <div class="section">
      <div class="section-title">产品规格与定制图案</div>
      <div class="spec-box">
        <div class="artwork-box">
          ${safeImageHref ? `<img id="wo-artwork" src="${safeImageHref}" alt="定制图案" />` : '<div class="artwork-empty">暂无图案</div>'}
        </div>
        <div class="spec-list">
          <p><span class="label">产品名称：</span><strong>${safeProductName}</strong></p>
          <p><span class="label">SKU 规格：</span>${safeSkuName}</p>
          <p><span class="label">定制数量：</span><strong>${safeQty}</strong></p>
          <p><span class="label">买家定制要求：</span>${safeCustomRemark}</p>
          ${safeImageHref ? `<div class="url-line"><span class="label">原图链接：</span>${safeImageHref}</div>` : ''}
        </div>
      </div>
    </div>

    <div class="section">
      <div class="section-title">对接厂家信息</div>
      <div class="grid-2">
        <div class="cell"><span class="label">对接厂家名称</span>${safeFactoryName}</div>
        <div class="cell"><span class="label">厂家联系人</span>${safeFactoryContact}</div>
        <div class="cell"><span class="label">厂家外部单号</span>${safeFactoryOrderNo}</div>
        <div class="cell"><span class="label">工单核对号</span>${safeWorkOrderNo}</div>
        <div class="cell span-2"><span class="label">生产备注</span>${safeFactoryRemark}</div>
      </div>
    </div>

    <div class="return-box">
      <div class="return-title">我方仓库键帽回寄收货信息</div>
      <div class="return-addr">${safeReturnAddress}</div>
      <div class="return-note">请随货标注工单号 ${safeWorkOrderNo} 与定制单号 ${safeCustomNo}，以便我方仓库验收与整机组装。</div>
    </div>

    <div class="footer-sign">
      <div>厂家发出确认：________________</div>
      <div>仓库开箱验收：________________</div>
      <div>组装核对完成：________________</div>
    </div>
  </div>
</body>
</html>`;

  win.document.open();
  win.document.write(html);
  win.document.close();

  let printed = false;
  const triggerPrint = () => {
    if (printed || win.closed) return;
    printed = true;
    win.focus();
    win.print();
  };

  if (safeImageHref) {
    const img = win.document.getElementById('wo-artwork') as HTMLImageElement | null;
    if (img && !img.complete) {
      img.onload = triggerPrint;
      img.onerror = triggerPrint;
      setTimeout(triggerPrint, 1200);
      return;
    }
  }
  setTimeout(triggerPrint, 150);
};

const open = (row: ShopOrderCustomizationRow) => {
  record.value = row;
  visible.value = true;
};

defineExpose({
  open
});
</script>

<style scoped lang="scss">
.work-order-sheet {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.sheet-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 14px;
  border-bottom: 2px solid #ebeef5;
}

.sheet-title {
  font-size: 18px;
  font-weight: 700;
  color: #303133;
}

.sheet-subtitle {
  margin-top: 4px;
  font-size: 12px;
  color: #909399;
}

.sheet-header-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.work-order-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 6px;
  background: #ecf5ff;
  color: #409eff;
  font-size: 13px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.meta-cell,
.factory-cell {
  padding: 10px 12px;
  border-radius: 8px;
  background: #f6f8fb;
  color: #606266;
  font-size: 13px;
  word-break: break-word;
}

.factory-cell,
.spec-row {
  white-space: pre-wrap;
}

.meta-cell span,
.factory-cell span,
.spec-row span {
  color: #909399;
}

.meta-cell span {
  display: block;
  font-size: 12px;
  margin-bottom: 4px;
}

.meta-cell strong {
  color: #303133;
  font-size: 14px;
}

.sheet-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.section-heading {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
  padding-left: 8px;
  border-left: 3px solid #409eff;
}

.spec-artwork-box {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 14px;
  border-radius: 10px;
  background: #f6f8fb;
}

.artwork-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.artwork-thumb {
  width: 104px;
  height: 104px;
  border-radius: 8px;
  background: #ebeef5;
}

.artwork-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #909399;
  font-size: 12px;
}

.spec-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
  color: #303133;
  line-height: 1.6;
  word-break: break-word;
}

.factory-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.factory-span-2 {
  grid-column: span 2;
}

.return-highlight {
  padding: 14px 16px;
  border-radius: 10px;
  border: 1px solid #f3d19e;
  background: #fdf6ec;
}

.return-badge {
  font-size: 13px;
  font-weight: 700;
  color: #b88230;
  margin-bottom: 6px;
}

.return-address {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.return-tip {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
}

.dialog-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}

.footer-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

@media (max-width: 680px) {
  .meta-grid,
  .factory-grid {
    grid-template-columns: 1fr;
  }

  .factory-span-2 {
    grid-column: span 1;
  }

  .spec-artwork-box {
    flex-direction: column;
  }
}
</style>
