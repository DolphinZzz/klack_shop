export const CUSTOMIZATION_MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024;
export const CUSTOMIZATION_MAX_REMARK_LENGTH = 500;
export const CUSTOMIZATION_ACCEPT = '.jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp';

const ALLOWED_EXTENSIONS = new Set(['jpg', 'jpeg', 'png', 'webp']);
const ALLOWED_MIME_TYPES = new Set(['image/jpeg', 'image/jpg', 'image/png', 'image/webp']);

const STATUS_LABEL_MAP: Record<number, string> = {
  0: '待支付',
  1: '待审核确认',
  2: '审核驳回待重传',
  3: '定制键帽生产中',
  6: '键帽已寄回仓库待组装',
  4: '定制键帽已组装完成',
  5: '已取消'
};

export type CustomizationTagType = 'info' | 'warning' | 'danger' | 'primary' | 'success';

const STATUS_TAG_TYPE_MAP: Record<number, CustomizationTagType> = {
  0: 'info',
  1: 'warning',
  2: 'danger',
  3: 'primary',
  6: 'primary',
  4: 'success',
  5: 'info'
};

export function validateCustomizationImageFile(file: File): string | null {
  if (!file || file.size <= 0) {
    return '请选择有效的定制图案图片';
  }
  if (file.size > CUSTOMIZATION_MAX_IMAGE_SIZE_BYTES) {
    return '定制图案图片大小不能超过 10MB';
  }

  const fileName = file.name || '';
  const dotIdx = fileName.lastIndexOf('.');
  const extension = dotIdx >= 0 ? fileName.slice(dotIdx + 1).trim().toLowerCase() : '';
  if (!extension || !ALLOWED_EXTENSIONS.has(extension)) {
    return '仅支持上传 jpg、jpeg、png、webp 格式的图片';
  }

  const mimeType = (file.type || '').trim().toLowerCase();
  if (mimeType && !ALLOWED_MIME_TYPES.has(mimeType)) {
    return '仅支持上传 jpg、jpeg、png、webp 格式的图片';
  }

  return null;
}

export function normalizeCustomizationRemark(value?: string | null): string | undefined {
  const trimmed = (value || '').trim();
  if (!trimmed) return undefined;
  return trimmed.slice(0, CUSTOMIZATION_MAX_REMARK_LENGTH);
}

export function getCustomizationStatusLabel(status?: number | null, statusText?: string | null): string {
  if (statusText && statusText.trim()) {
    return statusText;
  }
  if (status == null) return '-';
  return STATUS_LABEL_MAP[status] || '-';
}

export function getCustomizationStatusTagType(status?: number | null): CustomizationTagType {
  if (status == null) return 'info';
  return STATUS_TAG_TYPE_MAP[status] || 'info';
}
