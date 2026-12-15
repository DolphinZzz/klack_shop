<template>
  <el-drawer v-model="visible" title="知识库 RAG 检索与精排调试" size="1060px" destroy-on-close @closed="handleClosed">
    <div class="search-debug-drawer">
      <!-- 查询输入与过滤区 -->
      <section class="query-panel">
        <div class="query-input-row">
          <el-input
            v-model="form.query"
            maxlength="500"
            show-word-limit
            clearable
            placeholder="输入测试问题（支持按 Enter 发起真实混合检索调试）..."
            class="query-input"
            :disabled="searching"
            @keyup.enter="handleSearch"
          />
          <el-button type="primary" :icon="Search" :loading="searching" :disabled="searching" @click="handleSearch">
            开始检索
          </el-button>
          <el-button :icon="RefreshRight" :disabled="searching" @click="resetParams">重置参数</el-button>
        </div>

        <div class="sample-row">
          <span class="sample-label">示例问题：</span>
          <el-button
            v-for="sample in SAMPLE_QUERIES"
            :key="sample"
            size="small"
            plain
            :disabled="searching"
            @click="fillSampleQuery(sample)"
          >
            {{ sample }}
          </el-button>
        </div>

        <div class="filter-row">
          <div class="filter-item">
            <span class="filter-label">文档分类</span>
            <el-select
              v-model="form.categories"
              multiple
              collapse-tags
              collapse-tags-tooltip
              clearable
              placeholder="全部分类（可多选）"
              class="filter-select"
              :disabled="searching"
            >
              <el-option v-for="item in KB_DOCUMENT_CATEGORY_OPTIONS" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </div>

          <div class="filter-item is-doc">
            <span class="filter-label">指定文档</span>
            <el-select
              v-model="form.doc_id"
              clearable
              filterable
              value-on-clear=""
              :loading="docsLoading"
              placeholder="全部已入库文档（可输入标题过滤）"
              class="filter-select"
              :disabled="searching"
            >
              <el-option v-for="doc in indexedDocs" :key="doc.id" :label="doc.title" :value="doc.id">
                <div class="doc-option-row">
                  <span class="doc-option-title">{{ doc.title }}</span>
                  <span class="doc-option-meta">{{ getCategoryLabel(doc.category) }}</span>
                </div>
              </el-option>
            </el-select>
          </div>
        </div>

        <div v-if="docsLoadError" class="docs-error-bar">
          <span>{{ docsLoadError }}</span>
          <el-button type="primary" link size="small" :loading="docsLoading" @click="loadIndexedDocuments">
            重新加载文档列表
          </el-button>
        </div>

        <!-- 可折叠高级参数 -->
        <el-collapse v-model="advancedCollapse" class="advanced-collapse">
          <el-collapse-item name="advanced">
            <template #title>
              <div class="advanced-title">
                <span>高级检索参数</span>
                <el-tag size="small" type="info" effect="plain">
                  top_k={{ form.top_k }} · fetch_k={{ form.fetch_k }} · min_score={{ form.rerank_min_score.toFixed(2) }}
                </el-tag>
                <el-tag v-if="!form.enable_rerank" size="small" type="warning" effect="light">已关闭精排</el-tag>
                <el-tag v-if="form.generate_answer" size="small" type="success" effect="light">含参考答案</el-tag>
              </div>
            </template>

            <div class="advanced-grid">
              <div class="param-field">
                <label class="param-label">top_k（最终父块数 1-20）</label>
                <el-input-number
                  v-model="form.top_k"
                  :min="1"
                  :max="20"
                  :step="1"
                  :precision="0"
                  :value-on-clear="DEFAULT_FORM.top_k"
                  :disabled="searching"
                  step-strictly
                  controls-position="right"
                />
              </div>

              <div class="param-field">
                <label class="param-label">fetch_k（单路召回上限 1-50）</label>
                <el-input-number
                  v-model="form.fetch_k"
                  :min="1"
                  :max="50"
                  :step="1"
                  :precision="0"
                  :value-on-clear="DEFAULT_FORM.fetch_k"
                  :disabled="searching"
                  step-strictly
                  controls-position="right"
                />
              </div>

              <div class="param-field">
                <label class="param-label">rerank_min_score（精排阈值 0-1）</label>
                <el-input-number
                  v-model="form.rerank_min_score"
                  :min="0"
                  :max="1"
                  :step="0.05"
                  :precision="2"
                  :value-on-clear="DEFAULT_FORM.rerank_min_score"
                  :disabled="searching || !form.enable_rerank"
                  controls-position="right"
                />
              </div>
            </div>

            <div class="switch-grid">
              <div class="switch-item">
                <span>查询改写 (enable_query_rewrite)</span>
                <el-switch v-model="form.enable_query_rewrite" :disabled="searching" />
              </div>
              <div class="switch-item">
                <span>HyDE 假设文档 (enable_hyde)</span>
                <el-switch v-model="form.enable_hyde" :disabled="searching" />
              </div>
              <div class="switch-item">
                <span>多跳子查询 (enable_multi_hop)</span>
                <el-switch v-model="form.enable_multi_hop" :disabled="searching" />
              </div>
              <div class="switch-item">
                <span>Rerank 精排 (enable_rerank)</span>
                <el-switch v-model="form.enable_rerank" :disabled="searching" />
              </div>
              <div class="switch-item">
                <span>插图父块回补 (enable_image_backfill)</span>
                <el-switch v-model="form.enable_image_backfill" :disabled="searching" />
              </div>
              <div class="switch-item is-highlight">
                <span>同时生成大模型参考答案 (generate_answer)</span>
                <el-switch v-model="form.generate_answer" :disabled="searching" />
              </div>
            </div>
          </el-collapse-item>
        </el-collapse>
      </section>

      <!-- 错误状态 -->
      <el-alert v-if="errorMessage" type="error" show-icon :closable="false" class="status-alert">
        <template #title>
          <div class="error-alert-header">
            <span>检索调试失败</span>
            <el-button type="danger" plain size="small" :loading="searching" @click="handleSearch">重试检索</el-button>
          </div>
        </template>
        <div class="plain-pre-text">{{ errorMessage }}</div>
      </el-alert>

      <!-- 加载状态 -->
      <section v-if="searching" class="loading-panel">
        <el-skeleton :rows="6" animated />
        <div class="loading-tip">
          {{
            form.generate_answer
              ? '正在执行查询规划、双路召回、精排及参考答案生成（超时上限 65 秒，请稍候）...'
              : '正在执行查询规划、稠密+稀疏双路召回与精排分析，请稍候...'
          }}
        </div>
      </section>

      <!-- 检索结果主区域 -->
      <template v-else-if="result">
        <!-- 概览指标条 -->
        <section class="metrics-bar">
          <div class="metric-card">
            <span class="metric-label">总耗时</span>
            <strong class="metric-value">{{ formatMs(result.retrieval_process.stage_timings_ms.total) }}</strong>
          </div>
          <div class="metric-card">
            <span class="metric-label">稠密 / 稀疏命中</span>
            <strong class="metric-value"> {{ result.summary.dense_total_hits }} / {{ result.summary.sparse_total_hits }} </strong>
          </div>
          <div class="metric-card">
            <span class="metric-label">RRF 融合候选</span>
            <strong class="metric-value">{{ result.summary.rrf_candidate_count }}</strong>
            <span class="metric-sub">精排窗口 {{ result.effective_params.rerank_window_size }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">精排通过 / 过滤</span>
            <strong v-if="!result.retrieval_process.rerank_stage.enabled" class="metric-value is-muted">已关闭</strong>
            <strong v-else class="metric-value">
              {{ result.summary.rerank_passed_count }} / {{ result.summary.rerank_filtered_count }}
            </strong>
            <el-tag
              v-if="result.retrieval_process.rerank_stage.fallback_used"
              size="small"
              type="warning"
              effect="dark"
              class="metric-tag"
            >
              精排已降级
            </el-tag>
          </div>
          <div class="metric-card">
            <span class="metric-label">最终父块</span>
            <strong class="metric-value">{{ result.summary.final_parent_count }}</strong>
            <span v-if="result.summary.image_backfill_count > 0" class="metric-sub">
              含插图回补 {{ result.summary.image_backfill_count }}
            </span>
          </div>
          <div class="metric-card is-precision">
            <div class="precision-head">
              <span class="metric-label">人工标注 Precision@{{ annotationStats.totalK }}</span>
              <el-button v-if="annotationStats.annotatedCount > 0" type="primary" link size="small" @click="clearAllAnnotations">
                清空
              </el-button>
            </div>
            <strong class="metric-value">{{ annotationStats.precisionLabel }}</strong>
            <span class="metric-sub">
              已标注 {{ annotationStats.annotatedCount }}/{{ annotationStats.totalK }}（相关 {{ annotationStats.relevantCount }} ·
              不相关 {{ annotationStats.irrelevantCount }}）
            </span>
          </div>
        </section>

        <!-- Rerank 降级告警 -->
        <el-alert
          v-if="result.retrieval_process.rerank_stage.fallback_used"
          type="warning"
          show-icon
          :closable="false"
          title="Rerank 精排已触发降级（回退至 RRF 排序）"
          class="status-alert"
        >
          <div class="plain-pre-text">
            {{ result.retrieval_process.rerank_stage.fallback_reason || 'Reranker 调用异常或未配置密钥，已降级为 RRF 排序。' }}
          </div>
        </el-alert>

        <!-- 可选大模型参考回答卡片 -->
        <section v-if="result.generated_answer?.enabled" class="answer-card">
          <div class="answer-header">
            <div class="answer-title-group">
              <strong>大模型参考答案</strong>
              <el-tag size="small" type="info" effect="plain">仅基于本次召回父块 · 不落库</el-tag>
            </div>
            <div class="answer-meta">
              <el-tag v-if="result.generated_answer.model" size="small" type="primary" effect="light">
                {{ result.generated_answer.model }}
              </el-tag>
              <el-tag size="small" type="info" effect="plain"> 耗时 {{ formatMs(result.generated_answer.elapsed_ms) }} </el-tag>
            </div>
          </div>
          <el-alert v-if="result.generated_answer.error" type="warning" show-icon :closable="false" title="参考答案生成未完成">
            <div class="plain-pre-text">{{ result.generated_answer.error }}</div>
          </el-alert>
          <div v-else-if="result.generated_answer.answer" class="answer-content">
            {{ result.generated_answer.answer }}
          </div>
          <div v-else class="answer-empty">暂无参考答案内容</div>
        </section>

        <!-- 3 个详情 Tab -->
        <el-tabs v-model="activeTab" class="debug-tabs">
          <!-- Tab 1: 最终精排父块 -->
          <el-tab-pane :label="`最终精排父块 (${result.final_parents.length})`" name="parents">
            <template v-if="result.final_parents.length">
              <div
                v-for="parent in result.final_parents"
                :key="getParentKey(parent)"
                class="parent-card"
                :class="getAnnotationCardClass(parent)"
              >
                <div class="parent-header">
                  <div class="parent-title-wrap">
                    <el-tag size="small" type="primary" effect="dark">#{{ parent.rank }}</el-tag>
                    <el-tag :type="getCategoryTagType(parent.category)" size="small" effect="plain">
                      {{ getCategoryLabel(parent.category) }}
                    </el-tag>
                    <span class="section-path">
                      {{ formatSectionPath(parent.section_path, parent.clause_name) }}
                    </span>
                  </div>

                  <div class="parent-right">
                    <el-tag size="small" type="info" effect="plain">P{{ parent.page }}</el-tag>
                    <el-tag size="small" :type="getScoreSourceTagType(parent.score_source)" effect="light">
                      {{ getScoreSourceLabel(parent.score_source) }} {{ formatScore(parent.score, 4) }}
                    </el-tag>
                    <el-tag v-if="parent.is_image_backfill" size="small" type="warning" effect="dark">插图回补</el-tag>
                  </div>
                </div>

                <!-- 人工相关性标注操作栏 -->
                <div class="annotation-bar">
                  <div class="parent-meta-inline">
                    <span>文档：{{ parent.clause_name }}</span>
                    <span>文件：{{ parent.metadata?.filename || '-' }}</span>
                    <span>
                      chunk_id：<code class="mono-id">{{ parent.metadata?.chunk_id || parent.parent_id }}</code>
                    </span>
                    <span>
                      分块：{{ parent.metadata?.chunk_index ?? '-' }} / {{ parent.metadata?.total_chunks ?? '-' }}（{{
                        parent.metadata?.chunk_size ?? parent.content.length
                      }}
                      字）
                    </span>
                  </div>

                  <el-button-group size="small" class="annotation-btn-group">
                    <el-button
                      :type="getAnnotation(parent) === 'relevant' ? 'success' : 'default'"
                      :plain="getAnnotation(parent) !== 'relevant'"
                      @click="setAnnotation(parent, 'relevant')"
                    >
                      相关
                    </el-button>
                    <el-button
                      :type="getAnnotation(parent) === 'irrelevant' ? 'danger' : 'default'"
                      :plain="getAnnotation(parent) !== 'irrelevant'"
                      @click="setAnnotation(parent, 'irrelevant')"
                    >
                      不相关
                    </el-button>
                    <el-button :disabled="!getAnnotation(parent)" @click="clearAnnotation(parent)">清除</el-button>
                  </el-button-group>
                </div>

                <div class="chunk-content-box">{{ parent.content }}</div>

                <!-- 关联插图预览（严格校验 ^https?://） -->
                <div v-if="getValidParentImages(parent).length" class="parent-images-section">
                  <div class="sub-section-title">关联插图（{{ getValidParentImages(parent).length }}）</div>
                  <div class="image-grid">
                    <div
                      v-for="(img, imgIdx) in getValidParentImages(parent)"
                      :key="`${parent.parent_id}-img-${imgIdx}`"
                      class="image-card"
                    >
                      <el-image
                        :src="img.url"
                        :preview-src-list="getValidParentImageUrls(parent)"
                        :initial-index="imgIdx"
                        fit="contain"
                        lazy
                        preview-teleported
                        class="parent-image"
                      />
                      <div v-if="img.caption" class="image-caption">{{ img.caption }}</div>
                    </div>
                  </div>
                </div>

                <!-- 命中子块明细 -->
                <el-collapse v-if="parent.matched_children?.length" class="child-collapse">
                  <el-collapse-item :name="getParentKey(parent)">
                    <template #title>
                      <span class="child-collapse-title"> 展开命中子块（{{ parent.matched_children.length }} 条） </span>
                    </template>
                    <div v-for="child in parent.matched_children" :key="child.chunk_id" class="child-item">
                      <div class="child-header">
                        <el-tag size="small" type="warning" effect="light">子块 #{{ child.chunk_index + 1 }}</el-tag>
                        <el-tag size="small" type="info" effect="plain">P{{ child.page }}</el-tag>
                        <el-tag size="small" type="success" effect="plain">得分 {{ formatScore(child.score, 4) }}</el-tag>
                        <span class="child-meta-inline">
                          RRF #{{ child.rrf_rank ?? '-' }} · Rerank #{{ child.rerank_rank ?? '-' }} · chunk_id={{
                            child.chunk_id
                          }}
                        </span>
                      </div>
                      <div class="chunk-content-box is-child">{{ child.content }}</div>
                    </div>
                  </el-collapse-item>
                </el-collapse>
                <div v-else-if="parent.is_image_backfill" class="backfill-note">
                  该父块由「关联插图父块回补」自动带出，无直接命中的子块。
                </div>
              </div>
            </template>
            <el-empty v-else description="未召回任何最终精排父块，可查看「粗排 vs 精排对比」或调整阈值重试" :image-size="76" />
          </el-tab-pane>

          <!-- Tab 2: 粗排 vs 精排对比 -->
          <el-tab-pane :label="`粗排 vs 精排对比 (${compareRows.length})`" name="compare">
            <div class="compare-toolbar">
              <div class="compare-meta">
                <el-tag size="small" type="info" effect="plain">
                  模型：{{ result.retrieval_process.rerank_stage.model || '未启用' }}
                </el-tag>
                <el-tag size="small" type="info" effect="plain">
                  阈值：{{ result.retrieval_process.rerank_stage.min_score.toFixed(2) }}
                </el-tag>
                <el-tag size="small" type="info" effect="plain">
                  送入精排：{{ result.retrieval_process.rerank_stage.input_count }}
                </el-tag>
                <el-tag size="small" type="success" effect="plain">
                  返回：{{ result.retrieval_process.rerank_stage.returned_count }}
                </el-tag>
                <el-tag size="small" type="danger" effect="plain">
                  低于阈值：{{ result.retrieval_process.rerank_stage.filtered_out_count }}
                </el-tag>
                <el-tag size="small" type="info" effect="plain">
                  耗时：{{ formatMs(result.retrieval_process.rerank_stage.elapsed_ms) }}
                </el-tag>
              </div>

              <el-radio-group v-model="compareFilter" size="small">
                <el-radio-button value="all">全部 ({{ compareRows.length }})</el-radio-button>
                <el-radio-button value="window">精排窗口内 ({{ compareWindowCount }})</el-radio-button>
                <el-radio-button value="selected">已入选 ({{ compareSelectedCount }})</el-radio-button>
                <el-radio-button value="filtered">低于阈值 ({{ compareFilteredCount }})</el-radio-button>
              </el-radio-group>
            </div>

            <div v-if="result.retrieval_process.rerank_stage.rerank_query" class="rerank-query-bar">
              <span class="rerank-query-label">精排查询词：</span>
              <span class="plain-pre-text">{{ result.retrieval_process.rerank_stage.rerank_query }}</span>
            </div>

            <el-table
              v-if="filteredCompareRows.length"
              :data="filteredCompareRows"
              row-key="chunk_id"
              border
              stripe
              size="small"
              class="compare-table"
            >
              <el-table-column type="expand">
                <template #default="{ row }">
                  <div class="compare-expand-box">
                    <div class="compare-expand-meta">
                      <span>文档：{{ row.clause_name }}</span>
                      <span>章节：{{ formatSectionPath(row.section_path, row.clause_name) }}</span>
                      <span>页码：P{{ row.page }}</span>
                      <span>
                        chunk_id：<code class="mono-id">{{ row.chunk_id }}</code>
                      </span>
                      <span>
                        parent_id：<code class="mono-id">{{ row.parent_id }}</code>
                      </span>
                    </div>
                    <div class="chunk-content-box">{{ row.content }}</div>
                  </div>
                </template>
              </el-table-column>

              <el-table-column label="RRF 粗排" width="112" align="center">
                <template #default="{ row }">
                  <div class="rank-cell">
                    <strong>#{{ row.rrf_rank }}</strong>
                    <span class="score-sub">{{ formatScore(row.rrf_score, 4) }}</span>
                  </div>
                </template>
              </el-table-column>

              <el-table-column label="Rerank 精排" width="118" align="center">
                <template #default="{ row }">
                  <div v-if="row.rerank_rank !== null || row.rerank_score !== null" class="rank-cell">
                    <strong>{{ row.rerank_rank !== null ? `#${row.rerank_rank}` : '-' }}</strong>
                    <span class="score-sub">{{ formatScore(row.rerank_score, 4) }}</span>
                  </div>
                  <span v-else class="muted-text">-</span>
                </template>
              </el-table-column>

              <el-table-column label="排名变化" width="96" align="center">
                <template #default="{ row }">
                  <span v-if="row.rank_delta === null" class="muted-text">-</span>
                  <span v-else-if="row.rank_delta > 0" class="delta-up">↑ +{{ row.rank_delta }}</span>
                  <span v-else-if="row.rank_delta < 0" class="delta-down">↓ {{ row.rank_delta }}</span>
                  <span v-else class="delta-flat">— 0</span>
                </template>
              </el-table-column>

              <el-table-column label="Dense / Sparse" width="152">
                <template #default="{ row }">
                  <div class="channel-cell">
                    <div>
                      <span class="channel-label">D:</span>
                      <span v-if="row.dense_rank !== null">#{{ row.dense_rank }} ({{ formatScore(row.dense_score, 3) }})</span>
                      <span v-else class="muted-text">-</span>
                    </div>
                    <div>
                      <span class="channel-label">S:</span>
                      <span v-if="row.sparse_rank !== null">
                        #{{ row.sparse_rank }} ({{ formatScore(row.sparse_score, 2) }})
                      </span>
                      <span v-else class="muted-text">-</span>
                    </div>
                  </div>
                </template>
              </el-table-column>

              <el-table-column label="精排状态" width="132" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.statusTagType" effect="light">{{ row.statusLabel }}</el-tag>
                </template>
              </el-table-column>

              <el-table-column label="章节与子块文本预览（展开行看全文）" min-width="260">
                <template #default="{ row }">
                  <div class="preview-cell">
                    <div class="preview-title">{{ formatSectionPath(row.section_path, row.clause_name) }} · P{{ row.page }}</div>
                    <div class="preview-snippet">{{ row.content }}</div>
                  </div>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="当前筛选条件下无粗排/精排对比数据" :image-size="72" />
          </el-tab-pane>

          <!-- Tab 3: 查询规划与检索过程 -->
          <el-tab-pane label="查询规划与检索过程" name="process">
            <!-- 查询规划 -->
            <section class="process-section">
              <div class="process-section-header">
                <strong>1. 查询规划 (Query Plan)</strong>
                <div class="process-tags">
                  <el-tag size="small" :type="result.query_plan.is_multi_hop ? 'warning' : 'info'" effect="plain">
                    {{ result.query_plan.is_multi_hop ? '多跳拆解' : '单跳查询' }}
                  </el-tag>
                  <el-tag v-if="result.query_plan.fallback_used" size="small" type="warning" effect="dark"> 规划已降级 </el-tag>
                  <el-tag size="small" type="info" effect="plain">耗时 {{ formatMs(result.query_plan.elapsed_ms) }}</el-tag>
                </div>
              </div>

              <el-descriptions :column="1" size="small" border class="plan-descriptions">
                <el-descriptions-item label="原始问题">
                  <div class="plain-pre-text">{{ result.query_plan.original_query }}</div>
                </el-descriptions-item>
                <el-descriptions-item label="改写后查询">
                  <div class="plain-pre-text">{{ result.query_plan.rewritten_query || '-' }}</div>
                </el-descriptions-item>
                <el-descriptions-item label="子查询列表">
                  <div v-if="result.query_plan.sub_queries?.length" class="sub-query-list">
                    <div v-for="(sq, sqIdx) in result.query_plan.sub_queries" :key="`${sqIdx}-${sq}`" class="sub-query-chip">
                      <el-tag size="small" type="primary" effect="plain">Q{{ sqIdx + 1 }}</el-tag>
                      <span class="plain-pre-text">{{ sq }}</span>
                    </div>
                  </div>
                  <span v-else class="muted-text">-</span>
                </el-descriptions-item>
                <el-descriptions-item label="HyDE 假设文档">
                  <div v-if="result.query_plan.hyde_document" class="chunk-content-box is-hyde">
                    {{ result.query_plan.hyde_document }}
                  </div>
                  <span v-else class="muted-text">未启用或未生成</span>
                </el-descriptions-item>
              </el-descriptions>
            </section>

            <!-- 各阶段耗时分布 -->
            <section class="process-section">
              <div class="process-section-header">
                <strong>2. 各阶段耗时分布 (stage_timings_ms)</strong>
                <el-tag size="small" type="primary" effect="light">
                  总耗时 {{ formatMs(result.retrieval_process.stage_timings_ms.total) }}
                </el-tag>
              </div>
              <div class="timings-list">
                <div v-for="stage in stageTimingRows" :key="stage.key" class="timing-row">
                  <span class="timing-name">{{ stage.label }}</span>
                  <el-progress :percentage="stage.percent" :stroke-width="10" :show-text="false" class="timing-bar" />
                  <span class="timing-ms">{{ formatMs(stage.ms) }}</span>
                </div>
              </div>
            </section>

            <!-- 子查询召回明细 -->
            <section class="process-section">
              <div class="process-section-header">
                <strong>3. 子查询双路召回明细 ({{ result.retrieval_process.sub_query_traces.length }})</strong>
              </div>

              <template v-if="result.retrieval_process.sub_query_traces.length">
                <div
                  v-for="(trace, traceIdx) in result.retrieval_process.sub_query_traces"
                  :key="`trace-${traceIdx}`"
                  class="trace-card"
                >
                  <div class="trace-header">
                    <div class="trace-title-wrap">
                      <el-tag size="small" type="primary" effect="dark">子查询 #{{ traceIdx + 1 }}</el-tag>
                      <span class="trace-query">{{ trace.sub_query }}</span>
                    </div>
                    <div class="trace-counts">
                      <el-tag size="small" type="success" effect="plain">稠密命中 {{ trace.dense_hit_count }}</el-tag>
                      <el-tag size="small" type="warning" effect="plain">稀疏命中 {{ trace.sparse_hit_count }}</el-tag>
                    </div>
                  </div>

                  <div v-if="trace.dense_query && trace.dense_query !== trace.sub_query" class="dense-query-box">
                    <div class="dense-query-label">稠密向量查询文本（含 HyDE 拼接）：</div>
                    <div class="chunk-content-box is-compact">{{ trace.dense_query }}</div>
                  </div>

                  <el-collapse class="trace-collapse">
                    <el-collapse-item :name="`dense-${traceIdx}`">
                      <template #title>
                        <span class="trace-collapse-title">Dense 稠密召回明细（{{ trace.dense_hits?.length || 0 }} 条）</span>
                      </template>
                      <template v-if="trace.dense_hits?.length">
                        <div v-for="hit in trace.dense_hits" :key="`d-${traceIdx}-${hit.chunk_id}-${hit.rank}`" class="hit-item">
                          <div class="hit-header">
                            <el-tag size="small" type="success" effect="dark">#{{ hit.rank }}</el-tag>
                            <el-tag size="small" type="success" effect="plain">得分 {{ formatScore(hit.score, 4) }}</el-tag>
                            <el-tag size="small" type="info" effect="plain">P{{ hit.page }}</el-tag>
                            <span class="hit-path">{{ formatSectionPath(hit.section_path, hit.clause_name) }}</span>
                            <code class="mono-id">{{ hit.chunk_id }}</code>
                          </div>
                          <div class="chunk-content-box is-compact">{{ hit.content }}</div>
                        </div>
                      </template>
                      <el-empty v-else description="无稠密召回命中" :image-size="56" />
                    </el-collapse-item>

                    <el-collapse-item :name="`sparse-${traceIdx}`">
                      <template #title>
                        <span class="trace-collapse-title">
                          Sparse 稀疏 BM25 召回明细（{{ trace.sparse_hits?.length || 0 }} 条）
                        </span>
                      </template>
                      <template v-if="trace.sparse_hits?.length">
                        <div v-for="hit in trace.sparse_hits" :key="`s-${traceIdx}-${hit.chunk_id}-${hit.rank}`" class="hit-item">
                          <div class="hit-header">
                            <el-tag size="small" type="warning" effect="dark">#{{ hit.rank }}</el-tag>
                            <el-tag size="small" type="warning" effect="plain">得分 {{ formatScore(hit.score, 4) }}</el-tag>
                            <el-tag size="small" type="info" effect="plain">P{{ hit.page }}</el-tag>
                            <span class="hit-path">{{ formatSectionPath(hit.section_path, hit.clause_name) }}</span>
                            <code class="mono-id">{{ hit.chunk_id }}</code>
                          </div>
                          <div class="chunk-content-box is-compact">{{ hit.content }}</div>
                        </div>
                      </template>
                      <el-empty v-else description="无稀疏召回命中" :image-size="56" />
                    </el-collapse-item>
                  </el-collapse>
                </div>
              </template>
              <el-empty v-else description="暂无子查询召回轨迹" :image-size="68" />
            </section>
          </el-tab-pane>
        </el-tabs>
      </template>

      <!-- 初始空状态 -->
      <el-empty
        v-else-if="!errorMessage"
        description="输入测试问题并点击「开始检索」，查看查询规划、双路召回、粗排/精排对比与父块回溯结果"
        :image-size="88"
        class="initial-empty"
      />
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { RefreshRight, Search } from '@element-plus/icons-vue';
import { ElMessage } from 'element-plus';
import {
  KB_DOCUMENT_CATEGORY_OPTIONS,
  extractApiErrorMessage,
  findCsOption,
  getKbDocumentListApi,
  searchDebugKbApi
} from '@/api/modules/shop_system/cs';
import type {
  KbChunkImage,
  KbDocumentCategory,
  KbDocumentRow,
  KbSearchDebugFinalParent,
  KbSearchDebugRequest,
  KbSearchDebugRerankItem,
  KbSearchDebugResponse
} from '@/api/types/shop_system/cs';

