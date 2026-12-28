// 路徑： hooks\skills.tsx
// /skill-board 技能清單（v1.3.0）：列出使用者層（~\.claude\skills）與入口資料夾層（<入口資料夾>\.claude\skills）的 skill，
// 點一列展開或收合它的描述。預設只讀這兩個位置的 SKILL.md 開頭欄位；Codex 的 ~\.agents\skills 是選配（Haley 2026-11-16 裁定 D7）；
// agy 的 skills 也是選配（Haley 2026-12-12 D1 第 3 項），分使用者層、專案層、內建三組，內建預設收合；讀取在 collector\cockpit\skills.py。
import { atom, read, update } from 'claude-code'
import type { On, PluginOptions } from 'claude-code'

import type { CockpitLoad, CockpitSkill, CockpitSkills } from '../types'
import { EMPTY, fetchOnce, fit, liveOptions, merge, runCli, shortPath, width } from './helpers'
import type { Dollar } from './helpers'

const skillsState = atom({ plugin: 'haley-cockpit', key: 'skills' } as const, EMPTY as CockpitLoad<CockpitSkills>)
const skillOpen = atom({ plugin: 'haley-cockpit', key: 'skillOpen' } as const, [] as string[])

const SOURCE_LABEL: Record<CockpitSkill['source'], string> = { user: '使用者層', entry: '入口資料夾', codex: 'Codex（選配）', agy: 'agy（選配）', agyProject: 'agy 專案層（選配）', agyBuiltin: 'agy 內建（選配）' }
/** 內建那一組預設收合；展開狀態和 skill 列共用 skillOpen，用這個 key */
const BUILTIN_KEY = 'group:agyBuiltin'

export async function refreshSkills($: Dollar, options: PluginOptions): Promise<void> {
  const live = await liveOptions($, options)
  const codex = live['skillsCodex'] === true
  const agy = live['skillsAgy'] === true
  const args = ['skills', '--root', await $.session.root(), ...(codex ? ['--codex'] : []), ...(agy ? ['--agy'] : [])]
  const r = await fetchOnce('skills', () => runCli<CockpitSkills>($, options, args))
  if (r) await update($, skillsState, merge(r, await $.clock.now()))
}

/** 描述依面板寬度切成多行（中文算兩格），不讓一行超出面板。 */
function wrap(text: string, cols: number): string[] {
  const out: string[] = []
  let line = ''
  for (const ch of text) {
    if (width(line + ch) > cols) {
      out.push(line)
      line = ''
    }
    line += ch
  }
  if (line) out.push(line)
  return out
}

export function registerSkills(on: On, options: PluginOptions): void {
  on('ui.render', { component: 'Pane', requestId: 'skill-board' }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const load = await read($, skillsState)
    const open = await read($, skillOpen)
    const cols = Math.max(40, e.props.bodyColumns)
    const home = (await $.env.get('USERPROFILE')) ?? ''
    const root = await $.session.root()
    const d = load.data
    const toolbar = <Button key="refresh" hotkey="r" onPress={() => void refreshSkills($, options)}>重新整理</Button>
    if (!d) {
      return (
        <Box flexDirection="column">
          {toolbar}
          <Text dimColor>{load.error ? `讀取失敗：${load.error}` : '讀取中…'}</Text>
        </Box>
      )
    }
    // 每一組可以有好幾個資料夾（agy 專案層）；null＝這一組沒有讀，不畫
    const groups: [CockpitSkill['source'], string[] | null][] = [
      ['user', [d.userDir]], ['entry', d.entryDir ? [d.entryDir] : null], ['codex', d.codexDir ? [d.codexDir] : null],
      ['agy', d.agyDir ? [d.agyDir] : null], ['agyProject', d.agyProjectDirs ?? null], ['agyBuiltin', d.agyBuiltinDir ? [d.agyBuiltinDir] : null],
    ]
    const descW = Math.max(20, cols - 4)
    const toggle = (key: string) => void update($, skillOpen, v => (v.includes(key) ? v.filter(x => x !== key) : [...v, key]))
    const skillRow = (s: CockpitSkill) => {
      // 專案層可能在不同層有同名的資料夾，key 要帶路徑
      const key = s.source === 'agyProject' ? `${s.source}:${s.path}` : `${s.source}:${s.folder}`
      const isOpen = open.includes(key)
      return (
        <Box key={`s:${key}`} flexDirection="column">
          <Button key={`skill:${key}`} plain onPress={() => toggle(key)}>
            <Text>{fit(`${isOpen ? '▼' : '▶'} ${s.name}`, cols)}</Text>
          </Button>
          {isOpen
            ? (s.error ? [s.error] : s.description ? wrap(s.description, descW) : ['（沒有描述）']).map((line, i) => (
                <Text key={`d:${key}:${i}`} dimColor={!s.description || !!s.error}>{`    ${line}`}</Text>
              ))
            : null}
        </Box>
      )
    }
    return (
      <Box flexDirection="column">
        {toolbar}
        {groups.map(([source, dirs]) => {
          if (!dirs) return null
          const rows = d.skills.filter(s => s.source === source)
          const title = `${SOURCE_LABEL[source]} ${rows.length} 個`
          const folded = source === 'agyBuiltin' && !open.includes(BUILTIN_KEY)
          return (
            <Box key={`g:${source}`} flexDirection="column">
              {source === 'agyBuiltin'
                ? <Box flexDirection="column">
                    <Text> </Text>
                    <Button key={BUILTIN_KEY} plain onPress={() => toggle(BUILTIN_KEY)}>
                      <Text weight="bold">{`${folded ? '▶' : '▼'} ${title}`}</Text>
                    </Button>
                  </Box>
                : <Text weight="bold">{`\n${title}`}</Text>}
              {dirs.length === 0 ? <Text dimColor>（入口資料夾到 repo 根目錄之間沒有 .agents/skills）</Text> : null}
              {dirs.map(dir => {
                const own = source === 'agyProject' ? rows.filter(s => s.dir === dir) : rows
                return (
                  <Box key={`dir:${source}:${dir}`} flexDirection="column">
                    <Text dimColor>{fit(shortPath(dir, root, home), cols)}</Text>
                    {folded ? null : own.length === 0 ? <Text dimColor>（沒有 skill）</Text> : own.map(skillRow)}
                  </Box>
                )
              })}
            </Box>
          )
        })}
        <Text dimColor>{'\n點一列展開或收合描述。只讀上列位置的 SKILL.md 開頭欄位，不讀其他位置；Codex、agy 的 skills 要在設定打開「技能清單：也列 Codex 的 skills」「技能清單：也列 agy 的 skills」。'}</Text>
        {load.error ? <Text color="warning">{`最近一次更新失敗：${load.error}`}</Text> : null}
      </Box>
    )
  })
}
