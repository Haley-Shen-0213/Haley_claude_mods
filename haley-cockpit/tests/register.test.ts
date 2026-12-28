// 路徑： tests\register.test.ts
// haley-cockpit 行為測試（claude plugin test）：總覽面板（進度、Fable 用量、ctx 比例與上限、點一列切換、agy 列的標籤與 ctx、agy 額度逐組顯示）、/go、/turn-timeline 編號、/cockpit、
// 代理面板的工作流程、讀取紀錄、專案檔案樹、worktree 解析、子代理檢視。
// 收集器（Python）、切換程式（PowerShell）與檔案系統都用掛鉤假造：測試環境沒有 fs、process，引擎底下沒人回答的呼叫會直接丟錯。
// $ 上的呼叫在掛鉤裡以 { value } 回答（OpEventResult）。
import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { width } from '../hooks/helpers'

const NOW_S = 1792193000

/** 元素底下所有文字依序串起來：用來算一列在終端機裡佔幾格寬（中文兩格）。 */
function textOf(node: unknown): string {
  if (typeof node === 'string') return node
  if (node !== null && typeof node === 'object') {
    const kids = (node as { children?: unknown[] }).children
    return Array.isArray(kids) ? kids.map(textOf).join('') : ''
  }
  return ''
}

const BOARD = {
  now: NOW_S,
  tzOffset: 28800,
  stallMinutes: 10,
  counts: { running: 2, idle: 1, stalled: 1, unknown: 0 },
  usage: {
    claude: {
      five_hour: { used: 34, resetsAt: NOW_S + 7200 },
      seven_day: { used: 85, resetsAt: NOW_S + 86400 * 3 },
      models: [{ label: 'Fable', used: 37, resetsAt: NOW_S + 86400 * 2, seenAt: NOW_S - 60 }],
    },
    codex: { primary: { used: 12, resetsAt: NOW_S + 86400 * 5, windowMinutes: 10080 }, secondary: null, plan: 'pro', ts: NOW_S - 60 },
  },
  sparks: { c5: new Array(20).fill(null), c7: new Array(28).fill(null), x1: new Array(28).fill(null) },
  sessions: [
    {
      no: 1, host: 'vscode', tabTitles: ['Alpha 中控台'],
      tool: 'claude', id: 'self-id', pid: 111, pids: [111, 222, 333], cwd: 'D:\\work\\alpha', project: 'alpha',
      title: '整理文件', state: 'running', since: NOW_S - 300, lastActivity: NOW_S - 5, pendingTools: ['Bash'],
      lastError: false, startedAt: NOW_S - 3600, plan: { done: 2, total: 5, current: '寫測試', startedAt: NOW_S - 600, eta: 900 },
      turnCount: 3, turn: { startedAt: NOW_S - 300, seconds: 300, calls: 4, outputTokens: 1200, tools: 6 },
      terminal: 'Alpha 中控台', terminalIndex: 1, window: 'workspace', ctx: { pct: 62, at: NOW_S - 30, tokens: 248000, size: 400000 },
    },
    {
      no: 2, host: 'vscode', tabTitles: ['審查'],
      tool: 'codex', id: 'thread-1', pid: 444, pids: [444, 555, 666, 333], cwd: 'D:\\work\\beta', project: 'beta',
      title: '審查', state: 'stalled', since: NOW_S - 1200, lastActivity: NOW_S - 1200, pendingTools: [], lastError: true,
      startedAt: NOW_S - 7200, plan: null, turnCount: 7, turn: { startedAt: NOW_S - 1500, seconds: 1500 },
    },
    {
      no: 3, host: 'wt', tabTitles: ['gamma'],
      tool: 'claude', id: 'other', pid: 777, pids: [777, 888, 333], cwd: 'D:\\work\\gamma', project: 'gamma', title: '',
      state: 'idle', since: NOW_S - 9000, lastActivity: NOW_S - 9000, pendingTools: [], lastError: false,
      startedAt: NOW_S - 99999, plan: null, turnCount: 1,
    },
    {
      no: 4, host: 'wt', tabTitles: ['收尾 任務'],
      tool: 'claude', id: 'delta-id', pid: 999, pids: [999, 1000, 333], cwd: 'D:\\work\\delta', project: 'delta',
      title: '收尾', state: 'running', since: NOW_S - 1600, lastActivity: NOW_S - 3, pendingTools: ['Task'], lastError: false,
      startedAt: NOW_S - 2000, plan: null, workflow: { name: 'audit', done: 8, total: 16, running: 8, stalled: 0, startedAt: NOW_S - 1600 },
      turnCount: 2, turn: { startedAt: NOW_S - 1600, seconds: 1600 },
    },
  ],
}

const PORCELAIN = [
  'worktree D:/work/alpha', 'HEAD 1234567890abcdef', 'branch refs/heads/main', '',
  'worktree D:/work/alpha-review', 'HEAD abcdef1234567890', 'branch refs/heads/feature/x', 'locked 正在審查', '',
].join('\n')

const SKILLS = {
  now: NOW_S,
  userDir: 'C:\\Users\\tester\\.claude\\skills',
  entryDir: 'D:\\work\\alpha\\.claude\\skills',
  codexDir: null,
  agyDir: null,
  skills: [
    { name: 'explain', folder: 'explain', description: '解釋系統怎麼運作', source: 'user', path: 'x', error: null },
    { name: 'recall', folder: 'recall', description: '接續主題前重建現況：已裁定的事、試過沒成功的做法', source: 'user', path: 'x', error: null },
    { name: 'deploy', folder: 'deploy', description: '', source: 'entry', path: 'x', error: null },
  ],
}

const NO_AGENTS = { now: NOW_S, tzOffset: 28800, runs: [] as unknown[] }

const RUNS = {
  now: NOW_S,
  tzOffset: 28800,
  runs: [
    {
      runId: 'run-1', name: 'audit-spec-outdated-demo', summary: '稽核過期規範', taskId: 'wf-1', startedAt: NOW_S - 1600, endedAt: null,
      state: 'running', counts: { done: 1, running: 1, stalled: 0, pending: 1 }, total: 3, outputTokens: 12345,
      agents: [
        { id: 'w1', phase: '盤點', description: '讀取規範清單', type: 'general-purpose', state: 'done', startedAt: NOW_S - 1500, lastActivity: NOW_S - 1400, seconds: 100, tools: 5, lastTool: 'Read', outputTokens: 800 },
        { id: 'w2', phase: '盤點', description: '比對引用', type: 'general-purpose', state: 'running', startedAt: NOW_S - 800, lastActivity: NOW_S - 2, seconds: 800, tools: 9, lastTool: 'Grep', outputTokens: 4000 },
        { id: 'w3', phase: '彙整', description: '撰寫報告', type: 'general-purpose', state: 'pending', startedAt: null, lastActivity: null, seconds: 0, tools: 0, lastTool: null, outputTokens: 0 },
      ],
    },
    {
      runId: 'run-2', name: 'old-scan', summary: '', taskId: 'wf-0', startedAt: NOW_S - 9000, endedAt: NOW_S - 8000,
      state: 'done', counts: { done: 1, running: 0, stalled: 0, pending: 0 }, total: 1, outputTokens: 500,
      agents: [
        { id: 'w9', phase: '舊階段', description: '已結束的工作', type: 'Explore', state: 'done', startedAt: NOW_S - 9000, lastActivity: NOW_S - 8000, seconds: 1000, tools: 3, lastTool: 'Read', outputTokens: 500 },
      ],
    },
  ],
}