defineOptions({
  name: 'KbSearchDebugDrawer'
});

type DebugTab = 'parents' | 'compare' | 'process';
type AnnotationValue = 'relevant' | 'irrelevant';
type CompareFilter = 'all' | 'window' | 'selected' | 'filtered';
type TagType = 'primary' | 'success' | 'warning' | 'info' | 'danger';

interface SearchDebugFormState {
  query: string;
  categories: KbDocumentCategory[];
  doc_id: string;
  top_k: number;
  fetch_k: number;
  rerank_min_score: number;
  enable_query_rewrite: boolean;
  enable_hyde: boolean;
  enable_multi_hop: boolean;
  enable_rerank: boolean;
  enable_image_backfill: boolean;
  generate_answer: boolean;
}

interface CompareTableRow {
  chunk_id: string;
  parent_id: string;
  doc_id: string;
  clause_name: string;
  category: KbDocumentCategory | string;
  section_path: string[];
  page: number;
  chunk_index: number;
  content: string;
  rrf_rank: number;
  rrf_score: number;
  dense_rank: number | null;
  dense_score: number | null;
  sparse_rank: number | null;
  sparse_score: number | null;
  in_rerank_window: boolean;
  rerank_rank: number | null;
  rerank_score: number | null;
  rank_delta: number | null;
  passed_threshold: boolean | null;
  selected_for_parent: boolean;
  statusLabel: string;
  statusTagType: TagType;
}

