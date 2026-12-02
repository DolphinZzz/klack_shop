<template>
  <el-drawer
    v-model="visible"
    title="知识库切片与 Metadata 详情"
    size="940px"
    destroy-on-close
    @closed="handleClosed"
  >
    <div v-loading="loading" class="chunk-drawer">
      <section v-if="activeDoc" class="doc-summary-card">
        <div class="doc-title-row">
          <strong class="doc-title">{{ activeDoc.title }}</strong>
          <el-tag :type="categoryOption?.tagType || 'info'" size="small" effect="plain">
            {{ categoryOption?.label || activeDoc.category }}
          </el-tag>
          <el-tag :type="statusOption?.tagType || 'info'" size="small">
            {{ statusOption?.label || activeDoc.status }}
          </el-tag>
        </div>
        <div class="doc-meta-grid">
          <div class="meta-cell">
            <span>文件名</span>
            <code>{{ activeDoc.file_name || '-' }}</code>
          </div>
          <div class="meta-cell">
            <span>父块总数 (PostgreSQL)</span>
            <strong>{{ parentTotal }}</strong>
          </div>
          <div class="meta-cell">
            <span>子块总数 (Milvus)</span>
            <strong>{{ childTotal }}</strong>
          </div>
          <div class="meta-cell">
            <span>解析模式</span>
            <strong>{{ activeDoc.mineru_mode || '-' }}</strong>
          </div>
        </div>
      </section>

      <div class="toolbar-row">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索切片正文、章节名称或 chunk_id..."
          class="keyword-input"
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
        <el-button :icon="RefreshRight" @click="reloadCurrentTab">刷新</el-button>
        <el-tag
          v-if="activeTab === 'child' && filterParentId"
          closable
          type="warning"
          @close="clearParentFilter"
        >
          已筛选父块：{{ filterParentId.slice(0, 8) }}...
        </el-tag>
      </div>

      <el-tabs v-model="activeTab" class="chunk-tabs" @tab-change="handleTabChange">
        <el-tab-pane :label="`父子层级视图 (${parentTotal})`" name="tree">
          <template v-if="parentChunks.length">
            <div v-for="parent in parentChunks" :key="parent.id" class="parent-card">
              <div class="parent-header">
                <div class="parent-title-wrap">
                  <el-tag size="small" type="primary" effect="dark">父块 #{{ parent.metadata.chunk_index + 1 }}</el-tag>
                  <span class="section-path">
                    {{ parent.section_path?.length ? parent.section_path.join(' / ') : parent.clause_name }}
                  </span>
                </div>
                <div class="parent-actions">
                  <el-tag size="small" type="info" effect="plain">页码 P{{ parent.metadata.page }}</el-tag>
                  <el-tag size="small" type="success" effect="plain">子块 {{ parent.child_count }} 条</el-tag>
                  <el-button type="primary" link size="small" @click="jumpToParentChildren(parent.id)">
                    在子块页查看
                  </el-button>
                </div>
              </div>

              <el-descriptions :column="3" size="small" border class="meta-descriptions">
                <el-descriptions-item label="source">{{ parent.metadata.source }}</el-descriptions-item>
                <el-descriptions-item label="filename">{{ parent.metadata.filename }}</el-descriptions-item>
                <el-descriptions-item label="page">{{ parent.metadata.page }}</el-descriptions-item>
                <el-descriptions-item label="chunk_id">
                  <code class="mono-id">{{ parent.metadata.chunk_id }}</code>
                </el-descriptions-item>
                <el-descriptions-item label="chunk_index / total_chunks">
                  {{ parent.metadata.chunk_index }} / {{ parent.metadata.total_chunks }}
                </el-descriptions-item>
                <el-descriptions-item label="chunk_size">{{ parent.metadata.chunk_size }} 字符</el-descriptions-item>
              </el-descriptions>

              <div class="chunk-content-box">{{ parent.content }}</div>

              <el-collapse v-if="parent.children?.length" class="child-collapse">
                <el-collapse-item :name="parent.id">
                  <template #title>
                    <span class="child-collapse-title">
                      展开所属子块（{{ parent.children.length }} 条，关联 parent_id = {{ parent.id }}）
                    </span>
                  </template>
                  <div v-for="child in parent.children" :key="child.id" class="child-item">
                    <div class="child-header">
                      <el-tag size="small" type="warning" effect="light">
                        子块 #{{ child.metadata.chunk_index + 1 }}
                      </el-tag>
                      <span class="child-meta-inline">
                        page={{ child.metadata.page }} · chunk_size={{ child.metadata.chunk_size }} · parent_id={{ child.parent_id }}
                      </span>
                    </div>
                    <el-descriptions :column="3" size="small" border class="meta-descriptions">
                      <el-descriptions-item label="source">{{ child.metadata.source }}</el-descriptions-item>
                      <el-descriptions-item label="filename">{{ child.metadata.filename }}</el-descriptions-item>
                      <el-descriptions-item label="page">{{ child.metadata.page }}</el-descriptions-item>
                      <el-descriptions-item label="chunk_id">
                        <code class="mono-id">{{ child.metadata.chunk_id }}</code>
                      </el-descriptions-item>
                      <el-descriptions-item label="chunk_index / total_chunks">
                        {{ child.metadata.chunk_index }} / {{ child.metadata.total_chunks }}
                      </el-descriptions-item>
                      <el-descriptions-item label="chunk_size">{{ child.metadata.chunk_size }} 字符</el-descriptions-item>
                    </el-descriptions>
                    <div class="chunk-content-box is-child">{{ child.content }}</div>
                  </div>
                </el-collapse-item>
              </el-collapse>
            </div>
          </template>
          <el-empty v-else description="暂无父块切片数据" :image-size="72" />
        </el-tab-pane>

        <el-tab-pane :label="`全量子块视图 (${childTotal})`" name="child">
          <template v-if="childChunks.length">
            <div v-for="child in childChunks" :key="child.id" class="parent-card">
              <div class="parent-header">
                <div class="parent-title-wrap">
                  <el-tag size="small" type="warning" effect="dark">子块 #{{ child.metadata.chunk_index + 1 }}</el-tag>
                  <span class="section-path">
                    {{ child.section_path?.length ? child.section_path.join(' / ') : child.clause_name }}
                  </span>
                </div>
                <div class="parent-actions">
                  <el-tag size="small" type="info" effect="plain">页码 P{{ child.metadata.page }}</el-tag>
                  <el-tag size="small" effect="plain">
                    parent_id: {{ child.parent_id.slice(0, 8) }}...
                  </el-tag>
                </div>
              </div>

              <el-descriptions :column="3" size="small" border class="meta-descriptions">
                <el-descriptions-item label="source">{{ child.metadata.source }}</el-descriptions-item>
                <el-descriptions-item label="filename">{{ child.metadata.filename }}</el-descriptions-item>
                <el-descriptions-item label="page">{{ child.metadata.page }}</el-descriptions-item>
                <el-descriptions-item label="chunk_id">
                  <code class="mono-id">{{ child.metadata.chunk_id }}</code>
                </el-descriptions-item>
                <el-descriptions-item label="chunk_index / total_chunks">
                  {{ child.metadata.chunk_index }} / {{ child.metadata.total_chunks }}
                </el-descriptions-item>
                <el-descriptions-item label="chunk_size">{{ child.metadata.chunk_size }} 字符</el-descriptions-item>
                <el-descriptions-item label="parent_id" :span="2">
                  <code class="mono-id">{{ child.parent_id }}</code>
                </el-descriptions-item>
                <el-descriptions-item label="product_id">
                  {{ child.product_id ?? '-' }}
                </el-descriptions-item>
              </el-descriptions>

              <div class="chunk-content-box is-child">{{ child.content }}</div>
            </div>
          </template>
          <el-empty v-else description="暂无子块切片数据" :image-size="72" />
        </el-tab-pane>

        <el-tab-pane label="Markdown 预览" name="markdown">
          <div v-if="markdownPreview.markdown" class="markdown-preview-wrap">
            <div class="markdown-source-bar">
              <span>当前版本：</span>
              <el-tag size="small" type="success" effect="light">
                {{ markdownPreview.source_type === 'optimized' ? '结构优化后 Markdown' : 'MinerU 原始 Markdown' }}
              </el-tag>
            </div>
            <pre class="markdown-pre">{{ markdownPreview.markdown }}</pre>
          </div>
          <el-empty v-else description="暂无 Markdown 缓存文本" :image-size="72" />
        </el-tab-pane>
      </el-tabs>

      <div v-if="activeTab !== 'markdown' && total > 0" class="pagination-bar">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="limit"
          :page-sizes="[10, 20, 50]"
          :total="total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadChunks"
          @size-change="handleSizeChange"
        />
      </div>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { RefreshRight, Search } from '@element-plus/icons-vue';
