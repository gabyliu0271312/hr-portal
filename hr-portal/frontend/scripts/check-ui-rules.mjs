#!/usr/bin/env node
import { execFileSync } from 'node:child_process'
import { readFile, readdir } from 'node:fs/promises'
import { join, relative, resolve, sep } from 'node:path'
import { isTokenDimension, tokenize } from '@csstools/css-tokenizer'
import colorNames from 'color-name'
import safeParse from 'postcss-safe-parser'
import ts from 'typescript'
import { parse } from 'vue/compiler-sfc'

const ROOT = resolve(process.cwd())
const SRC = 'src/'
const TOKENS = 'src/styles/tokens.css'
const UI = 'src/components/ui/'
const components = [
  [['table', 'eltable', 'eltablev2'], 'UiTable', 'table'],
  [['elpagination'], 'UiPagination'],
  [['dialog', 'eldialog'], 'UiDialogShell（绩效用 PerformanceDialogShell）'],
  [['eldrawer'], 'UiDrawerShell'],
  [['elcard'], 'UiSurface'],
  [['elswitch'], 'UiSwitch'],
  [['elcheckbox', 'input:checkbox'], 'UiCheckbox'],
  [['button', 'elbutton', 'input:button', 'input:submit', 'input:reset'], 'UiButton / PermissionButton'],
  [['elsteps'], 'UiStepFlow'],
  [['vueecharts'], 'UiChart'],
].flatMap(([tags, use, kind]) => tags.map(tag => [tag, { use, kind: kind ?? 'component' }]))
const componentRules = new Map(components)
const owners = new Map([
  ['table', 'UiTable'], ['eltable', 'UiTable'], ['eltablev2', 'UiTable'],
  ['elpagination', 'UiPagination'], ['dialog', 'UiDialogShell'], ['eldialog', 'UiDialogShell'],
  ['eldrawer', 'UiDrawerShell'], ['elcard', 'UiSurface'], ['elswitch', 'UiSwitch'],
  ['elcheckbox', 'UiCheckbox'], ['input:checkbox', 'UiCheckbox'],
  ['button', 'UiButton'], ['elbutton', 'UiButton'], ['elsteps', 'UiStepFlow'], ['vueecharts', 'UiChart'],
])
const scripts = /\.[cm]?[jt]sx?$/
const isSource = (file) => file?.startsWith(SRC) && /\.(?:vue|css|[cm]?[jt]sx?)$/.test(file)
  && !/\.(?:spec|test)\.[cm]?[jt]sx?$|(?:^|\/)__tests__\//.test(file)
const normalizeTag = (tag) => tag?.replaceAll('-', '').toLowerCase()
const cssName = (name) => name.startsWith('--') ? name : name.replace(/[A-Z]/g, c => '-' + c.toLowerCase())
const nameOf = (node) => node && (ts.isIdentifier(node) || ts.isStringLiteralLike(node) ? node.text : undefined)
const emptyColumns = (value) => !value?.trim() || /^(?:\[\s*\]|undefined|null|false|0|''|"")$/.test(value.trim())
const compact = (text) => text?.trim().replace(/\s+/g, ' ') ?? ''

