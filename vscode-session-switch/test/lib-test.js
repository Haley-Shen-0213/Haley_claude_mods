// 路徑： test\lib-test.js
// lib.js 的單元測試（不需安裝任何套件）：名稱清理、session 與終端機配對與排序、進度條種類（待辦清單／工作流程）、狀態列文字（含 Fable）、
// 面板 HTML 跳脫、ctx 比例與上限、Windows Terminal 切換的脈絡與結果說明、找收集程式、agy 列的顯示、用量 0% 的視窗不顯示（含 Claude 7d 補前綴、Codex 改畫第一個非 0% 視窗）。用法：node test/lib-test.js
'use strict'
const assert = require('assert')
const fs = require('fs')
const os = require('os')
const path = require('path')
const lib = require('../lib')

// 執行環境若已設定這個變數（例如在 Claude Code 裡跑測試），找收集程式的測試會讀到真的路徑
delete process.env.CLAUDE_CODE_PLUGIN_DIRS

const NOW = 1792193000
const terminals = [
  { pid: 300, name: 'Beta 交易所', index: 0 },
  { pid: 100, name: 'Alpha 中控台', index: 1 },
]
const rows = [
  { tool: 'claude', pid: 11, pids: [11, 100, 9], state: 'running', title: '中控', project: 'alpha', plan: { done: 2, total: 5, eta: 900, current: '寫測試' }, pendingTools: ['Bash'], lastActivity: NOW - 5, turn: { seconds: 300 }, ctx: { pct: 62 } },
  { tool: 'codex', pid: 22, pids: [22, 23, 300, 9], state: 'idle', title: '<script>alert(1)</script>', project: 'beta', pendingTools: [], lastActivity: NOW - 7200 },
  { tool: 'claude', pid: 33, pids: [33, 34], state: 'stalled', title: '', project: 'gamma', pendingTools: [], lastActivity: NOW - 1200, window: '另一個視窗', terminal: '外部名稱' },
  { no: 4, host: 'wt', tabTitles: ['收尾 任務'], tool: 'claude', pid: 44, pids: [44, 45], state: 'running', title: '收尾', project: 'delta', pendingTools: [], lastActivity: NOW - 3, startedAt: NOW - 2000, workflow: { name: 'audit', done: 8, total: 16, running: 8, stalled: 0, startedAt: NOW - 1600 } },
  { no: 5, host: 'console', tabTitles: ['乙'], tool: 'claude', pid: 55, pids: [55, 56], state: 'idle', title: '乙', project: 'epsilon', pendingTools: [], lastActivity: NOW - 900, startedAt: NOW - 5000 },
]

let passed = 0
function check(name, fn) {
  fn()
  passed++
}

check('去掉 Claude 標題前的狀態符號', () => {
  assert.strictEqual(lib.cleanName('✳ 整理文件'), '整理文件')
  assert.strictEqual(lib.cleanName('◐ 了解 Codex 的設定'), '了解 Codex 的設定')
  assert.strictEqual(lib.cleanName('Beta 交易所'), 'Beta 交易所')
})

check('依程序鏈配對終端機、依分頁順序排列', () => {
  assert.strictEqual(lib.matchTerminal(rows[0], terminals).name, 'Alpha 中控台')
  assert.strictEqual(lib.matchTerminal(rows[2], terminals), null)
  assert.deepStrictEqual(lib.orderRows(rows, terminals).map(r => r.pid), [22, 11, 33, 44, 55])
})

check('進度條種類：待辦清單優先，其次工作流程的代理完成數', () => {
  assert.strictEqual(lib.progressOf(rows[0]).kind, 'plan')
  assert.strictEqual(lib.progressOf(rows[0]).pct, 40)
  assert.strictEqual(lib.progressOf({ state: 'running' }).kind, 'busy')
  assert.strictEqual(lib.progressOf({ state: 'stalled' }).kind, 'stalled')
  assert.strictEqual(lib.progressOf({ state: 'idle' }).kind, 'empty')
  const wf = lib.progressOf(rows[3], NOW)
  assert.deepStrictEqual([wf.kind, wf.pct, wf.text], ['plan', 50, '代理 8/16 · 約 26分40秒'])
  // 有待辦清單時不被工作流程取代
  assert.strictEqual(lib.progressOf({ ...rows[0], workflow: rows[3].workflow }, NOW).text, '2/5 · 約 15分00秒')
  assert.strictEqual(lib.progressOf({ state: 'running', workflow: { done: 4, total: 4, startedAt: NOW - 10 } }, NOW).text, '代理 4/4 · 完成')
})

