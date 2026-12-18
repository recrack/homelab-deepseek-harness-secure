/** Check file endings without modifying Markdown fixtures or following instruction aliases. */
import { execFileSync } from 'node:child_process'
import { lstatSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * Find maintained Markdown and Cursor rules missing their single final line ending.
 * @param root - repository working tree.
 * @returns sorted repository-relative regular file paths.
 */
export function markdownFinalNewlineViolations(root: string): string[] {
  const candidates = execFileSync('git', [
    'ls-files', '--cached', '--others', '--exclude-standard', '-z', '--', '*.md', '*.mdc', '.cursorrules',
    ':!snapshots/**', ':!vendor/**', ':!.agents/notes/archived/**', ':!deploy/offline/plugins/**',
    ':!**/fixtures/**', ':!**/workspace.expected/**', ':!*.expected.md',
  ], { cwd: root, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 })
  return candidates.split('\0').filter((file) => {
    if (!file) return false
    const path = resolve(root, file)
    if (lstatSync(path, { throwIfNoEntry: false })?.isFile() !== true) return false
    const bytes = readFileSync(path)
    const beforeEnding = bytes.at(-2) === 13 ? -3 : -2
    return bytes.at(-1) !== 10 || bytes.at(beforeEnding) === 10
  }).sort()
}