interface StageTimingItem {
  key: string;
  label: string;
  ms: number;
  percent: number;
}

const SAMPLE_QUERIES: string[] = ['VGN s99的按键背光RGB灯效有哪些？', 'V98Pro V3 有线模式开关拨到哪'];

const SAFE_HTTP_URL_RE = /^https?:\/\//i;

const DEFAULT_FORM: Omit<SearchDebugFormState, 'query' | 'categories' | 'doc_id'> = {
  top_k: 4,
  fetch_k: 12,
  rerank_min_score: 0.15,
  enable_query_rewrite: true,
  enable_hyde: true,
  enable_multi_hop: true,
  enable_rerank: true,
  enable_image_backfill: true,
  generate_answer: false
};

const createInitialForm = (): SearchDebugFormState => ({
  query: '',
  categories: [],
  doc_id: '',
  ...DEFAULT_FORM
});

const visible = ref(false);
const searching = ref(false);
const errorMessage = ref('');
const activeTab = ref<DebugTab>('parents');
const advancedCollapse = ref<string[]>([]);
const compareFilter = ref<CompareFilter>('all');

const form = ref<SearchDebugFormState>(createInitialForm());
const result = ref<KbSearchDebugResponse | null>(null);
const annotations = ref<Record<string, AnnotationValue>>({});