check('狀態列用量文字與配色，含 Fable', () => {
  const usage = {
    claude: {
      five_hour: { used: 7, resetsAt: NOW + 3600 },
      seven_day: { used: 85, resetsAt: NOW + 86400 },
      models: [{ label: 'Fable', used: 38, resetsAt: NOW + 86400 * 4, seenAt: NOW - 60 }],
    },
    codex: { primary: { used: 55, resetsAt: NOW + 86400 * 5, windowMinutes: 10080 } },
  }
  const items = lib.usageItems(usage, NOW)
  assert.deepStrictEqual(items.map(i => [i.id, i.level]), [['c5', 'ok'], ['c7', 'bad'], ['m0', 'ok'], ['x1', 'warn']])
  assert.strictEqual(items[0].text, 'Claude 5h ▱▱▱▱▱ 7%')
  assert.strictEqual(items[2].text, 'Fable 7d ▰▰▱▱▱ 38%')
  assert.strictEqual(items[3].text, 'Codex 7d ▰▰▰▱▱ 55%')
  const tip = lib.usageTooltip(usage, NOW, NOW)
  assert.ok(tip.includes('| Claude 5 小時 | 7% |'))
  assert.ok(tip.includes('| Fable 7 天 | 38% |'))
})

const win = (id, window, windowMinutes, used, resetsAt) => ({ id, window, windowMinutes, used, resetsAt })

check('agy 額度（一組）：狀態列、滑鼠說明與面板都帶出，前面標組名；沒有 agy 時不出現', () => {
  const base = { claude: { five_hour: { used: 7, resetsAt: NOW + 3600 } } }
  const gemini = { name: 'Gemini Models', windows: [win('g5', '5h', 300, 44, NOW + 7200), win('gw', 'weekly', 10080, 85, NOW + 86400 * 5)] }
  const agy = { seenAt: NOW - 60, windows: gemini.windows, groups: [gemini] }
  const items = lib.usageItems({ ...base, agy }, NOW)
  assert.deepStrictEqual(items.map(i => [i.id, i.level]), [['c5', 'ok'], ['a1', 'ok'], ['a2', 'bad']])
  assert.strictEqual(items[1].text, 'agy Gemini 5h ▰▰▱▱▱ 44%')
  assert.strictEqual(items[2].text, '7d ▰▰▰▰▱ 85%')
  assert.ok(items[1].reset.includes('2時00分後'), '重置時間：2 小時後')
  // 每組最多顯示兩個視窗；認不得的視窗長度照 agy 給的原文；重置之後用量未知
  const more = { groups: [{ name: 'Gemini Models', windows: [win('a', 'monthly', null, 20, NOW + 100), win('b', '5h', 300, 25, NOW + 100), win('c', '3h', 180, 40, NOW + 100)] }] }
  assert.deepStrictEqual(lib.usageItems({ agy: more }, NOW).map(i => i.text), ['agy Gemini monthly ▰▱▱▱▱ 20%', '5h ▰▱▱▱▱ 25%'])
  assert.strictEqual(lib.usageItems({ agy: { groups: [{ name: 'Gemini Models', windows: [win('c', '3h', 180, 40, NOW + 100)] }] } }, NOW)[0].text, 'agy Gemini 3h ▰▰▱▱▱ 40%')
  const expired = lib.usageItems({ agy: { groups: [{ name: 'Gemini Models', windows: [win('g5', '5h', 300, null, NOW - 10)] }] } }, NOW)
  assert.deepStrictEqual([expired[0].text, expired[0].used], ['agy Gemini 5h 已重置', null])
  const tip = lib.usageTooltip({ ...base, agy }, NOW, NOW)
  assert.ok(tip.includes('| agy Gemini 5 小時 | 44% |'))
  assert.ok(tip.includes('| agy Gemini 7 天 | 85% |'))
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: { ...base, agy }, sessions: [] }, [], null)
  assert.ok(html.includes('agy Gemini 5 小時') && html.includes('agy Gemini 7 天'), '面板用量區有 agy')
  assert.ok(html.includes('data-pct="44"') && html.includes('data-pct="85"'))
  // 沒有 agy（沒裝、沒登入、太久沒查到）或沒有任何一組有視窗：一律不出現，也不影響其他項目
  for (const none of [undefined, null, {}, { windows: [] }, { windows: [], groups: [] }, { groups: [{ name: 'x', windows: [] }, null, '壞的'] }]) {
    const usage = { ...base, agy: none }
    assert.deepStrictEqual(lib.usageItems(usage, NOW).map(i => i.id), ['c5'])
    assert.ok(!lib.usageTooltip(usage, NOW, NOW).includes('agy'))
    assert.ok(!lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage, sessions: [] }, [], null).includes('agy'))
  }
})