const READS = {
  now: NOW_S,
  tzOffset: 28800,
  loaded: [{ path: 'C:\\Users\\tester\\.claude\\CLAUDE.md', type: 'User', at: NOW_S - 900 }, { path: 'D:\\work\\alpha\\CLAUDE.md', type: 'Project', at: NOW_S - 900 }],
  files: [
    { path: 'D:\\work\\alpha\\docs\\規格.md', count: 2, lastAt: NOW_S - 60, total: 300, lines: 120, complete: false, main: true },
    { path: 'D:\\work\\alpha\\README.md', count: 1, lastAt: NOW_S - 120, total: 40, lines: 40, complete: true, main: false },
    { path: 'D:\\work\\alpha\\圖.png', count: 1, lastAt: NOW_S - 200, total: null, lines: 0, complete: true, main: true },
  ],
  total: 4,
  shell: [{ path: 'src/main.py', count: 3, lastAt: NOW_S - 30 }],
  searches: { Grep: 7, Glob: 2 },
  agents: 1,
}

type Entry = { name: string; kind: 'file' | 'dir' | 'other'; size: number; mtimeMs: number; isLink: boolean }

type Calls = {
  argv: string[][]
  writes: { path: string; text: string }[]
  opened: string[]
  closed: string[]
  copied: string[]
  /** 假的切換程式（powershell）印出的內容 */
  ps: string
  /** 假的 `agents` 子命令輸出 */
  agents: unknown
  /** 假的資料夾內容，鍵是資料夾路徑 */
  listing: Record<string, Entry[]>
  /** 假的 `version` 子命令輸出（/cockpit-version）；--check 時 checkedNow 自動設為 true */
  version: Record<string, unknown>
  /** 假的 `board` 子命令輸出；沒給就用 BOARD */
  board?: unknown
  /** 假的 `skills` 子命令輸出；沒給就用 SKILLS */
  skills?: unknown
  /** 假的 `turns` 子命令輸出；沒給就是沒有回合 */
  turns?: unknown
}

function newCalls(): Calls {
  return { argv: [], writes: [], opened: [], closed: [], copied: [], ps: '', agents: NO_AGENTS, listing: {}, version: {} }
}

function ran(exitCode: number, stdout: string, stderr = '') {
  return { value: { exitCode, stdout, stderr, isStdoutTruncated: false, isStderrTruncated: false } }
}

/** 測試裡的 $ 是引擎自己的：指令要帶齊引擎呼叫時的欄位（來源、呈現方式）。 */
function cmd(command: string, args = '') {
  return { command, args, origin: { kind: 'composer' as const }, presentation: { isFullscreen: true, columns: 160 } }
}

/** 自動更新（v1.2.0）的假環境：收集器的 startup／update-asked／update-apply 回答，記下呼叫參數、/config 寫入與提示。
 * 從 mod 實際的入口 session.start 觸發；檢查在背景跑（不擋開場），所以用 settle() 等它跑完。 */
function updateWorld(on: On, startup: Record<string, unknown>) {
  const seen = { argv: [] as string[][], configSets: [] as unknown[], toasts: [] as string[] }
  mock.clock(on, { now: NOW_S * 1000 })
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('ui.panes', () => ({ value: [] }))
  on('command.register', ($, e) => ({ value: { command: e.name } }))
  on('ui.log', () => ({ value: undefined }))
  on('ui.toast', ($, e) => {
    seen.toasts.push(e.text)
    return { value: undefined }
  })
  on('config.set', ($, e) => {
    seen.configSets.push({ key: e.key, value: e.value })
    return { value: e.value }
  })
  on('process.run', ($, e) => {
    seen.argv.push([...e.argv])
    if (e.argv.includes('startup')) return ran(0, JSON.stringify(startup))
    if (e.argv.includes('update-asked')) return ran(0, JSON.stringify({ asked: true }))
    if (e.argv.includes('update-apply')) return ran(0, JSON.stringify({ ok: true, message: 'updated' }))
    return ran(1, '', 'unexpected call')
  })
  return seen
}

const START = { cwd: 'D:\\work\\alpha', surface: null, isInteractive: true }

async function settle(): Promise<void> {
  for (let i = 0; i < 200; i++) await Promise.resolve()
}

const STARTUP = { kind: 'marketplace', marketplace: 'haley-claude-mods', installed: '1.2.0', latest: '1.3.0', available: true, asked: true, launcherWritten: false, error: null }

test('自動更新：從資料夾載入只改寫狀態列啟動程式，不更新、不詢問', { options: { updateMode: '全自動' } }, async ($, on) => {
  const seen = updateWorld(on, { ...STARTUP, kind: 'local', marketplace: null, asked: false, available: false })
  await $.session.start(START)
  await settle()
  expect(seen.argv.length).toBe(1)
  expect(seen.argv[0]).toContain('startup')
  expect(seen.argv.some(a => a.includes('update-apply') || a.includes('update-asked'))).toBe(false)
})

test('自動更新：全自動有新版就直接更新並提示', { options: { updateMode: '全自動' } }, async ($, on) => {
  const seen = updateWorld(on, STARTUP)
  await $.session.start(START)
  await settle()
  expect(seen.argv.find(a => a.includes('startup')) ?? []).toContain('--check')
  expect(seen.argv.some(a => a.includes('update-apply') && a.includes('haley-claude-mods'))).toBe(true)
  expect(seen.toasts.join('\n')).toContain('1.3.0')
})

test('自動更新：不問不做（預設）不查新版、不更新', async ($, on) => {
  const seen = updateWorld(on, STARTUP)
  await $.session.start(START)
  await settle()
  expect(seen.argv.length).toBe(1)
  expect(seen.argv[0]).not.toContain('--check')
  expect(seen.argv.some(a => a.includes('update-apply'))).toBe(false)
})

test('自動更新：市集安裝第一次載入會詢問；關掉視窗就維持不問不做', async ($, on) => {
  const seen = updateWorld(on, { ...STARTUP, asked: false })
  on('tool.call', { tool: 'AskUserQuestion' }, () => {
    throw new Error('dismissed')
  })
  await $.session.start(START)
  await settle()
  expect(seen.argv.some(a => a.includes('update-asked'))).toBe(true)
  expect(seen.configSets).toEqual([])
  expect(seen.argv.some(a => a.includes('update-apply'))).toBe(false)
})

function paneProps(title: string) {
  return { title, isFocused: true, bodyColumns: 140, placement: 'dock' as const, scroll: { offset: 0, bodyRows: 40 }, view: {} }
}

const file = (name: string, size = 0): Entry => ({ name, kind: 'file', size, mtimeMs: 0, isLink: false })
const dir = (name: string): Entry => ({ name, kind: 'dir', size: 0, mtimeMs: 0, isLink: false })