const indexedDocs = ref<KbDocumentRow[]>([]);
const docsLoading = ref(false);
const docsLoadError = ref('');

let searchSeq = 0;
let docsLoadSeq = 0;

const isSafeHttpUrl = (url?: string | null): url is string => {
  if (typeof url !== 'string') return false;
  return SAFE_HTTP_URL_RE.test(url.trim());
};

const getValidParentImages = (parent: KbSearchDebugFinalParent): KbChunkImage[] => {
  if (!Array.isArray(parent.images)) return [];
  return parent.images
    .filter(img => img && isSafeHttpUrl(img.url))
    .map(img => ({
      url: img.url.trim(),
      caption: img.caption || ''
    }));
};

const getValidParentImageUrls = (parent: KbSearchDebugFinalParent): string[] => {
  return getValidParentImages(parent).map(img => img.url);
};

const getCategoryLabel = (category?: string | null): string => {
  return findCsOption(KB_DOCUMENT_CATEGORY_OPTIONS, category)?.label || category || '-';
};

const getCategoryTagType = (category?: string | null): TagType => {
  return findCsOption(KB_DOCUMENT_CATEGORY_OPTIONS, category)?.tagType || 'info';
};

const getScoreSourceLabel = (source?: string | null): string => {
  if (source === 'rerank') return '精排分';
  if (source === 'rrf') return 'RRF分';
  if (source === 'image_backfill') return '插图回补';
  return source || '得分';
};