check('agy 額度：舊資料只有 windows、沒有 groups 時，畫面和以前一樣（只有「agy」，沒有組名）', () => {
  const agy = { seenAt: NOW - 60, windows: [win('g5', '5h', 300, 44, NOW + 7200), win('gw', 'weekly', 10080, 85, NOW + 86400 * 5)] }
  assert.deepStrictEqual(lib.usageItems({ agy }, NOW).map(i => i.text), ['agy 5h ▰▰▱▱▱ 44%', '7d ▰▰▰▰▱ 85%'])
  assert.ok(lib.usageTooltip({ agy }, NOW, NOW).includes('| agy 5 小時 | 44% |'))
  assert.ok(lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: { agy }, sessions: [] }, [], null).includes('agy 7 天'))
})

check('agy 額度（兩組）：每一組都顯示，依 groups 的順序，每組前面標組名；沒有重置時間的視窗只畫比例', () => {
  const base = { claude: { five_hour: { used: 7, resetsAt: NOW + 3600 } } }
  const gemini = { name: 'Gemini Models', windows: [win('g5', '5h', 300, 44, NOW + 7200), win('gw', 'weekly', 10080, 85, NOW + 86400 * 5)] }
  const other = { name: 'Claude and GPT models', windows: [win('c5', '5h', 300, 12, null), win('cw', 'weekly', 10080, 1, null)] }
  const agy = { seenAt: NOW - 60, windows: gemini.windows, groups: [gemini, other] }
  const items = lib.usageItems({ ...base, agy }, NOW)
  assert.deepStrictEqual(items.map(i => [i.id, i.text, i.level]), [
    ['c5', 'Claude 5h ▱▱▱▱▱ 7%', 'ok'],
    ['a1', 'agy Gemini 5h ▰▰▱▱▱ 44%', 'ok'],
    ['a2', '7d ▰▰▰▰▱ 85%', 'bad'],
    ['a3', 'agy Claude and GPT 5h ▰▱▱▱▱ 12%', 'ok'],
    ['a4', '7d ▱▱▱▱▱ 1%', 'ok'],
  ])
  assert.ok(items[1].reset.includes('2時00分後'))
  assert.deepStrictEqual([items[3].reset, items[4].reset], ['', ''], '沒有重置時間：不寫重置')
  // 群組順序換了，畫面跟著換（windows 欄位只是舊讀取端用的，不影響逐組顯示）
  const swapped = lib.usageItems({ agy: { ...agy, groups: [other, gemini] } }, NOW).map(i => i.text)
  assert.deepStrictEqual(swapped, ['agy Claude and GPT 5h ▰▱▱▱▱ 12%', '7d ▱▱▱▱▱ 1%', 'agy Gemini 5h ▰▰▱▱▱ 44%', '7d ▰▰▰▰▱ 85%'])
  // 重置時間已過的視窗只影響自己那一組
  const expired = { ...agy, groups: [{ ...gemini, windows: [win('g5', '5h', 300, null, NOW - 10), gemini.windows[1]] }, other] }
  assert.deepStrictEqual(lib.usageItems({ agy: expired }, NOW).map(i => i.text).slice(0, 3), ['agy Gemini 5h 已重置', '7d ▰▰▰▰▱ 85%', 'agy Claude and GPT 5h ▰▱▱▱▱ 12%'])
  // 滑鼠說明與面板：每組每個視窗都列出，順序同 groups
  const tip = lib.usageTooltip({ ...base, agy }, NOW, NOW)
  for (const row of ['| agy Gemini 5 小時 | 44% |', '| agy Gemini 7 天 | 85% |', '| agy Claude and GPT 5 小時 | 12% | — |', '| agy Claude and GPT 7 天 | 1% | — |']) assert.ok(tip.includes(row), row)
  assert.ok(tip.indexOf('agy Gemini 5 小時') < tip.indexOf('agy Claude and GPT 5 小時'))
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: { ...base, agy }, sessions: [] }, [], null)
  for (const label of ['agy Gemini 5 小時', 'agy Gemini 7 天', 'agy Claude and GPT 5 小時', 'agy Claude and GPT 7 天']) assert.ok(html.includes(label), label)
  assert.ok(html.indexOf('agy Gemini 5 小時') < html.indexOf('agy Claude and GPT 5 小時'))
  assert.ok(html.includes('data-pct="12"') && html.includes('data-pct="1"'))
  assert.strictEqual((html.match(/後重置/g) || []).length, 3, '只有 Claude 5 小時與 Gemini 兩個視窗寫重置倒數')
  assert.ok(!html.includes('已重置') && !tip.includes('已重置'))
})