/** 每個測試都要的假環境：時鐘、環境變數、session 資訊、面板與指令登記、檔案讀寫，以及收集器、git、切換程式的輸出。 */
function world(on: On, calls: Calls): void {
  mock.clock(on, { now: NOW_S * 1000 })
  mock.env(on, { USERPROFILE: 'C:\\Users\\tester' })
  on('session.id', () => ({ value: 'self-id' }))
  on('session.cwd', () => ({ value: 'D:\\work\\alpha' }))
  on('session.root', () => ({ value: 'D:\\work\\alpha' }))
  on('session.usage', () => ({
    value: {
      startedAt: 0,
      context: { window: 200000 },
      rateLimits: [{ kind: 'five_hour', percentUsed: 34, resetsAt: '2026-10-17T03:00:00.000Z' }],
    },
  }))
  on('ui.open', ($, e) => {
    calls.opened.push(e.id)
    return { value: { isPlaced: true as const } }
  })
  on('ui.close', ($, e) => {
    calls.closed.push(e.id)
    return { value: undefined }
  })
  on('ui.copy', ($, e) => {
    calls.copied.push(e.text)
    return { value: { isCopied: true as const } }
  })
  on('ui.panes', () => ({ value: [] }))
  on('command.register', ($, e) => ({ value: { command: e.name } }))
  on('fs.write', ($, e) => {
    calls.writes.push({ path: e.path, text: e.text })
    return { value: undefined }
  })
  on('fs.list', ($, e) => ({ value: calls.listing[e.path] ?? [] }))
  on('process.run', ($, e) => {
    calls.argv.push([...e.argv])
    if (e.argv.includes('board')) return ran(0, JSON.stringify(calls.board ?? BOARD))
    if (e.argv.includes('agents')) return ran(0, JSON.stringify(calls.agents))
    if (e.argv.includes('edits')) return ran(0, JSON.stringify({ now: NOW_S, tzOffset: 28800, files: [], total: 0 }))
    if (e.argv.includes('reads')) return ran(0, JSON.stringify(READS))
    if (e.argv.includes('skills')) return ran(0, JSON.stringify(calls.skills ?? SKILLS))
    if (e.argv.includes('version')) return ran(0, JSON.stringify({ ...calls.version, checkedNow: e.argv.includes('--check') }))
    if (e.argv.includes('turns')) return ran(0, JSON.stringify(calls.turns ?? { now: NOW_S, tzOffset: 28800, turns: [] }))
    if (e.argv[0] === 'git') return ran(0, PORCELAIN)
    if (e.argv[0] === 'powershell') return ran(0, calls.ps)
    return ran(1, '', 'unexpected call')
  })
}

test('總覽面板畫出收集器的資料，點 VS Code 裡的一列寫出切換請求', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const out = await $.command.run(cmd('session-board'))
  expect(out.text ?? '').toContain('Session 總覽')
  const argv = calls.argv.find(a => a.includes('board'))
  expect(argv).toBeDefined()
  expect(argv ?? []).toContain('--claude-rate')
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface, component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
    expect(await ui.find({ type: 'Text', text: /Alpha 中控台/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /beta/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /▲ 停滯/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /██▍░░░ 2\/5 ≈15分00秒/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /62%/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /Codex 7 天/ })).toBeDefined()
    await ui.unmount()
  }
  // 窄版把工具縮成前綴：CL＝Claude、CX＝Codex（兩者不能都顯示成 C）；沒有終端機名稱時名稱用標題
  const narrow = await $.ui.mount({
    plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board',
    props: { ...paneProps('Session 總覽'), bodyColumns: 100 },
  })
  expect(await narrow.find({ type: 'Text', text: /CL Alpha 中控台/ })).toBeDefined()
  expect(await narrow.find({ type: 'Text', text: /CX 審查/ })).toBeDefined()
  await narrow.unmount()
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  await ui.press({ key: 'row:codex:444' })
  const written = calls.writes.find(w => w.path.endsWith('switch-request.json'))
  expect(written).toBeDefined()
  expect(JSON.parse(written?.text ?? '{}').pids).toEqual([444, 555, 666, 333])
  expect(await ui.find({ type: 'Text', text: /切換中：審查|切換到「審查」/ })).toBeDefined()
  // VS Code 裡的 session 不該跑 Windows Terminal 的切換程式
  expect(calls.argv.some(a => a[0] === 'powershell')).toBe(false)
})

test('總覽面板：沒有待辦清單時進度條改用工作流程的完成代理數，用量區多一列 Fable', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await ui.find({ type: 'Text', text: /███░░░ 代理 8\/16 ≈26分40秒/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Fable 7 天/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /37%/ })).toBeDefined()
  await ui.unmount()
})

test('總覽面板 ctx 欄：比例以自動壓縮門檻為準並標上限；欄寬不夠時上限寫在下方說明', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  await $.command.run(cmd('session-board'))
  const wide = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await wide.find({ type: 'Text', text: /62% \/400k/ })).toBeDefined()
  expect(await wide.find({ type: 'Text', text: /ctx 比例以自動壓縮門檻為準/ })).toBeDefined()
  expect(width(textOf(await wide.find({ key: 'row:claude:111' }))) + 3).toBeLessThanOrEqual(140)
  await wide.unmount()
  const mid = await $.ui.mount({
    plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board',
    props: { ...paneProps('Session 總覽'), bodyColumns: 120 },
  })
  expect(await mid.find({ type: 'Text', text: /62% \/400k/ })).toBeUndefined()
  expect(await mid.find({ type: 'Text', text: /62%/ })).toBeDefined()
  expect(await mid.find({ type: 'Text', text: /；上限 400k。/ })).toBeDefined()
  expect(width(textOf(await mid.find({ key: 'row:claude:111' }))) + 3).toBeLessThanOrEqual(120)
  await mid.unmount()
})

test('點 Windows Terminal 裡的一列：把脈絡寫成檔交給切換程式，並顯示結果', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  calls.ps = '雜訊一行\n' + JSON.stringify({ ok: true, how: 'title', tab: 'delta ', foreground: true })
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  await ui.press({ key: 'row:claude:999' })
  const ps = calls.argv.find(a => a[0] === 'powershell')
  expect(ps).toBeDefined()
  expect(ps ?? []).toContain('-ContextFile')
  expect((ps ?? []).some(a => a.endsWith('switch_terminal.ps1'))).toBe(true)
  const ctx = calls.writes.find(w => w.path.endsWith('switch-context.json'))
  expect(ctx).toBeDefined()
  const parsed = JSON.parse(ctx?.text ?? '{}')
  expect(parsed.target).toEqual({ titles: ['收尾 任務'], pids: [999, 1000, 333], startedAt: NOW_S - 2000 })
  // 同在 Windows Terminal 的其他 session 帶進去，切換程式才能用排除法對應被使用者改過名的分頁；VS Code 裡的不帶
  expect(parsed.others).toEqual([{ titles: ['gamma'], pids: [777, 888, 333], startedAt: NOW_S - 99999 }])
  expect(calls.writes.some(w => w.path.endsWith('switch-request.json'))).toBe(false)
  expect(await ui.find({ type: 'Text', text: /已切換到分頁「delta」/ })).toBeDefined()
})

