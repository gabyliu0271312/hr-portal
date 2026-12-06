#!/usr/bin/env node
/**
 * check-ui-rules.mjs —— 前端 UI 硬规则检查
 * 规则来源：hr-portal/CLAUDE.md「前端规范（硬规则）」铁律一 / 铁律二。
 *
 * 用法（在 hr-portal/frontend 下运行）：
 *   node scripts/check-ui-rules.mjs                     盘点模式：扫描 src/views，存量不阻断
 *   node scripts/check-ui-rules.mjs <file.vue...>       只检查指定文件，有违规 exit 1
 *   node scripts/check-ui-rules.mjs --files <file.vue>  同上
 *   node scripts/check-ui-rules.mjs --table-diff <base> [head]  比对表格复用（省略 head 检查工作区）
 */
import { execFileSync } from 'node:child_process'
import { readFile, readdir } from 'node:fs/promises'
import { join, relative, resolve, sep } from 'node:path'
import { parse } from 'vue/compiler-sfc'

const ROOT = resolve(process.cwd())
const SRC = join(ROOT, 'src')
const UI_SHELL_DIR = join(SRC, 'components', 'ui') // 壳组件本身允许使用 el-*

const COMPONENT_RULES = [
  { re: /<el-dialog\b/g, name: 'el-dialog', use: 'UiDialogShell（绩效用 PerformanceDialogShell）' },
  { re: /<el-drawer\b/g, name: 'el-drawer', use: 'UiDrawerShell' },
  { re: /<el-table\b(?!-column)/g, name: 'el-table', use: 'UiTable' },
  { re: /<el-pagination\b/g, name: 'el-pagination', use: 'UiPagination' },
  { re: /<el-card\b/g, name: 'el-card', use: 'UiSurface' },
  { re: /<el-switch\b/g, name: 'el-switch', use: 'UiSwitch' },
  { re: /<el-checkbox\b/g, name: 'el-checkbox', use: 'UiCheckbox' },
]

async function walk(dir) {
  const out = []
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const p = join(dir, entry.name)
    if (entry.isDirectory()) out.push(...await walk(p))
    else if (entry.name.endsWith('.vue')) out.push(p)
  }
  return out
}