import { ElMessage } from 'element-plus';
import {
  KB_DOCUMENT_CATEGORY_OPTIONS,
  KB_DOCUMENT_STATUS_OPTIONS,
  extractApiErrorMessage,
  findCsOption,
  getKbDocumentChunksApi,
  getKbDocumentMarkdownApi
} from '@/api/modules/shop_system/cs';
import type {
  KbChildChunkRow,
  KbDocumentMarkdownResponse,
  KbDocumentRow,
  KbParentChunkRow
} from '@/api/types/shop_system/cs';

defineOptions({
  name: 'KbChunkViewerDrawer'
});

type DrawerTab = 'tree' | 'child' | 'markdown';

const visible = ref(false);
const loading = ref(false);
const activeDoc = ref<KbDocumentRow | null>(null);
const activeTab = ref<DrawerTab>('tree');
const keyword = ref('');
const filterParentId = ref('');
const page = ref(1);
const limit = ref(10);
const total = ref(0);
const parentTotal = ref(0);
const childTotal = ref(0);
const parentChunks = ref<KbParentChunkRow[]>([]);
const childChunks = ref<KbChildChunkRow[]>([]);
const markdownPreview = ref<KbDocumentMarkdownResponse>({
  doc_id: '',
  title: '',
  filename: null,
  source_type: 'none',
  markdown: ''
});
let markdownLoadedForDocId = '';