test('/go：不帶參數列出編號，依編號或名稱切換，並處理各種失敗', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const list = await $.command.run(cmd('go'))
  expect(list.text ?? '').toContain('1. ● Alpha 中控台（Claude，alpha）')
  expect(list.text ?? '').toContain('2. ▲ 審查（Codex，beta）')
  expect(list.text ?? '').toContain('4. ● 收尾（Claude，delta）')

  expect((await $.command.run(cmd('go', '1'))).text).toBe('這就是目前的 session')
  expect((await $.command.run(cmd('go', '9'))).text ?? '').toContain('沒有編號 9')
  expect((await $.command.run(cmd('go', 'a'))).text ?? '').toContain('符合多個')
  expect((await $.command.run(cmd('go', 'zzz'))).text ?? '').toContain('找不到符合「zzz」')

  // VS Code 裡的：寫切換請求，不跑切換程式
  const vs = await $.command.run(cmd('go', '2'))
  expect(vs.text).toBe('已請 VS Code 切換到「審查」')
  expect(calls.writes.some(w => w.path.endsWith('switch-request.json'))).toBe(true)
  expect(calls.argv.some(a => a[0] === 'powershell')).toBe(false)

  // Windows Terminal 裡的：依名稱找到，交給切換程式
  calls.ps = JSON.stringify({ ok: true, how: 'elimination', tab: '自訂名稱 ', foreground: false })
  const wt = await $.command.run(cmd('go', 'delta'))
  expect(wt.text ?? '').toContain('已切換到分頁「自訂名稱」')
  expect(wt.text ?? '').toContain('依排除法推定')
  expect(wt.text ?? '').toContain('視窗沒能自動帶到最前面')

  calls.ps = JSON.stringify({ ok: false, error: 'no_wt_window' })
  expect((await $.command.run(cmd('go', '3'))).text ?? '').toContain('找不到 Windows Terminal 視窗')

  calls.ps = JSON.stringify({ ok: false, error: 'no_match', tabs: ['甲 ', '乙'] })
  const miss = (await $.command.run(cmd('go', '3'))).text ?? ''
  expect(miss).toContain('找不到對應的分頁')
  expect(miss).toContain('「甲」、「乙」')

  calls.ps = '這不是 JSON'
  expect((await $.command.run(cmd('go', '3'))).text ?? '').toContain('切換失敗')
})

/** agy（Antigravity CLI）的一列：欄位與 Codex 列相同，沒有待辦清單與 ctx。 */
const AGY_ROW = {
  no: 5, host: 'vscode', tabTitles: ['草稿審閱'],
  tool: 'agy', id: 'conv-zeta', pid: 1234, pids: [1234, 1235, 333], cwd: 'D:\\work\\zeta', project: 'zeta',
  title: '草稿審閱', state: 'running', since: NOW_S - 75, lastActivity: NOW_S - 4, pendingTools: [], lastError: false,
  startedAt: NOW_S - 600, turn: { startedAt: NOW_S - 75, seconds: 75 },
}

test('agy 的 session：窄版前綴 AG、寬版工具欄 agy、/go 清單寫 agy', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  calls.board = { ...BOARD, counts: { ...BOARD.counts, running: 3 }, sessions: [...BOARD.sessions, AGY_ROW] }
  await $.command.run(cmd('session-board'))
  const wide = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await wide.find({ type: 'Text', text: /^agy\s*$/ })).toBeDefined()
  expect(await wide.find({ type: 'Text', text: /^Claude\s*$/ })).toBeDefined()
  expect(await wide.find({ type: 'Text', text: /草稿審閱/ })).toBeDefined()
  await wide.unmount()
  const narrow = await $.ui.mount({
    plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board',
    props: { ...paneProps('Session 總覽'), bodyColumns: 100 },
  })
  expect(await narrow.find({ type: 'Text', text: /AG 草稿審閱/ })).toBeDefined()
  expect(await narrow.find({ type: 'Text', text: /CX 審查/ })).toBeDefined()
  await narrow.unmount()
  const list = await $.command.run(cmd('go'))
  expect(list.text ?? '').toContain('5. ● 草稿審閱（agy，zeta）')
  expect(list.text ?? '').toContain('2. ▲ 審查（Codex，beta）')
  // VS Code 裡的 agy：和其他工具一樣寫切換請求，帶上 tool
  const go = await $.command.run(cmd('go', '5'))
  expect(go.text).toBe('已請 VS Code 切換到「草稿審閱」')
  const req = JSON.parse(calls.writes.find(w => w.path.endsWith('switch-request.json'))?.text ?? '{}')
  expect(req.tool).toBe('agy')
  expect(req.pids).toEqual([1234, 1235, 333])
})

test('agy 的 ctx 沒有上限：只顯示 token 數，不顯示比例', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  calls.board = { ...BOARD, sessions: [...BOARD.sessions, { ...AGY_ROW, turnCount: 4, ctx: { pct: null, at: NOW_S - 4, tokens: 182400 } }] }
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await ui.find({ type: 'Text', text: /^182k\s*$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /62%/ })).toBeDefined()
  await ui.unmount()
})

/** 虛構的 agy 回合（cockpit_cli.py turns --tool agy 的輸出形狀） */
const AGY_TURNS = {
  now: NOW_S, tzOffset: 28800, tool: 'agy',
  turns: [
    { index: 1, start: NOW_S - 900, seconds: 120, calls: 3, steps: 7, outputTokens: 2400, inputTokens: 90000, tools: 4, interrupted: false, error: false, queued: false, running: false },
    { index: 2, start: NOW_S - 75, seconds: 75, calls: 1, steps: 2, outputTokens: 300, inputTokens: 40000, tools: 1, interrupted: false, error: false, queued: false, running: true },
  ],
}

test('/turn-timeline 編號：agy 帶 --tool agy 與對話 id、Claude 帶 session id；Codex 與沒有的編號說明原因；不帶編號回到本 session', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  calls.board = { ...BOARD, sessions: [...BOARD.sessions, AGY_ROW] }
  calls.turns = AGY_TURNS
  const turnArgv = () => calls.argv.filter(a => a.includes('turns')).pop() ?? []
  const out = await $.command.run(cmd('turn-timeline', '5'))
  expect(out.text ?? '').toContain('回合時間軸')
  expect(turnArgv().slice(-5)).toEqual(['turns', '--tool', 'agy', '--session', 'conv-zeta'])
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'turn-timeline', props: paneProps('回合時間軸') })
  expect(await ui.find({ type: 'Text', text: /5\. 草稿審閱（agy）：2 回合/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /執行中/ })).toBeDefined()
  await ui.unmount()

  await $.command.run(cmd('turn-timeline', '3'))
  expect(turnArgv().slice(-3)).toEqual(['turns', '--session', 'other'])
  expect(turnArgv()).not.toContain('--tool')

  expect((await $.command.run(cmd('turn-timeline', '2'))).text ?? '').toContain('Codex')
  expect((await $.command.run(cmd('turn-timeline', '9'))).text ?? '').toContain('沒有編號 9')

  calls.turns = undefined
  await $.command.run(cmd('turn-timeline'))
  expect(turnArgv().slice(-3)).toEqual(['turns', '--session', 'self-id'])
  const own = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'turn-timeline', props: paneProps('回合時間軸') })
  expect(await own.find({ type: 'Text', text: /本 session：0 回合/ })).toBeDefined()
  await own.unmount()
  // 編號指到自己：等同本 session
  await $.command.run(cmd('turn-timeline', '1'))
  expect(turnArgv().slice(-3)).toEqual(['turns', '--session', 'self-id'])
})

const ALL_PANES = ['agent-board', 'edit-heatmap', 'file-tree', 'read-map', 'session-board', 'skill-board', 'turn-timeline', 'worktree-map']