function hardcodedStyle(prop, value, numeric) {
  const unquoted = value.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(['"])(?:\\.|(?!\1)[^\\])*\1/g, ' ')
  const literals = unquoted.replace(/\burl\([^)]*\)/gi, ' ').replace(/\bvar\(\s*--[\w-]+\s*\)/gi, ' ').replace(/--[\w-]+/g, ' ')
  if (/(?:^|[^\w-])#[\da-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^)]*[\da-z]/i.test(literals)) return true
  if ((prop.startsWith('--') || /(?:background|color|shadow|border|outline|fill|stroke|filter|text-decoration|caret)/.test(prop))
    && (literals.toLowerCase().match(/[\w-]+/g) ?? []).some(word => Object.hasOwn(colorNames, word))) return true
  if (tokenize({ css: value }).some(token => {
    if (!isTokenDimension(token)) return false
    const { unit, value } = token[4]
    return /^px$/i.test(unit) || (value !== 0 && /^(?:rem|em|ch|ex|cap|lh|pt|pc|cm|mm|in|q|ms|s)$/i.test(unit))
  })) return true
  if (/^(?:opacity|z-index|font-weight|line-height)$/.test(prop) && /[1-9]/.test(literals)) return true
  if (prop === 'font-family' && value && !/^\s*(?:var\(--[\w-]+\)|inherit|initial|unset|revert(?:-layer)?)\s*$/.test(value)) return true
  return numeric && Number(value) !== 0 && /^(?:--|font-size|letter-spacing|word-spacing|(?:min-|max-)?(?:width|height)|line-height|(?:margin|padding|gap|row-gap|column-gap|inset|border-width|border-radius|top|left|right|bottom)(?:-|$))/.test(prop)
}

function inspect(text, file, tableOnly = false) {
  const issues = []
  const seen = new WeakMap()
  const aliases = new Map()
  const bindings = new Map()
  const add = (key, rule, line) => issues.push({ key, rule, line })
  const checkComponent = (name, columns, identity, line) => {
    const tag = normalizeTag(aliases.get(name) ?? name)
    if (tag === 'performancemanagementtable' && emptyColumns(columns)) {
      add(`${tag}:${compact(identity)}`, '绩效表格缺少有效的 :columns，仍会使用旧分支；请提供列定义并使用 #cell', line)
    }
    const rule = componentRules.get(tag)
    if (!rule || (tableOnly && rule.kind !== 'table') || file === `${UI}${owners.get(tag)}.vue`) return
    add(`${tag}:${compact(identity)}`, `禁止直接使用 ${name}；请复用 ${rule.use}`, line)
  }
  const styleDeclaration = (name, value, line, scope, numeric = false, node) => {
    const prop = cssName(name)
    if ((file === TOKENS && prop.startsWith('--')) || !hardcodedStyle(prop, value, numeric)) return
    const key = `style:${scope}:${prop}:${compact(value)}`
    if (node) {
      const keys = seen.get(node) ?? new Set()
      if (keys.has(key)) return
      keys.add(key)
      seen.set(node, keys)
    }
    add(key, `硬编码样式 ${prop}: ${compact(value)}；请引用 tokens.css 中的设计 token`, line)
  }
  const css = (source, startLine, scope, inline = false) => {
    if (tableOnly || !source.trim()) return
    const ast = safeParse(inline ? `x{${source}}` : source, { from: file })
    ast.walkDecls(decl => {
      styleDeclaration(decl.prop.startsWith('--') ? decl.prop : decl.prop.toLowerCase(), decl.value, startLine + decl.source.start.line - 1, scope)
    })
  }

  function resolveBinding(node, at) {
    for (let scope = node.parent; scope; scope = scope.parent) {
      if (ts.isFunctionLike(scope) && scope.parameters.some(param => nameOf(param.name) === node.text)) return
      for (const statement of scope.statements ?? []) {
        if (!ts.isVariableStatement(statement)) continue
        const local = statement.declarationList.declarations.find(entry => nameOf(entry.name) === node.text)
        if (local) return { node: local.initializer, at }
      }
    }
    return bindings.get(node.text)
  }

  function readStyle({ node, at }, property, scope, active = new Set()) {
    if (!node || active.has(node)) return
    const visit = (child, prop = property) => readStyle({ node: child, at }, prop, scope, active)
    active.add(node)
    if (ts.isStringLiteralLike(node) || ts.isNumericLiteral(node) || (ts.isPrefixUnaryExpression(node) && ts.isNumericLiteral(node.operand))) {
      const value = ts.isStringLiteralLike(node) ? node.text : node.getText()
      if (property) styleDeclaration(property, value, at(node), scope, !ts.isStringLiteralLike(node), node)
      else if (value.includes(':')) css(value, at(node), scope, true)
    } else if (ts.isIdentifier(node)) {
      const binding = resolveBinding(node, at)
      if (binding) readStyle(binding, property, scope, active)
    } else if (ts.isObjectLiteralExpression(node) && !property) {
      for (const entry of node.properties) {
        if (ts.isPropertyAssignment(entry)) {
          const prop = nameOf(entry.name) ?? (ts.isComputedPropertyName(entry.name) && ts.isStringLiteralLike(entry.name.expression) ? entry.name.expression.text : undefined)
          if (prop) visit(entry.initializer, prop)
        } else if (ts.isShorthandPropertyAssignment(entry)) visit(entry.name, entry.name.text)
        else if (ts.isSpreadAssignment(entry)) visit(entry.expression)
      }
    } else if (ts.isArrayLiteralExpression(node)) {
      node.elements.forEach(element => visit(ts.isSpreadElement(element) ? element.expression : element))
    } else if (ts.isConditionalExpression(node)) {
      visit(node.whenTrue)
      visit(node.whenFalse)
    } else if (ts.isBinaryExpression(node) && [ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken].includes(node.operatorToken.kind)) {
      if (node.operatorToken.kind !== ts.SyntaxKind.AmpersandAmpersandToken) visit(node.left)
      visit(node.right)
    } else if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isSatisfiesExpression(node) || ts.isNonNullExpression(node)) {
      visit(node.expression)
    } else if (ts.isCallExpression(node) && /^(?:computed|ref|shallowRef|reactive|readonly)$/.test(node.expression.getText())) {
      visit(node.arguments[0])
    } else if (ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isFunctionDeclaration(node)) {
      visit(node.body)
    } else if (ts.isBlock(node)) {
      for (const statement of node.statements) if (ts.isReturnStatement(statement)) visit(statement.expression)
    }
    active.delete(node)
  }

  const js = (source, startLine, ext = 'ts') => {
    const ast = ts.createSourceFile(`ui.${ext}`, source, ts.ScriptTarget.Latest, true)
    const at = node => startLine + ast.getLineAndCharacterOfPosition(node.getStart(ast)).line
    return { ast, at }
  }
  const expression = (source, line) => {
    const { ast, at } = js(`(${source}\n)`, line)
    const statement = ast.statements[0]
    return { node: statement && ts.isExpressionStatement(statement) && ts.isParenthesizedExpression(statement.expression) ? statement.expression.expression : undefined, at }
  }
  const propertyEntry = (node, name) => {
    if (!node || !ts.isObjectLiteralExpression(node)) return
    const entry = node.properties.find(prop => (ts.isPropertyAssignment(prop) || ts.isShorthandPropertyAssignment(prop)) && nameOf(prop.name) === name)
    return entry && (ts.isShorthandPropertyAssignment(entry) ? entry.name : entry.initializer)
  }
  const componentName = (node) => nameOf(node) ?? (node && ts.isCallExpression(node) && /^(?:resolveComponent|resolveDynamicComponent)$/.test(node.expression.getText()) ? nameOf(node.arguments[0]) : undefined)
  const renderCalls = new Set(['h', 'createVNode', 'createElementVNode', 'createBlock'])

  function scanScript({ ast, at }) {
    const walk = (node) => {
      if (ts.isVariableDeclaration(node) && node.initializer && /\bCSSProperties\b/.test(node.getText().slice(0, node.initializer.pos - node.getStart()))) {
        readStyle({ node: node.initializer, at }, undefined, 'script')
      }
      if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken && ts.isPropertyAccessExpression(node.left)) {
        const { expression: target, name } = node.left
        if (ts.isPropertyAccessExpression(target) && target.name.text === 'style') readStyle({ node: node.right, at }, name.text === 'cssText' ? undefined : name.text, 'DOM style')
      }
      if (ts.isCallExpression(node)) {
        const [first, second] = node.arguments
        const callee = node.expression.getText()
        if (renderCalls.has(callee)) {
          const type = nameOf(propertyEntry(second, 'type'))
          const name = componentName(first)
          checkComponent(name === 'input' && type ? `input:${type}` : name, propertyEntry(second, 'columns')?.getText(), (propertyEntry(second, 'rows') ?? propertyEntry(second, 'data'))?.getText(), at(node))
          readStyle({ node: propertyEntry(second, 'style'), at }, undefined, 'render style')
        } else if (/\.style\.setProperty$/.test(callee) && first && ts.isStringLiteralLike(first)) {
          readStyle({ node: second, at }, first.text, 'DOM style')
        }
      }
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
        const prop = name => node.attributes.properties.find(attr => ts.isJsxAttribute(attr) && attr.name.getText() === name)?.initializer
        const value = name => { const init = prop(name); return init && ts.isJsxExpression(init) ? init.expression : init }
        const tag = node.tagName.getText()
        const type = nameOf(value('type'))
        checkComponent(tag === 'input' && type ? `input:${type}` : tag, value('columns')?.getText(), (value('rows') ?? value('data'))?.getText(), at(node))
        readStyle({ node: value('style'), at }, undefined, 'JSX style')
      }
      ts.forEachChild(node, walk)
    }
    walk(ast)
  }

  const vue = file.endsWith('.vue') ? parse(text, { filename: file }) : undefined
  if (vue?.errors.length) throw new Error(`${file}: ${vue.errors[0].message ?? vue.errors[0]}`)
  const sfc = vue?.descriptor
  const sources = sfc
    ? [sfc.script, sfc.scriptSetup].filter(Boolean).map(block => js(block.content, block.loc.start.line, block.lang))
    : scripts.test(file) && !tableOnly ? [js(text, 1, file.split('.').at(-1))] : []
  for (const { ast, at } of sources) {
    for (const statement of ast.statements) {
      if (ts.isImportDeclaration(statement) && !statement.importClause?.isTypeOnly && ts.isStringLiteralLike(statement.moduleSpecifier)) {
        const module = statement.moduleSpecifier.text
        const imports = statement.importClause?.namedBindings
        if (/^element-plus(?:\/|$)/.test(module) && imports && ts.isNamedImports(imports)) {
          for (const item of imports.elements) if (!item.isTypeOnly) aliases.set(item.name.text, (item.propertyName ?? item.name).text)
        }
        if (module === 'vue-echarts' && statement.importClause?.name) aliases.set(statement.importClause.name.text, 'vue-echarts')
        const typeOnly = imports && ts.isNamedImports(imports) && imports.elements.length > 0 && imports.elements.every(item => item.isTypeOnly) && !statement.importClause.name
        if (!tableOnly && !typeOnly && /^echarts(?:\/|$)/.test(module) && file !== `${UI}UiChart.vue`) {
          add(`chart:${module}`, '禁止直接引入 ECharts 渲染；请复用 UiChart', at(statement))
        }
      } else if (ts.isVariableStatement(statement)) {
        for (const entry of statement.declarationList.declarations) {
          if (ts.isIdentifier(entry.name) && entry.initializer) bindings.set(entry.name.text, { node: entry.initializer, at })
        }
      } else if (ts.isFunctionDeclaration(statement) && statement.name) bindings.set(statement.name.text, { node: statement, at })
    }
  }
  if (!tableOnly) {
    for (const source of sources) scanScript(source)
    if (file.endsWith('.css')) css(text, 1, 'stylesheet')
    for (const [index, block] of (sfc?.styles ?? []).entries()) css(block.content, block.loc.start.line, `style block ${index}`)
  }
  function template(node) {
    if (node.type === 1) {
      const attribute = (name) => node.props.find(p => p.type === 6 && p.name === name)?.value
      const binding = (name) => node.props.find(p => p.type === 7 && p.name === 'bind' && p.arg?.isStatic && p.arg.content === name)?.exp
      const props = node.props.find(p => p.type === 7 && p.name === 'bind' && !p.arg)?.exp
      const object = props && expression(props.content, props.loc.start.line)
      const prop = (name) => binding(name)?.content ?? propertyEntry(object?.node, name)?.getText()
      const is = prop('is')?.trim()
      let tag = node.tag
      if (tag.toLowerCase() === 'component') tag = is?.replace(/^['"]|['"]$/g, '') ?? attribute('is')?.content
      const type = attribute('type')?.content ?? prop('type')?.match(/^['"]([^'"]+)['"]$/)?.[1]
      if (tag === 'input' && type) tag = `input:${type}`
      const click = node.props.find(p => p.type === 7 && p.name === 'on' && p.arg?.isStatic && p.arg.content === 'click')?.exp?.content
      const identity = prop('rows') ?? prop('data') ?? click ?? attribute('aria-label')?.content
      checkComponent(tag, prop('columns'), identity, node.loc.start.line)
      if (!tableOnly) {
        const style = attribute('style')
        if (style) css(style.content, style.loc.start.line, 'inline', true)
        const bound = binding('style')
        if (bound) readStyle(expression(bound.content, bound.loc.start.line), undefined, 'bound')
        if (object) readStyle({ node: propertyEntry(object.node, 'style'), at: object.at }, undefined, 'bound')
      }
    }
    for (const child of node.children ?? []) template(child)
  }
  if (sfc?.template?.ast) template(sfc.template.ast)
  return issues.sort((a, b) => a.line - b.line)
}

async function walk(dir) {
  const files = []
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const file = join(dir, entry.name)
    if (entry.isDirectory()) files.push(...await walk(file))
    else if (isSource(relative(ROOT, file).split(sep).join('/'))) files.push(file)
  }
  return files
}

