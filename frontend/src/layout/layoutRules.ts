// 单一呈现协议（generator 与运行页共同采用的唯一规则）。
// 纯函数、无 DOM 依赖：mono8 模式按题给等宽常数计算，actual 模式由调用方传入真实浏览器测量的像素宽。
// 超出位置允许范围即产出 findings（开问题单），不允许通过隐藏语言或删变量逃避。

export const MONO8 = {
  charWidthPx: 8, // 本地可控等宽示意文字：每字 8 像素
  ellipsisWidthPx: 8, // 省略号占一个字宽
  singleLineHeightPx: 32, // 单行省略每项 32px
  lineHeightPx: 32,
  defaultViewportPx: 640, // 可用视口（列表同屏容量按它计算）
}

export type Presentation = 'full' | 'wrap' | 'ellipsis'
export type FontMode = 'mono8' | 'actual'

export interface LayoutConstraint {
  container_width: number
  max_lines: number
  allow_ellipsis: boolean
  always_visible: boolean
  list_item_count: number
  constraint_revision?: number
}

export interface DecisionInput {
  text: string
  // 实际文本像素宽：mono8 由 measureMono8Width 得出；actual 由 DOM 测量得出。
  textWidthPx: number
  constraint: LayoutConstraint
  viewportPx: number
  // 省略位是否已保证全文可键盘聚焦（aria-label/title 保全文）。
  fullTextFocusable: boolean
}

export interface RenderDecision {
  presentation: Presentation
  lineCount: number
  itemHeightPx: number
  clipped: boolean
  textWidthPx: number
  // 省略协议下容器内实际可见的字数（不含省略号）；其余协议为 null。
  visibleChars: number | null
  visibleItemCount: number
  findings: string[]
  tooltipWidthPx: number
  tooltipWithinViewport: boolean
}

/** mono8 等宽示意：文本像素宽 = 字数 × 8。 */
export function measureMono8Width(text: string): number {
  return [...text].length * MONO8.charWidthPx
}

/**
 * 协议判定。注意：
 * - 常显内容（always_visible）永远不省略；两行放不下就报“超过允许行数”，交问题单处理。
 * - 换行只用于允许多行的位置；省略只用于 allow_ellipsis 的位置。
 */
export function decideRender(input: DecisionInput): RenderDecision {
  const { textWidthPx, constraint: c, viewportPx, fullTextFocusable } = input
  const W = c.container_width
  const findings: string[] = []
  const naturalLines = Math.max(1, Math.ceil(textWidthPx / W))
  const tooltipWidthPx = textWidthPx + 16
  const tooltipWithinViewport = tooltipWidthPx <= viewportPx

  // 单行即可全显
  if (textWidthPx <= W) {
    return finalize('full', 1, false, null, textWidthPx, findings, tooltipWidthPx,
      tooltipWithinViewport, viewportPx)
  }

  const fitsInMaxLines = textWidthPx <= W * c.max_lines

  // 常显内容：禁止省略，只允许换行；超过允许行数直接成为问题。
  if (c.always_visible) {
    if (naturalLines > c.max_lines) {
      findings.push(`常显内容实际 ${naturalLines} 行，超过位置允许的 ${c.max_lines} 行，且禁止省略`)
    }
    return finalize('wrap', naturalLines, false, null, textWidthPx, findings,
      tooltipWidthPx, tooltipWithinViewport, viewportPx)
  }

  // 优先两行换行（在允许多行且放得下时，更多完整文字直接可见）
  if (c.max_lines >= 2 && fitsInMaxLines) {
    return finalize('wrap', naturalLines, false, null, textWidthPx, findings,
      tooltipWidthPx, tooltipWithinViewport, viewportPx)
  }

  // 多行位但两行仍放不下、且允许省略：退回单行省略协议
  if (c.allow_ellipsis) {
    // 80px 容器：前 9 字（72px）+ 省略号（8px）= 80px
    const visibleChars = Math.max(0, Math.floor((W - MONO8.ellipsisWidthPx) / MONO8.charWidthPx))
    if (!fullTextFocusable) {
      findings.push('内容被单行省略，但全文不能通过键盘聚焦/辅助技术名称查看')
    }
    if (!tooltipWithinViewport) {
      findings.push('全文提示框超出视口，键盘/悬停用户无法看全')
    }
    return finalize('ellipsis', 1, true, visibleChars, textWidthPx, findings,
      tooltipWidthPx, tooltipWithinViewport, viewportPx)
  }

  // 不允许省略、又超出多行容量：只能开问题单（改译或设计调整），不隐藏文本。
  findings.push(`实际 ${naturalLines} 行，超过位置允许的 ${c.max_lines} 行，且该位置不允许省略`)
  return finalize('wrap', naturalLines, false, null, textWidthPx, findings,
    tooltipWidthPx, tooltipWithinViewport, viewportPx)
}

function finalize(
  presentation: Presentation,
  lineCount: number,
  clipped: boolean,
  visibleChars: number | null,
  textWidthPx: number,
  findings: string[],
  tooltipWidthPx: number,
  tooltipWithinViewport: boolean,
  viewportPx: number,
): RenderDecision {
  const itemHeightPx = lineCount * MONO8.lineHeightPx
  return {
    presentation,
    lineCount,
    itemHeightPx,
    clipped,
    visibleChars,
    textWidthPx,
    visibleItemCount: Math.max(1, Math.floor(viewportPx / itemHeightPx)),
    findings,
    tooltipWidthPx,
    tooltipWithinViewport,
  }
}

/** 复数键按 count 选择分支（与后端 i18n_template 规则一致：恰为 1 用 one，其余用 other）。 */
export function pluralBranch(count: unknown): 'one' | 'other' {
  return count === 1 ? 'one' : 'other'
}
