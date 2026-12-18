import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, it } from 'vitest'
import { markdownFinalNewlineViolations } from './markdown-final-newline.ts'

it('checks the actual bytes of maintained Markdown and Cursor rules, including new files', () => {
  const root = mkdtempSync(join(tmpdir(), 'dsh-markdown-eof-'))
  try {
    execFileSync('git', ['init', '--quiet', root])
    writeFileSync(join(root, 'AGENTS.md'), 'ok\n')
    symlinkSync('AGENTS.md', join(root, 'CLAUDE.md'))
    writeFileSync(join(root, 'crlf.md'), 'also valid\r\n')
    writeFileSync(join(root, 'missing.md'), 'incomplete')
    writeFileSync(join(root, 'blank.md'), 'extra\n\n')
    writeFileSync(join(root, 'mixed.mdc'), 'extra\n\r\n')
    writeFileSync(join(root, '.cursorrules'), '')
    mkdirSync(join(root, 'snapshots'))
    writeFileSync(join(root, 'snapshots/workspace.md'), 'exact bytes')
    writeFileSync(join(root, 'tool.expected.md'), 'snapshot')
    mkdirSync(join(root, 'tests/fixtures'), { recursive: true })
    writeFileSync(join(root, 'tests/fixtures/SKILL.md'), 'fixture')
    execFileSync('git', ['-C', root, 'add', 'missing.md'])
    expect(markdownFinalNewlineViolations(root)).toEqual(['.cursorrules', 'blank.md', 'missing.md', 'mixed.mdc'])
  }
  finally {
    rmSync(root, { recursive: true, force: true })
  }
})