const categoryOption = computed(() => findCsOption(KB_DOCUMENT_CATEGORY_OPTIONS, activeDoc.value?.category));
const statusOption = computed(() => findCsOption(KB_DOCUMENT_STATUS_OPTIONS, activeDoc.value?.status));

const loadChunks = async () => {
  if (!activeDoc.value) return;
  loading.value = true;
  try {
    const view = activeTab.value === 'child' ? 'child' : 'tree';
    const res = await getKbDocumentChunksApi(activeDoc.value.id, {
      view,
      parent_id: view === 'child' && filterParentId.value ? filterParentId.value : undefined,
      keyword: keyword.value.trim() || undefined,
      page: page.value,
      limit: limit.value
    });
    activeDoc.value = res.document;
    parentTotal.value = res.parent_total;
    childTotal.value = res.child_total;
    total.value = res.total;
    parentChunks.value = res.parent_chunks || [];
    childChunks.value = res.child_chunks || [];
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '加载切片数据失败'));
  } finally {
    loading.value = false;
  }
};

const loadMarkdown = async (force = false) => {
  if (!activeDoc.value) return;
  if (!force && markdownLoadedForDocId === activeDoc.value.id) return;
  loading.value = true;
  try {
    markdownPreview.value = await getKbDocumentMarkdownApi(activeDoc.value.id);
    markdownLoadedForDocId = activeDoc.value.id;
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '加载 Markdown 预览失败'));
  } finally {
    loading.value = false;
  }
};

const handleSearch = () => {
  page.value = 1;
  if (activeTab.value === 'markdown') {
    activeTab.value = 'tree';
  }
  loadChunks();
};

const handleTabChange = (tab: string | number) => {
  page.value = 1;
  if (tab === 'markdown') {
    loadMarkdown();
  } else {
    loadChunks();
  }
};

const handleSizeChange = () => {
  page.value = 1;
  loadChunks();
};

const clearParentFilter = () => {
  filterParentId.value = '';
  page.value = 1;
  loadChunks();
};

const jumpToParentChildren = (parentId: string) => {
  filterParentId.value = parentId;
  activeTab.value = 'child';
  page.value = 1;
  loadChunks();
};

const reloadCurrentTab = () => {
  if (activeTab.value === 'markdown') {
    loadMarkdown(true);
  } else {
    loadChunks();
  }
};

const handleClosed = () => {
  activeDoc.value = null;
  parentChunks.value = [];
  childChunks.value = [];
  filterParentId.value = '';
  keyword.value = '';
  markdownLoadedForDocId = '';
  markdownPreview.value = { doc_id: '', title: '', filename: null, source_type: 'none', markdown: '' };
};

const open = (doc: KbDocumentRow) => {
  activeDoc.value = doc;
  activeTab.value = 'tree';
  keyword.value = '';
  filterParentId.value = '';
  page.value = 1;
  limit.value = 10;
  parentTotal.value = doc.parent_chunk_count ?? 0;
  childTotal.value = doc.child_chunk_count ?? doc.chunk_count ?? 0;
  markdownLoadedForDocId = '';
  visible.value = true;
  loadChunks();
};

defineExpose({
  open
});
</script>

<style scoped lang="scss">
.chunk-drawer {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.doc-summary-card {
  padding: 14px 16px;
  background: var(--el-fill-color-light);
  border-radius: 8px;
  border: 1px solid var(--el-border-color-lighter);
}

.doc-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.doc-title {
  font-size: 15px;
  color: var(--el-text-color-primary);
}

.doc-meta-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.meta-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
  color: var(--el-text-color-secondary);

  strong,
  code {
    font-size: 13px;
    color: var(--el-text-color-primary);
    word-break: break-all;
  }
}

.toolbar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.keyword-input {
  width: 300px;
}

.parent-card {
  margin-bottom: 14px;
  padding: 14px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-light);
  background: var(--el-bg-color);
}

.parent-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.parent-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.section-path {
  font-weight: 600;
  color: var(--el-text-color-primary);
  word-break: break-word;
}

.parent-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.meta-descriptions {
  margin-bottom: 10px;
}

.mono-id {
  font-family: monospace;
  font-size: 12px;
  word-break: break-all;
}

.chunk-content-box {
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--el-fill-color-lighter);
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 240px;
  overflow-y: auto;

  &.is-child {
    background: var(--el-color-warning-light-9);
    max-height: 180px;
  }
}

.child-collapse {
  margin-top: 10px;
}

.child-collapse-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--el-color-primary);
}

.child-item {
  padding: 10px;
  margin-top: 8px;
  border-radius: 6px;
  border: 1px dashed var(--el-border-color);
  background: var(--el-bg-color-page);
}

.child-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.child-meta-inline {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  font-family: monospace;
}

.markdown-preview-wrap {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  overflow: hidden;
}

.markdown-source-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--el-fill-color-light);
  border-bottom: 1px solid var(--el-border-color-lighter);
  font-size: 12px;
}

.markdown-pre {
  margin: 0;
  padding: 14px;
  max-height: 540px;
  overflow: auto;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 8px;
}
</style>
