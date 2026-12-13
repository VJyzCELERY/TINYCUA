import { afterEach, describe, expect, test } from 'vitest'
import { defaultPanel, loadPanel, panelReducer, savePanel, type PanelState } from './panelTabs'

afterEach(() => localStorage.clear())

const open = (s: PanelState, kind: Parameters<typeof panelReducer>[1] extends infer A ? (A extends { type: 'open'; kind: infer K } ? K : never) : never, scope?: string) =>
  panelReducer(s, { type: 'open', kind, scope })

describe('panel tabs', () => {
  test('opening a kind and scope that already has a tab focuses it', () => {
    let s = open(defaultPanel(), 'trace', 'w1')
    s = open(s, 'changes')
    s = open(s, 'trace', 'w1')
    expect(s.tabs).toEqual([{ kind: 'agents' }, { kind: 'trace', scope: 'w1' }, { kind: 'changes' }])
    expect(s.selected).toBe(1)
  })

  test('a differently scoped tab opens beside the first', () => {
    let s = open(defaultPanel(), 'trace', 'w1')
    s = open(s, 'trace', 'w2')
    expect(s.tabs.filter((t) => t.kind === 'trace')).toHaveLength(2)
  })

  test('opening from the new-tab page replaces it', () => {
    let s = panelReducer(defaultPanel(), { type: 'new' })
    expect(s.tabs.at(-1)).toEqual({ kind: 'new' })
    s = open(s, 'screen')
    expect(s.tabs).toEqual([{ kind: 'agents' }, { kind: 'screen' }])
  })

  test('closing selects the neighbour and the last close shows the new-tab page', () => {
    let s = open(open(defaultPanel(), 'tasks'), 'trace')
    s = panelReducer(s, { type: 'close', index: 2 })
    expect(s.selected).toBe(1)
    s = panelReducer(s, { type: 'close', index: 0 })
    s = panelReducer(s, { type: 'close', index: 0 })
    expect(s.tabs).toEqual([{ kind: 'new' }])
    expect(s.selected).toBe(0)
  })

  test('opening a tab shows a hidden panel', () => {
    let s = panelReducer(defaultPanel(), { type: 'toggle' })
    expect(s.open).toBe(false)
    s = open(s, 'agents')
    expect(s.open).toBe(true)
  })

  test('close all and reset', () => {
    let s = open(defaultPanel(), 'tasks')
    s = panelReducer(s, { type: 'close-all' })
    expect(s.tabs).toEqual([{ kind: 'new' }])
    s = panelReducer(panelReducer(s, { type: 'expand' }), { type: 'reset' })
    expect(s).toEqual(defaultPanel())
  })
})

describe('persistence', () => {
  test('restores per session and drops unknown kinds', () => {
    savePanel('s1', { tabs: [{ kind: 'trace', scope: 'w1' }, { kind: 'bogus' as never }], selected: 0, open: true, expanded: true })
    expect(loadPanel('s1')).toEqual({ tabs: [{ kind: 'trace', scope: 'w1' }], selected: 0, open: true, expanded: true })
    expect(loadPanel('s2')).toEqual(defaultPanel())
  })

  test('a corrupt value resets to one Agents tab', () => {
    localStorage.setItem('tinycua-panel-s3', '{nope')
    expect(loadPanel('s3')).toEqual(defaultPanel())
  })
})
