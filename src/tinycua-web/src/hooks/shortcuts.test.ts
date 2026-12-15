import { describe, expect, test } from 'vitest'
import { shortcutFor } from './shortcuts'

const key = (k: string, mods: Partial<KeyboardEventInit> = {}) => new KeyboardEvent('keydown', { key: k, ...mods })
const plain = { editable: false, composer: false, overlay: false }

describe('shortcutFor', () => {
  test('Esc interrupts only without an open overlay', () => {
    expect(shortcutFor(key('Escape'), plain)).toBe('interrupt')
    expect(shortcutFor(key('Escape'), { ...plain, overlay: true })).toBeNull()
  })

  test('Esc in the composer interrupts; in other text fields it does nothing', () => {
    expect(shortcutFor(key('Escape'), { editable: true, composer: true, overlay: false })).toBe('interrupt')
    expect(shortcutFor(key('Escape'), { editable: true, composer: false, overlay: false })).toBeNull()
  })

  test('? and digits are ordinary text inside text fields', () => {
    expect(shortcutFor(key('?'), plain)).toBe('help')
    expect(shortcutFor(key('3'), plain)).toBe('view:3')
    expect(shortcutFor(key('?'), { ...plain, editable: true })).toBeNull()
    expect(shortcutFor(key('3'), { ...plain, editable: true, composer: true })).toBeNull()
    expect(shortcutFor(key('6'), plain)).toBeNull()
  })

  test('Cmd/Ctrl+B toggles the sidebar anywhere', () => {
    expect(shortcutFor(key('b', { metaKey: true }), { ...plain, editable: true, composer: true })).toBe('sidebar')
    expect(shortcutFor(key('B', { ctrlKey: true }), plain)).toBe('sidebar')
    expect(shortcutFor(key('b'), plain)).toBeNull()
  })

  test('Cmd/Ctrl+K opens the palette anywhere', () => {
    expect(shortcutFor(key('k', { metaKey: true }), { ...plain, editable: true })).toBe('palette')
    expect(shortcutFor(key('k', { ctrlKey: true }), plain)).toBe('palette')
    expect(shortcutFor(key('k'), plain)).toBeNull()
  })

  test('A jumps to the next approval outside text fields', () => {
    expect(shortcutFor(key('a'), plain)).toBe('approval')
    expect(shortcutFor(key('a'), { ...plain, overlay: true })).toBeNull()
  })

  test('digits with modifiers are left alone', () => {
    expect(shortcutFor(key('1', { metaKey: true }), plain)).toBeNull()
  })
})
