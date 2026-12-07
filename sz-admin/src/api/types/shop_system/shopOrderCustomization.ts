import type { IPageQuery } from '@/api/types';

export const CUSTOMIZATION_MAX_REMARK_LENGTH = 500;
export const CUSTOMIZATION_MAX_FACTORY_NAME_LENGTH = 120;
export const CUSTOMIZATION_MAX_FACTORY_CONTACT_LENGTH = 120;
export const CUSTOMIZATION_MAX_WAREHOUSE_ADDRESS_LENGTH = 300;
export const CUSTOMIZATION_MAX_FACTORY_ORDER_NO_LENGTH = 80;
export const CUSTOMIZATION_MAX_RETURN_EXPRESS_LENGTH = 80;
export const CUSTOMIZATION_MAX_RETURN_TRACKING_LENGTH = 80;

export const CUSTOMIZATION_STATUS = {
  PENDING_PAYMENT: 0,
  PENDING_AUDIT: 1,
  REJECTED: 2,
  IN_PRODUCTION: 3,
  COMPLETED: 4,
  CANCELLED: 5,
  KEYCAPS_SHIPPED: 6
} as const;

export type CustomizationStatusTagType = 'info' | 'warning' | 'danger' | 'primary' | 'success';

export type CustomizationStatusOption = {
  value: number;
  label: string;
  tabLabel: string;
  tagType: CustomizationStatusTagType;
};

export const CUSTOMIZATION_STATUS_META: Record<number, CustomizationStatusOption> = {
  [CUSTOMIZATION_STATUS.PENDING_PAYMENT]: {
    value: CUSTOMIZATION_STATUS.PENDING_PAYMENT,
    label: '待支付',
    tabLabel: '待支付',
    tagType: 'info'
  },
  [CUSTOMIZATION_STATUS.PENDING_AUDIT]: {
    value: CUSTOMIZATION_STATUS.PENDING_AUDIT,
    label: '待审核确认',
    tabLabel: '待审核确认',
    tagType: 'warning'
  },
  [CUSTOMIZATION_STATUS.REJECTED]: {
    value: CUSTOMIZATION_STATUS.REJECTED,
    label: '审核驳回待重传',
    tabLabel: '审核驳回',
    tagType: 'danger'
  },
  [CUSTOMIZATION_STATUS.IN_PRODUCTION]: {
    value: CUSTOMIZATION_STATUS.IN_PRODUCTION,
    label: '键帽工单生产中',
    tabLabel: '键帽工单生产中',
    tagType: 'primary'
  },
  [CUSTOMIZATION_STATUS.KEYCAPS_SHIPPED]: {
    value: CUSTOMIZATION_STATUS.KEYCAPS_SHIPPED,
    label: '键帽已寄回待签收',
    tabLabel: '键帽已寄回',
    tagType: 'warning'
  },
  [CUSTOMIZATION_STATUS.COMPLETED]: {
    value: CUSTOMIZATION_STATUS.COMPLETED,
    label: '已签收并组装完成',
    tabLabel: '已签收并组装完成',
    tagType: 'success'
  },
  [CUSTOMIZATION_STATUS.CANCELLED]: {
    value: CUSTOMIZATION_STATUS.CANCELLED,
    label: '已取消',
    tabLabel: '已取消',
    tagType: 'info'
  }
};

export const CUSTOMIZATION_STATUS_OPTIONS: CustomizationStatusOption[] = [
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.PENDING_AUDIT],
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.REJECTED],
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.IN_PRODUCTION],
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.KEYCAPS_SHIPPED],
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.COMPLETED],
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.PENDING_PAYMENT],
  CUSTOMIZATION_STATUS_META[CUSTOMIZATION_STATUS.CANCELLED]
];

export const CUSTOMIZATION_STATUS_TABS: Array<{ name: string; label: string }> = [
  { name: 'all', label: '全部' },
  ...CUSTOMIZATION_STATUS_OPTIONS.map(item => ({
    name: String(item.value),
    label: item.tabLabel
  }))
];

export function getCustomizationStatusLabel(status?: number | null, statusText?: string | null): string {
  if (statusText && statusText.trim()) {
    return statusText.trim();
  }
  if (status !== null && status !== undefined && CUSTOMIZATION_STATUS_META[status]) {
    return CUSTOMIZATION_STATUS_META[status].label;
  }
  return '-';
}

export function getCustomizationStatusTagType(status?: number | null): CustomizationStatusTagType {
  if (status !== null && status !== undefined && CUSTOMIZATION_STATUS_META[status]) {
    return CUSTOMIZATION_STATUS_META[status].tagType;
  }
  return 'info';
}

export function formatCustomizationDateTime(value?: string | null): string {
  if (!value) return '-';
  return String(value).replace('T', ' ');
}

export function normalizeCustomizationText(value?: string | null): string | undefined {
  const trimmed = (value || '').trim();
  return trimmed ? trimmed : undefined;
}

