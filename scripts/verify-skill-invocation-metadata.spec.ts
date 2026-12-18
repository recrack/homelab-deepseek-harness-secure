import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { collectAgentAliasViolations, collectSkillInvocationMetadataViolations } from './verify-skill-invocation-metadata.ts'

const roots: string[] = []

afterEach(() => {
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

function fixtureRoot(): string {
  const root = mkdtempSync(join(tmpdir(), 'dsh-skill-invocation-metadata-'))
  roots.push(root)
  return root
}

function writeSkill(root: string, name: string, frontmatter: string, policy = ''): void {
  const directory = join(root, '.agents/skills', name)
  mkdirSync(join(directory, 'agents'), { recursive: true })
  writeFileSync(join(directory, 'SKILL.md'), `---\nname: ${name}\ndescription: Test skill\n${frontmatter}---\n\nTest.\n`)
  writeFileSync(
    join(directory, 'agents/openai.yaml'),
    `interface:\n  display_name: "Test"\n${policy}`,
  )
}

describe('cross-product skill invocation metadata gate', () => {
  it('accepts aligned default and manual-only policies', () => {
    const root = fixtureRoot()
    writeSkill(root, 'default-skill', '')
    writeSkill(
      root,
      'manual-skill',
      'disable-model-invocation: true\nuser-invocable: true\n',
      'policy:\n  allow_implicit_invocation: false\n',
    )

    expect(collectSkillInvocationMetadataViolations(root)).toEqual([])
  })

  it('rejects either direction of a manual-only policy mismatch', () => {
    const root = fixtureRoot()
    writeSkill(root, 'claude-only', 'disable-model-invocation: true\n')
    writeSkill(root, 'codex-only', '', 'policy:\n  allow_implicit_invocation: false\n')

    expect(collectSkillInvocationMetadataViolations(root)).toEqual([
      '.agents/skills/claude-only: Claude Code manual-only=true but Codex manual-only=false',
      '.agents/skills/codex-only: Claude Code manual-only=false but Codex manual-only=true',
    ])
  })
})

describe('agent instruction aliases', () => {
  function aliasFixture(): string {
    const root = fixtureRoot()
    for (const directory of ['', 'packages', 'vendor', '.agents/notes/implemented']) {
      mkdirSync(join(root, directory), { recursive: true })
      writeFileSync(join(root, directory, 'AGENTS.md'), '# Instructions\n')
      symlinkSync('AGENTS.md', join(root, directory, 'CLAUDE.md'))
    }
    mkdirSync(join(root, '.agents/skills'), { recursive: true })
    mkdirSync(join(root, '.claude'))
    symlinkSync('../.agents/skills', join(root, '.claude/skills'), 'dir')
    return root
  }

  it('accepts pointers to each shared source', () => {
    expect(collectAgentAliasViolations(aliasFixture())).toEqual([])
  })

  it('accepts Git symlink placeholders only when configured and indexed as links', () => {
    const root = aliasFixture()
    const git = (...args: string[]) => execFileSync('git', ['-C', root, ...args])
    git('init', '--quiet')
    git('add', '.')
    git('config', 'core.symlinks', 'false')
    rmSync(join(root, 'CLAUDE.md'))
    writeFileSync(join(root, 'CLAUDE.md'), 'AGENTS.md')
    expect(collectAgentAliasViolations(root)).toEqual([])
    git('config', 'core.symlinks', 'true')
    expect(collectAgentAliasViolations(root)).toEqual(['CLAUDE.md must link to AGENTS.md'])
    git('add', 'CLAUDE.md')
    git('config', 'core.symlinks', 'false')
    expect(collectAgentAliasViolations(root)).toEqual(['CLAUDE.md must link to AGENTS.md'])
  })

  it('rejects copies, redirects and dangling pointers', () => {
    const root = aliasFixture()
    rmSync(join(root, 'CLAUDE.md'))
    writeFileSync(join(root, 'CLAUDE.md'), '# Instructions\n')
    rmSync(join(root, 'packages/CLAUDE.md'))
    symlinkSync('../AGENTS.md', join(root, 'packages/CLAUDE.md'))
    rmSync(join(root, '.agents/skills'), { recursive: true })
    rmSync(join(root, 'vendor/CLAUDE.md'))
    expect(collectAgentAliasViolations(root)).toEqual([
      'CLAUDE.md must link to AGENTS.md',
      'packages/CLAUDE.md must link to AGENTS.md',
      'vendor/CLAUDE.md must link to AGENTS.md',
      '.claude/skills must link to ../.agents/skills',
    ])
  })
})

describe('skills without Codex overrides', () => {
  it('uses the default implicit-invocation policy when agents/openai.yaml is absent', () => {
    const root = fixtureRoot()
    for (const name of ['implicit', 'manual']) {
      writeSkill(root, name, name === 'manual' ? 'disable-model-invocation: true\n' : '')
      rmSync(join(root, '.agents/skills', name, 'agents/openai.yaml'))
    }
    expect(collectSkillInvocationMetadataViolations(root)).toEqual([
      '.agents/skills/manual: Claude Code manual-only=true but Codex manual-only=false',
    ])
  })
})
