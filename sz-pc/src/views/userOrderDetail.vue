<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage, type UploadProps, type UploadRequestOptions } from 'element-plus';
import {
  confirmUserOrderReceiptApi,
  createCartItemApi,
  deleteUserOrderApi,
  getUserOrderDetailApi,
  reuploadOrderCustomizationApi,
  submitUserOrderEvaluateApi,
  uploadCustomizationImageApi,
  type OrderCustomizationItem,
  type UserOrderDetail,
  type UserOrderEvaluateParams
} from '@/api';
import { useCartStore } from '@/stores/modules/cart';
import UserCenterScaffold from '@/components/UserCenterScaffold.vue';
import { showConfirmDialog } from '@/utils/confirm';
import {
  CUSTOMIZATION_ACCEPT,
  CUSTOMIZATION_MAX_REMARK_LENGTH,
  getCustomizationStatusLabel,
  getCustomizationStatusTagType,
  normalizeCustomizationRemark,
  validateCustomizationImageFile
} from '@/utils/customization';

const route = useRoute();
const router = useRouter();
const cartStore = useCartStore();

const fallbackImage =
  'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="120" height="120" viewBox="0 0 120 120"%3E%3Crect width="120" height="120" rx="10" fill="%23f4f4f2"/%3E%3Cpath d="M34 72h52" stroke="%23c9c9c0" stroke-width="5" stroke-linecap="round"/%3E%3Cpath d="M40 52h40" stroke="%23c9c9c0" stroke-width="5" stroke-linecap="round"/%3E%3C/svg%3E';

const loading = ref(false);
const rebuying = ref(false);
const deleting = ref(false);
const detailOrder = ref<UserOrderDetail | null>(null);
const evaluateVisible = ref(false);
const evaluateLoading = ref(false);
const evaluateForm = ref<UserOrderEvaluateParams>({
  orderNo: '',
  score: 5,
  content: ''
});

type ReuploadDraft = {
  customImageUrl: string;
  customRemark: string;
  uploading: boolean;
  submitting: boolean;
};

const reuploadDrafts = reactive<Record<number, ReuploadDraft>>({});

const customizationList = computed<OrderCustomizationItem[]>(() => detailOrder.value?.customizationList || []);

const currentOrderNo = computed(() => {
  const raw = route.query.orderNo;
  if (Array.isArray(raw)) return raw[0] || '';
  return typeof raw === 'string' ? raw : '';
});

const productTotal = computed(() => {
  const list = detailOrder.value?.orderInfoList || [];
  return list.reduce((sum, item) => sum + calcItemTotal(item.price, item.cartNum), 0);
});

const statusDescription = computed(() => {
  const order = detailOrder.value;
  if (!order) return '-';
  if (order.canPay) return '订单已提交，请在有效时间内完成支付，超时后订单将自动取消。';
  if (order.canConfirmReceipt) return '外设包裹已发出，请留意物流动态，签收后可确认收货。';
  if (order.canEvaluate) return '订单已签收完成，分享你的真实使用体验与手感评测。';
  if (order.displayTab === 'pending_shipment') return '工坊正在为你质检备货，完成后将第一时间发出。';
  if (order.displayTab === 'cancelled') return '订单已取消，如需相同配置可直接点击再次购买。';
  return '订单已完成，相关配置与履约记录将持续保留。';
});

function calcItemTotal(price?: string | number | null, cartNum?: number | null) {
  return Number(price || 0) * Number(cartNum || 0);
}

function formatPrice(value?: string | number | null) {
  return Number(value || 0).toFixed(2);
}

function formatDateTime(value?: string) {
  if (!value) return '-';
  return value.replace('T', ' ');
}

function formatPayType(value?: string) {
  if (value === 'wxpay') return '微信支付';
  if (value === 'alipay') return '支付宝支付';
  if (value === 'yue') return '余额支付';
  return value || '-';
}

function toOrderList() {
  router.push('/user/order/list');
}

function toProduct(productId?: number) {
  if (!productId) return;
  router.push(`/product/${productId}`);
}

function openAfterSale() {
  const order = detailOrder.value;
  if (!order) return;
  if (order.canApplyAfterSale) {
    router.push({
      path: '/user/service/after-sale',
      query: { orderNo: order.orderNo, mode: 'apply' }
    });
    return;
  }
  if (order.afterSaleId) {
    router.push({
      path: '/user/service/after-sale',
      query: { afterSaleId: String(order.afterSaleId) }
    });
  }
}