export function buildCustomizationImageFilename(customNo?: string | null, imageUrl?: string | null): string {
  const cleanUrl = (imageUrl || '').split('#')[0].split('?')[0].trim();
  const pathSegment = cleanUrl.split('/').pop() || '';
  const dotIndex = pathSegment.lastIndexOf('.');
  const ext = dotIndex >= 0 && dotIndex < pathSegment.length - 1 ? pathSegment.slice(dotIndex + 1).toLowerCase() : '';
  const base = (customNo || '').trim();
  if (base && ext) {
    return `${base}.${ext}`;
  }
  if (base) {
    return `${base}.png`;
  }
  return pathSegment || 'customization-image.png';
}

export function computeCustomizationSummary(list?: ShopOrderCustomizationRow[] | null): {
  hasCustomization: boolean;
  summaryStatus: number | null;
  summaryText: string | null;
  allCompleted: boolean;
} {
  if (!list || !list.length) {
    return {
      hasCustomization: false,
      summaryStatus: null,
      summaryText: null,
      allCompleted: false
    };
  }
  const statuses = new Set(list.map(item => item.status).filter((s): s is number => typeof s === 'number'));
  const allCompleted = list.every(item => item.status === CUSTOMIZATION_STATUS.COMPLETED);

  let summaryStatus: number | null = null;
  if (statuses.has(CUSTOMIZATION_STATUS.REJECTED)) {
    summaryStatus = CUSTOMIZATION_STATUS.REJECTED;
  } else if (statuses.has(CUSTOMIZATION_STATUS.PENDING_PAYMENT)) {
    summaryStatus = CUSTOMIZATION_STATUS.PENDING_PAYMENT;
  } else if (statuses.has(CUSTOMIZATION_STATUS.PENDING_AUDIT)) {
    summaryStatus = CUSTOMIZATION_STATUS.PENDING_AUDIT;
  } else if (statuses.has(CUSTOMIZATION_STATUS.IN_PRODUCTION)) {
    summaryStatus = CUSTOMIZATION_STATUS.IN_PRODUCTION;
  } else if (statuses.has(CUSTOMIZATION_STATUS.KEYCAPS_SHIPPED)) {
    summaryStatus = CUSTOMIZATION_STATUS.KEYCAPS_SHIPPED;
  } else if (allCompleted) {
    summaryStatus = CUSTOMIZATION_STATUS.COMPLETED;
  } else if (statuses.has(CUSTOMIZATION_STATUS.CANCELLED)) {
    summaryStatus = CUSTOMIZATION_STATUS.CANCELLED;
  } else {
    summaryStatus = list[0].status ?? null;
  }

  return {
    hasCustomization: true,
    summaryStatus,
    summaryText: summaryStatus === null ? null : getCustomizationStatusLabel(summaryStatus),
    allCompleted
  };
}

export type ShopOrderCustomizationQuery = IPageQuery & {
  status?: number;
  orderNo?: string;
  customNo?: string;
  workOrderNo?: string;
  returnTrackingNo?: string;
  factoryName?: string;
  keyword?: string;
};

export type ShopOrderCustomizationRow = {
  id: number;
  customNo: string;
  workOrderNo?: string | null;
  orderId: number;
  orderNo: string;
  cartId: number;
  uid: number;
  productId: number;
  skuId: number;
  productName: string;
  skuName: string;
  quantity: number;
  customImageUrl: string;
  customRemark?: string | null;
  status: number;
  statusText?: string | null;
  rejectReason?: string | null;
  auditRemark?: string | null;
  auditBy?: number | null;
  auditByName?: string | null;
  auditTime?: string | null;
  factoryName?: string | null;
  factoryContact?: string | null;
  warehouseReturnAddress?: string | null;
  factoryOrderNo?: string | null;
  factoryRemark?: string | null;
  returnExpressCompany?: string | null;
  returnTrackingNo?: string | null;
  returnShipTime?: string | null;
  warehouseReceiveBy?: number | null;
  warehouseReceiveByName?: string | null;
  warehouseReceiveTime?: string | null;
  warehouseRemark?: string | null;
  productionStartTime?: string | null;
  productionFinishTime?: string | null;
  createTime?: string | null;
  updateTime?: string | null;
  orderStatus?: number | null;
  paid?: number | null;
  payTime?: string | null;
  realName?: string | null;
  userPhone?: string | null;
  userAddress?: string | null;
};

export type ShopOrderCustomizationApproveDTO = {
  factoryName: string;
  factoryContact?: string;
  warehouseReturnAddress?: string;
  factoryOrderNo?: string;
  auditRemark?: string;
  factoryRemark?: string;
};

export type ShopOrderCustomizationRejectDTO = {
  rejectReason: string;
  auditRemark?: string;
};

export type ShopOrderCustomizationUpdateFactoryDTO = {
  factoryName: string;
  factoryContact?: string;
  warehouseReturnAddress?: string;
  factoryOrderNo?: string;
  factoryRemark?: string;
};

export type ShopOrderCustomizationShipKeycapsDTO = {
  returnExpressCompany: string;
  returnTrackingNo?: string;
  factoryOrderNo?: string;
  factoryRemark?: string;
};

export type ShopOrderCustomizationReworkDTO = {
  reworkReason: string;
  factoryRemark?: string;
};

export type ShopOrderCustomizationCompleteDTO = {
  warehouseRemark?: string;
  factoryRemark?: string;
};
