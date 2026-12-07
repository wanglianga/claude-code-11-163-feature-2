// 呈现协议纯函数单测：复现题给等宽常数（每字 8px / 容器 80px / 18 字标签 / 20 项 / 视口 640）。
// 运行：node --experimental-strip-types --test layout-rules.test.ts
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { MONO8, decideRender, measureMono8Width, pluralBranch } from './src/layout/layoutRules.ts'
import type { LayoutConstraint } from './src/layout/layoutRules.ts'

const label18 = 'Review saved files' // 恰好 18 字符
const narrowWrap: LayoutConstraint = {
  container_width: 80, max_lines: 2, allow_ellipsis: false,
  always_visible: false, list_item_count: 20,
}
const narrowEllipsis: LayoutConstraint = {
  container_width: 80, max_lines: 1, allow_ellipsis: true,
  always_visible: false, list_item_count: 20,
}
const alwaysVisible: LayoutConstraint = {
  container_width: 80, max_lines: 2, allow_ellipsis: false,
  always_visible: true, list_item_count: 1,
}

test('18 字标签等宽测量为 144px', () => {
  assert.equal([...label18].length, 18)
  assert.equal(measureMono8Width(label18), 18 * MONO8.charWidthPx)
  assert.equal(measureMono8Width(label18), 144)
})

test('80px 容器两行换行：全文可见、每项 64px、同屏 10 项、无越界', () => {
  const d = decideRender({
    text: label18, textWidthPx: 144, constraint: narrowWrap,
    viewportPx: 640, fullTextFocusable: true,
  })
  assert.equal(d.presentation, 'wrap')
  assert.equal(d.lineCount, 2) // 每行最多 10 字（80/8）
  assert.equal(d.itemHeightPx, 64)
  assert.equal(d.visibleItemCount, 10) // 640/64
  assert.equal(d.clipped, false)
  assert.deepEqual(d.findings, [])
})

test('80px 容器单行省略：前 9 字 + 省略号共 80px、每项 32px、同屏 20 项、全文须可聚焦', () => {
  const d = decideRender({
    text: label18, textWidthPx: 144, constraint: narrowEllipsis,
    viewportPx: 640, fullTextFocusable: true,
  })
  assert.equal(d.presentation, 'ellipsis')
  assert.equal(d.clipped, true)
  assert.equal(d.visibleChars, 9)
  assert.equal(d.visibleChars * MONO8.charWidthPx + MONO8.ellipsisWidthPx, 80)
  assert.equal(d.itemHeightPx, 32)
  assert.equal(d.visibleItemCount, 20) // 640/32
  assert.deepEqual(d.findings, [])
  // 全文不可聚焦时必须开问题
  const bad = decideRender({
    text: label18, textWidthPx: 144, constraint: narrowEllipsis,
    viewportPx: 640, fullTextFocusable: false,
  })
  assert.ok(bad.findings.some((f) => f.includes('键盘聚焦')))
})

test('常显错误文本超长：禁止省略，超过两行即越界', () => {
  const long = 'Upload failed for Maximiliana: the file exceeds the allowed size'
  const d = decideRender({
    text: long, textWidthPx: measureMono8Width(long), constraint: alwaysVisible,
    viewportPx: 640, fullTextFocusable: true,
  })
  assert.equal(d.presentation, 'wrap')
  assert.equal(d.clipped, false) // 绝不省略
  assert.ok(d.findings.some((f) => f.includes('常显')))
})

test('整体拉宽 160px（80→240）后 18 字标签单行全显，旧溢出状态随测量更新', () => {
  const widened = { ...narrowWrap, container_width: 80 + 160, max_lines: 1 }
  const d = decideRender({
    text: label18, textWidthPx: 144, constraint: widened,
    viewportPx: 640, fullTextFocusable: true,
  })
  assert.equal(d.presentation, 'full')
  assert.equal(d.lineCount, 1)
  assert.deepEqual(d.findings, [])
})

test('全文提示框超视口（宽于 640）必须报越界', () => {
  const huge = '字'.repeat(90) // 720px + padding > 640
  const d = decideRender({
    text: huge, textWidthPx: measureMono8Width(huge), constraint: narrowEllipsis,
    viewportPx: 640, fullTextFocusable: true,
  })
  assert.equal(d.tooltipWithinViewport, false)
  assert.ok(d.findings.some((f) => f.includes('视口')))
})

test('复数分支：count=1 选 one，其余选 other', () => {
  assert.equal(pluralBranch(1), 'one')
  assert.equal(pluralBranch(0), 'other')
  assert.equal(pluralBranch(5), 'other')
})

test('不允许省略又超两行容量时只能开问题，不隐藏文本', () => {
  const d = decideRender({
    text: label18, textWidthPx: 400, constraint: narrowWrap, // 需 5 行 > 允许 2 行
    viewportPx: 640, fullTextFocusable: true,
  })
  assert.equal(d.clipped, false)
  assert.ok(d.findings.some((f) => f.includes('超过位置允许的 2 行')))
})