function goPay(orderNo: string) {
  router.push({ path: '/order_payment', query: { orderNo } });
}

function resetReuploadDrafts(list: OrderCustomizationItem[]) {
  Object.keys(reuploadDrafts).forEach(key => {
    delete reuploadDrafts[Number(key)];
  });
  list.forEach(item => {
    if (item.status === 2) {
      reuploadDrafts[item.id] = {
        customImageUrl: '',
        customRemark: item.customRemark || '',
        uploading: false,
        submitting: false
      };
    }
  });
}

function ensureReuploadDraft(item: OrderCustomizationItem): ReuploadDraft {
  if (!reuploadDrafts[item.id]) {
    reuploadDrafts[item.id] = {
      customImageUrl: '',
      customRemark: item.customRemark || '',
      uploading: false,
      submitting: false
    };
  }
  return reuploadDrafts[item.id];
}

function canReuploadItem(item: OrderCustomizationItem) {
  const order = detailOrder.value;
  if (!order) return false;
  return item.status === 2 && Number(order.paid ?? 0) === 1 && Number(order.status ?? -1) === 0;
}

const beforeReuploadImage: UploadProps['beforeUpload'] = rawFile => {
  const errorMessage = validateCustomizationImageFile(rawFile);
  if (errorMessage) {
    ElMessage.warning(errorMessage);
    return false;
  }
  return true;
};

async function handleReuploadImageUpload(item: OrderCustomizationItem, options: UploadRequestOptions) {
  const draft = ensureReuploadDraft(item);
  draft.uploading = true;
  try {
    const res = await uploadCustomizationImageApi(options.file as File);
    const url = (res.data?.url || '').trim();
    if (!url) {
      ElMessage.error('图片上传失败，未获取到文件地址');
      options.onError(new Error('missing upload url') as Parameters<UploadRequestOptions['onError']>[0]);
      return;
    }
    draft.customImageUrl = url;
    ElMessage.success('新图案上传成功');
    options.onSuccess(res.data);
  } catch (error) {
    options.onError(error as Parameters<UploadRequestOptions['onError']>[0]);
  } finally {
    draft.uploading = false;
  }
}

function clearReuploadImage(item: OrderCustomizationItem) {
  const draft = ensureReuploadDraft(item);
  draft.customImageUrl = '';
}

async function submitReupload(item: OrderCustomizationItem) {
  if (!canReuploadItem(item)) return;
  const draft = ensureReuploadDraft(item);
  if (draft.uploading) {
    ElMessage.warning('新图案正在上传中，请稍候');
    return;
  }
  const imageUrl = draft.customImageUrl.trim();
  if (!imageUrl) {
    ElMessage.warning('请先上传新的定制图案');
    return;
  }

  draft.submitting = true;
  try {
    await reuploadOrderCustomizationApi(item.id, {
      customImageUrl: imageUrl,
      customRemark: normalizeCustomizationRemark(draft.customRemark)
    });
    ElMessage.success('已重新提交定制图案，请等待审核');
    await loadOrderDetail();
  } finally {
    draft.submitting = false;
  }
}

async function loadOrderDetail() {
  const orderNo = currentOrderNo.value;
  if (!orderNo) {
    ElMessage.error('缺少订单号');
    router.replace('/user/order/list');
    return;
  }

  loading.value = true;
  resetReuploadDrafts([]);
  try {
    const res = await getUserOrderDetailApi(orderNo);
    detailOrder.value = res.data || null;
    resetReuploadDrafts(detailOrder.value?.customizationList || []);
  } finally {
    loading.value = false;
  }
}

async function buyAgain() {
  const order = detailOrder.value;
  if (!order) return;

  const items = (order.orderInfoList || []).filter(item => item.productId && item.skuId);
  if (!items.length) {
    ElMessage.warning('当前订单缺少可再次购买的商品');
    return;
  }

  rebuying.value = true;
  try {
    for (const item of items) {
      await createCartItemApi({
        productId: item.productId,
        skuId: item.skuId,
        cartNum: Math.max(1, Number(item.cartNum || 1))
      });
    }
    await cartStore.fetchCount();
    ElMessage.success('外设已重新加入购物车');
    router.push('/cart');
  } finally {
    rebuying.value = false;
  }
}