const getScoreSourceTagType = (source?: string | null): TagType => {
  if (source === 'rerank') return 'success';
  if (source === 'rrf') return 'primary';
  if (source === 'image_backfill') return 'warning';
  return 'info';
};

const formatSectionPath = (sectionPath?: string[] | null, fallback = '-'): string => {
  if (Array.isArray(sectionPath) && sectionPath.length > 0) {
    return sectionPath.join(' / ');
  }
  return fallback || '-';
};

const formatScore = (score?: number | null, digits = 4): string => {
  if (score === null || score === undefined || !Number.isFinite(score)) return '-';
  return score.toFixed(digits);
};

const formatMs = (ms?: number | null): string => {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '-';
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
  return `${Math.round(ms)} ms`;
};

const getParentKey = (parent: KbSearchDebugFinalParent): string => {
  return `${parent.rank}:${parent.parent_id}`;
};

const getAnnotation = (parent: KbSearchDebugFinalParent): AnnotationValue | undefined => {
  return annotations.value[getParentKey(parent)];
};

const setAnnotation = (parent: KbSearchDebugFinalParent, value: AnnotationValue) => {
  annotations.value = {
    ...annotations.value,
    [getParentKey(parent)]: value
  };
};

const clearAnnotation = (parent: KbSearchDebugFinalParent) => {
  const key = getParentKey(parent);
  if (!(key in annotations.value)) return;
  const next = { ...annotations.value };
  delete next[key];
  annotations.value = next;
};

