import { describe, expect, test } from 'vitest'
import type { FileChange } from '../api/types'
import { diffStats, editorUrl, turnFiles } from './changes'
import type { ChatItem } from './chat'

const diff = (...body: string[]) => ['--- a/f', '+++ b/f', '@@ -1,2 +1,2 @@', ...body].join('\n')

function change(id: string, path: string, at: number, body: string[], reverted: number | null = null): FileChange {
  return { id, agent_run_id: 'main-1', path, diff: diff(...body), created_at: at, reverted_at: reverted }
}

describe('diffStats', () => {
  test('counts added and removed lines, not the file headers', () => {
    expect(diffStats(diff('-a', '+b', '+c', ' same'))).toEqual({ added: 2, removed: 1 })
  })

  test('an empty diff has no lines', () => {
    expect(diffStats('')).toEqual({ added: 0, removed: 0 })
  })
})

describe('turnFiles', () => {
  const items: ChatItem[] = [
    { kind: 'user', seq: 0, text: 'one', at: 100 },
    { kind: 'assistant', seq: 1, text: 'a', reasoning: '', tools: [], at: 101 },
    { kind: 'assistant', seq: 2, text: 'b', reasoning: '', tools: [], at: 105 },
    { kind: 'user', seq: 3, text: 'two', at: 200 },
    { kind: 'assistant', seq: 4, text: 'c', reasoning: '', tools: [], at: 201 },
  ]

  test('puts each turn\'s files after its last reply, summed per path', () => {
    const cards = turnFiles(items, [
      change('1', 'x.py', 102, ['+1']),
      change('2', 'x.py', 103, ['-1', '+2']),
      change('3', 'y.py', 104, ['+1']),
      change('4', 'z.py', 202, ['-1']),
    ])
    expect(cards.get(2)).toEqual([
      { path: 'x.py', added: 2, removed: 1 },
      { path: 'y.py', added: 1, removed: 0 },
    ])
    expect(cards.get(4)).toEqual([{ path: 'z.py', added: 0, removed: 1 }])
    expect(cards.has(1)).toBe(false)
  })

  test('skips reverted changes and items without a time', () => {
    const cards = turnFiles(items, [change('1', 'x.py', 102, ['+1'], 150)])
    expect(cards.size).toBe(0)
    expect(turnFiles([{ kind: 'user', seq: 0, text: 'x' }], [change('1', 'x.py', 1, ['+1'])]).size).toBe(0)
  })
})

describe('editorUrl', () => {
  test.each([
    ['vscode', 'vscode://file/w/proj/src/a%20b.ts'],
    ['cursor', 'cursor://file/w/proj/src/a%20b.ts'],
    ['zed', 'zed://file/w/proj/src/a%20b.ts'],
  ] as const)('%s opens the file under the workdir', (editor, url) => {
    expect(editorUrl(editor, '/w/proj/', 'src/a b.ts')).toBe(url)
  })

  test('an absolute path is kept, and Off gives no link', () => {
    expect(editorUrl('vscode', '/w', '/etc/x')).toBe('vscode://file/etc/x')
    expect(editorUrl('off', '/w', 'a')).toBeNull()
    expect(editorUrl('vscode', undefined, 'a')).toBeNull()
  })

  const mount = { server_path: '/workspace', host_path: '/Users/me/Exp' }

  test('in Docker, a file under /workspace opens at its host path', () => {
    expect(editorUrl('vscode', '/workspace/proj', 'a.py', mount)).toBe('vscode://file/Users/me/Exp/proj/a.py')
    expect(editorUrl('zed', '/home/x', '/workspace/b.py', mount)).toBe('zed://file/Users/me/Exp/b.py')
  })

  test('in Docker, a file outside /workspace has no link', () => {
    expect(editorUrl('vscode', '/home/tinycua/Experiment-1', 'hello.py', mount)).toBeNull()
    expect(editorUrl('vscode', '/w', '/workspacex/a.py', mount)).toBeNull()
  })
})
