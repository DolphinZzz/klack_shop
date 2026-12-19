<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  ArrowLeft,
  ArrowRight,
  Close,
  FullScreen,
  Loading,
  Picture,
  RefreshLeft,
  RefreshRight,
  ScaleToOriginal,
  TopRight,
  ZoomIn,
  ZoomOut
} from '@element-plus/icons-vue';
import { normalizeSafeHttpImageUrl, type ChatMarkdownImage } from '@/utils/markdown';

const MIN_SCALE = 0.25;
const MAX_SCALE = 4;
const ZOOM_STEP = 0.25;
const WHEEL_ZOOM_STEP = 0.15;

const props = withDefaults(
  defineProps<{
    visible: boolean;
    images: ChatMarkdownImage[];
    initialIndex?: number;
  }>(),
  {
    initialIndex: 0
  }
);

const emit = defineEmits<{
  (e: 'update:visible', value: boolean): void;
  (e: 'close'): void;
}>();

const currentIndex = ref(0);
const scale = ref(1);
const fitMode = ref<'fit' | 'actual'>('fit');
const offsetX = ref(0);
const offsetY = ref(0);
const loadState = ref<'loading' | 'loaded' | 'error'>('loading');
const imageRenderKey = ref(0);
const imageMounted = ref(true);
const isDragging = ref(false);
const imgRef = ref<HTMLImageElement | null>(null);

let dragStartX = 0;
let dragStartY = 0;
let dragOriginX = 0;
let dragOriginY = 0;
let hasDraggedMoved = false;
let isScrollLocked = false;
let previousBodyOverflow = '';
let isKeyListenerBound = false;
let retryTimer: number | null = null;

const totalImages = computed(() => props.images.length);
const hasMultipleImages = computed(() => totalImages.value > 1);
const isOpen = computed(() => props.visible && totalImages.value > 0);

const currentImage = computed<ChatMarkdownImage | null>(() => {
  if (!totalImages.value) return null;
  const clamped = Math.min(Math.max(currentIndex.value, 0), totalImages.value - 1);
  return props.images[clamped] ?? null;
});

const currentSafeUrl = computed<string | null>(() =>
  normalizeSafeHttpImageUrl(currentImage.value?.url)
);

const currentCaption = computed(() => {
  const alt = (currentImage.value?.alt || '').trim();
  if (alt) return alt;
  const title = (currentImage.value?.title || '').trim();
  if (title) return title;
  return `参考图 ${currentIndex.value + 1}`;
});

const progressText = computed(() =>
  hasMultipleImages.value
    ? `图 ${currentIndex.value + 1} / ${totalImages.value}`
    : `图 ${currentIndex.value + 1}`
);

const scalePercentText = computed(() => `${Math.round(scale.value * 100)}%`);
const canPan = computed(() => loadState.value === 'loaded' && (scale.value > 1 || fitMode.value === 'actual'));

const imageTransformStyle = computed(() => ({
  transform: `translate3d(${offsetX.value}px, ${offsetY.value}px, 0) scale(${scale.value})`
}));

const clearRetryTimer = () => {
  if (retryTimer !== null) {
    window.clearTimeout(retryTimer);
    retryTimer = null;
  }
};

const stopDragging = () => {
  if (!isDragging.value) return;
  isDragging.value = false;
  window.removeEventListener('pointermove', handlePointerMove);
  window.removeEventListener('pointerup', handlePointerUp);
  window.removeEventListener('pointercancel', handlePointerUp);
};

const resetTransform = () => {
  stopDragging();
  scale.value = 1;
  fitMode.value = 'fit';
  offsetX.value = 0;
  offsetY.value = 0;
};

const syncCachedImageState = async () => {
  await nextTick();
  const el = imgRef.value;
  if (!el || !currentSafeUrl.value) return;
  if (el.complete && el.naturalWidth > 0) {
    loadState.value = 'loaded';
  }
};