const clearAllAnnotations = () => {
  annotations.value = {};
};

const getAnnotationCardClass = (parent: KbSearchDebugFinalParent): string => {
  const value = getAnnotation(parent);
  if (value === 'relevant') return 'is-relevant';
  if (value === 'irrelevant') return 'is-irrelevant';
  return '';
};

const annotationStats = computed(() => {
  const parents = result.value?.final_parents ?? [];
  const totalK = parents.length;
  let relevantCount = 0;
  let irrelevantCount = 0;
  for (const parent of parents) {
    const label = annotations.value[getParentKey(parent)];
    if (label === 'relevant') {
      relevantCount++;
    } else if (label === 'irrelevant') {
      irrelevantCount++;
    }
  }
  const annotatedCount = relevantCount + irrelevantCount;
  const precisionLabel =
    totalK === 0 || annotatedCount === 0 ? '待标注' : `${((relevantCount / annotatedCount) * 100).toFixed(1)}%`;

  return {
    totalK,
    annotatedCount,
    relevantCount,
    irrelevantCount,
    precisionLabel
  };
});

const selectedFinalChildIds = computed(() => {
  const ids = new Set<string>();
  const parents = result.value?.final_parents ?? [];
  for (const parent of parents) {
    for (const child of parent.matched_children ?? []) {
      ids.add(child.chunk_id);
    }
  }
  return ids;
});

const resolveCompareStatus = (
  inRerankWindow: boolean,
  rerankItem: KbSearchDebugRerankItem | undefined,
  chunkId: string,
  rerankEnabled: boolean,
  rerankFallback: boolean
): { label: string; tagType: TagType } => {
  if (!rerankEnabled) {
    return selectedFinalChildIds.value.has(chunkId)
      ? { label: '直通 RRF 入选', tagType: 'primary' }
      : { label: 'Rerank 已关闭', tagType: 'info' };
  }
  if (rerankFallback) {
    return selectedFinalChildIds.value.has(chunkId)
      ? { label: '降级 RRF 入选', tagType: 'warning' }
      : { label: '精排降级走 RRF', tagType: 'warning' };
  }
  if (!inRerankWindow) {
    return { label: '未进精排窗口', tagType: 'info' };
  }
  if (!rerankItem || rerankItem.rerank_rank === null || rerankItem.rerank_score === null) {
    return { label: '未在TopN返回', tagType: 'info' };
  }
  if (!rerankItem.passed_threshold) {
    return { label: '低于阈值过滤', tagType: 'danger' };
  }
  if (rerankItem.selected_for_parent) {
    return { label: '通过阈值并入选', tagType: 'success' };
  }
  return { label: '通过阈值未进TopK', tagType: 'warning' };
};

