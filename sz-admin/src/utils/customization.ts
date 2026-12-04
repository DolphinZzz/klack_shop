import { ElMessage } from 'element-plus';
import { useUrlDownload } from '@/hooks/useUrlDownload';
import { buildCustomizationImageFilename } from '@/api/types/shop_system/shopOrderCustomization';

function triggerAnchorDownload(href: string, filename: string, newTab = false) {
  const link = document.createElement('a');
  link.style.display = 'none';
  link.href = href;
  link.download = filename;
  if (newTab) {
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
  }
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export async function downloadCustomizationImage(imageUrl?: string | null, customNo?: string | null): Promise<void> {
  const url = (imageUrl || '').trim();
  if (!url) {
    ElMessage.warning('暂无可下载的定制图案');
    return;
  }

  const filename = buildCustomizationImageFilename(customNo, url);

  try {
    await useUrlDownload({ url, filename });
    return;
  } catch (err) {
    if (!(err instanceof TypeError)) {
      ElMessage.error(err instanceof Error ? err.message : '下载原图失败');
      return;
    }
  }

  try {
    const res = await fetch(url, { mode: 'cors', credentials: 'omit' });
    if (!res.ok) {
      ElMessage.error(`下载失败: ${res.status}`);
      return;
    }
    const blob = await res.blob();
    const objectUrl = URL.createObjectURL(blob);
    try {
      triggerAnchorDownload(objectUrl, filename);
    } finally {
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    }
  } catch (err) {
    if (err instanceof TypeError) {
      triggerAnchorDownload(url, filename, true);
      return;
    }
    ElMessage.error(err instanceof Error ? err.message : '下载原图失败');
  }
}
