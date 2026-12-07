import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { LayoutCheckReport, LayoutPreviewItem } from '../types'
import {
  MONO8,
  decideRender,
  measureMono8Width,
  pluralBranch,
  type FontMode,
  type RenderDecision,
} from './layoutRules'

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export interface MeasuredRow {
  item: LayoutPreviewItem
  decision: RenderDecision
  report: LayoutCheckReport
  // 实测设计宽度与本次生效宽度，用于提示“拉宽测量不能代替窄位核查”。
  designWidth: number
  effectiveWidth: number
}

interface Props {
  items: LayoutPreviewItem[]
  language: string
  fontMode: FontMode
  viewportPx: number
  widenDelta: number // 整体拉宽像素（演示 +160px 后旧溢出随测量更新）
  delayMs: number // 模拟测量迟回，验证快速切语言时旧结果不得覆盖新结果
  onMeasured: (rows: MeasuredRow[], runId: number) => void
  measuringChange: (measuring: boolean) => void
}

interface CellRefs {
  cell: HTMLDivElement | null
  text: HTMLSpanElement | null
  fullProbe: HTMLSpanElement | null
  tooltip: HTMLDivElement | null
}

/**
 * 逐位置实际渲染并从真实 DOM 取尺寸。
 * mono8：每个字符放进 8px 定宽盒，DOM 实测尺寸与题给等宽常数严格一致；
 * actual：普通字体用浏览器真实 scrollWidth/offsetHeight 测量，不套 8px 常数。
 */