const compareRows = computed<CompareTableRow[]>(() => {
  const data = result.value;
  if (!data) return [];

  const rerankStage = data.retrieval_process.rerank_stage;
  const rerankMap = new Map<string, KbSearchDebugRerankItem>();
  for (const item of rerankStage.items ?? []) {
    rerankMap.set(item.chunk_id, item);
  }

  const seenIds = new Set<string>();
  const rows: CompareTableRow[] = [];

  for (const cand of data.retrieval_process.rrf_candidates ?? []) {
    seenIds.add(cand.chunk_id);
    const rerankItem = rerankMap.get(cand.chunk_id);
    const status = resolveCompareStatus(
      cand.in_rerank_window,
      rerankItem,
      cand.chunk_id,
      rerankStage.enabled,
      rerankStage.fallback_used
    );
    rows.push({
      chunk_id: cand.chunk_id,
      parent_id: cand.parent_id,
      doc_id: cand.doc_id,
      clause_name: cand.clause_name,
      category: cand.category,
      section_path: cand.section_path,
      page: cand.page,
      chunk_index: cand.chunk_index,
      content: cand.content,
      rrf_rank: cand.rrf_rank,
      rrf_score: cand.rrf_score,
      dense_rank: cand.dense_rank,
      dense_score: cand.dense_score,
      sparse_rank: cand.sparse_rank,
      sparse_score: cand.sparse_score,
      in_rerank_window: cand.in_rerank_window,
      rerank_rank: rerankItem?.rerank_rank ?? null,
      rerank_score: rerankItem?.rerank_score ?? null,
      rank_delta: rerankItem?.rank_delta ?? null,
      passed_threshold: rerankItem ? rerankItem.passed_threshold : null,
      selected_for_parent: rerankItem?.selected_for_parent ?? selectedFinalChildIds.value.has(cand.chunk_id),
      statusLabel: status.label,
      statusTagType: status.tagType
    });
  }

  for (const item of rerankStage.items ?? []) {
    if (seenIds.has(item.chunk_id)) continue;
    const status = resolveCompareStatus(true, item, item.chunk_id, rerankStage.enabled, rerankStage.fallback_used);
    rows.push({
      chunk_id: item.chunk_id,
      parent_id: item.parent_id,
      doc_id: item.doc_id,
      clause_name: item.clause_name,
      category: item.category,
      section_path: item.section_path,
      page: item.page,
      chunk_index: item.chunk_index,
      content: item.content,
      rrf_rank: item.rrf_rank,
      rrf_score: item.rrf_score,
      dense_rank: null,
      dense_score: null,
      sparse_rank: null,
      sparse_score: null,
      in_rerank_window: true,
      rerank_rank: item.rerank_rank,
      rerank_score: item.rerank_score,
      rank_delta: item.rank_delta,
      passed_threshold: item.passed_threshold,
      selected_for_parent: item.selected_for_parent,
      statusLabel: status.label,
      statusTagType: status.tagType
    });
  }

  return rows;
});

const compareWindowCount = computed(() => compareRows.value.filter(row => row.in_rerank_window).length);
const compareSelectedCount = computed(() => compareRows.value.filter(row => row.selected_for_parent).length);
const compareFilteredCount = computed(
  () => compareRows.value.filter(row => row.rerank_score !== null && row.passed_threshold === false).length
);

const filteredCompareRows = computed(() => {
  if (compareFilter.value === 'window') {
    return compareRows.value.filter(row => row.in_rerank_window);
  }
  if (compareFilter.value === 'selected') {
    return compareRows.value.filter(row => row.selected_for_parent);
  }
  if (compareFilter.value === 'filtered') {
    return compareRows.value.filter(row => row.rerank_score !== null && row.passed_threshold === false);
  }
  return compareRows.value;
});

const stageTimingRows = computed<StageTimingItem[]>(() => {
  const timings = result.value?.retrieval_process.stage_timings_ms;
  if (!timings) return [];
  const total = timings.total > 0 ? timings.total : 1;
  const entries: Array<{ key: string; label: string; ms: number }> = [
    { key: 'query_transform', label: '查询规划 (query_transform)', ms: timings.query_transform },
    { key: 'vector_recall', label: '双路向量召回 (vector_recall)', ms: timings.vector_recall },
    { key: 'rrf_merge', label: 'RRF 粗排融合 (rrf_merge)', ms: timings.rrf_merge },
    { key: 'rerank', label: 'Rerank 精排 (rerank)', ms: timings.rerank },
    { key: 'parent_fetch', label: '父块回溯 (parent_fetch)', ms: timings.parent_fetch },
    { key: 'image_backfill', label: '插图回补 (image_backfill)', ms: timings.image_backfill },
    { key: 'answer_generation', label: '参考答案生成 (answer_generation)', ms: timings.answer_generation }
  ];
  return entries.map(entry => ({
    ...entry,
    percent: Math.min(100, Math.max(0, Math.round((entry.ms / total) * 100)))
  }));
});

const loadIndexedDocuments = async () => {
  const seq = ++docsLoadSeq;
  docsLoading.value = true;
  docsLoadError.value = '';
  try {
    const res = await getKbDocumentListApi({ status: 'INDEXED', limit: 100 });
    if (seq !== docsLoadSeq) return;
    indexedDocs.value = res.data?.rows ?? [];
  } catch (error) {
    if (seq !== docsLoadSeq) return;
    indexedDocs.value = [];
    docsLoadError.value = `已入库文档列表加载失败（${extractApiErrorMessage(error, '请稍后重试')}），不影响全库检索。`;
  } finally {
    if (seq === docsLoadSeq) {
      docsLoading.value = false;
    }
  }
};

const fillSampleQuery = (sample: string) => {
  form.value.query = sample;
};

const resetParams = () => {
  const currentQuery = form.value.query;
  form.value = {
    ...createInitialForm(),
    query: currentQuery
  };
};

const handleSearch = async () => {
  if (searching.value) return;
  const trimmedQuery = form.value.query.trim();
  if (!trimmedQuery) {
    ElMessage.warning('请输入要调试检索的问题');
    return;
  }

  const seq = ++searchSeq;
  searching.value = true;
  errorMessage.value = '';
  result.value = null;
  annotations.value = {};
  compareFilter.value = 'all';

  const payload: KbSearchDebugRequest = {
    query: trimmedQuery,
    categories: form.value.categories.length > 0 ? [...form.value.categories] : null,
    doc_id: form.value.doc_id || null,
    product_id: null,
    top_k: form.value.top_k,
    fetch_k: form.value.fetch_k,
    rerank_top_n: null,
    rerank_min_score: form.value.rerank_min_score,
    enable_query_rewrite: form.value.enable_query_rewrite,
    enable_hyde: form.value.enable_hyde,
    enable_multi_hop: form.value.enable_multi_hop,
    enable_rerank: form.value.enable_rerank,
    enable_image_backfill: form.value.enable_image_backfill,
    generate_answer: form.value.generate_answer
  };

  try {
    const res = await searchDebugKbApi(payload);
    if (seq !== searchSeq) return;
    result.value = res;
    activeTab.value = 'parents';
  } catch (error) {
    if (seq !== searchSeq) return;
    errorMessage.value = extractApiErrorMessage(error, '检索调试请求失败，请检查服务状态后重试');
  } finally {
    if (seq === searchSeq) {
      searching.value = false;
    }
  }
};

const handleClosed = () => {
  searchSeq++;
  docsLoadSeq++;
  searching.value = false;
  docsLoading.value = false;
  docsLoadError.value = '';
  errorMessage.value = '';
  result.value = null;
  annotations.value = {};
  activeTab.value = 'parents';
  compareFilter.value = 'all';
  advancedCollapse.value = [];
  form.value = createInitialForm();
};

const open = () => {
  searchSeq++;
  searching.value = false;
  errorMessage.value = '';
  result.value = null;
  annotations.value = {};
  activeTab.value = 'parents';
  compareFilter.value = 'all';
  visible.value = true;
  loadIndexedDocuments();
};

