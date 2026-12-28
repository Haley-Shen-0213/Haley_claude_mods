// 路徑： types\index.d.ts
// haley-cockpit 的 $.state 契約：各面板讀的資料（collector\cockpit_cli.py 的 JSON 輸出形狀）與面板自己的狀態。

export type CockpitWindow = { used: number | null; resetsAt: number | null; windowMinutes?: number | null }

/** 模型專屬的每週額度（例如 Fable），來自官方 /usage 的背景查詢 */
export type CockpitModelLimit = { label: string; used: number | null; resetsAt: number | null; seenAt: number | null }

/** agy（Antigravity CLI）帳號額度的一個視窗，來自官方 `agy usage --json` 的背景查詢；window 是 agy 給的原文（5h、weekly），windowMinutes 認不得時是 null */
export type CockpitAgyWindow = CockpitWindow & { id: string; window: string }

/** agy 額度的一個群組（例如「Gemini Models」）：windows 依視窗長短排好，沒有重置時間的視窗 resetsAt 是 null */
export type CockpitAgyGroup = { name: string; windows: CockpitAgyWindow[] }

export type CockpitUsage = {
  claude: { five_hour?: CockpitWindow; seven_day?: CockpitWindow; models?: CockpitModelLimit[] }
  codex: { primary: CockpitWindow | null; secondary: CockpitWindow | null; plan?: string | null; ts?: number | null } | null
  /** groups 是全部群組（依 agy 給的順序），畫面逐組顯示，每組前面標組名（群組名稱去掉結尾的 Models）；
   * windows 只為舊的讀取端保留（Gemini 那一組，沒有就第一組），新的讀取端請讀 groups；
   * 沒裝 agy、沒登入或太久沒查到時是 null 或沒有這個欄位 */
  agy?: { seenAt: number; windows: CockpitAgyWindow[]; groups: CockpitAgyGroup[] } | null
}

export type CockpitPlan = { done: number; total: number; current: string | null; startedAt: number | null; eta: number | null }

/** 沒有待辦清單的 session 有工作流程（Workflow 工具）在跑時，總覽的進度條改用代理的完成數 */
export type CockpitWorkflowSummary = { name: string; done: number; total: number; running: number; stalled: number; startedAt: number | null }

export type CockpitSession = {
  tool: 'claude' | 'codex' | 'agy'
  id: string | null
  /** 固定的編號（依 session 啟動時間排）：/go 編號、狀態列清單、各面板用同一套 */
  no: number
  pid: number
  pids: number[]
  cwd: string | null
  project: string
  title: string
  state: string
  since?: number | null
  lastActivity: number | null
  pendingTools: string[]
  lastError: boolean
  startedAt: number | null
  plan?: CockpitPlan | null
  workflow?: CockpitWorkflowSummary | null
  turnCount?: number
  turn?: { startedAt: number | null; seconds: number; calls?: number; outputTokens?: number; tools?: number }
  model?: string | null
  /** session 在哪種終端機裡：vscode＝VS Code 整合終端機；wt＝鏈上看得到 Windows Terminal；console＝其他（例如從開始功能表開的 cmd） */
  host?: 'vscode' | 'wt' | 'console'
  /** 終端機分頁可能顯示的名稱，給切換程式比對 */
  tabTitles?: string[]
  /** 登記檔裡自動產生的代號（例如 myproject-8e），不是標題；標題在 title */
  slug?: string
  /** VS Code 擴充回報的終端機名稱（和分頁清單相同）；沒裝擴充或不在 VS Code 時沒有 */
  terminal?: string
  terminalIndex?: number | null
  window?: string
  /** context 使用比例：Claude 取自該 session 紀錄檔最後一次請求，Codex 取自 rollout 的 token 事件（Codex 只有 pct、at）；
   * agy 沒有可靠的上限，只有 tokens（最後一次模型回應的輸入 token），pct 是 null、沒有 size */
  ctx?: {
    pct: number | null
    at: number | null
    /** 最後一次請求的輸入 token（含快取） */
    tokens?: number
    /** 比例的分母（上限）：自動壓縮門檻，沒開自動壓縮時是模型上限；由狀態列反推，還推不出來時沒有（舊快取時是模型上限） */
    size?: number
    /** 模型上限（狀態列的 context_window_size） */
    window?: number | null
  } | null
}

/** 不在終端機裡的 session（例如 VS Code 的 Claude 面板在背景開的）：不列進總覽，只告知有幾個 */
export type CockpitOther = { tool: string; pid: number; entrypoint: string | null; state: string; project: string }

export type CockpitSparks = { c5: (number | null)[]; c7: (number | null)[]; x1: (number | null)[] }

export type CockpitBoard = {
  now: number
  tzOffset: number
  stallMinutes: number
  sessions: CockpitSession[]
  counts: { running: number; idle: number; stalled: number; unknown: number }
  others?: CockpitOther[]
  usage: CockpitUsage
  sparks?: CockpitSparks
}

export type CockpitEdit = { path: string; count: number; lastAt: number | null; sessions: number }
export type CockpitEdits = { now: number; tzOffset: number; files: CockpitEdit[]; total: number }