check('agy 額度：狀態列最多顯示每組前兩個視窗、前三組；超過的只在滑鼠說明與面板', () => {
  const group = (name, n) => ({ name, windows: [win(`${name}-5h`, '5h', 300, 10, null), win(`${name}-7d`, 'weekly', 10080, 20, null), win(`${name}-x`, '3h', 180, 30, null)].slice(0, n) })
  const agy = { seenAt: NOW, windows: [], groups: [group('One Models', 3), group('Two Models', 1), group('Three Models', 2), group('Four Models', 2)] }
  const items = lib.usageItems({ agy }, NOW)
  assert.strictEqual(lib.AGY_MAX_ITEMS, 6)
  assert.deepStrictEqual(items.map(i => i.id), ['a1', 'a2', 'a3', 'a4', 'a5'])
  assert.deepStrictEqual(items.map(i => i.text), ['agy One 5h ▰▱▱▱▱ 10%', '7d ▰▱▱▱▱ 20%', 'agy Two 5h ▰▱▱▱▱ 10%', 'agy Three 5h ▰▱▱▱▱ 10%', '7d ▰▱▱▱▱ 20%'])
  const tip = lib.usageTooltip({ agy }, NOW, NOW)
  assert.ok(tip.includes('| agy Four 5 小時 |') && tip.includes('| agy One 3 小時 |'), '狀態列放不下的仍在滑鼠說明裡')
})

check('用量是 0% 的視窗不顯示：Claude、Codex 逐視窗；0.4 與「已重置」照舊顯示', () => {
  const usage = {
    claude: { five_hour: { used: 0, resetsAt: NOW + 3600 }, seven_day: { used: 20, resetsAt: NOW + 86400 }, models: [{ label: 'Fable', used: 0, resetsAt: NOW + 86400 }] },
    codex: { primary: { used: 0, windowMinutes: 300 }, secondary: { used: 0, windowMinutes: 10080 } },
  }
  assert.deepStrictEqual(lib.usageItems(usage, NOW).map(i => [i.id, i.text]), [['c7', 'Claude 7d ▰▱▱▱▱ 20%']])
  const tip = lib.usageTooltip(usage, NOW, NOW)
  assert.ok(tip.includes('| Claude 7 天 | 20% |'))
  for (const hidden of ['Claude 5 小時', 'Fable', 'Codex']) assert.ok(!tip.includes(hidden), `滑鼠說明不該有 ${hidden}`)
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage, sessions: [] }, [], null)
  assert.ok(html.includes('Claude 7 天') && html.includes('data-pct="20"'))
  for (const hidden of ['Claude 5 小時', 'Fable', 'Codex']) assert.ok(!html.includes(hidden), `面板不該有 ${hidden}`)
  // 0.4 不是 0：照舊顯示（文字四捨五入成 0%，面板長條保留原值）；已重置（null、undefined）不算 0%
  const near = { claude: { five_hour: { used: 0.4, resetsAt: NOW + 60 }, seven_day: { used: null, resetsAt: NOW - 10 }, models: [{ label: 'Fable', resetsAt: NOW - 10 }] } }
  assert.deepStrictEqual(lib.usageItems(near, NOW).map(i => [i.id, i.text]), [['c5', 'Claude 5h ▱▱▱▱▱ 0%'], ['c7', '7d 已重置'], ['m0', 'Fable 7d 已重置']])
  const nearTip = lib.usageTooltip(near, NOW, NOW)
  assert.ok(nearTip.includes('| Claude 5 小時 | 0% |') && nearTip.includes('| Claude 7 天 | 已重置 |') && nearTip.includes('| Fable 7 天 | 已重置 |'))
  const nearHtml = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: near, sessions: [] }, [], null)
  assert.ok(nearHtml.includes('data-pct="0.4"') && nearHtml.includes('已重置，等下一次回應更新'))
  assert.deepStrictEqual([0, -0, 0.4, null, undefined].map(used => lib.isZeroUsage({ used })), [true, true, false, false, false])
  assert.strictEqual(lib.isZeroUsage(null), false)
})