const prepareCurrentImage = () => {
  clearRetryTimer();
  resetTransform();
  imageMounted.value = true;
  imageRenderKey.value += 1;

  if (!currentSafeUrl.value) {
    loadState.value = 'error';
    return;
  }

  loadState.value = 'loading';
  void syncCachedImageState();
};

const clampScale = (next: number) =>
  Math.min(MAX_SCALE, Math.max(MIN_SCALE, Math.round(next * 100) / 100));

const setScale = (next: number) => {
  const clamped = clampScale(next);
  scale.value = clamped;
  if (clamped <= 1 && fitMode.value === 'fit') {
    offsetX.value = 0;
    offsetY.value = 0;
  }
};

const handleZoomIn = () => {
  setScale(scale.value + ZOOM_STEP);
};

const handleZoomOut = () => {
  setScale(scale.value - ZOOM_STEP);
};

const handleToggleActualSize = () => {
  stopDragging();
  if (fitMode.value === 'actual') {
    fitMode.value = 'fit';
    scale.value = 1;
  } else {
    fitMode.value = 'actual';
    scale.value = 1;
  }
  offsetX.value = 0;
  offsetY.value = 0;
};

const handleResetView = () => {
  resetTransform();
};

const handlePrev = () => {
  if (!hasMultipleImages.value) return;
  currentIndex.value = (currentIndex.value - 1 + totalImages.value) % totalImages.value;
  prepareCurrentImage();
};

const handleNext = () => {
  if (!hasMultipleImages.value) return;
  currentIndex.value = (currentIndex.value + 1) % totalImages.value;
  prepareCurrentImage();
};

const handleRetry = () => {
  clearRetryTimer();
  if (!currentSafeUrl.value) {
    loadState.value = 'error';
    return;
  }

  // 不修改原始签名 URL 的 query 参数，而是通过卸载并重新挂载 <img> 触发重新请求
  resetTransform();
  loadState.value = 'loading';
  imageMounted.value = false;
  retryTimer = window.setTimeout(() => {
    retryTimer = null;
    imageRenderKey.value += 1;
    imageMounted.value = true;
    void syncCachedImageState();
  }, 40);
};

const handleImageLoad = () => {
  loadState.value = 'loaded';
};

const handleImageError = () => {
  loadState.value = 'error';
};

const handleWheel = (event: WheelEvent) => {
  if (loadState.value !== 'loaded') return;
  const delta = event.deltaY < 0 ? WHEEL_ZOOM_STEP : -WHEEL_ZOOM_STEP;
  setScale(scale.value + delta);
};

const handleImageDblClick = () => {
  if (loadState.value !== 'loaded') return;
  if (scale.value === 1 && fitMode.value === 'fit') {
    setScale(2);
  } else {
    resetTransform();
  }
};

const handlePointerMove = (event: PointerEvent) => {
  if (!isDragging.value) return;
  const dx = event.clientX - dragStartX;
  const dy = event.clientY - dragStartY;
  if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
    hasDraggedMoved = true;
  }
  offsetX.value = dragOriginX + dx;
  offsetY.value = dragOriginY + dy;
};

const handlePointerUp = () => {
  stopDragging();
};

const handleImagePointerDown = (event: PointerEvent) => {
  if (!canPan.value || event.button !== 0) return;
  event.preventDefault();
  isDragging.value = true;
  hasDraggedMoved = false;
  dragStartX = event.clientX;
  dragStartY = event.clientY;
  dragOriginX = offsetX.value;
  dragOriginY = offsetY.value;
  window.addEventListener('pointermove', handlePointerMove);
  window.addEventListener('pointerup', handlePointerUp);
  window.addEventListener('pointercancel', handlePointerUp);
};

const handleClose = () => {
  emit('update:visible', false);
  emit('close');
};

const handleStageClick = () => {
  if (hasDraggedMoved) {
    hasDraggedMoved = false;
    return;
  }
  handleClose();
};