async function removeOrder() {
  const order = detailOrder.value;
  if (!order) return;

  try {
    await showConfirmDialog('确认删除该订单吗？删除后将不再显示。', '删除确认', { type: 'warning' });
  } catch {
    return;
  }

  deleting.value = true;
  try {
    await deleteUserOrderApi(order.orderNo);
    ElMessage.success('订单已删除');
    router.replace('/user/order/list');
  } finally {
    deleting.value = false;
  }
}

function openEvaluate(orderNo: string) {
  evaluateForm.value = {
    orderNo,
    score: 5,
    content: ''
  };
  evaluateVisible.value = true;
}

async function confirmReceipt(orderNo: string) {
  try {
    await showConfirmDialog('确认当前订单已签收吗？确认后可进入评价。', '签收确认', { type: 'warning' });
  } catch {
    return;
  }

  await confirmUserOrderReceiptApi(orderNo);
  ElMessage.success('已确认收货');
  await loadOrderDetail();
  openEvaluate(orderNo);
}

async function submitEvaluate() {
  const content = evaluateForm.value.content.trim();
  if (!content) {
    ElMessage.warning('请输入评价内容');
    return;
  }

  evaluateLoading.value = true;
  try {
    await submitUserOrderEvaluateApi({
      orderNo: evaluateForm.value.orderNo,
      score: evaluateForm.value.score || 5,
      content
    });
    ElMessage.success('评价提交成功');
    evaluateVisible.value = false;
    await loadOrderDetail();
  } finally {
    evaluateLoading.value = false;
  }
}

watch(currentOrderNo, (next, prev) => {
  if (!next || next === prev) return;
  void loadOrderDetail();
});

onMounted(async () => {
  await Promise.all([loadOrderDetail(), cartStore.fetchCount()]);
});
</script>