check('Claude 5h 沒有出現在狀態列時，7d 標成「Claude 7d」；5h 有出現時維持「7d」', () => {
  const text = usage => lib.usageItems(usage, NOW).map(i => [i.id, i.text])
  // 5h 剛好 0%（被隱藏）
  assert.deepStrictEqual(text({ claude: { five_hour: { used: 0 }, seven_day: { used: 40 } } }), [['c7', 'Claude 7d ▰▰▱▱▱ 40%']])
  // 5h 有用量：照舊
  assert.deepStrictEqual(text({ claude: { five_hour: { used: 30 }, seven_day: { used: 40 } } }), [['c5', 'Claude 5h ▰▰▱▱▱ 30%'], ['c7', '7d ▰▰▱▱▱ 40%']])
  // 5h 是「已重置」（有出現）：7d 維持「7d」
  assert.deepStrictEqual(text({ claude: { five_hour: { used: null }, seven_day: { used: 40 } } }), [['c5', 'Claude 5h 已重置'], ['c7', '7d ▰▰▱▱▱ 40%']])
  // 5h 用量 0.4（不是 0，有出現）：維持「7d」
  assert.deepStrictEqual(text({ claude: { five_hour: { used: 0.4 }, seven_day: { used: 40 } } }).map(x => x[1]), ['Claude 5h ▱▱▱▱▱ 0%', '7d ▰▰▱▱▱ 40%'])
  // 沒有 5h 資料
  assert.deepStrictEqual(text({ claude: { seven_day: { used: 40 } } }), [['c7', 'Claude 7d ▰▰▱▱▱ 40%']])
  // 7d 是 0% 或沒有資料：不出現；7d 已重置且 5h 被隱藏：也補前綴
  assert.deepStrictEqual(text({ claude: { five_hour: { used: 30 }, seven_day: { used: 0 } } }), [['c5', 'Claude 5h ▰▰▱▱▱ 30%']])
  assert.deepStrictEqual(text({ claude: { five_hour: { used: 0 }, seven_day: { used: null } } }), [['c7', 'Claude 7d 已重置']])
  // 模型專屬項目的標籤本來就有名稱，不受影響
  assert.deepStrictEqual(text({ claude: { five_hour: { used: 0 }, seven_day: { used: 0 }, models: [{ label: 'Fable', used: 38 }] } }), [['m0', 'Fable 7d ▰▰▱▱▱ 38%']])
})

check('Codex 狀態列只佔一項：畫 primary、secondary 中第一個有資料而且不是 0% 的視窗，標籤依被畫出的視窗', () => {
  const x = (primary, secondary) => lib.usageItems({ codex: { primary, secondary } }, NOW).map(i => [i.id, i.text, i.used])
  const p = used => ({ used, windowMinutes: 300 })
  const s = used => ({ used, windowMinutes: 10080 })
  // primary 0、secondary 13：畫 secondary，標 7d
  assert.deepStrictEqual(x(p(0), s(13)), [['x1', 'Codex 7d ▰▱▱▱▱ 13%', 13]])
  // primary 0、secondary 0：沒有 Codex 項目
  assert.deepStrictEqual(x(p(0), s(0)), [])
  // primary 25：照舊畫 primary（secondary 不畫）
  assert.deepStrictEqual(x(p(25), s(13)), [['x1', 'Codex 5h ▰▱▱▱▱ 25%', 25]])
  // 只有 primary、或 secondary 缺資料
  assert.deepStrictEqual(x(p(25), undefined), [['x1', 'Codex 5h ▰▱▱▱▱ 25%', 25]])
  assert.deepStrictEqual(x(p(0), undefined), [])
  // 只有 secondary（primary 沒有資料）
  assert.deepStrictEqual(x(undefined, s(13)), [['x1', 'Codex 7d ▰▱▱▱▱ 13%', 13]])
  assert.deepStrictEqual(x(null, null), [])
  // 「已重置」算有資料、會畫：primary 已重置時畫 primary；primary 0、secondary 已重置時畫 secondary
  assert.deepStrictEqual(x(p(null), s(13)), [['x1', 'Codex 5h 已重置', null]])
  assert.deepStrictEqual(x(p(0), s(null)), [['x1', 'Codex 7d 已重置', null]])
  // 認不得的視窗長度：標籤只有「Codex」
  assert.deepStrictEqual(x({ used: 0, windowMinutes: 300 }, { used: 13, windowMinutes: 60 }), [['x1', 'Codex ▰▱▱▱▱ 13%', 13]])
  // 滑鼠說明本來就逐視窗列出兩個視窗
  const tip = lib.usageTooltip({ codex: { primary: p(25), secondary: s(13) } }, NOW, NOW)
  assert.ok(tip.includes('| Codex 5 小時 | 25% |') && tip.includes('| Codex 7 天 | 13% |'))
})

