import type {
  EventRow,
  LayoutCheckDto,
  LayoutCheckReport,
  LayoutGate,
  LayoutIssueDto,
  LayoutPositionDto,
  LayoutPreview,
  LoginUser,
  MessageKeyDto,
  PrefillResult,
  ReleaseBatch,
  SamplePage,
  Stats,
  TranslationDto,
} from './types'

const TOKEN_KEY = 'i18n_username'

export function getUsername(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setUsername(username: string | null) {
  if (username) localStorage.setItem(TOKEN_KEY, username)
  else localStorage.removeItem(TOKEN_KEY)
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const username = getUsername()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> | undefined),
  }
  if (username) headers['X-Username'] = username
  const resp = await fetch(path, { ...options, headers })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      detail = body.detail || detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  if (resp.status === 204) return undefined as T
  return resp.json() as Promise<T>
}

export const api = {
  login: (username: string, password: string) =>
    request<LoginUser>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ status: string }>('/api/auth/logout', { method: 'POST' }),
  meta: () => request<{
    languages: Array<{ code: string; name: string }>
    prefill_strategies: Array<{ code: string; name: string }>
    statuses: Record<string, string>
  }>('/api/meta'),

  listKeys: (pageCode?: string, includeDeleted = false) =>
    request<MessageKeyDto[]>(
      `/api/keys?include_deleted=${includeDeleted}${pageCode ? `&page_code=${pageCode}` : ''}`,
    ),
  createKey: (payload: unknown) =>
    request<MessageKeyDto>('/api/keys', { method: 'POST', body: JSON.stringify(payload) }),
  updateKey: (id: number, payload: unknown) =>
    request<MessageKeyDto>(`/api/keys/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteKey: (id: number) =>
    request<{ is_deleted: boolean }>(`/api/keys/${id}`, { method: 'DELETE' }),
  keyHistory: (id: number) =>
    request<{
      key: string
      revisions: Array<{
        revision: number
        source_template: unknown
        context_tag: string
        change_note: string
        created_at: string
      }>
      review_records: Array<{
        action: string
        language: string
        source_revision: number
        target_template: unknown
        reviewer: string
        comment: string
        created_at: string
      }>
    }>(`/api/keys/${id}/history`),

  validateTemplate: (template: unknown) =>
    request<{ valid: boolean; type?: string; placeholders?: unknown; detail?: string }>(
      '/api/templates/validate',
      { method: 'POST', body: JSON.stringify({ template, variables: {} }) },
    ),
  renderTemplate: (template: unknown, variables: Record<string, unknown>) =>
    request<{ text: string; html_escaped: string }>('/api/templates/render', {
      method: 'POST',
      body: JSON.stringify({ template, variables }),
    }),

  translations: (language: string, status?: string, pageCode?: string) => {
    const q = new URLSearchParams({ language })
    if (status) q.set('status', status)
    if (pageCode) q.set('page_code', pageCode)
    return request<TranslationDto[]>(`/api/translations?${q.toString()}`)
  },
  stats: (language: string) => request<Stats>(`/api/stats?language=${language}`),
  saveDraft: (id: number, target_template: unknown) =>
    request<TranslationDto>(`/api/translations/${id}/draft`, {
      method: 'PUT',
      body: JSON.stringify({ target_template }),
    }),
  submit: (id: number) =>
    request<TranslationDto>(`/api/translations/${id}/submit`, { method: 'POST' }),
  review: (id: number, approve: boolean, comment: string) =>
    request<TranslationDto>(
      `/api/translations/${id}/review?approve=${approve}`,
      { method: 'POST', body: JSON.stringify({ comment }) },
    ),
  prefill: (language: string, strategy: string) =>
    request<PrefillResult>('/api/prefill', {
      method: 'POST',
      body: JSON.stringify({ language, strategy }),
    }),
  suggestions: (language: string) =>
    request<
      Array<{
        target_key: string
        donor_key: string
        language: string
        strategy: string
        target_template: unknown
        applied: boolean
        created_at: string
      }>
    >(`/api/suggestions?language=${language}`),

  createRelease: (language: string) =>
    request<ReleaseBatch>('/api/releases', {
      method: 'POST',
      body: JSON.stringify({ language }),
    }),
  listReleases: () => request<ReleaseBatch[]>('/api/releases'),
  getRelease: (id: number) => request<ReleaseBatch>(`/api/releases/${id}`),
  releasePackage: (id: number) =>
    request<{
      batch_no: string
      language: string
      messages: Record<string, unknown>
      fallback_keys: string[]
    }>(`/api/releases/${id}/package`),

  samplePage: (pageCode: string, batchId: number, variables: Record<string, unknown>) =>
    request<SamplePage>(
      `/api/sample-pages/${pageCode}?batch_id=${batchId}&variables=${encodeURIComponent(
        JSON.stringify(variables),
      )}`,
    ),

  events: (limit = 100) => request<EventRow[]>(`/api/events?limit=${limit}`),

  // —— 本地化界面适配核查 ——
  layoutPositions: (pageCode?: string) =>
    request<LayoutPositionDto[]>(
      `/api/layout/positions${pageCode ? `?page_code=${pageCode}` : ''}`,
    ),
  createPosition: (payload: unknown) =>
    request<LayoutPositionDto>('/api/layout/positions', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updatePosition: (id: number, payload: unknown) =>
    request<LayoutPositionDto>(`/api/layout/positions/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deletePosition: (id: number) =>
    request<{ is_deleted: boolean }>(`/api/layout/positions/${id}`, { method: 'DELETE' }),
  layoutPreview: (
    language: string,
    variables: Record<string, unknown>,
    pageCode?: string,
  ) => {
    const q = new URLSearchParams({ language, variables: JSON.stringify(variables) })
    if (pageCode) q.set('page_code', pageCode)
    return request<LayoutPreview>(`/api/layout/preview?${q.toString()}`)
  },
  reportChecks: (checks: LayoutCheckReport[]) =>
    request<{ checks: LayoutCheckDto[]; issue_ids: number[] }>('/api/layout/checks', {
      method: 'POST',
      body: JSON.stringify({ checks }),
    }),
  layoutChecks: (positionId?: number, language?: string) => {
    const q = new URLSearchParams()
    if (positionId != null) q.set('position_id', String(positionId))
    if (language) q.set('language', language)
    const qs = q.toString()
    return request<LayoutCheckDto[]>(`/api/layout/checks${qs ? `?${qs}` : ''}`)
  },
  layoutIssues: (language?: string, status?: string) => {
    const q = new URLSearchParams()
    if (language) q.set('language', language)
    if (status) q.set('status', status)
    const qs = q.toString()
    return request<LayoutIssueDto[]>(`/api/layout/issues${qs ? `?${qs}` : ''}`)
  },
  decideIssue: (
    issueId: number,
    payload: {
      action: 'retranslate' | 'design_change' | 'accept'
      comment?: string
      acceptance_reason?: string
      evidence_note?: string
    },
  ) =>
    request<LayoutIssueDto>(`/api/layout/issues/${issueId}/decision`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  layoutGate: (language: string) =>
    request<LayoutGate>(`/api/layout/gate/${language}`),
}