<template>
  <UserCenterScaffold
    active-menu="orders"
    crumb-section="我的订单"
    crumb-label="订单详情"
    title="订单详情"
    :description="currentOrderNo ? `订单编号：${currentOrderNo}` : ''"
  >
    <template #toolbar-extra>
      <el-button @click="toOrderList">返回订单列表</el-button>
    </template>

    <div class="detail-body" v-loading="loading">
      <template v-if="detailOrder">
        <section class="status-card">
          <div>
            <span class="status-pill">{{ detailOrder.displayStatus }}</span>
            <p class="status-desc">{{ statusDescription }}</p>
          </div>
          <div class="status-pay kc-mono">
            <span>PAID AMOUNT</span>
            <strong>¥{{ formatPrice(detailOrder.payPrice) }}</strong>
          </div>
        </section>

        <section class="info-two-col">
          <div class="info-block">
            <h3>订单基础信息</h3>
            <div class="kv-row"><span>订单编号</span><strong class="kc-mono">{{ detailOrder.orderNo }}</strong></div>
            <div class="kv-row"><span>订单类型</span><strong>{{ detailOrder.orderTypeLabel || (Number(detailOrder.orderType || 0) === 1 ? '闪购订单' : '常规订单') }}</strong></div>
            <div class="kv-row"><span>下单时间</span><strong class="kc-mono">{{ formatDateTime(detailOrder.createTime) }}</strong></div>
            <div class="kv-row"><span>支付时间</span><strong class="kc-mono">{{ formatDateTime(detailOrder.payTime) }}</strong></div>
            <div class="kv-row"><span>支付方式</span><strong>{{ formatPayType(detailOrder.payType) }}</strong></div>
            <div class="kv-row"><span>外设件数</span><strong class="kc-mono">{{ detailOrder.totalNum || 0 }} 件</strong></div>
          </div>

          <div class="info-block">
            <h3>收货与物流</h3>
            <div class="kv-row"><span>收货人</span><strong>{{ detailOrder.realName || '-' }}</strong></div>
            <div class="kv-row"><span>联系电话</span><strong class="kc-mono">{{ detailOrder.userPhone || '-' }}</strong></div>
            <div class="kv-row"><span>收货地址</span><strong>{{ detailOrder.userAddress || '-' }}</strong></div>
            <div class="kv-row"><span>物流公司</span><strong>{{ detailOrder.expressName || '-' }}</strong></div>
            <div class="kv-row"><span>快递单号</span><strong class="kc-mono">{{ detailOrder.expressNo || '-' }}</strong></div>
          </div>
        </section>

        <section class="info-block">
          <h3>外设清单</h3>
          <div class="goods-table">
            <div class="goods-head goods-grid">
              <span>外设信息</span>
              <span>单价</span>
              <span>数量</span>
              <span>小计</span>
            </div>
            <div
              v-for="item in detailOrder.orderInfoList"
              :key="`${detailOrder.orderNo}-${item.skuId}-${item.productId}`"
              class="goods-row goods-grid"
            >
              <div class="goods-item-main">
                <img :src="item.image || fallbackImage" :alt="item.productName" @click="toProduct(item.productId)" />
                <div>
                  <button type="button" class="goods-name" @click="toProduct(item.productId)">{{ item.productName }}</button>
                  <p class="goods-sku kc-mono">{{ item.sku || '标准配置' }}</p>
                </div>
              </div>
              <span class="kc-mono">¥{{ formatPrice(item.price) }}</span>
              <span class="kc-mono">×{{ item.cartNum || 0 }}</span>
              <strong class="kc-mono goods-sub">¥{{ formatPrice(calcItemTotal(item.price, item.cartNum)) }}</strong>
            </div>
          </div>
        </section>

        <section v-if="customizationList.length" class="info-block custom-section">
          <div class="custom-section-head">
            <h3>客制化图案与制作进度</h3>
            <div class="custom-section-meta">
              <el-tag
                v-if="detailOrder.customizationSummaryText"
                size="small"
                :type="getCustomizationStatusTagType(detailOrder.customizationSummaryStatus)"
                effect="light"
                round
              >
                {{ detailOrder.customizationSummaryText }}
              </el-tag>
              <span class="custom-count kc-mono">{{ customizationList.length }} 项定制</span>
            </div>
          </div>

          <div class="custom-item-list">
            <article v-for="item in customizationList" :key="item.id" class="custom-item-card">
              <div class="custom-item-head">
                <div class="custom-item-title">
                  <strong>{{ item.productName || '-' }}</strong>
                  <span class="custom-item-sku kc-mono">{{ item.skuName || '标准配置' }} × {{ item.quantity || 1 }}</span>
                  <span class="custom-item-no kc-mono">定制单号：{{ item.customNo }}</span>
                </div>
                <el-tag :type="getCustomizationStatusTagType(item.status)" effect="light" round>
                  {{ getCustomizationStatusLabel(item.status, item.statusText) }}
                </el-tag>
              </div>

              <el-alert
                v-if="item.status === 2"
                class="custom-reject-alert"
                type="error"
                :closable="false"
                show-icon
                title="图案审核驳回，请重新上传"
                :description="item.rejectReason || '请按要求调整图案后重新提交审核'"
              />

              <div class="custom-item-body">
                <div class="custom-image-col">
                  <el-image
                    v-if="item.customImageUrl"
                    class="custom-item-img"
                    :src="item.customImageUrl"
                    :preview-src-list="[item.customImageUrl]"
                    fit="cover"
                    preview-teleported
                  />
                  <span class="custom-image-tip">点击图案可放大预览</span>
                </div>

                <div class="custom-meta-col">
                  <div class="kv-row">
                    <span>定制备注</span>
                    <strong>{{ item.customRemark || '无' }}</strong>
                  </div>
                  <div v-if="item.factoryName" class="kv-row">
                    <span>对接厂家</span>
                    <strong>{{ item.factoryName }}</strong>
                  </div>
                  <div v-if="item.factoryOrderNo" class="kv-row">
                    <span>厂家单号</span>
                    <strong class="kc-mono">{{ item.factoryOrderNo }}</strong>
                  </div>
                  <div v-if="item.auditTime" class="kv-row">
                    <span>审核时间</span>
                    <strong class="kc-mono">{{ formatDateTime(item.auditTime) }}</strong>
                  </div>
                  <div v-if="item.productionStartTime" class="kv-row">
                    <span>投产时间</span>
                    <strong class="kc-mono">{{ formatDateTime(item.productionStartTime) }}</strong>
                  </div>
                  <div v-if="item.productionFinishTime" class="kv-row">
                    <span>完工时间</span>
                    <strong class="kc-mono">{{ formatDateTime(item.productionFinishTime) }}</strong>
                  </div>
                  <div v-if="item.factoryRemark" class="kv-row">
                    <span>制作说明</span>
                    <strong>{{ item.factoryRemark }}</strong>
                  </div>
                </div>
              </div>

              <div v-if="canReuploadItem(item)" class="reupload-panel">
                <div class="reupload-head">
                  <strong>重新上传图案</strong>
                  <span class="kc-mono">JPG / JPEG / PNG / WEBP · ≤ 10MB</span>
                </div>

                <div class="reupload-body">
                  <div class="reupload-upload-col">
                    <div v-if="ensureReuploadDraft(item).customImageUrl" class="reupload-preview-box">
                      <el-image
                        class="reupload-preview-img"
                        :src="ensureReuploadDraft(item).customImageUrl"
                        :preview-src-list="[ensureReuploadDraft(item).customImageUrl]"
                        fit="cover"
                        preview-teleported
                      />
                      <div class="reupload-preview-actions">
                        <el-upload
                          action="#"
                          :show-file-list="false"
                          :disabled="ensureReuploadDraft(item).uploading || ensureReuploadDraft(item).submitting"
                          :accept="CUSTOMIZATION_ACCEPT"
                          :before-upload="beforeReuploadImage"
                          :http-request="(opts: UploadRequestOptions) => handleReuploadImageUpload(item, opts)"
                        >
                          <el-button size="small" :loading="ensureReuploadDraft(item).uploading">替换新图</el-button>
                        </el-upload>
                        <el-button
                          size="small"
                          type="danger"
                          plain
                          :disabled="ensureReuploadDraft(item).uploading || ensureReuploadDraft(item).submitting"
                          @click="clearReuploadImage(item)"
                        >
                          清除
                        </el-button>
                      </div>
                    </div>

                    <el-upload
                      v-else
                      class="reupload-uploader"
                      action="#"
                      :show-file-list="false"
                      :disabled="ensureReuploadDraft(item).uploading || ensureReuploadDraft(item).submitting"
                      :accept="CUSTOMIZATION_ACCEPT"
                      :before-upload="beforeReuploadImage"
                      :http-request="(opts: UploadRequestOptions) => handleReuploadImageUpload(item, opts)"
                    >
                      <div class="reupload-empty">
                        <el-icon class="reupload-empty-icon"><Plus /></el-icon>
                        <span>{{ ensureReuploadDraft(item).uploading ? '新图案上传中...' : '点击上传新图案' }}</span>
                      </div>
                    </el-upload>
                  </div>

                  <div class="reupload-form-col">
                    <el-input
                      v-model="ensureReuploadDraft(item).customRemark"
                      type="textarea"
                      :rows="3"
                      :maxlength="CUSTOMIZATION_MAX_REMARK_LENGTH"
                      show-word-limit
                      :disabled="ensureReuploadDraft(item).submitting"
                      placeholder="选填：更新定制备注说明（最多 500 字）"
                    />
                    <div class="reupload-submit-row">
                      <el-button
                        type="danger"
                        size="small"
                        :loading="ensureReuploadDraft(item).submitting"
                        :disabled="!ensureReuploadDraft(item).customImageUrl.trim() || ensureReuploadDraft(item).uploading"
                        @click="submitReupload(item)"
                      >
                        提交重传
                      </el-button>
                    </div>
                  </div>
                </div>
              </div>
            </article>
          </div>
        </section>

        <section class="info-two-col">
          <div class="info-block">
            <h3>费用明细</h3>
            <div class="kv-row"><span>外设总额</span><strong class="kc-mono">¥{{ formatPrice(productTotal) }}</strong></div>
            <div class="kv-row"><span>物流运费</span><strong class="kc-mono">¥{{ formatPrice(detailOrder.freightTotalFee) }}</strong></div>
            <div class="kv-row total"><span>实付款</span><strong class="kc-mono">¥{{ formatPrice(detailOrder.payPrice) }}</strong></div>
          </div>

          <div class="info-block">
            <h3>订单履约轨迹</h3>
            <div v-if="detailOrder.orderStatusList?.length" class="timeline-list">
              <div
                v-for="(item, index) in detailOrder.orderStatusList"
                :key="`${item.changeType}-${index}`"
                class="timeline-item"
              >
                <span class="tl-dot" />
                <div>
                  <div class="tl-msg">{{ item.changeMessage || item.changeType || '-' }}</div>
                  <div class="tl-time kc-mono">{{ formatDateTime(item.createTime) }}</div>
                </div>
              </div>
            </div>
            <el-empty v-else description="暂无履约轨迹" :image-size="68" />
          </div>
        </section>

        <section class="detail-actions">
          <div class="action-total">
            合计 <strong class="kc-mono">¥{{ formatPrice(detailOrder.payPrice) }}</strong>
          </div>
          <div class="action-btns">
            <el-button v-if="detailOrder.canDelete" :loading="deleting" @click="removeOrder">删除订单</el-button>
            <el-button v-if="detailOrder.canBuyAgain" :loading="rebuying" @click="buyAgain">再次购买</el-button>
            <el-button v-if="detailOrder.canApplyAfterSale" @click="openAfterSale">申请售后</el-button>
            <el-button v-else-if="detailOrder.afterSaleId" @click="openAfterSale">查看售后</el-button>
            <el-button v-if="detailOrder.canConfirmReceipt" type="danger" @click="confirmReceipt(detailOrder.orderNo)">确认收货</el-button>
            <el-button v-if="detailOrder.canEvaluate" type="danger" @click="openEvaluate(detailOrder.orderNo)">去评价</el-button>
            <el-button v-if="detailOrder.canPay" type="danger" @click="goPay(detailOrder.orderNo)">立即支付</el-button>
          </div>
        </section>
      </template>

      <el-empty v-else description="未找到该订单信息">
        <el-button type="primary" @click="toOrderList">返回订单列表</el-button>
      </el-empty>
    </div>

    <el-dialog v-model="evaluateVisible" title="订单评价" width="520px" destroy-on-close>
      <div class="evaluate-dialog">
        <p class="evaluate-order-no kc-mono">ORDER NO. {{ evaluateForm.orderNo || '-' }}</p>
        <div class="evaluate-field">
          <span class="evaluate-label">外设评分</span>
          <el-rate v-model="evaluateForm.score" />
        </div>
        <div class="evaluate-field block">
          <span class="evaluate-label">体验反馈</span>
          <el-input
            v-model="evaluateForm.content"
            type="textarea"
            :rows="5"
            maxlength="200"
            show-word-limit
            placeholder="分享手感、做工或桌搭体验..."
          />
        </div>
      </div>
      <template #footer>
        <el-button @click="evaluateVisible = false">取消</el-button>
        <el-button type="danger" :loading="evaluateLoading" @click="submitEvaluate">提交评价</el-button>
      </template>
    </el-dialog>
  </UserCenterScaffold>
