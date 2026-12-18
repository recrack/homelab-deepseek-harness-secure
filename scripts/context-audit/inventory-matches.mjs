/** Compare whole fenced declarations with parsed declarations from the requested Git commit. */
import { execFileSync } from 'node:child_process'
import ts from 'typescript'

const revision = process.argv[2]
const run = (args, input) => execFileSync('git', args, { input, maxBuffer: 128 * 1024 * 1024 })
const tree = new Map()
for (const row of run(['ls-tree', '-rz', revision]).toString().split('\0').filter(Boolean)) {
  const split = row.indexOf('\t')
  const [mode, kind, oid] = row.slice(0, split).split(' ')
  if (mode !== '120000' && kind === 'blob') tree.set(row.slice(split + 1), oid)
}

function* filesMatching(test) {
  const entries = [...tree].filter(([path]) => test(path))
  for (let start = 0; start < entries.length; start += 100) {
    const batch = entries.slice(start, start + 100)
    const data = run(['cat-file', '--batch'], batch.map(([, oid]) => oid + '\n').join(''))
    let offset = 0
    for (const [path, oid] of batch) {
      const newline = data.indexOf(10, offset)
      const [actual, type, size] = data.toString('ascii', offset, newline).split(' ')
      if (actual !== oid || type !== 'blob') throw Error('Git object mismatch for ' + path)
      offset = newline + 1
      yield [path, data.toString('utf8', offset, offset + Number(size))]
      offset += Number(size) + 1
    }
  }
}

const declarations = new Map()
const references = []
const names = new Set()
function* statements(filename, code) {
  const source = ts.createSourceFile(filename, code, ts.ScriptTarget.Latest, false)
  if (source.parseDiagnostics.length) return
  for (const node of source.statements) {
    let name
    if (ts.isVariableStatement(node) && node.declarationList.declarations.length === 1) {
      name = node.declarationList.declarations[0].name
    } else if (ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)
      || ts.isClassDeclaration(node) || ts.isEnumDeclaration(node) || ts.isFunctionDeclaration(node)) {
      name = node.name
    }
    if (!name || !ts.isIdentifier(name)) continue
    const first = node.getStart(source)
    // Strip only the actual leading export modifier. Literal contents and comments within
    // the declaration remain byte-sensitive, including whitespace and semicolons.
    const leading = node.modifiers?.[0]
    const begin = leading?.kind === ts.SyntaxKind.ExportKeyword ? leading.end : first
    const codeText = code.slice(begin, node.end).trim()
    if (codeText.length >= 32) yield {
      codeText, symbol: name.text, start: source.getLineAndCharacterOfPosition(first).line,
      end: source.getLineAndCharacterOfPosition(node.end - 1).line,
    }
  }
}

for (const [path, markdown] of filesMatching(p => /\.(md|mdc|mdx|markdown)$/i.test(p))) {
  const lines = markdown.split(/\r?\n/)
  for (let line = 0; line < lines.length; line++) {
    const opener = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(lines[line])
    if (!opener) continue
    const first = line + 1
    const fence = opener[1]
    const closes = new RegExp('^ {0,3}' + fence[0] + '{' + fence.length + ',}[ \\t]*$')
    while (++line < lines.length && !closes.test(lines[line])) { /* scan to matching fence */ }
    const language = opener[2].trim().split(/\s+/)[0]
    if (!['ts', 'typescript', 'js', 'javascript'].includes(language)) continue
    for (const item of statements('snippet.ts', lines.slice(first, line).join('\n'))) {
      declarations.set(item.codeText, new Set())
      names.add(item.symbol)
      references.push([path, first + 1 + item.start, first + 1 + item.end, item.codeText])
    }
  }
}

for (const [path, code] of filesMatching(p => /\.(?:[mc]?[jt]s|tsx)$/i.test(p)
  && !/(?:^|\/)(?:tests?|fixtures|snapshots|__tests__|\.agents|\.archify)(?:\/|$)/.test(p)
  && !/\.(?:test|spec)\.[cm]?[jt]sx?$/.test(p))) {
  // Narrow parsing to files with a candidate declaration identifier. AST equality is
  // still required; multiline or generic syntax need not match a declaration regex.
  if (!(code.match(/[A-Za-z_$][\w$]*/g) ?? []).some(t => names.has(t))) continue
  for (const item of statements(path, code)) {
    const hits = declarations.get(item.codeText)
    if (hits) hits.add(path + ':' + (item.start + 1))
  }
}

for (const [path, start, end, signature] of references) {
  const hits = [...declarations.get(signature)]
  if (hits.length) process.stdout.write(JSON.stringify([path, start, end, hits[0], hits.length]) + '\n')
}