check('用量是 0% 的視窗不顯示：agy 逐視窗；一組全是 0% 連組名一起拿掉；第一個視窗被隱藏時組名前綴移到下一個', () => {
  const grp = (name, ...usedList) => ({ name, windows: usedList.map((used, i) => win(`${name}-${i}`, ['3h', '5h', 'weekly'][i], [180, 300, 10080][i], used, null)) })
  const wrap = groups => ({ agy: { seenAt: NOW, windows: [], groups } })
  // 第一個視窗是 0%：組名前綴落在該組第一個仍顯示的視窗；每組最多兩個仍顯示的視窗
  const moved = lib.usageItems(wrap([grp('One Models', 0, 10, 20)]), NOW)
  assert.deepStrictEqual(moved.map(i => [i.id, i.text]), [['a1', 'agy One 5h ▰▱▱▱▱ 10%'], ['a2', '7d ▰▱▱▱▱ 20%']])
  // 第二個視窗是 0%：只剩第一個，前綴不變
  assert.deepStrictEqual(lib.usageItems(wrap([grp('One Models', 10, 0)]), NOW).map(i => i.text), ['agy One 3h ▰▱▱▱▱ 10%'])
  // 整組都是 0%：不佔項目、組名不出現，後面的組往前補，編號接續；仍受前三組的限制
  const groups = [grp('Zero Models', 0, 0), grp('One Models', 10), grp('Two Models', 0, 10), grp('Three Models', 10), grp('Four Models', 10)]
  const items = lib.usageItems(wrap(groups), NOW)
  assert.deepStrictEqual(items.map(i => [i.id, i.text]), [['a1', 'agy One 3h ▰▱▱▱▱ 10%'], ['a2', 'agy Two 5h ▰▱▱▱▱ 10%'], ['a3', 'agy Three 3h ▰▱▱▱▱ 10%']])
  const tip = lib.usageTooltip(wrap(groups), NOW, NOW)
  assert.ok(!tip.includes('agy Zero') && !tip.includes('| agy Two 3 小時'), '滑鼠說明沒有 0% 的視窗與整組 0% 的組名')
  assert.ok(tip.includes('| agy One 3 小時 | 10% |') && tip.includes('| agy Two 5 小時 | 10% |') && tip.includes('| agy Four 3 小時 | 10% |'), '放不下狀態列的仍在滑鼠說明裡')
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: wrap(groups), sessions: [] }, [], null)
  assert.ok(!html.includes('agy Zero') && !html.includes('agy Two 3 小時') && html.includes('agy Two 5 小時') && html.includes('agy One 3 小時'))
  // 舊資料（只有 windows、沒有群組名）：前綴「agy」同樣移到第一個仍顯示的視窗
  const old = { agy: { windows: [win('g5', '5h', 300, 0, NOW + 60), win('gw', 'weekly', 10080, 40, NOW + 60)] } }
  assert.deepStrictEqual(lib.usageItems(old, NOW).map(i => i.text), ['agy 7d ▰▰▱▱▱ 40%'])
  assert.ok(!lib.usageTooltip(old, NOW, NOW).includes('agy 5 小時'))
  // 一組全是 0% 的 agy 不影響其他項目
  const mixed = { claude: { five_hour: { used: 7, resetsAt: NOW + 3600 } }, ...wrap([grp('Zero Models', 0, 0)]) }
  assert.deepStrictEqual(lib.usageItems(mixed, NOW).map(i => i.id), ['c5'])
  assert.ok(!lib.usageTooltip(mixed, NOW, NOW).includes('agy'))
  assert.ok(!lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: mixed, sessions: [] }, [], null).includes('agy'))
})