const handleKeydown = (event: KeyboardEvent) => {
  if (!isOpen.value) return;

  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
    handleClose();
    return;
  }

  if (event.key === 'ArrowLeft' && hasMultipleImages.value) {
    event.preventDefault();
    event.stopPropagation();
    handlePrev();
    return;
  }

  if (event.key === 'ArrowRight' && hasMultipleImages.value) {
    event.preventDefault();
    event.stopPropagation();
    handleNext();
    return;
  }

  if (event.key === '+' || event.key === '=') {
    event.preventDefault();
    handleZoomIn();
    return;
  }

  if (event.key === '-' || event.key === '_') {
    event.preventDefault();
    handleZoomOut();
    return;
  }

  if (event.key === '0') {
    event.preventDefault();
    handleResetView();
  }
};

const lockBodyScroll = () => {
  if (isScrollLocked || typeof document === 'undefined') return;
  previousBodyOverflow = document.body.style.overflow;
  document.body.style.overflow = 'hidden';
  isScrollLocked = true;
};

const unlockBodyScroll = () => {
  if (!isScrollLocked || typeof document === 'undefined') return;
  document.body.style.overflow = previousBodyOverflow;
  previousBodyOverflow = '';
  isScrollLocked = false;
};

const bindKeyListener = () => {
  if (isKeyListenerBound || typeof window === 'undefined') return;
  window.addEventListener('keydown', handleKeydown, true);
  isKeyListenerBound = true;
};

const unbindKeyListener = () => {
  if (!isKeyListenerBound || typeof window === 'undefined') return;
  window.removeEventListener('keydown', handleKeydown, true);
  isKeyListenerBound = false;
};

watch(
  () => [props.visible, props.initialIndex, props.images] as const,
  ([visible, initialIndex, images], prev) => {
    if (!visible || !images.length) {
      clearRetryTimer();
      stopDragging();
      unbindKeyListener();
      unlockBodyScroll();
      return;
    }

    const wasVisible = prev?.[0] ?? false;
    const clampedIndex = Math.min(Math.max(initialIndex ?? 0, 0), images.length - 1);

    if (!wasVisible || prev?.[2] !== images || prev?.[1] !== initialIndex) {
      currentIndex.value = clampedIndex;
      prepareCurrentImage();
    }

    lockBodyScroll();
    bindKeyListener();
  },
  { immediate: true }
);

onBeforeUnmount(() => {
  clearRetryTimer();
  stopDragging();
  unbindKeyListener();
  unlockBodyScroll();
});
</script>