test('/cockpit 一次開啟全部面板，close 全部關閉', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const out = await $.command.run(cmd('cockpit'))
  expect(out.text ?? '').toContain('已開啟 8 個面板')
  expect(out.text ?? '').toContain('技能清單')
  expect([...calls.opened].sort()).toEqual(ALL_PANES)
  const closed = await $.command.run(cmd('cockpit', 'close'))
  expect(closed.text ?? '').toContain('已關閉全部')
  expect([...calls.closed].sort()).toEqual(ALL_PANES)
})

test('/cockpit 只開設定裡勾選的面板；close 仍然全部關閉', { options: { cockpitEdits: false, cockpitReads: false, cockpitTurns: false, cockpitWorktrees: false, cockpitTree: false, cockpitSkills: false } }, async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const out = await $.command.run(cmd('cockpit'))
  expect(out.text ?? '').toContain('已開啟 2 個面板')
  expect([...calls.opened].sort()).toEqual(['agent-board', 'session-board'])
  await $.command.run(cmd('cockpit', 'close'))
  expect([...calls.closed].sort()).toEqual(ALL_PANES)
})

test('/cockpit 全部面板都不勾時提示，不開任何面板', { options: { cockpitBoard: false, cockpitAgents: false, cockpitEdits: false, cockpitReads: false, cockpitTurns: false, cockpitWorktrees: false, cockpitTree: false, cockpitSkills: false } }, async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const out = await $.command.run(cmd('cockpit'))
  expect(out.text ?? '').toContain('沒有勾選任何面板')
  expect(calls.opened).toEqual([])
})

test('技能清單：分使用者層與入口資料夾列出，點一列展開描述、再點收合', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  await $.command.run(cmd('skill-board'))
  expect(calls.argv.some(a => a.includes('skills') && a.includes('D:\\work\\alpha'))).toBe(true)
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'skill-board', props: paneProps('技能清單') })
  expect(await ui.find({ type: 'Text', text: /使用者層 2 個/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /入口資料夾 1 個/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /接續主題前重建現況/ })).toBeUndefined()
  await ui.press({ key: 'skill:user:recall' })
  expect(await ui.find({ type: 'Text', text: /接續主題前重建現況/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /（沒有描述）/ })).toBeUndefined()
  await ui.press({ key: 'skill:entry:deploy' })
  expect(await ui.find({ type: 'Text', text: /（沒有描述）/ })).toBeDefined()
  await ui.press({ key: 'skill:user:recall' })
  expect(await ui.find({ type: 'Text', text: /接續主題前重建現況/ })).toBeUndefined()
  await ui.unmount()
})

test('/cockpit-config：列出八個面板開關，點一列寫回設定；/cockpit 依現在的設定值開面板', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const stored: Record<string, boolean> = { 'haley-cockpit.cockpitTree': false }
  const sets: { key: string; value: unknown }[] = []
  on('config.list', () => ({
    value: Object.entries(stored).map(([key, value]) => ({ key, label: key, kind: 'boolean' as const, value, provider: { kind: 'plugin' as const, name: 'haley-cockpit' }, isLocked: false })),
  }))
  on('config.set', ($, e) => {
    sets.push({ key: e.key, value: e.value })
    stored[e.key] = e.value as boolean
    return { value: e.value }
  })
  const out = await $.command.run(cmd('cockpit-config'))
  expect(out.text ?? '').toContain('/cockpit 面板設定')
  expect(calls.opened).toContain('cockpit-config')
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'cockpit-config', props: paneProps('/cockpit 面板設定') })
  expect(await ui.find({ type: 'Text', text: /已選 7／8/ })).toBeDefined()
  expect(textOf(await ui.find({ key: 'cfg:tree' }))).toContain('[ ] 專案檔案樹')
  expect(textOf(await ui.find({ key: 'cfg:board' }))).toContain('[✔] Session 總覽')
  await ui.press({ key: 'cfg:skills' })
  expect(sets).toEqual([{ key: 'haley-cockpit.cockpitSkills', value: false }])
  await ui.press({ key: 'cfg:tree' })
  expect(sets[1]).toEqual({ key: 'haley-cockpit.cockpitTree', value: true })
  await ui.unmount()
  calls.opened.length = 0
  await $.command.run(cmd('cockpit'))
  expect(calls.opened).not.toContain('skill-board')
  expect(calls.opened).toContain('file-tree')
})

test('技能清單：設定打開「也列 Codex 的 skills」才帶 --codex', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  let codex = false
  on('config.list', () => ({
    value: [{ key: 'haley-cockpit.skillsCodex', label: 'x', kind: 'boolean' as const, value: codex, provider: { kind: 'plugin' as const, name: 'haley-cockpit' }, isLocked: false }],
  }))
  await $.command.run(cmd('skill-board'))
  expect(calls.argv.find(a => a.includes('skills')) ?? []).not.toContain('--codex')
  codex = true
  calls.argv.length = 0
  await $.command.run(cmd('skill-board'))
  expect(calls.argv.find(a => a.includes('skills')) ?? []).toContain('--codex')
})

test('技能清單：設定打開「也列 agy 的 skills」才帶 --agy，且面板另列 agy 一組', async ($, on) => {
  const calls = newCalls()
  calls.skills = {
    ...SKILLS,
    agyDir: 'C:\\Users\\tester\\.gemini\\config\\skills',
    skills: [...SKILLS.skills, { name: 'fake-agy-skill', folder: 'fake-agy-skill', description: '虛構的 agy 技能', source: 'agy', path: 'x', error: null }],
  }
  world(on, calls)
  let agy = false
  // 設定列的完整型別不影響這個測試要驗的事，這裡不重複現有測試已有的型別警告
  on('config.list', () => ({
    value: [{ key: 'haley-cockpit.skillsAgy', label: 'x', kind: 'boolean', value: agy, provider: { kind: 'plugin', name: 'haley-cockpit' }, isLocked: false }] as never,
  }))
  await $.command.run(cmd('skill-board'))
  expect(calls.argv.find(a => a.includes('skills')) ?? []).not.toContain('--agy')
  agy = true
  calls.argv.length = 0
  await $.command.run(cmd('skill-board'))
  expect(calls.argv.find(a => a.includes('skills')) ?? []).toContain('--agy')
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'skill-board', props: paneProps('技能清單') })
  expect(await ui.find({ type: 'Text', text: /agy（選配） 1 個/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /虛構的 agy 技能/ })).toBeUndefined()
  await ui.press({ key: 'skill:agy:fake-agy-skill' })
  expect(await ui.find({ type: 'Text', text: /虛構的 agy 技能/ })).toBeDefined()
  await ui.unmount()
})