check('所有額度都是 0%：狀態列沒有項目，滑鼠說明寫「目前所有額度都是 0%」，不是「還沒有用量資料」', () => {
  const zeros = {
    claude: { five_hour: { used: 0 }, seven_day: { used: 0 }, models: [{ label: 'Fable', used: 0 }] },
    codex: { primary: { used: 0, windowMinutes: 300 }, secondary: { used: 0, windowMinutes: 10080 } },
    agy: { groups: [{ name: 'Gemini Models', windows: [win('a', '5h', 300, 0, null), win('b', 'weekly', 10080, 0, null)] }] },
  }
  assert.deepStrictEqual(lib.usageItems(zeros, NOW), [])
  assert.strictEqual(lib.usageTooltip(zeros, NOW, NOW), '目前所有額度都是 0%')
  assert.strictEqual(lib.usageTooltip({ claude: { five_hour: { used: 0 } } }, NOW, NOW), '目前所有額度都是 0%')
  // 真的沒有資料時說法不變
  for (const none of [null, undefined, {}, { claude: {} }, { agy: { groups: [] } }]) assert.ok(lib.usageTooltip(none, NOW, NOW).startsWith('還沒有用量資料'))
  // 面板：用量區沒有任何長條，也不出現「Claude 用量要等…」（0% 是有資料）
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: zeros, sessions: [] }, [], null)
  assert.ok(html.includes('帳號用量') && !html.includes('class="gauge') && !html.includes('Claude 用量要等'))
})

check('agy 組名標籤：去掉結尾的「 Models」「 models」；沒有這個結尾、去完會變空、沒有名稱時照原樣', () => {
  for (const [name, want] of [['Gemini Models', 'Gemini'], ['Claude and GPT models', 'Claude and GPT'], ['Gemini', 'Gemini'], ['Models', 'Models'], [' Models', 'Models'],
    ['Gemini Modelsx', 'Gemini Modelsx'], ['Gemini  Models', 'Gemini'], ['Models Models', 'Models'], ['', ''], [null, ''], [undefined, '']]) {
    assert.strictEqual(lib.agyGroupLabel(name), want, String(name))
  }
  assert.deepStrictEqual(lib.agyGroups({ groups: [{ name: 'Gemini Models', windows: [{ id: 'a' }] }, { name: '空的', windows: [] }, null, '壞的', { name: 'x', windows: '壞的' }] })
    .map(g => [g.label, g.windows.length]), [['Gemini', 1]])
  assert.deepStrictEqual(lib.agyGroups(null), [])
})

check('面板 HTML：名稱取自終端機、內容跳脫、標出目前的終端機', () => {
  const usage = { claude: { five_hour: { used: 7, resetsAt: NOW + 3600 }, models: [{ label: 'Fable', used: 38, resetsAt: NOW + 86400 }] } }
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: { running: 2, idle: 2, stalled: 1 }, usage, sessions: rows }, terminals, 100)
  assert.ok(html.includes('Alpha 中控台'))
  assert.ok(html.includes('Beta 交易所'))
  assert.ok(html.includes('外部名稱'))
  assert.ok(!html.includes('<script>'), '標題要跳脫')
  assert.ok(html.includes('&lt;script&gt;'))
  assert.ok(html.includes('class="row st-running active"'))
  assert.ok(html.includes('data-key="claude:11"'))
  assert.ok(html.includes('2/5 · 約 15分00秒'))
  assert.ok(html.includes('（等 Bash）'))
  assert.ok(html.includes('（在另一個 VS Code 視窗：另一個視窗）'))
  assert.ok(html.includes('Fable 7 天'), '用量區有 Fable')
  assert.ok(html.includes('<span class="r-no">4</span>'), '顯示編號')
  assert.ok(html.includes('代理 8/16 · 約 26分40秒'), '沒有待辦清單時用工作流程的完成代理數')
  assert.ok(html.includes('（在 Windows Terminal，點一下切過去）'))
})