/** 一個被 Read 工具讀過的檔案。complete：true＝讀完、false＝只讀部分、null＝沒有行數資訊 */
export type CockpitReadFile = { path: string; count: number; lastAt: number | null; total: number | null; lines: number; complete: boolean | null; main: boolean }
export type CockpitReads = {
  now: number
  tzOffset: number
  loaded: { path: string; type: string; at: number | null }[]
  files: CockpitReadFile[]
  total: number
  shell: { path: string; count: number; lastAt: number | null }[]
  searches: Record<string, number>
  agents: number
  error?: string
}

export type CockpitTurn = {
  index: number
  start: number | null
  seconds: number
  calls: number
  outputTokens: number
  inputTokens: number
  tools: number
  interrupted: boolean
  error: boolean
  queued: boolean
  running: boolean
  /** 只有 agy：這一回合除了使用者輸入以外的步驟數 */
  steps?: number
}
export type CockpitTurns = { now: number; tzOffset: number; turns: CockpitTurn[]; tool?: 'agy'; error?: string }
/** /turn-timeline 編號 指定的對象；label 是面板標題用的「編號. 名稱（工具）」 */
export type CockpitTurnsTarget = { tool: 'claude' | 'agy'; id: string; label: string }

export type CockpitWorktree = {
  path: string
  head: string | null
  branch: string | null
  detached: boolean
  bare: boolean
  locked: string | null
  prunable: string | null
  isCurrent: boolean
}
export type CockpitWorktrees = { root: string; items: CockpitWorktree[] }

/** 工作流程派出的一個代理（資料來自它在 session 資料夾底下的 meta 與對話紀錄） */
export type CockpitWorkflowAgent = {
  id: string
  phase: string
  description: string
  type: string
  state: 'done' | 'running' | 'stalled' | 'pending'
  startedAt: number | null
  lastActivity: number | null
  seconds: number
  tools: number
  lastTool: string | null
  outputTokens: number
}
export type CockpitWorkflowRun = {
  runId: string
  name: string
  summary: string
  taskId: string | null
  startedAt: number | null
  endedAt: number | null
  state: 'done' | 'running' | 'stalled'
  counts: { done: number; running: number; stalled: number; pending: number }
  total: number
  outputTokens: number
  agents: CockpitWorkflowAgent[]
}
export type CockpitAgentsData = { now: number; tzOffset: number; runs: CockpitWorkflowRun[]; error?: string }

/** 一份面板資料：最後一次成功的結果、最後一次的錯誤（成功後清掉）、成功的時間（毫秒）。 */
export type CockpitLoad<T> = { data: T | null; error: string | null; loadedAt: number | null }

export type CockpitAgentTime = { startedAt: number; endedAt: number | null }

/** 檔案樹的一個項目 */
/** cockpit_cli.py startup：安裝方式、版本與是否有新版（v1.2.0 自動更新）。 */
export type CockpitStartup = {
  kind: 'marketplace' | 'local'
  marketplace: string | null
  installed: string | null
  latest: string | null
  available: boolean
  asked: boolean
  launcherWritten: boolean
  error: string | null
}
export type CockpitUpdateApply = { ok: boolean; message: string }
/** cockpit_cli.py version：/cockpit-version（v1.3.1）。 */
export type CockpitVersion = {
  kind: 'marketplace' | 'local'
  marketplace: string | null
  installed: string | null
  latest: string | null
  available: boolean
  checkedAt: number | null
  checkedNow: boolean
  error: string | null
  now: number
  tzOffset: number
}

/** cockpit_cli.py skills：使用者層（user）與入口資料夾層（entry）的 skill（v1.3.0）。 */
export type CockpitSkill = { name: string; folder: string; description: string; source: 'user' | 'entry' | 'codex' | 'agy' | 'agyProject' | 'agyBuiltin'; dir: string; path: string; error: string | null }
export type CockpitSkills = { now: number; userDir: string; entryDir: string | null; codexDir: string | null; agyDir: string | null; agyProjectDirs: string[] | null; agyBuiltinDir: string | null; skills: CockpitSkill[] }

export type CockpitTreeEntry ={ name: string; kind: 'file' | 'dir' | 'other'; size: number }

declare module 'claude-code' {
  interface PluginState {
    'haley-cockpit': {
      board: CockpitLoad<CockpitBoard>
      edits: CockpitLoad<CockpitEdits>
      editsAll: boolean
      reads: CockpitLoad<CockpitReads>
      turns: CockpitLoad<CockpitTurns>
      turnsTarget: CockpitTurnsTarget | null
      worktrees: CockpitLoad<CockpitWorktrees>
      agentTimes: Record<string, CockpitAgentTime>
      workflows: CockpitLoad<CockpitAgentsData>
      flippedRuns: string[]
      notice: string | null
      treeRoot: string | null
      treeOpen: string[]
      treeDirs: Record<string, CockpitTreeEntry[]>
      treeAbs: boolean
      treeHidden: boolean
      treeNotice: string | null
      treeError: string | null
      skills: CockpitLoad<CockpitSkills>
      skillOpen: string[]
      configNotice: string | null
    }
  }
}