test('技能清單：agy 專案層依資料夾分段、同名各自展開；內建預設收合，點標題才列出', async ($, on) => {
  const calls = newCalls()
  const near = 'D:\\work\\alpha\\.agents\\skills'
  const top = 'D:\\work\\.agents\\skills'
  calls.skills = {
    ...SKILLS,
    agyDir: 'C:\\Users\\tester\\.gemini\\config\\skills',
    agyProjectDirs: [near, top],
    agyBuiltinDir: 'C:\\Users\\tester\\.gemini\\antigravity-cli\\builtin\\skills',
    skills: [
      ...SKILLS.skills,
      { name: 'fake-check', folder: 'fake-check', description: '近的那一份', source: 'agyProject', dir: near, path: `${near}\\fake-check`, error: null },
      { name: 'fake-check', folder: 'fake-check', description: '根目錄那一份', source: 'agyProject', dir: top, path: `${top}\\fake-check`, error: null },
      { name: 'fake-builtin', folder: 'fake-builtin', description: '虛構的內建技能', source: 'agyBuiltin', dir: 'x', path: 'x', error: null },
    ],
  }
  world(on, calls)
  await $.command.run(cmd('skill-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'skill-board', props: paneProps('技能清單') })
  expect(await ui.find({ type: 'Text', text: /agy 專案層（選配） 2 個/ })).toBeDefined()
  await ui.press({ key: `skill:agyProject:${top}\\fake-check` })
  expect(await ui.find({ type: 'Text', text: /根目錄那一份/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /近的那一份/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /▶ agy 內建（選配） 1 個/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /fake-builtin/ })).toBeUndefined()
  await ui.press({ key: 'group:agyBuiltin' })
  await ui.press({ key: 'skill:agyBuiltin:fake-builtin' })
  expect(await ui.find({ type: 'Text', text: /虛構的內建技能/ })).toBeDefined()
  await ui.press({ key: 'group:agyBuiltin' })
  expect(await ui.find({ type: 'Text', text: /fake-builtin/ })).toBeUndefined()
  await ui.unmount()
})

test('技能清單：agy 專案層沒有資料夾時說明；沒打開選配時三組都不畫', async ($, on) => {
  const calls = newCalls()
  calls.skills = { ...SKILLS, agyProjectDirs: [], agyBuiltinDir: null }
  world(on, calls)
  await $.command.run(cmd('skill-board'))
  const props = { plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'skill-board', props: paneProps('技能清單') } as const
  const ui = await $.ui.mount(props)
  expect(await ui.find({ type: 'Text', text: /agy 專案層（選配） 0 個/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /沒有 .agents\/skills/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /agy 內建/ })).toBeUndefined()
  await ui.unmount()
  calls.skills = SKILLS
  await $.command.run(cmd('skill-board'))
  const off = await $.ui.mount(props)
  expect(await off.find({ type: 'Text', text: /agy 專案層/ })).toBeUndefined()
  await off.unmount()
})

test('/cockpit-version：顯示版本、安裝方式、更新模式與上次查到的最新版；check 才帶 --check', { options: { updateMode: '可選' } }, async ($, on) => {
  const calls = newCalls()
  calls.version = { kind: 'marketplace', marketplace: 'haley-claude-mods', installed: '1.3.0', latest: '1.3.1', available: true, checkedAt: NOW_S - 600, error: null, now: NOW_S, tzOffset: 28800 }
  world(on, calls)
  const out = await $.command.run(cmd('cockpit-version'))
  const text = out.text ?? ''
  expect(text).toContain('haley-cockpit 1.3.0')
  expect(text).toContain('市集 haley-claude-mods')
  expect(text).toContain('更新模式：可選')
  expect(text).toContain('市集最新版：1.3.1（上次查詢')
  expect(text).toContain('10 分前')
  expect(text).toContain('有新版本')
  expect(calls.argv.find(a => a.includes('version')) ?? []).not.toContain('--check')
  const checked = await $.command.run(cmd('cockpit-version', 'check'))
  expect(checked.text ?? '').toContain('剛剛查詢')
  expect(calls.argv.filter(a => a.includes('version')).pop() ?? []).toContain('--check')
})

test('/cockpit-version：從資料夾載入時說明不檢查更新', async ($, on) => {
  const calls = newCalls()
  calls.version = { kind: 'local', marketplace: null, installed: '1.3.1', latest: null, available: false, checkedAt: null, error: null, now: NOW_S, tzOffset: 28800 }
  world(on, calls)
  const out = await $.command.run(cmd('cockpit-version'))
  expect(out.text ?? '').toContain('haley-cockpit 1.3.1')
  expect(out.text ?? '').toContain('從資料夾載入')
})

test('讀取紀錄面板：列出開場載入、Read 涵蓋行數、推測讀檔與搜尋次數，窄面板不換行', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  await $.command.run(cmd('read-map'))
  expect(calls.argv.some(a => a.includes('reads') && a.includes('self-id'))).toBe(true)
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'read-map', props: paneProps('讀取紀錄') })
  expect(await ui.find({ type: 'Text', text: /開場自動載入 2 檔/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /使用者層/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Read 工具 3 檔、4 次（1 檔只讀部分）/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /120\/300 行/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /README\.md（子代理）/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Bash／PowerShell 推測 1 檔/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Grep 7 次、Glob 2 次/ })).toBeDefined()
  await ui.unmount()
  const narrow = await $.ui.mount({
    plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'read-map',
    props: { ...paneProps('讀取紀錄'), bodyColumns: 72 },
  })
  for (const key of ['f:D:\\work\\alpha\\docs\\規格.md', 's:src/main.py', 'l:D:\\work\\alpha\\CLAUDE.md']) {
    const el = await narrow.find({ key })
    expect(el, key).toBeDefined()
    expect(width(textOf(el)), key).toBeLessThanOrEqual(72)
  }
  await narrow.unmount()
})

test('worktree 面板解析 porcelain 並標出目前所在', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  await $.command.run(cmd('worktree-map'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'worktree-map', props: paneProps('Worktree') })
  expect(await ui.find({ type: 'Text', text: /▶ D:\/work\/alpha / })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /鎖定：正在審查/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /feature\/x/ })).toBeDefined()
})