function issueZone(line, hunks, old) {
  let shift = 0
  for (const [index, hunk] of hunks.entries()) {
    const { before, removed, after, added } = hunk
    const start = old ? before : after
    const count = old ? removed : added
    if (line < start || (!count && line === start)) break
    if (line < start + count) return `change:${index}`
    if (old) shift += added - removed
  }
  return `line:${line + shift}`
}

async function checkDiff(base, head, tableOnly) {
  if (!base) throw new Error('用法：--ui-diff <base> [head]')
  const git = (cwd, ...args) => execFileSync('git', args, { cwd, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 })
  const repo = git(ROOT, 'rev-parse', '--show-toplevel').trimEnd()
  const prefix = git(ROOT, 'rev-parse', '--show-prefix').trimEnd()
  const tree = (ref) => git(repo, 'rev-parse', '--verify', '--end-of-options', `${ref}^{tree}`).trim()
  const oldTree = tree(base)
  const newTree = head ? tree(head) : undefined
  const path = `${prefix}${SRC}`
  const changes = git(repo, 'diff', '--name-status', '-z', '--find-renames', '--diff-filter=ACMRT', oldTree, ...(newTree ? [newTree] : []), '--', path).split('\0')
  const files = new Map()
  for (let i = 0; i < changes.length && changes[i];) {
    const status = changes[i++]
    const oldPath = changes[i++]
    const newPath = /^[RC]/.test(status) ? changes[i++] : oldPath
    files.set(newPath, /^[AC]/.test(status) ? undefined : oldPath)
  }
  if (!newTree) {
    for (const file of git(repo, 'ls-files', '--others', '--exclude-standard', '-z', '--', path).split('\0')) {
      if (file) files.set(file, undefined)
    }
  }
  const applicable = (file) => file?.startsWith(path) && isSource(file.slice(prefix.length)) && (!tableOnly || file.endsWith('.vue'))
  let checked = 0
  let added = 0
  for (const [file, before] of files) {
    if (!applicable(file)) continue
    checked++
    const text = newTree ? git(repo, 'show', `${newTree}:${file}`) : await readFile(join(repo, file), 'utf8')
    const current = inspect(text, file.slice(prefix.length), tableOnly)
    if (!current.length) continue
    const previous = applicable(before) ? inspect(git(repo, 'show', `${oldTree}:${before}`), before.slice(prefix.length), tableOnly) : []
    const patch = previous.length ? git(repo, 'diff', '--unified=0', '--no-color', '--no-ext-diff', '--no-textconv', '--find-renames', oldTree, ...(newTree ? [newTree] : []), '--', ...new Set([before, file])) : ''
    const hunks = Array.from(patch.matchAll(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/gm), ([, before, removed = 1, after, added = 1]) => ({ before: Number(before), removed: Number(removed), after: Number(after), added: Number(added) }))
    const key = (issue, old) => `${issueZone(issue.line, hunks, old)}:${issue.key}`
    const remaining = new Map()
    for (const issue of previous) {
      const id = key(issue, true)
      remaining.set(id, (remaining.get(id) ?? 0) + 1)
    }
    for (const issue of current) {
      const id = key(issue, false)
      if (remaining.get(id)) remaining.set(id, remaining.get(id) - 1)
      else {
        added++
        console.error(`${file}:${issue.line}: ${issue.rule}`)
      }
    }
  }
  console.log(`${tableOnly ? '表格复用' : 'UI 门禁'}：检查 ${checked} 个变更文件，新增违规 ${added} 处。`)
  return added ? 1 : 0
}

const [mode, base, head] = process.argv.slice(2)
if (mode === '--ui-diff' || mode === '--table-diff') {
  process.exitCode = await checkDiff(base, head, mode === '--table-diff')
} else {
  const args = process.argv.slice(2).filter(arg => arg !== '--files')
  const explicit = args.length > 0
  const files = explicit ? args.map(file => resolve(ROOT, file)) : await walk(join(ROOT, SRC))
  let total = 0
  for (const file of files) {
    const rel = relative(ROOT, file).split(sep).join('/')
    const issues = inspect(await readFile(file, 'utf8'), rel)
    total += issues.length
    for (const { line, rule } of issues) console.log(`${rel}:${line}: ${rule}`)
  }
  console.log(`UI 盘点：检查 ${files.length} 个文件，发现 ${total} 处违规${explicit ? '' : '（存量不阻断）'}。`)
  process.exitCode = explicit && total ? 1 : 0
}