<template>
  <Teleport to="body">
    <Transition name="kc-cs-preview-fade">
      <div
        v-if="isOpen"
        class="kc-cs-preview-overlay"
        role="dialog"
        aria-modal="true"
        :aria-label="`图片预览：${currentCaption}`"
        @click.self="handleClose"
      >
        <!-- 顶部标题与关闭栏 -->
        <header class="kc-cs-preview-header" @click.stop>
          <div class="kc-cs-preview-meta">
            <span class="kc-cs-preview-counter kc-mono">{{ progressText }}</span>
            <span class="kc-cs-preview-caption" :title="currentCaption">{{ currentCaption }}</span>
          </div>
          <button
            type="button"
            class="kc-cs-preview-close"
            title="关闭预览 (Esc)"
            aria-label="关闭图片预览"
            @click="handleClose"
          >
            <el-icon><Close /></el-icon>
          </button>
        </header>

        <!-- 中间主展示区 -->
        <div
          class="kc-cs-preview-stage"
          @click.self="handleStageClick"
          @wheel.prevent="handleWheel"
        >
          <button
            v-if="hasMultipleImages"
            type="button"
            class="kc-cs-preview-nav is-prev"
            title="上一张 (←)"
            aria-label="上一张图片"
            @click.stop="handlePrev"
          >
            <el-icon><ArrowLeft /></el-icon>
          </button>

          <!-- 加载中状态 -->
          <div v-if="loadState === 'loading'" class="kc-cs-preview-status" @click.stop>
            <el-icon class="kc-cs-preview-spinner"><Loading /></el-icon>
            <span>图片加载中...</span>
          </div>

          <!-- 加载失败状态 -->
          <div v-if="loadState === 'error'" class="kc-cs-preview-error" @click.stop>
            <div class="kc-cs-preview-error-icon">
              <el-icon><Picture /></el-icon>
            </div>
            <div class="kc-cs-preview-error-title">图片加载失败</div>
            <div class="kc-cs-preview-error-desc">
              可能是网络波动或图片链接访问受限，请重试或在新窗口打开查看原图。
            </div>
            <div class="kc-cs-preview-error-actions">
              <button type="button" class="kc-cs-preview-action-btn is-primary" @click="handleRetry">
                <el-icon><RefreshRight /></el-icon>
                <span>重试</span>
              </button>
              <a
                v-if="currentSafeUrl"
                class="kc-cs-preview-action-btn"
                :href="currentSafeUrl"
                target="_blank"
                rel="noopener noreferrer"
              >
                <el-icon><TopRight /></el-icon>
                <span>新窗口打开原图</span>
              </a>
            </div>
          </div>

          <!-- 图片实体（完整自适应 object-fit: contain） -->
          <img
            v-if="currentSafeUrl && imageMounted && loadState !== 'error'"
            :key="`${currentIndex}-${imageRenderKey}`"
            ref="imgRef"
            class="kc-cs-preview-img"
            :class="{
              'is-loaded': loadState === 'loaded',
              'is-actual': fitMode === 'actual',
              'is-pannable': canPan,
              'is-dragging': isDragging
            }"
            :src="currentSafeUrl"
            :alt="currentCaption"
            :style="imageTransformStyle"
            draggable="false"
            @click.stop
            @dblclick.stop="handleImageDblClick"
            @pointerdown="handleImagePointerDown"
            @load="handleImageLoad"
            @error="handleImageError"
          />

          <button
            v-if="hasMultipleImages"
            type="button"
            class="kc-cs-preview-nav is-next"
            title="下一张 (→)"
            aria-label="下一张图片"
            @click.stop="handleNext"
          >
            <el-icon><ArrowRight /></el-icon>
          </button>
        </div>

        <!-- 底部缩放控制与说明栏 -->
        <footer class="kc-cs-preview-footer" @click.stop>
          <p v-if="currentImage?.alt" class="kc-cs-preview-footer-caption">
            {{ currentImage.alt }}
          </p>
          <div class="kc-cs-preview-toolbar" role="toolbar" aria-label="图片缩放控制">
            <button
              type="button"
              class="kc-cs-preview-tool-btn"
              title="缩小 (-)"
              aria-label="缩小"
              :disabled="loadState !== 'loaded' || scale <= MIN_SCALE"
              @click="handleZoomOut"
            >
              <el-icon><ZoomOut /></el-icon>
            </button>
            <span class="kc-cs-preview-scale kc-mono">{{ scalePercentText }}</span>
            <button
              type="button"
              class="kc-cs-preview-tool-btn"
              title="放大 (+)"
              aria-label="放大"
              :disabled="loadState !== 'loaded' || scale >= MAX_SCALE"
              @click="handleZoomIn"
            >
              <el-icon><ZoomIn /></el-icon>
            </button>
            <span class="kc-cs-preview-divider" aria-hidden="true" />
            <button
              type="button"
              class="kc-cs-preview-tool-btn"
              :class="{ 'is-active': fitMode === 'actual' }"
              :title="fitMode === 'actual' ? '适配视口' : '1:1 原始尺寸'"
              :aria-label="fitMode === 'actual' ? '适配视口' : '1:1 原始尺寸'"
              :disabled="loadState !== 'loaded'"
              @click="handleToggleActualSize"
            >
              <el-icon>
                <FullScreen v-if="fitMode === 'actual'" />
                <ScaleToOriginal v-else />
              </el-icon>
            </button>
            <button
              type="button"
              class="kc-cs-preview-tool-btn"
              title="还原视图 (0)"
              aria-label="还原视图"
              :disabled="loadState !== 'loaded'"
              @click="handleResetView"
            >
              <el-icon><RefreshLeft /></el-icon>
            </button>
            <template v-if="currentSafeUrl">
              <span class="kc-cs-preview-divider" aria-hidden="true" />
              <a
                class="kc-cs-preview-tool-link"
                :href="currentSafeUrl"
                target="_blank"
                rel="noopener noreferrer"
                title="在新窗口打开原图"
                aria-label="在新窗口打开原图"
              >
                <el-icon><TopRight /></el-icon>
                <span>原图</span>
              </a>
            </template>
          </div>
        </footer>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped lang="scss">