test('子代理面板列出代理，點一列切換檢視', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const viewed: unknown[] = []
  on('agent.list', () => ({
    value: [
      { id: 'a1', description: '搜尋設定', type: 'Explore', status: 'running' as const },
      { id: 'a2', description: '寫報告', type: 'general-purpose', status: 'completed' as const },
    ],
  }))
  on('ui.view', ($, e) => {
    viewed.push({ ...e })
    return { value: {} }
  })
  await $.command.run(cmd('agent-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'agent-board', props: paneProps('子代理') })
  expect(await ui.find({ type: 'Text', text: /搜尋設定/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /執行中 1/ })).toBeDefined()
  await ui.press({ key: 'a:a1' })
  expect(viewed).toEqual([{ agentId: 'a1' }])
})

test('代理面板：工作流程依階段列出代理，執行中的預設展開、已完成的預設收合，點標題列反轉', async ($, on) => {
  const calls = newCalls()
  calls.agents = RUNS
  world(on, calls)
  on('agent.list', () => ({ value: [] }))
  await $.command.run(cmd('agent-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'agent-board', props: paneProps('代理與工作流程') })
  expect(await ui.find({ type: 'Text', text: /工作流程 audit/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /1\/3 完成/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /盤點（1\/2）/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /彙整（0\/1）/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /比對引用/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /工作流程 2 個（執行中 1）/ })).toBeDefined()
  // 已完成的 run 預設收合：只看得到標題列
  expect(await ui.find({ type: 'Text', text: /工作流程 old-scan/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /已結束的工作/ })).toBeUndefined()
  await ui.press({ key: 'run:run-2' })
  expect(await ui.find({ type: 'Text', text: /已結束的工作/ })).toBeDefined()
  // 執行中的 run 按一下收合
  await ui.press({ key: 'run:run-1' })
  expect(await ui.find({ type: 'Text', text: /比對引用/ })).toBeUndefined()
})

test('代理面板在九十欄左右的窄面板不換行：每列寬度不超過 bodyColumns', async ($, on) => {
  const calls = newCalls()
  calls.agents = RUNS
  world(on, calls)
  on('agent.list', () => ({ value: [{ id: 'a1', description: '搜尋設定', type: 'Explore', status: 'running' as const }] }))
  await $.command.run(cmd('agent-board'))
  // 使用者的實機面板約 88 欄；超過寬度時右對齊的欄位會被擠到下一行（驗收截圖看到過）
  for (const cols of [88, 72]) {
    const ui = await $.ui.mount({
      plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'agent-board',
      props: { ...paneProps('代理與工作流程'), bodyColumns: cols },
    })
    // 熱鍵按鈕（plain Button 前面的「1: 」）會多佔 3 格，標題列按鈕沒有熱鍵
    for (const [key, extra] of [['wa:w1', 0], ['wa:w2', 0], ['wa:w3', 0], ['run:run-1', 0], ['a:a1', 3]] as const) {
      const el = await ui.find({ key })
      expect(el, key).toBeDefined()
      expect(width(textOf(el)) + extra, `${key} 在 ${cols} 欄`).toBeLessThanOrEqual(cols)
    }
    await ui.unmount()
  }
})

test('檔案樹：預設略過 .git，點資料夾展開，點檔名複製絕對或相對路徑', async ($, on) => {
  const calls = newCalls()
  calls.listing = {
    'D:\\work\\alpha': [file('README.md', 2048), dir('src'), dir('.git')],
    'D:\\work\\alpha\\src': [file('main.py', 10)],
  }
  world(on, calls)
  await $.command.run(cmd('file-tree'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'file-tree', props: paneProps('專案檔案樹') })
  expect(await ui.find({ type: 'Text', text: /src\\/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /README\.md/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /2\.0 KB/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /\.git/ })).toBeUndefined()
  // 點檔名：複製絕對路徑
  await ui.press({ key: 'n:D:\\work\\alpha\\README.md' })
  expect(calls.copied).toEqual(['D:\\work\\alpha\\README.md'])
  expect(await ui.find({ type: 'Text', text: /已複製：D:\\work\\alpha\\README\.md/ })).toBeDefined()
  // 點資料夾：展開，不複製
  await ui.press({ key: 'n:D:\\work\\alpha\\src' })
  expect(calls.copied).toHaveLength(1)
  expect(await ui.find({ type: 'Text', text: /main\.py/ })).toBeDefined()
  // 切成相對路徑，再用每列右側的「複製」
  await ui.press({ key: 'fmt' })
  await ui.press({ key: 'c:D:\\work\\alpha\\src\\main.py' })
  expect(calls.copied.at(-1)).toBe('src\\main.py')
  // 顯示全部：.git 出現
  await ui.press({ key: 'all' })
  expect(await ui.find({ type: 'Text', text: /\.git/ })).toBeDefined()
})

/** agy 帳號額度（背景查官方 agy usage 取得）：每一組各自的視窗，5 小時在前；第二組的視窗沒有重置時間（沒用過的群組就是這樣）。
 *  windows 是舊讀取端用的欄位（Gemini 那一組），畫面依 groups 逐組顯示。 */
const AGY_GEMINI = {
  name: 'Gemini Models',
  windows: [
    { id: 'g5', window: '5h', windowMinutes: 300, used: 44, resetsAt: NOW_S + 7200 },
    { id: 'gw', window: 'weekly', windowMinutes: 10080, used: 85, resetsAt: NOW_S + 86400 * 4 },
    { id: 'gx', window: 'monthly', windowMinutes: null, used: null, resetsAt: NOW_S - 60 },
  ],
}
const AGY_OTHER = {
  name: 'Claude and GPT models',
  windows: [
    { id: 'c5', window: '5h', windowMinutes: 300, used: 12, resetsAt: null },
    { id: 'cw', window: 'weekly', windowMinutes: 10080, used: 0.4, resetsAt: null }, // 0.4% 畫面寫 0%，照樣顯示（剛好是 0 才隱藏）
  ],
}
const AGY_USAGE = { seenAt: NOW_S - 30, windows: AGY_GEMINI.windows, groups: [AGY_GEMINI, AGY_OTHER] }

test('總覽面板：用量區 agy 額度每一組都顯示、前面標組名（認不得的視窗照原文、重置後顯示已重置、沒有重置時間的只畫比例）；沒有 agy 額度時不出現', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  await $.command.run(cmd('session-board'))
  const without = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await without.find({ type: 'Text', text: /Codex 7 天/ })).toBeDefined()
  expect(await without.find({ type: 'Text', text: /agy/ })).toBeUndefined()
  await without.unmount()
  calls.board = { ...BOARD, usage: { ...BOARD.usage, agy: AGY_USAGE } }
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await ui.find({ type: 'Text', text: /agy Gemini 5 小時/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /44%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /agy Gemini 7 天/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /85%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /agy Gemini monthly/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /已重置，等下一次回應更新/ })).toBeDefined()
  // 第二組：組名去掉結尾的 models；沒有重置時間，照樣畫比例、不寫倒數、不報錯
  expect(await ui.find({ type: 'Text', text: /agy Claude and GPT 5 小時/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /agy Claude and GPT 7 天/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Models|models/ })).toBeUndefined()
  const otherRow = textOf(await ui.find({ key: 'u-agy-1-0-c5' }))
  expect(otherRow).toContain('12%')
  expect(otherRow).not.toContain('後重置')
  expect(textOf(await ui.find({ key: 'u-agy-0-0-g5' }))).toContain('2時00分後重置')
  // 其他用量照舊
  expect(await ui.find({ type: 'Text', text: /Codex 7 天/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Fable 7 天/ })).toBeDefined()
  await ui.unmount()
})

test('總覽面板：agy 組名讓標籤變長時，用量區的進度條仍對齊、每一列都不超出欄寬（組名很長時標籤截短）', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  // 第三組的名稱很長：標籤放不下時截短（結尾「…」），不把進度條與比例擠到換行
  const longGroup = { name: 'An Unusually Long Group Name Models', windows: [{ id: 'l5', window: '5h', windowMinutes: 300, used: 61, resetsAt: NOW_S + 3600 }] }
  const agy = { ...AGY_USAGE, groups: [...AGY_USAGE.groups, longGroup] }
  calls.board = { ...BOARD, usage: { ...BOARD.usage, agy }, sparks: { c5: new Array(20).fill(5), c7: new Array(28).fill(8), x1: new Array(28).fill(null) } }
  await $.command.run(cmd('session-board'))
  const barStart = (row: string): number => width(row.slice(0, row.search(/[█▏▎▍▌▋▊▉░]/)))
  for (const cols of [140, 120, 100, 90, 70]) {
    const ui = await $.ui.mount({
      plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board',
      props: { ...paneProps('Session 總覽'), bodyColumns: cols },
    })
    const keys = ['u-c5', 'u-c7', 'u-agy-0-0-g5', 'u-agy-0-1-gw', 'u-agy-1-0-c5', 'u-agy-1-1-cw', 'u-agy-2-0-l5']
    const rows = new Map<string, string>()
    for (const key of keys) rows.set(key, textOf(await ui.find({ key })))
    const tooWide = [...rows].filter(([, text]) => width(text) > cols).map(([key]) => `${cols} 欄：${key}`)
    expect(tooWide).toEqual([])
    // 標籤欄一樣寬：Claude 與 agy 各列的進度條從同一格開始
    const starts = keys.map(k => barStart(rows.get(k) ?? ''))
    expect(starts.map(s => `${cols} 欄：${s}`)).toEqual(starts.map(() => `${cols} 欄：${starts[0]}`))
    await ui.unmount()
  }
})

