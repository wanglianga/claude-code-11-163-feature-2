import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type {
  LayoutCheckReport,
  LayoutGate,
  LayoutIssueDto,
  LayoutPositionDto,
  LayoutPreview,
  LoginUser,
  MessageKeyDto,
} from '../types'
import { formatTime, prettyJson, tryParseJson } from '../components/shared'
import PreviewRunner, { type MeasuredRow } from './PreviewRunner'
import type { FontMode } from './layoutRules'

const LANGS = ['zh-CN', 'fr-FR']

export default function LayoutPage({ user }: { user: LoginUser }) {
  const isPm = user.roles.includes('pm')
  const isReviewer = user.roles.includes('reviewer')

  const [positions, setPositions] = useState<LayoutPositionDto[]>([])
  const [allKeys, setAllKeys] = useState<MessageKeyDto[]>([])
  const [preview, setPreview] = useState<LayoutPreview | null>(null)
  const [issues, setIssues] = useState<LayoutIssueDto[]>([])
  const [gate, setGate] = useState<LayoutGate | null>(null)
  const [language, setLanguage] = useState('zh-CN')
  const [pageFilter, setPageFilter] = useState('')
  const [fontMode, setFontMode] = useState<FontMode>('mono8')
  const [widenDelta, setWidenDelta] = useState(0)
  const [delayMs, setDelayMs] = useState(0)
  const [varsText, setVarsText] = useState('{"name":"Ada","amount":"¥20","count":3}')
  const [measuring, setMeasuring] = useState(false)
  const [lastRows, setLastRows] = useState<MeasuredRow[]>([])
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [posModal, setPosModal] = useState<LayoutPositionDto | 'new' | null>(null)
  const [issueModal, setIssueModal] = useState<LayoutIssueDto | null>(null)
  const [lastRunId, setLastRunId] = useState(0)
  const previewTokenRef = useRef(0)

  const loadPositions = useCallback(async () => {
    const [plist, klist] = await Promise.all([
      api.layoutPositions(pageFilter || undefined),
      api.listKeys(),
    ])
    setPositions(plist)
    setAllKeys(klist)
  }, [pageFilter])

  const loadIssues = useCallback(async () => {
    setIssues(await api.layoutIssues(language))
  }, [language])

  const loadGate = useCallback(async () => {
    setGate(await api.layoutGate(language))
  }, [language])

  const loadPreview = useCallback(async () => {
    setError('')
    const parsed = tryParseJson(varsText)
    if (!parsed.ok) {
      setError(`变量 JSON 不合法：${parsed.error}`)
      return
    }
    // 快速切语言/页面时，丢弃先发出但后返回的旧响应，保证页面只对应当前选择。
    const token = ++previewTokenRef.current
    try {
      const data = await api.layoutPreview(language, parsed.value as Record<string, unknown>,
        pageFilter || undefined)
      if (token === previewTokenRef.current) setPreview(data)
    } catch (e) {
      if (token === previewTokenRef.current) setError((e as Error).message)
    }
  }, [language, varsText, pageFilter])

  useEffect(() => { loadPositions().catch((e) => setError(e.message)) }, [loadPositions])
  useEffect(() => { loadIssues().catch((e) => setError(e.message)) }, [loadIssues])
  useEffect(() => { loadGate().catch((e) => setError(e.message)) }, [loadGate])
  useEffect(() => { loadPreview() }, [loadPreview])

  function handleMeasured(rows: MeasuredRow[], runId: number) {
    // 测量迟回保护在 PreviewRunner 内已做一层；这里再按 runId 丢弃过期批次。
    if (runId < lastRunId) return
    setLastRunId(runId)
    setLastRows(rows)
  }

  async function reportAll() {
    if (lastRows.length === 0) {
      setError('还没有测量结果，等待测量完成')
      return
    }
    const widened = lastRows.filter((r) => r.effectiveWidth !== r.designWidth)
    if (widened.length > 0 && !window.confirm(
      `有 ${widened.length} 个位置处于拉宽（+${widenDelta}px）测量，其结果不能满足设计窄位门禁，仅用于观察“拉宽后全显”。仍要上报吗？`,
    )) return
    setError('')
    try {
      const checks: LayoutCheckReport[] = lastRows.map((r) => r.report)
      const res = await api.reportChecks(checks)
      setInfo(`已上报 ${res.checks.length} 个位置的实际测量，开出/更新问题单 ${res.issue_ids.length} 个`)
      await Promise.all([loadIssues(), loadGate()])
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const openCount = issues.filter((i) => ['open', 'retranslate', 'design_change'].includes(i.status)).length

  return (
    <div>
      <div className="page-head">
        <h2>本地化界面适配核查</h2>
        <span className="hint">
          逐位置实际渲染 · 真实 DOM 测量 · 同一键多位置分别核查，最宽截图不能证明窄位
        </span>
      </div>

      {info && <div className="notice ok">{info}</div>}
      {error && <div className="notice err">{error}</div>}

      <div className="panel">
        <div className="toolbar">
          <label>语言
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              {LANGS.map((l) => <option key={l} value={l}>{l}</option>)}
            </select>
          </label>
          <label>页面
            <select value={pageFilter} onChange={(e) => setPageFilter(e.target.value)}>
              <option value="">全部</option>
              <option value="file">文件工作台</option>
              <option value="promo">促销活动页</option>
            </select>
          </label>
          <label>字体测量
            <select value={fontMode} onChange={(e) => setFontMode(e.target.value as FontMode)}>
              <option value="mono8">8px 等宽示意（本地可控常数）</option>
              <option value="actual">实际浏览器字体测量</option>
            </select>
          </label>
          <label>整体拉宽
            <select value={widenDelta} onChange={(e) => setWidenDelta(Number(e.target.value))}>
              <option value={0}>设计宽度（不改）</option>
              <option value={160}>+160px（验证旧溢出随测量更新）</option>
            </select>
          </label>
          <label>测量延迟
            <select value={delayMs} onChange={(e) => setDelayMs(Number(e.target.value))}>
              <option value={0}>无</option>
              <option value={600}>600ms（验证迟回不覆盖新语言）</option>
            </select>
          </label>
          {isPm && (
            <button className="btn" onClick={() => setPosModal('new')}>登记设计位置</button>
          )}
        </div>
        <div className="form-row">
          <label>变量覆盖（姓名/金额/数量；换长姓名、改金额、切复数分支都会产生新指纹并要求重测）</label>
          <textarea rows={2} value={varsText} onChange={(e) => setVarsText(e.target.value)} />
        </div>

        {gate && (
          <div className={`notice ${gate.releasable ? 'ok' : 'err'}`}>
            发布门禁（{gate.language}）：{gate.total_positions} 个位置，
            {gate.blocking_positions === 0
              ? '全部在当前采用稿上通过核查或持有有效接受，可发布。'
              : `${gate.blocking_positions} 个位置阻塞，发布将被拦截。`}
            {' '}待办问题单 <b>{openCount}</b> 个。
          </div>
        )}
      </div>

      {preview && (
        <div className="panel">
          <div className="toolbar">
            <h3 style={{ margin: 0 }}>响应式预览（{preview.items.length} 个位置，逐位置渲染）</h3>
            <button className="btn" disabled={measuring} onClick={reportAll}>
              {measuring ? '测量中…' : '上报全部核查（真实 DOM 尺寸）'}
            </button>
          </div>
          <PreviewRunner
            items={preview.items}
            language={language}
            fontMode={fontMode}
            viewportPx={640}
            widenDelta={widenDelta}
            delayMs={delayMs}
            onMeasured={handleMeasured}
            measuringChange={setMeasuring}
          />
        </div>
      )}

      <div className="panel">
        <h3>设计位置登记（{positions.length}）</h3>
        <table>
          <thead>
            <tr>
              <th>消息键</th><th>位置</th><th>宽度</th><th>行数</th><th>省略</th><th>常显</th>
              <th>列表项</th><th>约束版本</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            {positions.map((p) => (
              <tr key={p.id}>
                <td className="mono">{p.key}</td>
                <td>{p.location_name}<br /><span className="muted mono">{p.location_code}</span></td>
                <td>{p.container_width}px</td>
                <td>{p.max_lines}</td>
                <td>{p.allow_ellipsis ? '允许' : '不允许'}</td>
                <td>{p.always_visible ? <span className="badge fallback">必须常显</span> : '—'}</td>
                <td>{p.list_item_count}</td>
                <td>v{p.constraint_revision}</td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  {isPm && (
                    <button className="btn small secondary" onClick={() => setPosModal(p)}>
                      编辑约束
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>适配问题单（{issues.length}）— 引用语言、消息键、位置与原文/译文采用稿</h3>
        <table>
          <thead>
            <tr>
              <th>ID</th><th>键/位置</th><th>语言</th><th>越界原因</th><th>状态</th>
              <th>现行</th><th>证据/理由</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            {issues.map((i) => (
              <tr key={i.id} className={['open', 'retranslate', 'design_change'].includes(i.status) ? 'issue-open' : ''}>
                <td>{i.id}</td>
                <td className="mono" style={{ maxWidth: 200 }}>
                  {i.key}
                  <br /><span className="muted">{i.location_name}（{i.location_code}）</span>
                </td>
                <td>{i.language}</td>
                <td style={{ maxWidth: 280 }}>{i.reason}</td>
                <td><IssueStatusBadge status={i.status} /></td>
                <td>{i.is_current === false ? <span className="badge stale">已失效</span>
                  : <span className="badge approved">现行</span>}</td>
                <td style={{ maxWidth: 220, fontSize: 12 }}>
                  {i.acceptance_reason && <div>接受理由：{i.acceptance_reason}</div>}
                  {i.evidence_note && <div>证据：{i.evidence_note}</div>}
                  <div className="muted">测量：{prettyJson(i.measurement)}</div>
                </td>
                <td>
                  {isReviewer && ['open', 'retranslate', 'design_change'].includes(i.status) && (
                    <button className="btn small" onClick={() => setIssueModal(i)}>办理</button>
                  )}
                </td>
              </tr>
            ))}
            {issues.length === 0 && (
              <tr><td colSpan={8} className="muted">暂无问题单</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {posModal && (
        <PositionModal
          model={posModal === 'new' ? null : posModal}
          allKeys={allKeys}
          onClose={() => setPosModal(null)}
          onSaved={async () => { setPosModal(null); await Promise.all([loadPositions(), loadGate()]) }}
        />
      )}
      {issueModal && (
        <IssueModal
          issue={issueModal}
          onClose={() => setIssueModal(null)}
          onSaved={async () => { setIssueModal(null); await Promise.all([loadIssues(), loadGate()]) }}
        />
      )}
    </div>
  )
}

function IssueStatusBadge({ status }: { status: LayoutIssueDto['status'] }) {
  const map: Record<LayoutIssueDto['status'], { label: string; cls: string }> = {
    open: { label: '待办', cls: 'fallback' },
    retranslate: { label: '改译中', cls: 'draft' },
    design_change: { label: '设计调整中', cls: 'draft' },
    accepted: { label: '有范围接受', cls: 'suggest' },
    resolved: { label: '已解决', cls: 'approved' },
  }
  const m = map[status]
  return <span className={`badge ${m.cls}`}>{m.label}</span>
}

function PositionModal(
  { model, allKeys, onClose, onSaved }:
  { model: LayoutPositionDto | null; allKeys: MessageKeyDto[]; onClose: () => void; onSaved: () => Promise<void> },
) {
  const [form, setForm] = useState({
    key: model?.key ?? allKeys[0]?.key ?? '',
    location_code: model?.location_code ?? '',
    location_name: model?.location_name ?? '',
    page_code: model?.page_code ?? allKeys[0]?.page_code ?? 'file',
    container_width: model?.container_width ?? 80,
    max_lines: model?.max_lines ?? 2,
    allow_ellipsis: model?.allow_ellipsis ?? false,
    always_visible: model?.always_visible ?? false,
    list_item_count: model?.list_item_count ?? 1,
    note: model?.note ?? '',
  })
  const [error, setError] = useState('')

  function chooseKey(key: string) {
    const mk = allKeys.find((k) => k.key === key)
    setForm((f) => ({ ...f, key, page_code: mk?.page_code ?? f.page_code }))
  }

  async function save() {
    setError('')
    try {
      if (model) {
        await api.updatePosition(model.id, {
          location_name: form.location_name,
          container_width: form.container_width,
          max_lines: form.max_lines,
          allow_ellipsis: form.allow_ellipsis,
          always_visible: form.always_visible,
          list_item_count: form.list_item_count,
          note: form.note,
        })
      } else {
        await api.createPosition(form)
      }
      await onSaved()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="modal-mask" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{model ? `编辑位置约束：${model.key} @ ${model.location_code}` : '登记设计位置'}</h3>
          <button className="btn small ghost" onClick={onClose}>关闭</button>
        </div>
        {model && (
          <div className="notice warn">
            调整宽度/行数/省略/常显/列表项会使约束版本 +1，该位置已结论问题单按新约束重新核查；
            同键其他位置与其他键不受影响。
          </div>
        )}
        <div className="form-row">
          <label>消息键</label>
          {model ? <div className="mono">{model.key}</div> : (
            <select value={form.key} onChange={(e) => chooseKey(e.target.value)}>
              {allKeys.map((k) => (
                <option key={k.id} value={k.key}>
                  {k.key}（{k.page_code}）
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="grid2">
          <div className="form-row">
            <label>位置码（键内唯一）</label>
            <input type="text" disabled={!!model} value={form.location_code}
              onChange={(e) => setForm({ ...form, location_code: e.target.value })}
              placeholder="如 sidebar-nav" />
          </div>
          <div className="form-row">
            <label>位置名称</label>
            <input type="text" value={form.location_name}
              onChange={(e) => setForm({ ...form, location_name: e.target.value })} />
          </div>
          <div className="form-row">
            <label>容器宽度（px）</label>
            <input type="number" value={form.container_width}
              onChange={(e) => setForm({ ...form, container_width: Number(e.target.value) })} />
          </div>
          <div className="form-row">
            <label>允许行数</label>
            <input type="number" min={1} max={4} value={form.max_lines}
              onChange={(e) => setForm({ ...form, max_lines: Number(e.target.value) })} />
          </div>
          <div className="form-row">
            <label>列表项数</label>
            <input type="number" min={1} max={200} value={form.list_item_count}
              onChange={(e) => setForm({ ...form, list_item_count: Number(e.target.value) })} />
          </div>
          <div className="form-row">
            <label>所属页面</label>
            <select disabled={!!model} value={form.page_code}
              onChange={(e) => setForm({ ...form, page_code: e.target.value })}>
              <option value="file">file</option>
              <option value="promo">promo</option>
            </select>
          </div>
        </div>
        <div className="toolbar">
          <label><input type="checkbox" checked={form.allow_ellipsis}
            onChange={(e) => setForm({ ...form, allow_ellipsis: e.target.checked })} />允许单行省略</label>
          <label><input type="checkbox" checked={form.always_visible}
            onChange={(e) => setForm({ ...form, always_visible: e.target.checked })} />必须常显（错误/金额单位，禁省略）</label>
        </div>
        <div className="form-row">
          <label>备注</label>
          <input type="text" value={form.note}
            onChange={(e) => setForm({ ...form, note: e.target.value })} />
        </div>
        {error && <div className="err-text">{error}</div>}
        <div style={{ textAlign: 'right' }}>
          <button className="btn" onClick={save}>{model ? '保存约束（生成新版本）' : '登记'}</button>
        </div>
      </div>
    </div>
  )
}

function IssueModal(
  { issue, onClose, onSaved }:
  { issue: LayoutIssueDto; onClose: () => void; onSaved: () => Promise<void> },
) {
  const [action, setAction] = useState<'retranslate' | 'design_change' | 'accept'>('retranslate')
  const [comment, setComment] = useState('')
  const [acceptanceReason, setAcceptanceReason] = useState('')
  const [evidence, setEvidence] = useState('')
  const [error, setError] = useState('')

  async function decide() {
    setError('')
    try {
      await api.decideIssue(issue.id, {
        action,
        comment,
        acceptance_reason: acceptanceReason,
        evidence_note: evidence,
      })
      await onSaved()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="modal-mask" onClick={onClose}>
      <div className="modal wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>办理问题单 #{issue.id}：{issue.key} @ {issue.location_name}</h3>
          <button className="btn small ghost" onClick={onClose}>关闭</button>
        </div>
        <div className="grid2">
          <div>
            <div className="form-row">
              <label>原文采用稿（v{issue.source_revision}）</label>
              <div className="raw-template">{prettyJson(issue.source_template)}</div>
            </div>
            <div className="form-row">
              <label>译文采用稿</label>
              <div className="raw-template">{prettyJson(issue.target_template)}</div>
            </div>
          </div>
          <div>
            <div className="form-row">
              <label>越界原因</label>
              <div className="notice err">{issue.reason}</div>
            </div>
            <div className="form-row">
              <label>测量参数（可复现）</label>
              <div className="raw-template">{prettyJson(issue.measurement)}</div>
            </div>
          </div>
        </div>

        <div className="form-row">
          <label>处置方式（逐问题选择，不使同键另一位置自动通过）</label>
          <div className="toolbar">
            <label><input type="radio" checked={action === 'retranslate'}
              onChange={() => setAction('retranslate')} />改译（译者给更短等义稿，受影响位置重核）</label>
            <label><input type="radio" checked={action === 'design_change'}
              onChange={() => setAction('design_change')} />设计调整（改该位置约束，约束版本+1 后重核）</label>
            <label><input type="radio" checked={action === 'accept'}
              onChange={() => setAction('accept')} />有范围接受（仅限本位置本指纹）</label>
          </div>
        </div>
        {action !== 'accept' ? (
          <div className="form-row">
            <label>意见</label>
            <input type="text" value={comment} onChange={(e) => setComment(e.target.value)} />
          </div>
        ) : (
          <>
            <div className="form-row">
              <label>接受理由（必填）</label>
              <input type="text" value={acceptanceReason}
                onChange={(e) => setAcceptanceReason(e.target.value)} />
            </div>
            <div className="form-row">
              <label>实际截图说明或可复现参数（必填）</label>
              <textarea rows={2} value={evidence}
                placeholder="如 mono8/80px/640 视口/2026-12-07 截图；或 font_mode=mono8&width=80&text=…"
                onChange={(e) => setEvidence(e.target.value)} />
            </div>
          </>
        )}
        {error && <div className="err-text">{error}</div>}
        <div style={{ textAlign: 'right' }}>
          <button className="btn" onClick={decide}>提交办理</button>
        </div>
        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
          问题单创建于 {formatTime(issue.created_at)}；内容指纹变化后任何接受都会失效并自动重开，
          旧截图不得当作已验证。
        </div>
      </div>
    </div>
  )
}