export default function PreviewRunner(props: Props) {
  const { items, language, fontMode, viewportPx, widenDelta, delayMs } = props
  const [rows, setRows] = useState<MeasuredRow[]>([])
  const runIdRef = useRef(0)
  const refsByPos = useRef<Map<number, CellRefs>>(new Map())
  const [hoverFocus, setHoverFocus] = useState<number | null>(null)

  const measure = useCallback(async () => {
    const runId = ++runIdRef.current
    props.measuringChange(true)
    if (delayMs > 0) await sleep(delayMs)
    // 测量迟回保护：语言/参数又变过，本次结果直接丢弃，绝不覆盖更新的运行。
    if (runId !== runIdRef.current) return
    // 等浏览器把本轮 DOM 布局完成
    await new Promise((r) => requestAnimationFrame(() => r(null)))
    if (runId !== runIdRef.current) return

    const measured: MeasuredRow[] = items.map((item) => {
      const refs = refsByPos.current.get(item.position_id)
      const c = item.constraint
      const effectiveWidth = c.container_width + widenDelta
      const text = item.target_text ?? item.source_text ?? ''
      // 缺译回退原文时，复数分支按实际渲染的模板（译文为空则原文）判定。
      const effectiveTemplate = item.target_template ?? item.source_template
      const isPlural = typeof effectiveTemplate === 'object' && effectiveTemplate !== null
      const branch = isPlural ? pluralBranch(item.variables.count) : null

      let textWidthPx: number
      let lineCount: number
      let itemHeightPx: number
      if (fontMode === 'mono8') {
        textWidthPx = measureMono8Width(text)
        // DOM 实测交叉校验：定宽字符盒的完整文本探针宽度应与常数一致
        const probe = refs?.fullProbe
        if (probe && Math.abs(probe.scrollWidth - textWidthPx) > 1) {
          textWidthPx = probe.scrollWidth
        }
      } else {
        textWidthPx = refs?.fullProbe?.scrollWidth ?? measureMono8Width(text)
      }

      const decision = decideRender({
        text,
        textWidthPx,
        constraint: { ...c, container_width: effectiveWidth },
        viewportPx,
        // 省略位渲染时始终提供 aria-label/title 全文与可聚焦元素
        fullTextFocusable: true,
      })

      if (fontMode === 'actual') {
        const cell = refs?.cell
        const probe = refs?.fullProbe
        lineCount = cell
          ? Math.max(1, Math.round(cell.offsetHeight / parseFloat(getComputedStyle(cell).lineHeight || '20')))
          : decision.lineCount
        itemHeightPx = cell?.offsetHeight ?? decision.itemHeightPx
        void probe
      } else {
        lineCount = decision.lineCount
        itemHeightPx = decision.itemHeightPx
      }

      const tooltipWidthPx = refs?.tooltip?.offsetWidth ?? decision.tooltipWidthPx
      const tooltipWithinViewport = tooltipWidthPx <= viewportPx

      const report: LayoutCheckReport = {
        position_id: item.position_id,
        language,
        variables: item.variables,
        plural_branch: branch,
        rendered_text: text,
        font_mode: fontMode,
        viewport_width: viewportPx,
        container_width_px: effectiveWidth,
        text_width_px: textWidthPx,
        line_count: lineCount,
        item_height_px: itemHeightPx,
        presentation: decision.presentation,
        clipped: decision.clipped,
        full_text_focusable: decision.presentation === 'ellipsis',
        list_item_count: c.list_item_count,
        visible_item_count: Math.max(1, Math.floor(viewportPx / itemHeightPx)),
        tooltip_width_px: tooltipWidthPx,
        tooltip_within_viewport: tooltipWithinViewport,
        findings: decision.findings,
      }
      return { item, decision, report, designWidth: c.container_width, effectiveWidth }
    })

    if (runId !== runIdRef.current) return
    setRows(measured)
    props.measuringChange(false)
    props.onMeasured(measured, runId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, language, fontMode, viewportPx, widenDelta, delayMs])

  useLayoutEffect(() => {
    measure()
  }, [measure])

  useEffect(() => () => { runIdRef.current += 1 }, [])

  const setRefs = (positionId: number, key: keyof CellRefs) => (el: HTMLElement | null) => {
    const bucket = refsByPos.current.get(positionId) ?? { cell: null, text: null, fullProbe: null, tooltip: null }
    ;(bucket[key] as HTMLElement | null) = el
    refsByPos.current.set(positionId, bucket)
  }

  return (
    <div className="lp-runner">
      <div className="lp-viewport-hint">
        视口 {viewportPx}px · 字体模式 {fontMode === 'mono8' ? '8px 等宽示意（每字定宽 8px）' : '实际浏览器字体实测'}
        {widenDelta > 0 && <span className="lp-widen"> · 已整体拉宽 +{widenDelta}px</span>}
      </div>
      {rows.length !== items.length && <div className="notice info">测量中…</div>}
      {items.map((item) => {
        const row = rows.find((r) => r.item.position_id === item.position_id)
        const d = row?.decision
        const c = item.constraint
        const effectiveWidth = c.container_width + widenDelta
        const text = item.target_text ?? item.source_text ?? ''
        const renderError = item.target_error ?? item.source_error
        const listCount = Math.min(c.list_item_count, 20)
        const widthMismatch = effectiveWidth !== c.container_width
        return (
          <div key={item.position_id} className={`lp-item ${d && d.findings.length ? 'has-finding' : ''}`}>
            <div className="lp-item-head">
              <b className="mono">{item.key}</b>
              <span className="badge ctx">{item.location_name}</span>
              <span className="muted">
                设计宽 {c.container_width}px / 生效 {effectiveWidth}px · 允许 {c.max_lines} 行 ·{' '}
                {c.allow_ellipsis ? '可省略' : '不可省略'} · {c.always_visible ? '必须常显' : '普通'}
              </span>
              {widthMismatch && <span className="badge stale">拉宽测量，不能代替设计窄位核查</span>}
            </div>
            {renderError && <div className="notice err" style={{ margin: '6px 0' }}>{renderError}</div>}

            <div className="lp-frame" style={{ maxHeight: viewportPx, width: effectiveWidth + 24 }}>
              {Array.from({ length: listCount }).map((_, idx) => (
                <div
                  key={idx}
                  ref={setRefs(item.position_id, 'cell')}
                  className={`lp-cell p-${d?.presentation ?? 'full'}`}
                  style={{ width: effectiveWidth }}
                >
                  <span
                    ref={setRefs(item.position_id, 'text')}
                    className={fontMode === 'mono8' ? 'mono8-text' : 'actual-text'}
                    tabIndex={d?.presentation === 'ellipsis' ? 0 : -1}
                    aria-label={d?.presentation === 'ellipsis' ? `全文：${text}` : undefined}
                    title={d?.presentation === 'ellipsis' ? text : undefined}
                    onFocus={() => setHoverFocus(item.position_id)}
                    onBlur={() => setHoverFocus(null)}
                    onMouseEnter={() => setHoverFocus(item.position_id)}
                    onMouseLeave={() => setHoverFocus(null)}
                  >
                    {fontMode === 'mono8'
                      ? renderMono8(text, d?.presentation === 'ellipsis' ? d.visibleChars : null)
                      : d?.presentation === 'ellipsis'
                        ? `${[...text].slice(0, d.visibleChars ?? 0).join('')}…`
                        : text}
                  </span>
                  {d?.presentation === 'ellipsis' && hoverFocus === item.position_id && (
                    <div
                      ref={setRefs(item.position_id, 'tooltip')}
                      className="lp-tooltip"
                      role="tooltip"
                    >
                      {text}
                    </div>
                  )}
                </div>
              ))}
            </div>

            {/* 不参与可见布局的完整文本探针：actual 模式用浏览器实测全宽 */}
            <span
              ref={setRefs(item.position_id, 'fullProbe')}
              className={`lp-probe ${fontMode === 'mono8' ? 'mono8-text' : 'actual-text'}`}
              aria-hidden
            >
              {fontMode === 'mono8' ? renderMono8(text, null) : text}
            </span>

            {d && (
              <div className="lp-measure">
                <span>文本宽 <b>{d.textWidthPx}px</b></span>
                <span>呈现 <b>{labelPresentation(d.presentation)}</b></span>
                <span>行数 <b>{d.lineCount}</b></span>
                <span>每项高 <b>{d.itemHeightPx}px</b></span>
                <span>同屏 <b>{Math.floor(viewportPx / d.itemHeightPx)}</b> 项 / 共 {listCount} 项</span>
                <span>提示框 {d.tooltipWidthPx}px·{d.tooltipWithinViewport ? '视口内' : '越视口'}</span>
                {d.findings.length > 0 ? (
                  <span className="badge fallback">越界 {d.findings.length}：{d.findings.join('；')}</span>
                ) : (
                  <span className="badge approved">符合位置约束</span>
                )}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

function renderMono8(text: string, visibleChars: number | null) {
  const all = [...text]
  const chars = visibleChars == null ? all : all.slice(0, visibleChars)
  return (
    <>
      {chars.map((ch, i) => (
        <span key={i} className="mono8-char">{ch === ' ' ? '\u00A0' : ch}</span>
      ))}
      {visibleChars != null && visibleChars < all.length && (
        <span className="mono8-char mono8-ellipsis">…</span>
      )}
    </>
  )
}

function labelPresentation(p: string) {
  return p === 'full' ? '单行全显' : p === 'wrap' ? '换行' : '单行省略'
}

export { MONO8 }