test('總覽面板：agy 額度只有舊的 windows、沒有 groups 時，畫面和以前一樣（只有「agy」，沒有組名）', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  calls.board = { ...BOARD, usage: { ...BOARD.usage, agy: { seenAt: NOW_S - 30, windows: AGY_GEMINI.windows } } }
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await ui.find({ type: 'Text', text: /agy 5 小時/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /agy 7 天/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Gemini/ })).toBeUndefined()
  await ui.unmount()
  // 群組都沒有視窗：整段不出現
  calls.board = { ...BOARD, usage: { ...BOARD.usage, agy: { seenAt: NOW_S - 30, windows: [], groups: [{ name: 'Gemini Models', windows: [] }] } } }
  await $.command.run(cmd('session-board'))
  const none = await $.ui.mount({ plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board', props: paneProps('Session 總覽') })
  expect(await none.find({ type: 'Text', text: /agy/ })).toBeUndefined()
  expect(await none.find({ type: 'Text', text: /Fable 7 天/ })).toBeDefined()
  await none.unmount()
})

/** 用量 0% 不顯示的測試共用：換成指定的用量資料（其餘沿用 BOARD），讓 /session-board 讀到它。 */
function useUsage(calls: Calls, usage: Record<string, unknown>): void {
  calls.board = { ...BOARD, usage }
}

const BOARD_PANE = { plugin: 'haley-cockpit', surface: 'terminal', component: 'Pane', requestId: 'session-board' } as const

test('總覽面板：用量剛好是 0 的視窗不顯示，0.4 照樣顯示寫 0%，null 照舊顯示已重置', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  useUsage(calls, {
    claude: {
      five_hour: { used: 0, resetsAt: NOW_S + 7200 },
      seven_day: { used: 85, resetsAt: NOW_S + 86400 * 3 },
      models: [{ label: 'Fable', used: 0.4, resetsAt: NOW_S + 86400 * 2 }, { label: 'Quill', used: 0.0, resetsAt: NOW_S + 86400 * 2 }],
    },
    codex: { primary: { used: 0, resetsAt: NOW_S + 86400 * 5, windowMinutes: 10080 }, secondary: { used: null, resetsAt: NOW_S - 60, windowMinutes: 300 } },
  })
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ ...BOARD_PANE, component: 'Pane', props: paneProps('Session 總覽') })
  // 0 的視窗：Claude 5 小時、Quill 模型額度、Codex 7 天；整列（含標籤）都不出現
  expect(await ui.find({ key: 'u-c5' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /Claude 5 小時/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /Quill/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /Codex 7 天/ })).toBeUndefined()
  // 有用量的照舊：85%；0.4 顯示成 0%；null 顯示已重置
  expect(textOf(await ui.find({ key: 'u-c7' }))).toContain('85%')
  expect(textOf(await ui.find({ key: 'u-m-Fable' }))).toMatch(/Fable 7 天.*\b0%/)
  expect(textOf(await ui.find({ key: 'u-x2' }))).toContain('已重置，等下一次回應更新')
  await ui.unmount()
})

test('總覽面板：Claude 一組的視窗全是 0 時整組不顯示（含模型額度），也不出現「等第一個回應」的提示；Codex 兩個視窗都是 0 時也不顯示', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  useUsage(calls, {
    claude: {
      five_hour: { used: 0, resetsAt: NOW_S + 7200 },
      seven_day: { used: 0.0, resetsAt: NOW_S + 86400 * 3 },
      models: [{ label: 'Fable', used: 0, resetsAt: NOW_S + 86400 * 2 }],
    },
    codex: { primary: { used: 0, resetsAt: NOW_S + 86400 * 5, windowMinutes: 10080 }, secondary: { used: 0, resetsAt: NOW_S + 3600, windowMinutes: 300 } },
  })
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ ...BOARD_PANE, component: 'Pane', props: paneProps('Session 總覽') })
  for (const label of [/Claude 5 小時/, /Claude 7 天/, /Fable/, /Codex 7 天/, /Codex 5 小時/, /agy/, /用量要等/]) {
    expect(await ui.find({ type: 'Text', text: label })).toBeUndefined()
  }
  // 帳號用量標題與其他區塊不受影響
  expect(await ui.find({ type: 'Text', text: /帳號用量/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /停滯門檻/ })).toBeDefined()
  await ui.unmount()
})

test('總覽面板：沒有任何 Claude 用量資料時，照舊顯示「要等 API 回應」的提示（資料是 0 不算沒有資料）', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  useUsage(calls, { claude: { models: [] }, codex: null })
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ ...BOARD_PANE, component: 'Pane', props: paneProps('Session 總覽') })
  expect(await ui.find({ type: 'Text', text: /Claude 用量要等任一個 session 收到 API 回應後才有數字/ })).toBeDefined()
  await ui.unmount()
})

test('總覽面板：agy 每一組逐視窗隱藏 0，整組都是 0 時連組名一起不顯示；全部是 0 時整段不出現', async ($, on) => {
  const calls = newCalls()
  world(on, calls)
  const gemini = { name: 'Gemini Models', windows: [
    { id: 'g5', window: '5h', windowMinutes: 300, used: 0, resetsAt: NOW_S + 7200 },
    { id: 'gw', window: 'weekly', windowMinutes: 10080, used: 44, resetsAt: NOW_S + 86400 },
  ] }
  const other = { name: 'Claude and GPT models', windows: [
    { id: 'c5', window: '5h', windowMinutes: 300, used: 0, resetsAt: null },
    { id: 'cw', window: 'weekly', windowMinutes: 10080, used: 0, resetsAt: null },
  ] }
  useUsage(calls, { ...BOARD.usage, agy: { seenAt: NOW_S - 30, windows: gemini.windows, groups: [gemini, other] } })
  await $.command.run(cmd('session-board'))
  const ui = await $.ui.mount({ ...BOARD_PANE, component: 'Pane', props: paneProps('Session 總覽') })
  expect(await ui.find({ type: 'Text', text: /agy Gemini 5 小時/ })).toBeUndefined()
  expect(textOf(await ui.find({ key: 'u-agy-0-1-gw' }))).toContain('agy Gemini 7 天')
  expect(textOf(await ui.find({ key: 'u-agy-0-1-gw' }))).toContain('44%')
  expect(await ui.find({ type: 'Text', text: /agy Claude and GPT/ })).toBeUndefined()
  await ui.unmount()
  // 每一組都是 0：agy 整段不出現，其他用量照舊
  const allZero = { ...gemini, windows: gemini.windows.map(w => ({ ...w, used: 0 })) }
  useUsage(calls, { ...BOARD.usage, agy: { seenAt: NOW_S - 30, windows: allZero.windows, groups: [allZero, other] } })
  await $.command.run(cmd('session-board'))
  const none = await $.ui.mount({ ...BOARD_PANE, component: 'Pane', props: paneProps('Session 總覽') })
  expect(await none.find({ type: 'Text', text: /agy/ })).toBeUndefined()
  expect(await none.find({ type: 'Text', text: /Fable 7 天/ })).toBeDefined()
  await none.unmount()
})
