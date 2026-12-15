import type { IPageQuery } from '@/api/types';

export type CsTicketStatus = 'OPEN' | 'REPLIED' | 'CLOSED';

export type CsTicketCategory = 'order_issue' | 'after_sale' | 'product_consult' | 'complaint' | 'other';

export interface CsTicketQuery extends IPageQuery {
  status?: CsTicketStatus | '';
  category?: CsTicketCategory | '';
  related_order_no?: string;
  keyword?: string;
}

export interface CsTicketSummary {
  id: string;
  ticket_no: string;
  user_id: number;
  session_id?: string | null;
  category: CsTicketCategory | string;
  title: string;
  summary?: string | null;
  related_order_no?: string | null;
  status: CsTicketStatus | string;
  last_reply_at?: string | null;
  closed_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CsTicketReply {
  id: string;
  ticket_id: string;
  sender_type: 'USER' | 'ADMIN' | string;
  sender_id: number;
  sender_name?: string | null;
  content: string;
  created_at: string;
}

export interface CsSessionMessage {
  id: string;
  session_id: string;
  role: 'user' | 'assistant' | 'system' | string;
  content: string;
  intent?: string | null;
  cards?: Record<string, unknown>[] | null;
  citations?: Record<string, unknown>[] | null;
  interrupt_payload?: Record<string, unknown> | null;
  created_at: string;
}

export interface CsTicketDetail extends CsTicketSummary {
  replies: CsTicketReply[];
}

export interface CsAdminTicketDetail extends CsTicketDetail {
  session_messages: CsSessionMessage[];
}

export interface CsTicketPageRaw {
  current: number;
  limit: number;
  total: number;
  total_page: number;
  items: CsTicketSummary[];
}

export interface CsAdminTicketReplyDTO {
  content: string;
  close_ticket?: boolean;
}

export interface CsAdminTicketCloseDTO {
  reason?: string;
}

export type KbDocumentStatus = 'PENDING' | 'PARSING' | 'INDEXED' | 'FAILED';

export type KbDocumentCategory = 'consumer_law' | 'mall_policy' | 'faq' | 'product_guide';

export interface KbDocumentQuery extends IPageQuery {
  status?: KbDocumentStatus | '';
  category?: KbDocumentCategory | '';
}

export interface KbDocumentRow {
  id: string;
  title: string;
  category: KbDocumentCategory | string;
  file_name?: string | null;
  file_path?: string | null;
  file_sha256?: string | null;
  file_size?: number | null;
  mineru_mode?: string | null;
  panels_per_page?: number;
  status: KbDocumentStatus | string;
  chunk_count: number;
  parent_chunk_count?: number;
  child_chunk_count?: number;
  error_msg?: string | null;
  uploaded_by?: number | null;
  created_at: string;
  updated_at: string;
}

export interface KbChunkImage {
  url: string;
  caption: string;
}

export interface KbChunkMetadata {
  source: string;
  filename: string;
  page: number;
  chunk_id: string;
  chunk_index: number;
  total_chunks: number;
  chunk_size: number;
  images?: KbChunkImage[];
  questions?: string[];
  keys?: string[];
  panel?: number;
}

export interface KbChildChunkRow {
  id: string;
  parent_id: string;
  doc_id: string;
  product_id?: number | null;
  clause_name: string;
  category: string;
  section_path: string[];
  content: string;
  metadata: KbChunkMetadata;
  created_at: string;
}

export interface KbParentChunkRow {
  id: string;
  doc_id: string;
  product_id?: number | null;
  clause_name: string;
  category: string;
  section_path: string[];
  content: string;
  child_count: number;
  metadata: KbChunkMetadata;
  children: KbChildChunkRow[];
  created_at: string;
}

export type KbChunksViewMode = 'tree' | 'parent' | 'child';

export interface KbDocumentChunksQuery {
  view?: KbChunksViewMode;
  parent_id?: string;
  keyword?: string;
  page?: number;
  limit?: number;
}

export interface KbDocumentChunksResponse {
  document: KbDocumentRow;
  view: KbChunksViewMode;
  current: number;
  limit: number;
  total: number;
  total_page: number;
  parent_total: number;
  child_total: number;
  parent_chunks: KbParentChunkRow[];
  child_chunks: KbChildChunkRow[];
}

export interface KbDocumentMarkdownResponse {
  doc_id: string;
  title: string;
  filename?: string | null;
  source_type: 'optimized' | 'raw' | 'none' | string;
  markdown: string;
}

export interface KbDocumentPageRaw {
  current: number;
  limit: number;
  total: number;
  total_page: number;
  items: KbDocumentRow[];
}

export interface KbUploadDTO {
  file: File;
  category: KbDocumentCategory;
  title?: string;
  panelsPerPage?: number;
}

export interface KbReindexDTO {
  use_cached_markdown?: boolean;
}

export interface KbDeleteResult {
  deleted: boolean;
  id: string;
}

export interface KbSearchDebugRequest {
  query: string;
  categories?: KbDocumentCategory[] | null;
  doc_id?: string | null;
  product_id?: number | null;
  top_k?: number;
  fetch_k?: number;
  rerank_top_n?: number | null;
  rerank_min_score?: number | null;
  enable_query_rewrite?: boolean;
  enable_hyde?: boolean;
  enable_multi_hop?: boolean;
  enable_rerank?: boolean;
  enable_image_backfill?: boolean;
  generate_answer?: boolean;
}

export interface KbSearchDebugEffectiveParams {
  categories: (KbDocumentCategory | string)[] | null;
  doc_id: string | null;
  product_id: number | null;
  top_k: number;
  fetch_k: number;
  rerank_window_size: number;
  rerank_top_n: number;
  rerank_min_score: number;
  enable_query_rewrite: boolean;
  enable_hyde: boolean;
  enable_multi_hop: boolean;
  enable_rerank: boolean;
  enable_image_backfill: boolean;
  generate_answer: boolean;
}

export interface KbSearchDebugQueryPlan {
  original_query: string;
  rewritten_query: string;
  sub_queries: string[];
  hyde_document: string | null;
  is_multi_hop: boolean;
  fallback_used: boolean;
  elapsed_ms: number;
}

export type KbSearchDebugChannel = 'dense' | 'sparse';

export interface KbSearchDebugRecallHit {
  chunk_id: string;
  parent_id: string;
  doc_id: string;
  clause_name: string;
  category: KbDocumentCategory | string;
  section_path: string[];
  page: number;
  chunk_index: number;
  content: string;
  score: number;
  rank: number;
  channel: KbSearchDebugChannel | string;
}

export interface KbSearchDebugSubQueryTrace {
  sub_query: string;
  dense_query: string;
  dense_hit_count: number;
  sparse_hit_count: number;
  dense_hits: KbSearchDebugRecallHit[];
  sparse_hits: KbSearchDebugRecallHit[];
}

export interface KbSearchDebugRrfCandidate {
  chunk_id: string;
  parent_id: string;
  doc_id: string;
  clause_name: string;
  category: KbDocumentCategory | string;
  section_path: string[];
  page: number;
  chunk_index: number;
  content: string;
  rrf_score: number;
  rrf_rank: number;
  dense_rank: number | null;
  dense_score: number | null;
  sparse_rank: number | null;
  sparse_score: number | null;
  in_rerank_window: boolean;
}

export interface KbSearchDebugRerankItem {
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
  rerank_rank: number | null;
  rerank_score: number | null;
  rank_delta: number | null;
  passed_threshold: boolean;
  selected_for_parent: boolean;
}

export interface KbSearchDebugRerankStage {
  enabled: boolean;
  model: string | null;
  rerank_query: string | null;
  input_count: number;
  returned_count: number;
  filtered_out_count: number;
  min_score: number;
  fallback_used: boolean;
  fallback_reason: string | null;
  elapsed_ms: number;
  items: KbSearchDebugRerankItem[];
}

export interface KbSearchDebugStageTimings {
  query_transform: number;
  vector_recall: number;
  rrf_merge: number;
  rerank: number;
  parent_fetch: number;
  image_backfill: number;
  answer_generation: number;
  total: number;
}

export interface KbSearchDebugRetrievalProcess {
  sub_query_traces: KbSearchDebugSubQueryTrace[];
  rrf_candidates: KbSearchDebugRrfCandidate[];
  rerank_stage: KbSearchDebugRerankStage;
  stage_timings_ms: KbSearchDebugStageTimings;
}

export type KbSearchDebugScoreSource = 'rerank' | 'rrf' | 'image_backfill';

export interface KbSearchDebugMatchedChild {
  chunk_id: string;
  chunk_index: number;
  page: number;
  content: string;
  score: number;
  rrf_rank: number | null;
  rerank_rank: number | null;
}

export interface KbSearchDebugFinalParent {
  rank: number;
  parent_id: string;
  doc_id: string;
  product_id: number | null;
  clause_name: string;
  category: KbDocumentCategory | string;
  section_path: string[];
  page: number;
  score: number;
  score_source: KbSearchDebugScoreSource | string;
  is_image_backfill: boolean;
  content: string;
  images: KbChunkImage[];
  matched_children: KbSearchDebugMatchedChild[];
  metadata: KbChunkMetadata;
}

export interface KbSearchDebugGeneratedAnswer {
  enabled: boolean;
  model: string | null;
  answer: string | null;
  elapsed_ms: number;
  error: string | null;
}

export interface KbSearchDebugSummary {
  dense_total_hits: number;
  sparse_total_hits: number;
  rrf_candidate_count: number;
  rerank_input_count: number;
  rerank_passed_count: number;
  rerank_filtered_count: number;
  final_parent_count: number;
  image_backfill_count: number;
}

export interface KbSearchDebugResponse {
  query: string;
  effective_params: KbSearchDebugEffectiveParams;
  query_plan: KbSearchDebugQueryPlan;
  retrieval_process: KbSearchDebugRetrievalProcess;
  final_parents: KbSearchDebugFinalParent[];
  generated_answer: KbSearchDebugGeneratedAnswer;
  summary: KbSearchDebugSummary;
}
