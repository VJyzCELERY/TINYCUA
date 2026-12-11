// @vitest-environment node
/// <reference types="node" />
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, test } from 'vitest'

const SRC = fileURLToPath(new URL('.', import.meta.url))
const CSS = readFileSync(join(SRC, 'index.css'), 'utf8')

/** `--color-*` declarations inside the first block opened by `selector`. */
function colors(selector: string): Record<string, string> {
  const start = CSS.indexOf(`${selector} {`)
  if (start < 0) return {}
  const body = CSS.slice(start, CSS.indexOf('}', start))
  return Object.fromEntries([...body.matchAll(/--color-([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [m[1], m[2].toUpperCase()]))
}

const light = colors('@theme')
const dark = { ...light, ...colors(':root.dark') }

// style.md §2.1
const EXPECTED: Record<string, [string, string]> = {
  ink: ['#1E2A4A', '#E6EAF2'],
  muted: ['#5C6A88', '#9AA6C2'],
  ground: ['#F5F7FA', '#18223B'],
  sheet: ['#FFFFFF', '#1F2A47'],
  sidebar: ['#FFFFFF', '#151C30'],
  tile: ['#F5F7FA', '#2A3657'],
  rule: ['#E3E7EE', '#33416A'],
  edge: ['#7D89A3', '#6B7BA3'],
  action: ['#1A6FD6', '#5AA2FF'],
  'on-action': ['#FFFFFF', '#0F1629'],
  danger: ['#B3261E', '#FF8A80'],
  warn: ['#8A5A00', '#F2C14E'],
  add: ['#1A6E33', '#6FD08C'],
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

// [foreground, background, minimum]: text 4.5:1, control boundaries 3:1.
const PAIRS: [string, string, number][] = [
  ['ink', 'sheet', 4.5],
  ['ink', 'ground', 4.5],
  ['ink', 'tile', 4.5],
  ['muted', 'sheet', 4.5],
  ['muted', 'ground', 4.5],
  ['muted', 'tile', 4.5],
  ['action', 'sheet', 4.5],
  ['action', 'ground', 4.5],
  ['on-action', 'action', 4.5],
  ['danger', 'sheet', 4.5],
  ['warn', 'sheet', 4.5],
  ['add', 'sheet', 4.5],
  ['edge', 'sheet', 3],
  ['edge', 'ground', 3],
]

describe('design tokens', () => {
  test.each(Object.entries(EXPECTED))('%s has the style guide values in both themes', (name, [l, d]) => {
    expect(light[name]).toBe(l)
    expect(dark[name]).toBe(d)
  })

  test.each(PAIRS)('%s on %s meets its contrast minimum in both themes', (fg, bg, min) => {
    expect(contrast(light[fg], light[bg])).toBeGreaterThanOrEqual(min)
    expect(contrast(dark[fg], dark[bg])).toBeGreaterThanOrEqual(min)
  })

  test('the UI and goal font families come first in their stacks', () => {
    expect(CSS).toMatch(/--font-sans:\s*Inter,/)
    expect(CSS).toMatch(/--font-script:\s*"Courier Prime",/)
  })
})

const PALETTE =
  /\b(?:bg|text|border(?:-[trblxy])?|ring|divide|outline|fill|stroke|from|via|to|decoration|placeholder|accent|caret)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|white|black)(?:-\d{2,3})?\b/g

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

test('components use token utilities, not raw Tailwind palette colours', () => {
  const offenders = sources(SRC).flatMap((path) =>
    [...readFileSync(path, 'utf8').matchAll(PALETTE)].map((m) => `${path.slice(SRC.length)}: ${m[0]}`),
  )
  expect(offenders).toEqual([])
})