function styleBlocks(text) {
  const blocks = []
  const re = /<style[^>]*>([\s\S]*?)<\/style>/gi
  let m
  while ((m = re.exec(text))) {
    // 剥离 CSS 注释（注释里出现 #hex 不算违规），用空白占位以保持行号不变
    const body = m[1].replace(/\/\*[\s\S]*?\*\//g, c => c.replace(/[^\n]/g, ' '))
    blocks.push({ start: m.index + m[0].indexOf(m[1]), body })
  }
  return blocks
}

function lineAt(text, index) {
  return text.slice(0, index).split('\n').length
}

async function checkFile(file) {
  const rel = relative(ROOT, file).split(sep).join('/')
  const text = await readFile(file, 'utf8')
  const issues = []
  if (!file.startsWith(UI_SHELL_DIR)) {
    for (const rule of COMPONENT_RULES) {
      rule.re.lastIndex = 0
      let m
      while ((m = rule.re.exec(text))) {
        issues.push({ line: lineAt(text, m.index), rule: `禁止 ${rule.name}`, fix: `改用 ${rule.use}` })
      }
    }
  }
  // 硬编码色值：只查 <style> 块，避免误伤 SVG fill/stroke 与 data-uri
  for (const block of styleBlocks(text)) {
    const hexRe = /#[0-9a-fA-F]{3,8}\b/g
    let m
    while ((m = hexRe.exec(block.body))) {
      issues.push({ line: lineAt(text, block.start + m.index), rule: '硬编码色值', fix: `改用 tokens.css 变量（${m[0]}）` })
    }
  }
  issues.sort((a, b) => a.line - b.line)
  return { rel, issues }
}

function tableIssues(text, file) {
  const { descriptor, errors } = parse(text, { filename: file })
  if (errors.length) throw new Error(`${file}: ${errors[0].message ?? errors[0]}`)
  const issues = []
  function visit(node) {
    if (node.type === 1) {
      const binding = (name) => node.props.find(prop => prop.type === 7 && prop.name === 'bind' && prop.arg?.isStatic && prop.arg.content === name)?.exp?.content?.trim()
      const tag = (node.tag.toLowerCase() === 'component' ? binding('is')?.replace(/^["']|["']$/g, '') : node.tag)?.replaceAll('-', '').toLowerCase()
      const columns = binding('columns')
      const legacy = tag === 'performancemanagementtable' && (!columns || /^(?:\[\s*\]|undefined|null|false)$/.test(columns))
      const raw = ['eltable', 'eltablev2'].includes(tag) || (tag === 'table' && file !== 'src/components/ui/UiTable.vue')
      if (legacy || raw) {
        const rule = legacy ? '绩效表格缺少有效的 :columns，仍会使用旧分支；请提供列定义并使用 #cell' : '禁止新增裸表格；请复用 UiTable'
        const rows = (binding('rows') ?? binding('data') ?? '').replace(/\s+/g, '')
        issues.push({ key: `${tag}:${rows}`, rule, line: node.loc.start.line })
      }
    }
    for (const child of node.children ?? []) visit(child)
  }
  if (descriptor.template?.ast) visit(descriptor.template.ast)
  return issues
}

async function checkTableDiff(base, head) {
  if (!base) throw new Error('用法：--table-diff <base> [head]')
  const git = (cwd, ...args) => execFileSync('git', args, { cwd, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 })
  const repo = git(ROOT, 'rev-parse', '--show-toplevel').trimEnd()
  const prefix = git(ROOT, 'rev-parse', '--show-prefix').trimEnd()
  const current = (ref) => git(repo, 'rev-parse', '--verify', '--end-of-options', `${ref}^{tree}`).trim()
  const oldTree = current(base)
  const newTree = head ? current(head) : undefined
  const changes = git(repo, 'diff', '--name-status', '-z', '--find-renames', '--diff-filter=ACMRT', oldTree, ...(newTree ? [newTree] : []), '--', `${prefix}src/`).split('\0')
  const files = new Map()
  for (let i = 0; i < changes.length && changes[i];) {
    const status = changes[i++]
    const oldPath = changes[i++]
    const newPath = /^[RC]/.test(status) ? changes[i++] : oldPath
    files.set(newPath, /^[AC]/.test(status) ? undefined : oldPath)
  }
  if (!newTree) {
    for (const file of git(repo, 'ls-files', '--others', '--exclude-standard', '-z', '--', `${prefix}src/`).split('\0')) {
      if (file) files.set(file, undefined)
    }
  }
  const isVueSource = (file) => file?.startsWith(`${prefix}src/`) && file.endsWith('.vue')
  let checked = 0
  let added = 0
  for (const [file, before] of files) {
    if (!isVueSource(file)) continue
    checked++
    const rel = file.slice(prefix.length)
    const previous = isVueSource(before) ? tableIssues(git(repo, 'show', `${oldTree}:${before}`), before.slice(prefix.length)) : []
    const remaining = new Map()
    for (const { key } of previous) remaining.set(key, (remaining.get(key) ?? 0) + 1)
    const text = newTree ? git(repo, 'show', `${newTree}:${file}`) : await readFile(join(repo, file), 'utf8')
    for (const { key, rule, line } of tableIssues(text, rel)) {
      if (remaining.get(key)) remaining.set(key, remaining.get(key) - 1)
      else {
        added++
        console.error(`${file}:${line}: ${rule}`)
      }
    }
  }
  console.log(`表格复用：检查 ${checked} 个变更的 Vue 文件，新增违规 ${added} 处。`)
  return added ? 1 : 0
}

if (process.argv[2] === '--table-diff') {
  process.exit(await checkTableDiff(process.argv[3], process.argv[4]))
}

const args = process.argv.slice(2).filter(a => a !== '--files')
const explicit = args.length > 0
const files = explicit
  ? args.map(f => resolve(ROOT, f))
  : await walk(join(SRC, 'views'))

const results = await Promise.all(files.map(checkFile))
const total = results.reduce((n, r) => n + r.issues.length, 0)

for (const { rel, issues } of results) {
  if (!issues.length) continue
  console.log(`\n${rel}`)
  for (const i of issues) console.log(`  ${i.line}: ${i.rule} → ${i.fix}`)
}

if (explicit) {
  console.log(total ? `\n✗ ${total} 处违规（改动文件必须 0 违规）` : '\n✓ 0 违规')
  process.exit(total ? 1 : 0)
}
const filesWithIssues = results.filter(r => r.issues.length).length
console.log(`\n盘点：${results.length} 个页面，${filesWithIssues} 个有违规，共 ${total} 处（存量不阻断）`)