</template>

<style scoped lang="scss">
.detail-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.status-card {
  padding: 22px 24px;
  border-radius: 20px;
  background: var(--kc-carbon);
  color: #ffffff;
  box-shadow: var(--kc-shadow-md);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}

.status-pill {
  display: inline-block;
  padding: 4px 12px;
  border-radius: 999px;
  background: var(--kc-accent);
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}

.status-desc {
  margin: 10px 0 0;
  font-size: 13px;
  color: #a4a9b8;
  line-height: 1.6;
}

.status-pay {
  text-align: right;
  flex-shrink: 0;
}

.status-pay span {
  display: block;
  font-size: 10px;
  letter-spacing: 0.12em;
  color: #8c919f;
}

.status-pay strong {
  font-size: 28px;
  color: var(--kc-accent);
}

.info-two-col {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.info-block {
  padding: 20px 22px;
  border-radius: 18px;
  background: var(--kc-surface-muted);
}

.info-block h3 {
  margin: 0 0 14px;
  font-size: 15px;
  color: var(--kc-text);
}

.kv-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 6px 0;
  font-size: 13px;
}

.kv-row span {
  color: var(--kc-text-muted);
  flex-shrink: 0;
}

.kv-row strong {
  color: var(--kc-text);
  text-align: right;
  font-weight: 600;
}