defineExpose({
  open
});
</script>

<style scoped lang="scss">
.search-debug-drawer {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.query-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  background: var(--el-fill-color-light);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}

.query-input-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.query-input {
  flex: 1;
}

.sample-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.sample-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.filter-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr);
  gap: 12px;
}

.filter-item {
  display: flex;
  align-items: center;
  gap: 8px;
}

.filter-label {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--el-text-color-regular);
}

.filter-select {
  flex: 1;
  min-width: 0;
}

.doc-option-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.doc-option-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-option-meta {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.docs-error-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  font-size: 12px;
  color: var(--el-color-warning-dark-2);
  background: var(--el-color-warning-light-9);
  border-radius: 6px;
}

.advanced-collapse {
  border-radius: 6px;
  overflow: hidden;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);

  :deep(.el-collapse-item__header) {
    height: 40px;
    padding: 0 12px;
    font-size: 13px;
  }

  :deep(.el-collapse-item__content) {
    padding: 12px;
  }
}

.advanced-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.advanced-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}

.param-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.param-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.switch-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 12px;
}

.switch-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  font-size: 12px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color-lighter);
  border-radius: 6px;

  &.is-highlight {
    background: var(--el-color-primary-light-9);
    color: var(--el-color-primary-dark-2);
  }
}

.status-alert {
  border-radius: 8px;
}

.error-alert-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.loading-panel {
  padding: 18px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-lighter);
  background: var(--el-bg-color);
}

.loading-tip {
  margin-top: 12px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
  text-align: center;
}

.metrics-bar {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.metric-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;

  &.is-precision {
    background: var(--el-color-primary-light-9);
    border-color: var(--el-color-primary-light-7);
  }
}

.precision-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.metric-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.metric-value {
  font-size: 17px;
  line-height: 1.3;
  color: var(--el-text-color-primary);

  &.is-muted {
    font-size: 14px;
    color: var(--el-text-color-secondary);
  }
}

.metric-sub {
  font-size: 11px;
  color: var(--el-text-color-secondary);
}

.metric-tag {
  align-self: flex-start;
}

.answer-card {
  padding: 14px 16px;
  border-radius: 8px;
  border: 1px solid var(--el-color-success-light-5);
  background: var(--el-color-success-light-9);
}

.answer-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.answer-title-group,
.answer-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.answer-content {
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--el-bg-color);
  font-size: 13px;
  line-height: 1.7;
  color: var(--el-text-color-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.answer-empty {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.parent-card {
  margin-bottom: 14px;
  padding: 14px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-light);
  background: var(--el-bg-color);
  transition: border-color 0.2s ease;

  &.is-relevant {
    border-color: var(--el-color-success-light-3);
  }

  &.is-irrelevant {
    border-color: var(--el-color-danger-light-3);
  }
}

.parent-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.parent-title-wrap,
.parent-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.section-path {
  font-weight: 600;
  color: var(--el-text-color-primary);
  word-break: break-word;
}

.annotation-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  padding: 6px 10px;
  background: var(--el-fill-color-lighter);
  border-radius: 6px;
}

.parent-meta-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.annotation-btn-group {
  flex-shrink: 0;
}

.mono-id {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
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
  max-height: 260px;
  overflow-y: auto;

  &.is-child {
    background: var(--el-color-warning-light-9);
    max-height: 180px;
  }

  &.is-hyde {
    background: var(--el-color-primary-light-9);
    max-height: 200px;
  }

  &.is-compact {
    max-height: 150px;
    font-size: 12px;
  }
}

.plain-pre-text {
  white-space: pre-wrap;
  word-break: break-word;
}

.parent-images-section {
  margin-top: 10px;
}

.sub-section-title {
  margin-bottom: 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-regular);
}

.image-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 10px;
}

.image-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-blank);
}

.parent-image {
  width: 100%;
  height: 112px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
}

.image-caption {
  font-size: 12px;
  line-height: 1.4;
  color: var(--el-text-color-secondary);
  white-space: pre-wrap;
  word-break: break-word;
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
  gap: 6px;
  margin-bottom: 8px;
}

.child-meta-inline {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.backfill-note {
  margin-top: 8px;
  font-size: 12px;
  color: var(--el-color-warning-dark-2);
}

.compare-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.compare-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.rerank-query-bar {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-bottom: 10px;
  padding: 8px 10px;
  font-size: 12px;
  background: var(--el-fill-color-lighter);
  border-radius: 6px;
}

.rerank-query-label {
  flex-shrink: 0;
  font-weight: 600;
  color: var(--el-text-color-regular);
}

.compare-expand-box {
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.compare-expand-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.rank-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}

.score-sub {
  font-size: 11px;
  color: var(--el-text-color-secondary);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.delta-up {
  font-weight: 600;
  color: var(--el-color-success);
}

.delta-down {
  font-weight: 600;
  color: var(--el-color-danger);
}

.delta-flat,
.muted-text {
  color: var(--el-text-color-secondary);
}

.channel-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.channel-label {
  margin-right: 4px;
  font-weight: 600;
  color: var(--el-text-color-regular);
}

.preview-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.preview-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.preview-snippet {
  font-size: 12px;
  line-height: 1.5;
  color: var(--el-text-color-regular);
  white-space: pre-wrap;
  word-break: break-word;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.process-section {
  margin-bottom: 16px;
  padding: 14px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-lighter);
  background: var(--el-bg-color);
}

.process-section-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.process-tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.sub-query-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.sub-query-chip {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.timings-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.timing-row {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr) 78px;
  align-items: center;
  gap: 12px;
}

.timing-name {
  font-size: 12px;
  color: var(--el-text-color-regular);
}

.timing-ms {
  text-align: right;
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  color: var(--el-text-color-primary);
}

.trace-card {
  margin-bottom: 12px;
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-light);
  background: var(--el-fill-color-blank);
}

.trace-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.trace-title-wrap,
.trace-counts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.trace-query {
  font-weight: 600;
  color: var(--el-text-color-primary);
  word-break: break-word;
}

.dense-query-box {
  margin-bottom: 10px;
}

.dense-query-label {
  margin-bottom: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.trace-collapse-title {
  font-size: 13px;
  font-weight: 500;
}

.hit-item {
  padding: 8px 10px;
  margin-top: 8px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
  background: var(--el-bg-color-page);
}

.hit-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}

.hit-path {
  font-size: 12px;
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.initial-empty {
  padding: 40px 0;
}
</style>