check('側欄 ctx：比例以自動壓縮門檻為準並標上限（k／M），舊資料沒有上限只顯示比例', () => {
  assert.deepStrictEqual([400000, 1000000, 1500000, 166000, 999600, 512].map(lib.shortTokens), ['400k', '1M', '1.5M', '166k', '1M', '512'])
  const capped = lib.ctxMeta({ pct: 83.5, size: 400000 })
  assert.ok(capped.includes('ctx 84% /400k'), capped)
  assert.ok(capped.includes('class="lvl-bad"'))
  assert.ok(capped.includes('自動壓縮門檻') && capped.includes('上限 400k'))
  assert.ok(lib.ctxMeta({ pct: 25, size: 1000000 }).includes('ctx 25% /1M'))
  const old = lib.ctxMeta({ pct: 62 })
  assert.ok(old.includes('>ctx 62%</span>') && !old.includes('% /'), old)
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: {}, usage: {}, sessions: [{ ...rows[0], ctx: { pct: 83.5, size: 400000, window: 1000000 } }] }, terminals, null)
  assert.ok(html.includes('ctx 84% /400k'), '面板每列標上限')
})

check('Windows Terminal 的 session：只認 wt 與 console，脈絡含目標分頁名稱與同在 Windows Terminal 的其他 session', () => {
  assert.deepStrictEqual(rows.map(r => lib.isTerminalHost(r)), [false, false, false, true, true])
  const ctx = lib.buildSwitchContext(rows[3], rows)
  assert.deepStrictEqual(ctx.target, { titles: ['收尾 任務'], pids: [44, 45], startedAt: NOW - 2000 })
  assert.deepStrictEqual(ctx.others, [{ titles: ['乙'], pids: [55, 56], startedAt: NOW - 5000 }])
  // 沒有 tabTitles 時退回標題
  assert.deepStrictEqual(lib.buildSwitchContext({ pid: 9, pids: [9], title: '備用', host: 'wt' }, []).target.titles, ['備用'])
})

check('切換程式的結果換成中文說明', () => {
  assert.strictEqual(lib.describeTerminal({ ok: true, how: 'title', tab: ' 甲 ', foreground: true }), '已切換到分頁「甲」')
  const el = lib.describeTerminal({ ok: true, how: 'elimination', tab: '自訂', foreground: false })
  assert.ok(el.includes('依排除法推定') && el.includes('視窗沒能自動帶到最前面'))
  assert.ok(lib.describeTerminal({ ok: false, error: 'no_wt_window' }).includes('找不到 Windows Terminal 視窗'))
  const miss = lib.describeTerminal({ ok: false, error: 'no_match', tabs: ['甲 ', '乙'] })
  assert.ok(miss.includes('「甲」、「乙」'))
  assert.ok(lib.describeTerminal({ ok: false, error: 'exception', message: '壞了' }).includes('切換失敗：壞了'))
})

check('找收集程式：設定值、settings.json 的 CLAUDE_CODE_PLUGIN_DIRS', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'haley-lib-'))
  try {
    const plugin = path.join(home, 'mods', 'haley-cockpit')
    fs.mkdirSync(path.join(plugin, 'collector'), { recursive: true })
    const cli = path.join(plugin, 'collector', 'cockpit_cli.py')
    fs.writeFileSync(cli, '')
    fs.mkdirSync(path.join(home, '.claude'))
    assert.strictEqual(lib.findCollector('', home), null)
    fs.writeFileSync(path.join(home, '.claude', 'settings.json'), JSON.stringify({ env: { CLAUDE_CODE_PLUGIN_DIRS: plugin } }))
    assert.strictEqual(lib.findCollector('', home), cli)
    assert.strictEqual(lib.findCollector(cli, home), cli)
    assert.strictEqual(lib.findCollector(path.join(home, 'nope.py'), home), null)
  } finally {
    fs.rmSync(home, { recursive: true, force: true })
  }
})

check('agy 的 session：工具名稱寫 agy，狀態與標題照常顯示', () => {
  assert.deepStrictEqual(['claude', 'codex', 'agy', undefined].map(lib.toolName), ['Claude', 'Codex', 'agy', 'Claude'])
  const agy = { no: 6, tool: 'agy', pid: 66, pids: [66, 67], state: 'running', title: '審查草稿', project: 'zeta', pendingTools: [], lastActivity: NOW - 4, turn: { seconds: 75 } }
  const html = lib.renderBoard({ now: NOW, stallMinutes: 10, counts: { running: 1 }, usage: { claude: {} }, sessions: [agy] }, [], null)
  assert.ok(html.includes('<span class="r-tool">agy</span>'))
  assert.ok(html.includes('data-key="agy:66"'))
  assert.ok(html.includes('審查草稿'))
  assert.ok(html.includes('class="row st-running"'))
  assert.ok(html.includes('agy · zeta'), '滑鼠停留說明的工具名稱')
})

console.log(`通過：${passed} 項`)
