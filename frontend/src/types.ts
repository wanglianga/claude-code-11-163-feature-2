// 与后端 schemas 对应的类型定义

export type Role = 'pm' | 'translator' | 'reviewer'
export type TranslationStatus = 'empty' | 'draft' | 'submitted' | 'approved'

export interface LoginUser {
  username: string
  display_name: string
  role: string
  roles: Role[]
}

export interface MessageKeyDto {
  id: number
  key: string
  page_code: string
  page_name: string
  context_tag: string
  description: string
  sample_data: Record<string, unknown>
  source_template: unknown
  current_revision: number
  is_deleted: boolean
}

export interface TranslationDto {
  id: number
  key_id: number
  key: string
  page_code: string
  context_tag: string
  language: string
  target_template: unknown | null
  status: TranslationStatus
  source_revision: number
  current_revision: number
  stale: boolean
  suggested: boolean
  last_translator: string | null
  last_reviewer: string | null
  source_template: unknown
  sample_data: Record<string, unknown>
}

export interface PrefillResult {
  strategy: 'cross_context' | 'context_bound'
  suggested: number
  skipped_already_filled: number
  suggestions: Array<{
    target_key: string
    donor_key: string
    context_tag: string
    target_template: unknown
  }>
}

export interface ReleaseItem {
  key: string
  page_code: string
  context_tag: string
  source_revision: number
  source_template: unknown
  target_template: unknown
  is_fallback: boolean
  reviewer: string | null
}

export interface ReleaseBatch {
  id: number
  batch_no: string
  language: string
  total_keys: number
  translated_count: number
  fallback_count: number
  created_by: string
  created_at: string
  items: ReleaseItem[]
  missing_keys?: Array<{ key: string; reason: string }>
}

export interface SamplePageItem {
  key: string
  context_tag: string
  is_fallback: boolean
  source_revision: number
  raw_template: unknown
  text: string | null
  error?: string
}

export interface SamplePage {
  page_code: string
  batch_no: string
  language: string
  variables: Record<string, unknown>
  items: SamplePageItem[]
  errors: Array<{ key: string; error: string }>
}

export interface EventRow {
  id: number
  actor: string
  action: string
  target: string
  detail: string
  created_at: string
}

export interface Stats {
  language: string
  total: number
  by_status: Record<TranslationStatus, number>
  stale_count: number
  open_suggestions: number
}

// ---------- 本地化界面适配核查 ----------

export interface LayoutPositionDto {
  id: number
  key_id: number
  key: string
  page_code: string
  location_code: string
  location_name: string
  container_width: number
  max_lines: number
  allow_ellipsis: boolean
  always_visible: boolean
  list_item_count: number
  note: string
  constraint_revision: number
  is_deleted: boolean
  sample_data?: Record<string, unknown>
}

export interface PreviewConstraint {
  container_width: number
  max_lines: number
  allow_ellipsis: boolean
  always_visible: boolean
  list_item_count: number
  constraint_revision: number
}

export interface LayoutPreviewItem {
  position_id: number
  key: string
  key_id: number
  location_code: string
  location_name: string
  page_code: string
  constraint: PreviewConstraint
  language: string
  translation_status: TranslationStatus
  source_revision: number
  variables: Record<string, unknown>
  source_template: unknown
  target_template: unknown
  source_text: string | null
  source_error: string | null
  target_text: string | null
  target_error: string | null
}

export interface LayoutPreview {
  language: string
  variables: Record<string, unknown>
  items: LayoutPreviewItem[]
}

export interface LayoutCheckReport {
  position_id: number
  language: string
  variables: Record<string, unknown>
  plural_branch: string | null
  rendered_text: string
  font_mode: 'actual' | 'mono8'
  viewport_width: number
  container_width_px: number
  text_width_px: number
  line_count: number
  item_height_px: number
  presentation: 'full' | 'wrap' | 'ellipsis'
  clipped: boolean
  full_text_focusable: boolean
  list_item_count: number | null
  visible_item_count: number | null
  tooltip_width_px: number | null
  tooltip_within_viewport: boolean | null
  findings: string[]
}

export interface LayoutCheckDto extends LayoutCheckReport {
  id: number
  key_id: number
  content_hash: string
  source_revision: number
  constraint_revision: number
  passed: boolean
  checked_by: string
  created_at: string
  is_current: boolean | null
}

export type IssueStatus =
  | 'open'
  | 'retranslate'
  | 'design_change'
  | 'accepted'
  | 'resolved'

export interface LayoutIssueDto {
  id: number
  position_id: number
  key_id: number
  key: string
  language: string
  location_code: string
  location_name: string
  source_revision: number
  source_template: unknown
  target_template: unknown
  constraint_revision: number
  content_hash: string
  reason: string
  measurement: Record<string, unknown>
  status: IssueStatus
  acceptance_reason: string | null
  evidence_note: string | null
  decided_by: string | null
  decided_at: string | null
  created_at: string
  is_current: boolean | null
}

export interface LayoutGatePosition {
  position_id: number
  key: string
  location_code: string
  location_name: string
  ok: boolean
  has_passing_current_check: boolean
  accepted_current: number
  open_issue_ids: number[]
  latest_check: LayoutCheckDto | null
}

export interface LayoutGate {
  language: string
  total_positions: number
  blocking_positions: number
  releasable: boolean
  positions: LayoutGatePosition[]
}