.kv-row.total {
  margin-top: 10px;
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--kc-surface);
  box-shadow: var(--kc-shadow-sm);
}

.kv-row.total strong {
  font-size: 20px;
  color: var(--kc-accent);
}

.goods-table {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.goods-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 96px 64px 104px;
  align-items: center;
  gap: 12px;
}

.goods-head {
  padding: 4px 12px;
  font-size: 12px;
  color: var(--kc-text-muted);
  font-weight: 600;
}

.goods-row {
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--kc-surface);
  box-shadow: var(--kc-shadow-sm);
  font-size: 13px;
  color: var(--kc-text-secondary);
}

.goods-item-main {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.goods-item-main img {
  width: 60px;
  height: 60px;
  object-fit: cover;
  border-radius: 10px;
  outline: 1px solid oklch(0 0 0 / 0.08);
  outline-offset: -1px;
  cursor: pointer;
}

.goods-name {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--kc-text);
  font-size: 14px;
  font-weight: 600;
  text-align: left;
  cursor: pointer;
}

.goods-sku {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--kc-text-muted);
}

.goods-sub {
  color: var(--kc-text);
}

.timeline-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.timeline-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--kc-surface);
}

.tl-dot {
  width: 8px;
  height: 8px;
  margin-top: 5px;
  border-radius: 999px;
  background: var(--kc-accent);
  flex-shrink: 0;
}

