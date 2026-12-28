# Haley Claude Mods

給在 Windows 上同時開很多個 Claude Code、Codex、agy（Antigravity CLI）session 的人：在一個畫面看到每個 session 的進度與帳號用量，點一下就切過去。自製工具，非官方。

| 資料夾 | 是什麼 |
|---|---|
| [`haley-cockpit/`](haley-cockpit/) | Claude Code mod「駕駛艙」：八個面板、session 切換指令，另附一支狀態列程式 |
| [`vscode-session-switch/`](vscode-session-switch/) | 配套的 VS Code 擴充（選用）：狀態列顯示用量，右側欄列出每個 session 的進度，點一下切到該終端機 |

> ⚠️ **使用前請先讀完〈[免責聲明](#免責聲明)〉。** 這是個人工具，不是官方產品；它會在本機讀取你的 session 紀錄檔。

## 現況

- 可以使用：面板、狀態列、VS Code 擴充都能用，只支援 Windows。最後核對日期：2026-12-28。
- 還沒做的功能列在[開著的工單](https://github.com/Haley-Shen-0213/Haley_claude_mods/issues)。
- 最新版本：[Releases](https://github.com/Haley-Shen-0213/Haley_claude_mods/releases)。
- 進度：[計畫表](docs/計畫表.yaml)與[工單](https://github.com/Haley-Shen-0213/Haley_claude_mods/issues)。看板沒有公開。

## 功能

### 面板與指令

| 指令 | 面板內容 |
|---|---|
| `/cockpit` | 一次開啟設定裡勾選的面板（預設全部八個，上方有分頁可切換）；`/cockpit close` 全部關閉。<br><br><img src="docs/acceptance/01-cockpit.png" alt="/cockpit 的輸出：已開啟 6 個面板" width="720"> |
| `/cockpit-config` | 選擇 `/cockpit` 一次要開哪些面板：每個面板一個開關，點一列（或按編號）切換，馬上生效；也可在 `/config` 或桌面版的外掛設定頁切換。個別指令不受影響。 |
| `/cockpit-version` | 版本查詢：目前版本、安裝方式（市集或從資料夾載入）、更新模式、上次查到的市集最新版與查詢時間；只讀本機紀錄。`/cockpit-version check` 馬上向市集查一次（只限市集安裝，不受一小時一次的限制）。 |
| `/go` | 列出編號的 session；`/go 3` 或 `/go 名稱` 切到那個 session 的終端機。 |
| `/session-board` | 帳號用量（Claude 5 小時／7 天、Fable 等模型額度、Codex、agy 每一組的 5 小時／7 天額度）與所有 session（Claude、Codex、agy）的狀態、進度、context 比例；點一列切到該 session 的終端機（VS Code 或 Windows Terminal）。<br><br><img src="docs/acceptance/03-session-board.png" alt="/session-board：帳號用量與 session 清單" width="720"> |
| `/agent-board` | 子代理與工作流程派出的代理：依階段分組，顯示進度、狀態與已執行時間。<br><br><img src="docs/acceptance/04-agent-board.png" alt="/agent-board：工作流程的代理清單" width="720"> |
| `/edit-heatmap` | 本 session 各檔案被 Edit／Write 修改的次數排行。<br><br><img src="docs/acceptance/05-edit-heatmap.png" alt="/edit-heatmap：編輯熱點" width="720"> |
| `/read-map` | 本 session（含子代理）讀了哪些檔案：開場自動載入的規範檔、Read 工具的次數與涵蓋行數（完整／部分）、Bash／PowerShell 從指令文字推測的讀檔、Grep／Glob 次數。 |
| `/turn-timeline` | 本 session 每個回合的耗時、輸出 token、API 呼叫與工具次數。`/turn-timeline 3` 看編號 3（與 `/go` 相同）的 Claude 或 agy session；agy 的「呼叫」是模型回應的次數。Codex 目前不支援。<br><br><img src="docs/acceptance/06-turn-timeline.png" alt="/turn-timeline：回合時間軸" width="720"> |
| `/worktree-map` | 目前 repo 的 git worktree、分支與 HEAD，標出本 session 所在的那一個。<br><br><img src="docs/acceptance/07-worktree-map.png" alt="/worktree-map：git worktree 對照" width="720"> |
| `/file-tree` | 專案檔案樹：點資料夾展開，點檔名或「複製」複製路徑（絕對或相對）。<br><br><img src="docs/acceptance/02-file-tree.png" alt="/file-tree：專案檔案樹" width="720"> |
| `/skill-board` | 技能清單：列出使用者層（`~/.claude/skills`）與入口資料夾層（開 session 的資料夾底下 `.claude/skills`）的 skills，點一列展開或收合描述。設定打開「技能清單：也列 Codex 的 skills」時，另外列出 `~/.agents/skills`；打開「技能清單：也列 agy 的 skills」時，另外列出 agy 的三組：使用者層 `~/.gemini/config/skills`、專案層（入口資料夾往上到 repo 根目錄的 `.agents/skills`）、內建（預設收合，點標題展開）（兩個都預設關）。 |

數字怎麼算、有哪些推定，寫在〈[判斷規則](#判斷規則)〉。

### 狀態列（選用）

```
Claude 5h █████▍░░░░ 54% 2時12分後重置  7d ████▎░░░░░ 43% 4天22時後重置  Fable 7d ███▊░░░░░░ 38% │ Codex 7d ███▌░░░░░░ 35%
ctx ███▍░░░░░░ 34% /400k · $3.42 │ session 5：執行中 3 · 閒置 2 · 停滯 0
1:○ 甲專案  2:● 乙專案  3:○ 丙專案  4:● 丁專案  5:● 戊專案
```

- 顏色：低於 50% 綠、50～80% 黃、超過 80% 紅（面板相同）。
- 用量是 0% 的視窗不顯示，整組都是 0% 時連組名也不顯示。原始值剛好是 0 才隱藏，0.4% 這類畫面上寫 0% 的照樣顯示；重置後還沒有新數字的「已重置」也照舊顯示。全部視窗都是 0% 時，整個第 1 行不印。
- 有 agy 額度時，第 1 行最後每一組多一段，例如 `│ agy Gemini 5h ████▍░░░░░ 44%  7d ██▌░░░░░░░ 25% │ agy Claude and GPT 5h █░░░░░░░░░ 12%  7d ▍░░░░░░░░░ 4%`。組名是群組名稱去掉結尾的 `Models`；沒有重置時間的視窗只畫比例；查不到 agy 額度時整段不出現。
- 放不下時先拿掉重置倒數，再縮短進度條；縮到最短仍放不下，就維持最短的寫法。
- 指令最後可加旗標：`--list` 多顯示一行「編號:狀態點 名稱」的 session 清單，目前這個 session 加粗，放不下的收成 `+N`，搭配 `/go 編號` 快速切換；`--hide-usage` 不顯示用量那一行，適合已經用 VS Code 擴充看用量的人。

### VS Code 擴充（選用）

狀態列右側顯示用量；右側欄「Claude 駕駛艙」每個 session 一條進度條，名稱和終端機分頁相同，點一下切到該終端機（VS Code 或 Windows Terminal）。完整說明見 [`vscode-session-switch/README.md`](vscode-session-switch/README.md)。

## 安裝與啟動

不需要 `.env`，也不需要任何金鑰。

### 需求

- Windows 10／11（偵測程序用的是 Windows API；在其他系統目前讀不到任何 session）
- Claude Code 2.1.287 以上（mod API）
- Python 3.10 以上（只用標準函式庫，不需安裝套件）
- Windows PowerShell 5.1（Windows 內建；切換 Windows Terminal 分頁時使用）
- 選用：Codex CLI（顯示 Codex 的 session 與額度）、agy（Antigravity CLI，顯示 agy 的 session 與額度）、VS Code（點一列切換 VS Code 終端機）、Windows Terminal（點一列切換分頁）

最近一次核對（2026-12-28）用的版本：Windows 11、Claude Code 2.1.358、Codex CLI 0.180.0、agy 1.6.4、VS Code 1.151.1、Python 3.15.2。自動測試另外在 Python 3.13 執行。

### 安裝 mod

**方法一：從本 repo 安裝。** 在 Claude Code 的提示列輸入：

```
/plugin install haley-cockpit --marketplace Haley-Shen-0213/Haley_claude_mods
```

或在終端機執行：

```
claude plugin install haley-cockpit --marketplace Haley-Shen-0213/Haley_claude_mods
```

**方法二：下載 ZIP 或 clone 後，從資料夾載入**（ZIP 在本 repo 的 Releases 頁；方便自行修改，存檔就會熱重載）。在 `~/.claude/settings.json` 加入下面這段，路徑換成解壓縮或 clone 後 `haley-cockpit` 資料夾的位置，之後新開的 session 都會載入：

```json
{
  "env": { "CLAUDE_CODE_PLUGIN_DIRS": "C:/path/to/Haley_claude_mods/haley-cockpit" }
}
```

裝好後新開一個 session，輸入 `/cockpit`，看得到面板就是成功。

### 設定

在 `/config` 裡 haley-cockpit 的欄位：

- `stallMinutes`：停滯門檻（分鐘），預設 10；狀態列也讀這個值。
- `python`：執行收集程式用的 Python，預設 `python`；不在 PATH 上時填完整路徑。
- `updateMode`（更新模式）：`不問不做`（預設）、`可選`、`全自動`。見下方〈自動更新〉。
- `skillsCodex`（技能清單：也列 Codex 的 skills）：預設關。
- `skillsAgy`（技能清單：也列 agy 的 skills）：預設關。打開時列三組：使用者層 `~/.gemini/config/skills`；專案層 `.agents/skills`（也認 `.agent`、`_agents`、`_agent`），從入口資料夾往上找到 repo 根目錄為止，不在 repo 內就只看入口資料夾，`skills.json` 另外登記的位置不列；內建 `~/.gemini/antigravity-cli/builtin/skills`，列的是 agy 附的檔案，實際掛載哪些由 agy 決定。
- `cockpitBoard`、`cockpitAgents`、`cockpitEdits`、`cockpitReads`、`cockpitTurns`、`cockpitWorktrees`、`cockpitTree`、`cockpitSkills`（/cockpit 開啟：各面板）：預設全開；用 `/cockpit-config` 切換最方便。

### 自動更新

v1.2.0 起提供，只對方法一有效：

- 用方法一安裝後第一次開啟 mod，會問你要不要開啟自動更新；不選或關掉視窗就維持「不問不做」。之後在 `/config` 的「更新模式」修改。
- 「可選」：開啟 mod 時發現新版會先問你；「全自動」：直接更新並提示。新版在執行 `/reload-plugins` 或重開 session 後生效。
- 查新版與更新都是執行官方的 `claude plugin marketplace update`、`claude plugin update`，同一台電腦一小時內只查一次。
- 用方法二（從資料夾載入）時不檢查更新，請自己更新資料夾內容。
- Claude Code 本身也有市集的自動更新開關（`/plugin` → Marketplaces，第三方市集預設關，開了不會先問）；兩者擇一使用即可。
- Claude 桌面版：在「設定 → 外掛程式 → Haley cockpit → 設定」分頁也能切換更新模式。

<img src="docs/acceptance/08-update-mode.png" alt="Claude 桌面版的外掛設定：Haley cockpit 1.2.0 來自 haley-claude-mods，更新模式三選一" width="720">

### 裝狀態列（選用）

先開啟一次 Claude Code 讓 mod 載入（v1.2.0 起，mod 每次載入都會在 `~/.claude/haley-cockpit/statusline_launcher.py` 寫一支啟動程式，指向目前載入的版本），再在 `~/.claude/settings.json` 加入下面這段，`C:/Users/你的帳號` 換成你的使用者資料夾並使用正斜線（Windows 上 Claude Code 會經 Git Bash 執行這個指令）：

```json
{
  "statusLine": {
    "type": "command",
    "command": "python -X utf8 -B C:/Users/你的帳號/.claude/haley-cockpit/statusline_launcher.py --list",
    "refreshInterval": 30
  }
}
```

`--list` 會多顯示一行 session 清單，不需要可以拿掉。方法一、方法二都用這個寫法：方法一的外掛放在 Claude Code 的外掛快取資料夾，路徑會隨版本改變，啟動程式會自動跟上。

### 裝 VS Code 擴充（選用）

本專案不附打包好的 `.vsix`，也不會自動改你的 VS Code；要用的話自己打包並安裝（在解壓縮或 clone 後的資料夾裡執行）：

```
cd vscode-session-switch
python pack.py            # 在系統暫存資料夾產生 .vsix，並印出路徑
code --install-extension <上一步印出的 .vsix 路徑>
```

安裝或升級後，在每個已開啟的 VS Code 視窗執行一次「Developer: Reload Window」。移除：`code --uninstall-extension haley-shen-0213.haley-session-switch`。完整說明與設定見 [`vscode-session-switch/README.md`](vscode-session-switch/README.md)。

### 移除

1. 方法一：`/plugin uninstall haley-cockpit`；方法二：從 `settings.json` 刪掉 `CLAUDE_CODE_PLUGIN_DIRS`。
2. 有設定狀態列的話，從 `settings.json` 刪掉 `statusLine`。
3. 刪除 `~/.claude/haley-cockpit/` 資料夾。

## 測試

```
claude plugin validate haley-cockpit
claude plugin test haley-cockpit
python -X utf8 -B -m unittest discover -s haley-cockpit/collector/tests -v
node vscode-session-switch/test/lib-test.js
node vscode-session-switch/test/run-test.js
```

測試資料一律用虛構名稱；測試不會碰真正的用量快取（資料夾導到暫存區，結束時刪除）。

每個原始碼檔第一行的「路徑」相對於該元件自己的資料夾（`haley-cockpit/` 或 `vscode-session-switch/`）。

前兩個指令需要裝好並登入 Claude Code，只在本機執行；後三個在每個 PR 由 GitHub Actions 自動執行。

## 部署

無。沒有伺服器，直接裝在使用者自己的 Windows 電腦；更新方式見〈[自動更新](#自動更新)〉。

## 文件入口

- [CHANGELOG.md](CHANGELOG.md)：每一版改了什麼（v1.4.3 起；更早的看 [Releases](https://github.com/Haley-Shen-0213/Haley_claude_mods/releases)）
- [vscode-session-switch/README.md](vscode-session-switch/README.md)：VS Code 擴充的設定、運作方式與限制
- [docs/計畫表.yaml](docs/計畫表.yaml)：計畫與完成證據
- 本 repo 沒有 `AGENTS.md`、檔案地圖與規格書；行為的細節寫在下面兩節。

## 判斷規則

- **執行中／閒置**：Claude 看 `~/.claude/sessions/<pid>.json` 的狀態；Codex 看最後一個任務事件是不是 `task_started`；agy 看對話摘要資料庫的 `status`（`RUNNING` 或 `IDLE`），剛開、還沒開始對話的算閒置。
- **停滯**：執行中，但超過門檻（預設 10 分鐘，可在 `/config` 調整）沒有新紀錄。
- **預估剩餘時間**：有待辦清單時，依「已耗時 ÷ 已完成 × 未完成」估算；沒有清單顯示「無計畫」。沒有清單但有工作流程在跑時，進度改看代理的完成數。
- **名稱與標題**：Claude 取自紀錄檔裡 Claude Code 自己產生的標題，`/rename` 取過名字的以自訂名稱為準；在 VS Code 終端機裡的 session，名稱用終端機分頁名稱（需要 VS Code 擴充）。Codex 取自 `~/.codex/session_index.jsonl` 的 thread 名稱。agy 取自對話摘要資料庫的標題。
- **context 比例**：最後一次請求的輸入 token（含快取）除以上限，旁邊標上限（例：`84% /400k`）；上限是自動壓縮門檻，沒開自動壓縮時是模型上限，與官方狀態列的 `used_percentage` 同一個基準。狀態列輸入只給模型上限、沒給門檻，所以由同一份輸入的 token 數 ÷ 比例反推：比例是整數，一次只能算出一個區間，同一個 session 多次回報取交集，區間夠窄（比例約 10% 以上）才定出上限，取區間內最整的數；還推不出來時只顯示比例。總覽與 VS Code 側欄用同一個上限，欄寬不夠時上限寫在面板下方說明。剛 `/compact` 完、下一次請求之前留白。agy 找不到可靠的 context 上限，只顯示最後一次模型回應的輸入 token 數（`input_tokens`＋`cache_read_tokens`，例如 `182k`），不顯示比例。
- **agy 的回合**：讀對話的步驟紀錄 `brain/<對話 id>/.system_generated/logs/transcript.jsonl`（一列一個步驟），只取步驟編號、種類、狀態、時間、token 數與工具呼叫的筆數。種類是 `USER_INPUT` 的步驟開始一回合，其他步驟依步驟編號歸到它前面最近的使用者輸入（步驟偶爾不照編號順序寫入）。呼叫數＝模型回應（`PLANNER_RESPONSE`）的次數；工具次數＝這些回應裡的工具呼叫筆數；回合裡有 `ERROR_MESSAGE` 步驟標為錯誤。最後一回合是否執行中看對話摘要資料庫的 `status`。只在面板（`/session-board`、`/turn-timeline`）解析，狀態列不讀步驟紀錄。
- **用量**：每個 session 只知道自己最近一次回應時的數字，閒置 session 的狀態列仍會一直重畫舊數字。本工具記住每個 session 上次回報的值，值有變才代表剛收到新回應並採用，比原本低也照用（例如用了清除券之後）；值沒變的不採用。session 第一次回報時分不出新舊，比目前的數字高才採用；所以用量降低後才新開的 session，低數字最慢等下一次官方查詢（約 5 分鐘）才會出現。用量快取讀不到時不寫入、保留舊內容；內容壞掉時把壞檔改名留著再重建，兩種情況狀態列都會提示。用量是 0% 的視窗不顯示，整組都是 0% 時連組名不顯示（狀態列與 `/session-board` 相同；只影響畫面，用量快取照常記錄）。Codex 的額度從最近修改的紀錄檔讀，VS Code、子代理裡的 Codex 也算。Fable 這類模型專屬額度，由背景定期執行官方 `/usage` 取得（見免責聲明第 4 點）；同一次也更新 5 小時與 7 天，數字沒變時照樣更新時間。`/usage` 有用量的行讀不到（例如官方改了格式）時，狀態列的 Claude 那段最後會寫「/usage 有 N 行讀不到，數字可能過期」；讀不到的是 5 小時或 7 天時舊數字照留，是單一模型時先不顯示那個模型。
- **讀取紀錄**：分段讀到檔尾也算完整（行數取聯集）；Grep／Glob 只有搜尋條件，只計次數；Bash／PowerShell 是從指令文字推測，腳本裡讀的檔看不到，也可能多列。讀過不等於讀懂，只表示內容進過 context。
- **工作流程的代理**：官方的子代理清單不含工作流程派出的代理，所以直接讀 session 資料夾底下各代理的描述檔與對話紀錄；最後一列是結束回合的結果就算完成。
- **Codex 的對應**：Codex 紀錄檔沒有程序編號，改用「codex.exe 啟動時間與 rollout 檔名時間相差 15 秒內」對應；用 `codex resume` 接續的舊 session 可能對應不到。
- **agy 的對應**：agy 的命令列沒有對話 id，改用 agy 自己的日誌：每個 agy 程序寫一份 `log/cli-<啟動時間>.log`，開頭記著程序編號，建立或接續對話時記著對話 id。以「檔名時間與 agy.exe 啟動時間相差 15 秒內、日誌裡的程序編號相同」找到日誌，取最後一個對話 id；再看那個對話的鎖檔（`presence/<id>.lock`）是否被鎖住來核對，沒被鎖住就不採用。日誌對不到的程序只剩一個、沒人認領的被鎖對話也只剩一個時，用排除法配對；其他情況顯示「未對應」。檢查鎖檔只開檔讀 1 個位元組後立刻關閉，自己不上鎖，不影響 agy 取得或釋放鎖。
- **agy 額度**：背景最多每 5 分鐘執行一次官方 `agy usage --json`（本機指令，不呼叫模型、不開對話），解析各群組的 5 小時與每週額度，已用比例＝1−剩餘比例（`remaining_fraction`），寫進用量快取的 `agy` 欄位。狀態列、`/session-board` 與 VS Code（狀態列、滑鼠說明、側欄）依 agy 給的順序顯示每一組的 5 小時與 7 天，每組前面標組名（群組名稱去掉結尾的 ` Models`，例如 `Gemini`、`Claude and GPT`）；沒有重置時間的視窗（例如沒用過的群組）只顯示比例，不顯示重置時間。VS Code 的狀態列位置有限，每組最多顯示前兩個視窗、最多三組，放不下的在滑鼠說明與側欄看得到。快取的 `windows` 欄位只為舊的讀取端保留（Gemini 那一組，沒有就第一組），畫面讀 `groups`。重置時間已過的視窗顯示「已重置」，要等下一次查詢。找不到 `agy`、執行逾時（45 秒）、結束碼不是 0、輸出解析不了、沒登入時不寫入任何額度數字，也不影響 Claude、Codex 的用量；最近一次成功查詢超過 30 分鐘（例如一直查不到）就整段不顯示。這個查詢與 Claude 的 `/usage` 背景查詢各用自己的鎖檔與時間戳，互不阻擋。
- **編號**：依 session 啟動時間固定編號，與狀態無關；`/go`、狀態列、各面板是同一套。
- **不列入總覽的 session**：不在終端機裡的（例如 VS Code 的 Claude 面板在背景開的），點了也切不過去。
- **切換 Windows Terminal 分頁**：依分頁名稱對應 session 標題；分頁被改過名時用排除法或啟動順序推定（會註明），推定不出唯一一個就不切。只認 Windows Terminal；Windows 不允許背景程式搶前景，視窗不一定能自動帶到最前面。

## 會讀寫哪些檔案

只讀：

- `~/.claude/sessions/*.json`：Claude Code 的存活 session 登記表（狀態、名稱、工作目錄、程序編號）
- `~/.claude/projects/*/<session>.jsonl`：Claude session 紀錄檔；只擷取回合時間、待辦項目、工具名稱、編輯與讀取的檔案路徑、Bash／PowerShell 讀檔指令裡的路徑、讀取行數、token 數，不擷取提示、回覆與檔案內文
- `~/.claude/settings.json`：只讀 `pluginConfigs` 裡本外掛的設定值
- `~/.claude/projects/*/<session>/subagents/workflows/*/agent-*.meta.json`、`agent-*.jsonl`：工作流程代理的描述檔與對話紀錄；只擷取描述、階段、時間、工具名稱與次數、token 數，不擷取內文
- `~/.codex/sessions/**/rollout-*.jsonl`、`~/.codex/session_index.jsonl`：Codex 的紀錄與標題
- `~/.gemini/antigravity-cli/conversation_summaries.db`：agy 的對話摘要資料庫，以唯讀模式開啟；只讀對話 id、標題、狀態、最後修改與最後輸入時間、工作區，不讀對話內文
- `~/.gemini/antigravity-cli/brain/<對話 id>/.system_generated/logs/transcript.jsonl`：agy 對話的步驟紀錄（只讀總覽對應到的對話，或 `/turn-timeline 編號` 指定的那一個）；只取步驟編號、種類、狀態、時間、token 數與工具呼叫的筆數，不擷取內文、思考與工具參數
- `~/.gemini/antigravity-cli/log/cli-*.log`：agy 的日誌；只擷取程序編號、對話 id、工作區路徑三種固定格式的行
- `~/.gemini/antigravity-cli/presence/*.lock`：agy 的鎖檔；開檔讀 1 個位元組後立刻關閉，只用來判斷是否被鎖住，不上鎖、不寫入
- Windows 的程序清單：程序編號、父程序、執行檔名、啟動時間
- 專案資料夾的檔名與檔案大小（`/file-tree` 展開時才讀，只列名稱，不讀檔案內容）
- `~/.claude/skills/*/SKILL.md`、`<入口資料夾>/.claude/skills/*/SKILL.md`（打開選配時加上 Codex 的 `~/.agents/skills/*/SKILL.md`、agy 的 `~/.gemini/config/skills/*/SKILL.md`、入口資料夾到 repo 根目錄每一層的 `.agents/skills/*/SKILL.md`（與 `.agent`、`_agents`、`_agent`）、`~/.gemini/antigravity-cli/builtin/skills/*/SKILL.md`）：`/skill-board` 只讀開頭 `---` 之間的 `name`、`description`，不讀本文與其他檔案
- Windows Terminal 視窗的分頁名稱（UI Automation，只在你點選切換時）

會寫入（全部在 `~/.claude/haley-cockpit/`）：

- `usage.json`、`usage_history.jsonl`：用量快取與走勢樣本（保留 8 天）
- `usage.lock`：寫入 `usage.json` 時的鎖，避免多個 session 同時寫入互相蓋掉（空檔，會一直留著）
- `usage-broken.json`：`usage.json` 內容壞掉時改名留下的那一份（只留最近一次）
- `ctx/<session>.json`：各 Claude session 的狀態列回報的 context 比例、上限（自動壓縮門檻或模型上限）與花費（每個 session 一個小檔，可隨時刪除）
- `terminals/terminals-<程序編號>.json`：VS Code 擴充回報的終端機名稱（每個 VS Code 視窗一份，關閉視窗時刪除）
- `cache/`：紀錄檔的增量解析結果（數字、待辦文字、讀寫過的檔案路徑、工作流程代理的進度；agy 日誌的程序編號、對話 id、工作區路徑；agy 步驟紀錄的各回合時間與數字）
- `switch-request.json`、`switch-ack.json`：和 VS Code 擴充交換的切換請求與回覆
- `switch-context.json`、`switch-context-vscode-<程序編號>.json`：交給 Windows Terminal 切換程式的脈絡（目標與其他 session 的分頁名稱、程序編號、啟動時間）
- `usage-refresh.lock`：背景查詢 Fable 額度時的鎖，避免同時啟動兩個
- `agy-usage-refresh.lock`：背景查詢 agy 額度時的鎖，避免同時啟動兩個（與上一項各自獨立，互不阻擋）；查詢結果寫在 `usage.json` 的 `agy` 欄位（各群組視窗的已用比例、重置時間、查詢時間與嘗試時間）
- `statusline_launcher.py`：狀態列的啟動程式，內容只有目前載入的外掛位置（mod 每次載入時更新）
- `update.json`：自動更新的狀態（是否問過、上次查詢時間與查到的版本）
- `statusline-error.log`：狀態列出錯時的錯誤訊息

除此之外，本工具自己不連網（背景查詢 Fable 額度、查新版與更新時執行的是官方 `claude` 程式，背景查詢 agy 額度時執行的是官方 `agy` 程式，見免責聲明第 4 點），也不修改任何 session 紀錄檔或專案檔案。會改的設定只有本外掛自己的欄位，都透過 Claude Code 的設定介面：第一次詢問自動更新時選了「可選」或「全自動」，會把「更新模式」改成你選的值；在 `/cockpit-config` 點選時，改的是對應的「/cockpit 開啟：…」開關。

## 免責聲明

1. **非官方**：本專案是個人自製的工具，與 Anthropic、OpenAI、Microsoft、Google 沒有任何關係，也未經它們審核、認可或背書。Claude、Claude Code、Codex、ChatGPT、Visual Studio Code、Antigravity 等名稱與商標屬於各自的所有者。
2. **API 可能變動**：Claude Code 的 mod（函式掛鉤外掛）API 目前是搶先體驗（early access），官方註明各版本之間可能變動而不另行通知。本專案只在 Windows 11 與〈需求〉列出的版本用過。其他版本或平台可能部分或完全無法運作。
3. **依現狀提供，不負擔保責任**：本專案依「現狀」提供，不附任何明示或默示的保證，包括但不限於適售性、特定用途適用性與不侵權。因使用或無法使用本專案而產生的任何直接或間接損失，例如資料遺失、帳號用量或費用消耗、工作中斷、設定檔損壞，作者概不負責；使用風險由使用者自行承擔。[MIT 授權條款](LICENSE)中的免責條款同樣適用，以英文原文為準。
4. **會讀取你的 session 紀錄**：為了顯示進度，本工具會在你的電腦上讀取 Claude Code 與 Codex 的 session 紀錄檔（`~/.claude/projects/`、`~/.codex/sessions/` 等），以及 agy 的對話摘要資料庫、日誌與步驟紀錄（`~/.gemini/antigravity-cli/`），這些檔案可能含有你的程式碼、提示與 AI 回覆。所有解析都在本機進行：本工具自己不連網、不上傳，也不修改那些紀錄檔（間接例外有三個：為了顯示 Fable 這類模型專屬額度，背景每 5 分鐘會執行一次官方的 `claude -p /usage` 指令；為了顯示 agy 的額度，背景每 5 分鐘會執行一次官方的 `agy usage --json` 指令，agy 自己每次執行會在 `~/.gemini/antigravity-cli/log/` 留一份日誌；開啟自動更新時，開啟 mod 會執行官方的 `claude plugin marketplace update` 與 `claude plugin update`。連網的都是官方程式，本工具只解析它們印出的文字，不碰你的登入憑證）。面板會在畫面上顯示 session 標題與待辦項目的文字，檔案樹會顯示你的資料夾與檔名，在共用螢幕、錄影或受管理的電腦上使用前，請自行評估風險。完整清單見〈會讀寫哪些檔案〉。
5. **會操作你的視窗**：點選切換到 Windows Terminal 裡的 session 時，本工具會用 Windows 的 UI Automation 讀取 Windows Terminal 視窗的分頁名稱、選取對應的分頁並把視窗帶到前景。只在你主動點選或輸入 `/go` 時才會執行；找不到唯一對應的分頁時不會亂選。
6. **數字是推算的**：用量百分比、重置倒數、預估剩餘時間與停滯判斷，都是依本機紀錄，以及各 session 最近一次收到的回應推算，可能落後，也可能與官方顯示不同。請以官方介面（例如 Claude Code 的 `/usage`）為準，不要依這些數字做計費或排程決策。
7. **不保證維護**：本專案可能隨時停止更新，也可能不經通知修改或移除功能。

## 授權

[MIT](LICENSE)：可以自由使用、修改、再散布，包括商業用途，條件是保留著作權與授權聲明；本專案不提供任何保證。條文以英文原文為準。