.kc-cs-preview-overlay {
  position: fixed;
  inset: 0;
  z-index: 4000;
  display: flex;
  flex-direction: column;
  background: rgba(15, 16, 20, 0.86);
  backdrop-filter: blur(8px);
  color: #ffffff;
  user-select: none;
}

.kc-cs-preview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 20px;
  background: linear-gradient(180deg, rgba(15, 16, 20, 0.72), rgba(15, 16, 20, 0));
  flex-shrink: 0;
}

.kc-cs-preview-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.kc-cs-preview-counter {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(255, 77, 0, 0.2);
  border: 1px solid rgba(255, 77, 0, 0.45);
  color: #ffb292;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}

.kc-cs-preview-caption {
  font-size: 13px;
  font-weight: 500;
  color: rgba(255, 255, 255, 0.9);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}

.kc-cs-preview-close {
  width: 36px;
  height: 36px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: rgba(255, 255, 255, 0.1);
  color: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color 140ms ease, border-color 140ms ease, transform 100ms ease;
}

.kc-cs-preview-close:hover {
  background: rgba(255, 77, 0, 0.85);
  border-color: rgba(255, 77, 0, 0.95);
}

.kc-cs-preview-close:active {
  transform: scale(0.95);
}

.kc-cs-preview-stage {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  padding: 16px 72px;
}

.kc-cs-preview-img {
  display: block;
  max-width: 100%;
  max-height: 100%;
  width: auto;
  height: auto;
  object-fit: contain;
  border-radius: 8px;
  box-shadow: 0 20px 56px rgba(0, 0, 0, 0.48);
  opacity: 0;
  transition: opacity 160ms ease, transform 120ms ease-out;
  transform-origin: center center;
  touch-action: none;
}

.kc-cs-preview-img.is-loaded {
  opacity: 1;
}

.kc-cs-preview-img.is-actual {
  max-width: none;
  max-height: none;
}

.kc-cs-preview-img.is-pannable {
  cursor: grab;
}

.kc-cs-preview-img.is-dragging {
  cursor: grabbing;
  transition: opacity 160ms ease;
}

.kc-cs-preview-nav {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  z-index: 2;
  width: 42px;
  height: 42px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: rgba(21, 22, 26, 0.72);
  color: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.kc-cs-preview-nav.is-prev {
  left: 18px;
}

.kc-cs-preview-nav.is-next {
  right: 18px;
}

.kc-cs-preview-nav:hover {
  background: var(--kc-accent, #ff4d00);
  border-color: var(--kc-accent, #ff4d00);
}

.kc-cs-preview-status {
  position: absolute;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 10px 18px;
  border-radius: 999px;
  background: rgba(21, 22, 26, 0.8);
  border: 1px solid rgba(255, 255, 255, 0.14);
  font-size: 13px;
  color: rgba(255, 255, 255, 0.88);
}

.kc-cs-preview-spinner {
  font-size: 16px;
  color: var(--kc-accent, #ff4d00);
  animation: kc-cs-preview-spin 1s linear infinite;
}

@keyframes kc-cs-preview-spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.kc-cs-preview-error {
  max-width: 360px;
  width: calc(100% - 32px);
  padding: 24px 22px;
  border-radius: 16px;
  background: rgba(24, 26, 32, 0.92);
  border: 1px solid rgba(255, 255, 255, 0.14);
  text-align: center;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
}

.kc-cs-preview-error-icon {
  width: 44px;
  height: 44px;
  margin: 0 auto 12px;
  border-radius: 12px;
  background: rgba(255, 77, 0, 0.16);
  color: #ff824d;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
}

.kc-cs-preview-error-title {
  font-size: 15px;
  font-weight: 700;
  color: #ffffff;
}

.kc-cs-preview-error-desc {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.6;
  color: rgba(255, 255, 255, 0.7);
}

.kc-cs-preview-error-actions {
  margin-top: 16px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 10px;
}

.kc-cs-preview-action-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  background: rgba(255, 255, 255, 0.08);
  color: #ffffff;
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.kc-cs-preview-action-btn:hover {
  background: rgba(255, 255, 255, 0.16);
}

.kc-cs-preview-action-btn.is-primary {
  background: var(--kc-accent, #ff4d00);
  border-color: var(--kc-accent, #ff4d00);
}

.kc-cs-preview-action-btn.is-primary:hover {
  background: var(--kc-accent-hover, #e44400);
  border-color: var(--kc-accent-hover, #e44400);
}

.kc-cs-preview-footer {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px 20px 20px;
  flex-shrink: 0;
}

.kc-cs-preview-footer-caption {
  margin: 0;
  max-width: min(720px, 100%);
  font-size: 12px;
  line-height: 1.5;
  color: rgba(255, 255, 255, 0.82);
  text-align: center;
  word-break: break-word;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.kc-cs-preview-toolbar {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: 999px;
  background: rgba(21, 22, 26, 0.84);
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
}

.kc-cs-preview-tool-btn {
  width: 32px;
  height: 32px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: rgba(255, 255, 255, 0.88);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease;
}

.kc-cs-preview-tool-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.14);
  color: #ffffff;
}

.kc-cs-preview-tool-btn.is-active {
  background: rgba(255, 77, 0, 0.24);
  color: #ff9c70;
}

.kc-cs-preview-tool-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.kc-cs-preview-scale {
  min-width: 46px;
  text-align: center;
  font-size: 12px;
  font-weight: 600;
  color: rgba(255, 255, 255, 0.88);
}

.kc-cs-preview-divider {
  width: 1px;
  height: 16px;
  background: rgba(255, 255, 255, 0.16);
  margin: 0 2px;
}

.kc-cs-preview-tool-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border-radius: 999px;
  color: rgba(255, 255, 255, 0.88);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  transition: background-color 140ms ease, color 140ms ease;
}

.kc-cs-preview-tool-link:hover {
  background: rgba(255, 255, 255, 0.14);
  color: #ffffff;
}

.kc-cs-preview-fade-enter-active,
.kc-cs-preview-fade-leave-active {
  transition: opacity 160ms ease;
}

.kc-cs-preview-fade-enter-from,
.kc-cs-preview-fade-leave-to {
  opacity: 0;
}

@media (max-width: 640px) {
  .kc-cs-preview-header {
    padding: 12px 14px;
  }

  .kc-cs-preview-stage {
    padding: 12px 16px;
  }

  .kc-cs-preview-nav {
    width: 36px;
    height: 36px;
    font-size: 16px;
  }

  .kc-cs-preview-nav.is-prev {
    left: 10px;
  }

  .kc-cs-preview-nav.is-next {
    right: 10px;
  }
}
</style>