.tl-msg {
  font-size: 13px;
  color: var(--kc-text);
}

.tl-time {
  margin-top: 3px;
  font-size: 11px;
  color: var(--kc-text-muted);
}

.detail-actions {
  padding: 16px 20px;
  border-radius: 18px;
  background: var(--kc-surface-muted);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.action-total {
  font-size: 14px;
  color: var(--kc-text-secondary);
}

.action-total strong {
  margin-left: 6px;
  font-size: 22px;
  color: var(--kc-accent);
}

.action-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.action-btns :deep(.el-button) {
  border-radius: 999px;
}

.action-btns :deep(.el-button + .el-button) {
  margin-left: 0;
}

.evaluate-order-no {
  margin: 0 0 14px;
  font-size: 12px;
  color: var(--kc-text-muted);
}

.evaluate-field {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.evaluate-field.block {
  flex-direction: column;
  align-items: stretch;
}

.evaluate-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--kc-text);
}

.custom-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.custom-section-head h3 {
  margin: 0;
}

.custom-section-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.custom-count {
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--kc-surface);
  font-size: 11px;
  color: var(--kc-text-muted);
}

.custom-item-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.custom-item-card {
  padding: 16px 18px;
  border-radius: 16px;
  background: var(--kc-surface);
  box-shadow: var(--kc-shadow-sm);
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.custom-item-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.custom-item-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.custom-item-title strong {
  font-size: 14px;
  color: var(--kc-text);
}

.custom-item-sku,
.custom-item-no {
  font-size: 12px;
  color: var(--kc-text-muted);
}

.custom-reject-alert {
  border-radius: 12px;
}

.custom-item-body {
  display: grid;
  grid-template-columns: 128px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.custom-image-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}

.custom-item-img {
  width: 120px;
  height: 120px;
  border-radius: 12px;
  outline: 1px solid oklch(0 0 0 / 0.08);
  outline-offset: -1px;
  cursor: zoom-in;
}

.custom-image-tip {
  font-size: 11px;
  color: var(--kc-text-muted);
}

.custom-meta-col {
  min-width: 0;
}

.reupload-panel {
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--kc-surface-muted);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.reupload-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.reupload-head strong {
  font-size: 13px;
  color: var(--kc-text);
}

.reupload-head span {
  font-size: 11px;
  color: var(--kc-text-muted);
}

.reupload-body {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

.reupload-uploader :deep(.el-upload) {
  width: 100%;
}

.reupload-empty {
  width: 100%;
  min-height: 98px;
  padding: 12px;
  border-radius: 12px;
  border: 1px dashed #d3d7e0;
  background: var(--kc-surface);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--kc-text-secondary);
  cursor: pointer;
}

.reupload-empty:hover {
  border-color: var(--kc-accent);
  color: var(--kc-accent);
}

.reupload-empty-icon {
  font-size: 18px;
}

.reupload-preview-box {
  display: flex;
  align-items: center;
  gap: 10px;
}

.reupload-preview-img {
  width: 96px;
  height: 96px;
  border-radius: 12px;
  outline: 1px solid oklch(0 0 0 / 0.08);
  outline-offset: -1px;
  flex-shrink: 0;
  cursor: zoom-in;
}

.reupload-preview-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.reupload-preview-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.reupload-form-col {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.reupload-submit-row {
  display: flex;
  justify-content: flex-end;
}

@media (hover: hover) {
  .goods-name:hover {
    color: var(--kc-accent);
  }
}

@media (max-width: 860px) {
  .status-card,
  .detail-actions {
    flex-direction: column;
    align-items: flex-start;
  }

  .status-pay {
    text-align: left;
  }

  .info-two-col {
    grid-template-columns: 1fr;
  }

  .goods-head {
    display: none;
  }

  .goods-grid {
    grid-template-columns: 1fr;
  }

  .custom-item-body,
  .reupload-body {
    grid-template-columns: 1fr;
  }
}
</style>
