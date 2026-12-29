import {
  $,
  $$,
  actions,
  forms,
  state,
  get,
  post,
  go,
  esc,
  badge,
  button,
  detailHeader,
  area,
  field,
  table,
  icon,
  empty,
  modal,
  close,
  values,
  foot,
  url,
  format,
  options,
  confirmAction,
  toast,
  later,
  searchBox,
} from './ui.js'
import {
  address, bindDrop, changes, documentBody, documentForm, dropZone, filePath, fileTag,
  originalText, overview, watchFile,
} from './bookcase.js'
import { answers } from './patient-forms.js'
import { personalView } from './knowledge.js'
import { wikiView } from './wiki.js'
const labels = {
  literature: ['文件', '份文档', '搜索标题或正文', '上传文档'],
  scale: ['量表库', '个量表', '搜索名称或代码', '新建量表'],
  article: ['患教文章', '篇文章', '搜索标题、摘要或正文', '新建文章'],
}
let selected,
  asset,
  items,
  query = '',
  category = '',
  iteration = 0
const base = (kind) => 'knowledge/' + kind
const tag = (a) => a.kind === 'literature' ? fileTag(a) :
  badge(
    a.kind === 'scale' && a.state === '启用' ? 'v' + a.current : a.state,
    ['已就绪', '启用', '已发布'].includes(a.state) ? 'good' : a.state === '解析失败' ? 'bad' : '',
  )
function metadata(a) {
  if (a.kind === 'scale') return `${a.category} · ${a.meta.count} 题 · ${a.summary} · v1 起 ${a.current} 版`
  if (a.kind === 'article')
    return `${a.category} · ${a.current ? 'v' + a.current : '草稿'} · 更新 ${a.changed}`
  return `v${a.current || a.head}${a.head > a.current && a.current ? ' · 最新 v'+a.head : ''} · ${a.meta.size || ''}${a.meta.chars ? ' · ' + a.meta.chars + ' 字' : ''} · ${a.changed?.slice(0,10)}`
}
function card(a) {
  const symbol =
    a.kind === 'scale'
      ? a.category.replaceAll('-', '').slice(0, 4)
      : a.kind === 'article'
        ? a.category[0]
        : a.category
  return `<a class="library-card ${a.kind}-card" href="#${base(a.kind)}/${a.ref}"><span class="lib-mark">${esc(symbol)}</span>
 <div class="lib-inner"><div class="lib-heading"><h3>${esc(a.title)}</h3>${tag(a)}</div>
 <p>${esc(metadata(a))}${a.draft && a.current ? ' · 草稿未发布' : ''}</p></div><span class="card-arrow">›</span></a>`
}
function tabStrip(kind) {
  return `<nav class="library-tabs">${Object.entries(labels)
    .map(
      ([id, l]) =>
        `<a href="#${base(id)}" class="${kind === id ? 'current' : ''}">${l[0]}<span>${items.filter((x) => x.kind === id).length}</span></a>`,
    )
    .join('')}${[['wiki','主题'], ['review','待审核'], ['personal','我的数字医生']].map(([id,name]) =>
      `<a href="#knowledge/${id}" class="${kind === id ? 'current' : ''}">${name}</a>`).join('')}</nav>`
}
function grid(records) {
  const filtered = records.filter((x) => x.kind === selected && (!category || x.category === category))
  $('#library-count').textContent = filtered.length + ' ' + labels[selected][1]
  $('#library-list').innerHTML = filtered.length
    ? `<div class="library-grid">${filtered.map(card).join('')}</div>`
    : query ? empty('没有匹配的结果') : selected === 'literature' ? '' : empty('暂无内容')
}
function results() {
  if (selected === 'literature') {
    const count = items.filter(x => x.kind === selected).length
    return `<div class="catalog library-catalog bookcase">${overview(count)}
      <div class="file-toolbar">${searchBox('kb-search', '搜索文件名、标题或正文', query)}</div>
      ${dropZone(!count)}<div id="library-list"></div></div>`
  }
  const [title, , placeholder, newLabel] = labels[selected]
  const fields = [...new Set(items.filter((x) => x.kind === 'article').map((x) => x.category))]
  return `<div class="catalog library-catalog"><div class="catalog-head"><div><h1>${title}</h1></div><span id="library-count"></span></div>
 <div class="toolbar">${searchBox('kb-search', placeholder, query)}
 ${selected === 'article' ? `<select id="article-category" aria-label="文章类别">${options([['', '全部类别'], ...fields], category)}</select>` : ''}
 ${button('new-asset', icon(selected === 'literature' ? 'upload' : 'plus', 16) + newLabel, 'btn primary big')}</div>
 <div id="library-list"></div></div>`
}
async function search() {
  const n = ++iteration
  const res = query ? await get('library', { q: query }) : items
  if (n === iteration && $('#library-list')) grid(res)
}
function detailActions(a) {
  const collect = (a.page?.body?.trim() || a.state === '已发布')
    ? `<a class="btn" href="#knowledge/personal/from-${esc(a.ref)}/${a.page?.page || 1}">整理为知识</a>` : ''
  const act = (key, label, main = false) =>
    button('asset-state', label, 'btn' + (main ? ' primary' : ''), `data-state="${key}"`)
  if (a.kind === 'scale')
    return (
      button('trial', '测试') +
      button('edit-asset', '编辑 → 新版本', 'btn primary') +
      (a.state === '启用' ? act('disable', '停用') : act('enable', '启用'))
    )
  return (
    collect + button('edit-asset', '编辑', 'btn primary') +
    (a.current ? (a.state === '已归档' ? act('restore', '恢复') : act('archive', '归档')) : '')
  )
}
function pageContent(a) {
  const n = a.page.page
  if (a.category === 'DOCX') {
    return `<section class="card"><h3>原文 · 按标题与段落定位</h3>
      <div class="prose space document-text">${originalText(a)}</div></section>`
  }
  const unit = a.category === 'PPTX' ? '张幻灯片' : '页'
  const jump = (i, l, disabled) =>
    button('page-jump', l, 'btn small', `data-page="${i}" ${disabled ? 'disabled' : ''}`)
  return `<section class="card">
 <form id="page-jumper" class="row"><strong>${a.meta.count} ${unit}</strong>
 ${jump(n - 1, '上一页', n === 1)}<input type="number" name="page" min="1" max="${a.meta.count}" value="${n}" aria-label="跳转页码" required><button class="btn small">跳转</button>${jump(n + 1, '下一页', n >= a.meta.count)}</form>
 ${a.matches.length ? `<div class="row space">匹配页区 ${a.matches.map((v) => jump(v, v, n === v)).join('')}</div>` : ''}
 <h3 class="space">第 ${n} ${unit}</h3>
 <div class="prose space document-text">${originalText(a)}</div></section>`
}
function scaleContent(a) {
  const v = a.versions[0],
    info = v.info
  return `<section class="card"><div class="between"><h2>题目</h2><span class="muted">${info.questions.length} 题</span></div>
 ${table(['#', '题干', '计分'], info.questions.map((q) => `<tr><td>${esc(q.key)}</td><td>${esc(q.label)}</td><td><div class="row">${badge('单选')}${q.options.map((o) => badge(o.label + '=' + o.score, 'good')).join('')}</div></td></tr>`).join(''))}</section>
 <section class="card"><h2>计分规则</h2><div class="prose mt8">${esc(info.rule)}</div></section>
 <section class="card"><h2>版本历史</h2>${table(['版本', '状态', '发布'], a.versions.map((v) => `<tr><td>${button('version-preview', 'v' + v.ver, 'plain', `data-ver="${v.ver}"`)}</td><td>${esc(v.ver === a.current ? a.state : v.state)}</td><td>${esc(v.published)}</td></tr>`).join(''))}</section>`
}
function articleBody(v) {
  if (!v) return empty('暂无发布版本')
  if (!v.info.blocks) return format(v.content)
  return v.info.blocks
    .map((b) => {
      if (b.kind === 'hr') return '<hr>'
      if (b.kind === 'table') {
        const [h, ...cells] = b.text.split('\n').map((t) => t.split('\t'))
        return table(
          h.map(esc),
          cells.map((row) => '<tr>' + row.map((x) => '<td>' + esc(x) + '</td>').join('') + '</tr>').join(''),
        )
      }
      const kind = ['h1', 'h2', 'h3'].includes(b.kind) ? b.kind : 'p'
      return `<${kind}>${esc(b.text)}</${kind}>`
    })
    .join('')
}
function detail(a) {
  if (a.kind === 'literature') return documentBody(a, pageContent)
  const meta = metadata(a)
  return `<section class="card"><div class="between"><div class="row">${tag(a)}<h2>${esc(a.title)}</h2></div><div class="actions">${detailActions(a)}</div></div>
 <p class="muted mt8">${esc(meta)}</p>${a.kind === 'article' ? `<p class="prose mt8">${esc(a.summary)}</p>` : ''}</section>
 ${
a.kind === 'scale'
       ? scaleContent(a)
       : `${a.draft ? '<div class="card muted">已保存未发布的草稿，点击编辑继续。</div>' : ''}
 <article class="card prose">${articleBody(a.versions[0])}</article>
 <details class="card version"><summary>历史发布版本 (${a.versions.length})</summary>${a.versions.map((v) => `<details class="version"><summary>v${v.ver} · ${esc(v.title)} · ${esc(v.published)}</summary><div class="prose">${articleBody(v)}</div></details>`).join('')}</details>`
 }`
}
export async function knowledgeView(type, ref, page, current, frame) {
  if (type === 'wiki' || type === 'review') {
    items = await get('library')
    if (current()) return wikiView(type, ref, current, frame, tabStrip(type))
    return
  }
  if (type === 'history') {
    items = await get('library')
    if (current()) return changes(current, frame, tabStrip('literature'))
    return
  }
  if (type === 'personal') {
    const all = await get('library')
    if (!current()) return
    items = all
    return personalView(tabStrip(type), ref, page, current, frame)
  }
  const kind = Object.hasOwn(labels, type) ? type : 'literature'
  if (kind !== selected) {
    query = ''
    category = ''
  }
  const location = kind === 'literature' ? address(page) : { page }
  const [list, entry] = await Promise.all([
    get('library'),
    ref ? get('asset', { ref, ...location, q: query }) : null,
  ])
  if (!current()) return
  items = list
  if (entry) entry.section = location.section
  asset = entry
  selected = kind
  frame(
    'knowledge',
    `${tabStrip(kind)}${entry ? detailHeader(base(kind), entry.title, '返回列表') + `<div class="detail-body"><div class="detail-inner">${detail(entry)}</div></div>` : `<div class="scroll-pane">${results()}</div>`}`,
    'knowledge',
  )
  if (entry) {
    if (entry.kind === 'literature') watchFile(entry,current)
    return
  }
  bindDrop()
  await search()
  if (!current()) return
  if (kind === 'literature') {
    const monitor = later(async () => {
      if (!current()) return
      const latest = await get('library')
      if (!current()) return
      items = latest
      await search()
      watch()
    })
    const watch = () => {
      if (items.some(a => ['排队中','解析中'].includes(a.parse_state))) setTimeout(monitor, 1500)
    }
    watch()
  }
  $('#kb-search').oninput = later(async (e) => {
    query = e.target.value
    await search()
  })
  if ($('#article-category'))
    $('#article-category').onchange = later(async (e) => {
      category = e.target.value
      await search()
    })
}
actions['page-jump'] = (b) => go(filePath(asset.ref, b.dataset.page, asset.version))
forms['page-jumper'] = (f) => go(filePath(asset.ref, values(f).page, asset.version))

function articleForm(a) {
  const first = a?.versions?.[0]
  const draft = a?.draft
  modal(
    a ? '编辑文章' : '新建文章',
    `<form id="article-form" data-ref="${a?.ref || ''}" class="stack">
 <div class="form-grid">${field('标题', 'title', draft?.title || a?.title || '', 'required maxlength="220"')}${field('分类', 'category', draft?.category || a?.category || '', 'required')}</div>
 ${area('摘要', 'summary', draft?.summary ?? a?.summary ?? '', 'rows="3"')}
 ${area('正文', 'body', draft?.body || first?.content || '', 'rows="10" required')}
 <footer class="dialog-footer">${button('close', '取消')}<button class="btn" value="draft" type="submit">保存草稿</button><button class="btn primary" value="publish" type="submit">发布</button></footer></form>`,
    'large',
  )
}
forms['article-form'] = async (f, b) => {
  const result = await post('asset-save', {
    ...values(f),
    kind: 'article',
    publish: b?.value === 'publish',
    ref: f.dataset.ref,
    current: asset?.current,
  })
  close()
  go(base('article') + '/' + result.ref)
  toast(result.state === '草稿' ? '已保存草稿' : '已发布')
}
actions['new-asset'] = () =>
  selected === 'article' ? articleForm() : selected === 'scale' ? scaleForm() : documentForm()
actions['edit-asset'] = () => (selected === 'article' ? articleForm(asset) : scaleForm(asset))
actions['asset-state'] = (b) => {
  const action = b.dataset.state
  const ref = asset.ref
  const details = {
    archive: ['归档文章', '归档后不可再分发。'],
    restore: ['恢复文章', '恢复后可再次分发。'],
    disable: ['停用量表', '已派发的问卷仍按派发时的版本计分。'],
    enable: ['启用量表', '启用后可再次分发。'],
    delete: ['删除文档', '删除文档与索引？此操作不可恢复。'],
    retry: ['重新解析', '重新解析将替换现有索引。'],
  }
  const file = selected === 'literature'
  if (file) {
    details.disable = ['停用文件', '文件将退出新回答，已引用它的知识和说明需重新审核。历史版本保留。']
    details.enable = ['恢复查阅', '恢复原文查阅。依赖此文件的知识和患者说明仍需重新审核。']
    details.retry = ['重新解析', '有变动将保留新旧版本。已引用的经验和患者说明需重新审核。']
  }
  const stamp = file ? { head:asset.head, revision:asset.revision } : {}
  const [title, description] = details[action]
  confirmAction(title, asset.title + '\n' + description, async () => {
    const result = await post('asset-state', { ref, action, ...stamp })
    if (result.deleted) go(base(selected))
    else await state.render()
  })
}
actions['version-preview'] = (b) => {
  const v = asset.versions.find((v) => v.ver === +b.dataset.ver)
  modal(
    v.title + ' · v' + v.ver,
    `<p class="prose">${esc(v.info.rule)}</p>${answers(v.info.questions, [], true)}`,
  )
}
actions.trial = () => {
  const info = asset.versions[0].info
  modal(
    '测试 · ' + asset.title,
    `<form id="scale-trial" data-ref="${asset.ref}">
 ${answers(info.questions)}<div class="trial-result" aria-live="polite">请选择全部题目</div>${foot('计算结果')}</form>`,
  )
  const f = $('#scale-trial')
  f.onchange = later(async () => {
    if (Object.keys(values(f)).length === info.questions.length) await trial(f)
  })
}
async function trial(f) {
  const result = await post('trial', { ref: f.dataset.ref, answers: values(f) })
  $('.trial-result', f).innerHTML =
    `<b>${result.score} · ${esc(result.band)}</b><p class="danger">${esc(result.alerts.join('、'))}</p>`
}
forms['scale-trial'] = trial

const removeEditorRow = () =>
  button('remove-editor-row', icon('close', 16), 'plain danger', 'aria-label="移除此项"')
const mini = (name, placeholder, value = '', type = 'text') =>
  `<input aria-label="${esc(placeholder)}" data-key="${name}" type="${type}" value="${esc(value)}" placeholder="${esc(placeholder)}" ${type === 'number' ? 'step="any"' : ''} required>`
function optionRow(o = {}) {
  return `<div class="option-line editor-line">${mini('label', '选项名称', o.label)}${mini('score', '分值', o.score ?? 0, 'number')}${removeEditorRow()}</div>`
}
function questionRow(q = {}) {
  return `<section class="card q-editor"><div class="between"><b class="q-order"></b>${button('remove-question', '移除题目', 'plain danger')}</div>
 <div class="space">${mini('label', '单选题题干', q.label)}</div>
 <div class="opts">${(q.options || [{ score: 0 }, { score: 1 }]).map(optionRow).join('')}</div>
 ${button('add-opt', icon('plus', 15) + '选项', 'btn small mt8')}</section>`
}
function bandRow([label, lo, hi, include] = []) {
  return `<div class="editor-line band-line">${mini('label', '分级名称', label)}${mini('lo', '下界（含）', lo, 'number')}${mini('hi', '上界', hi, 'number')}
 <label class="check-line"><input type="checkbox" data-key="include" ${include ? 'checked' : ''}>含上界</label>${removeEditorRow()}</div>`
}
function alertRow([key, score, msg] = []) {
  return `<div class="editor-line alert-line">${mini('key', '题号 q1', key)}${mini('score', '分值 ≥', score, 'number')}${mini('message', '提示语', msg)}${removeEditorRow()}</div>`
}
function renumber() {
  $$('.q-editor .q-order').forEach((b, i) => (b.textContent = '题目 q' + (i + 1)))
}
function scaleForm(a) {
  const info = a?.versions[0].info
  modal(
    a ? '编辑量表 · 发布新版本' : '新建量表',
    `<form id="scale-form" data-ref="${a?.ref || ''}" class="stack">
 <div class="form-grid">${field('量表名称', 'title', a?.title, 'required')}${field('代码', 'category', a?.category, 'required placeholder="code"')}</div>
 <div class="q-list stack">${(info?.questions || [{}]).map(questionRow).join('')}</div>
 <div>${button('add-question', icon('plus', 16) + '添加题目')}</div>
 ${field('计分维度', 'dimension', info?.dimension || '总分', 'required')}
 <div><h3>分级规则</h3><div class="bands">${(info?.bounds || []).map(bandRow).join('')}</div>
 ${button('add-band', icon('plus', 16) + '添加分级', 'btn small mt8')}</div>
 <div><h3>高危提示</h3><div class="alerts">${(info?.alerts || []).map(alertRow).join('')}</div>
 ${button('add-alert', icon('plus', 16) + '添加提醒', 'btn small mt8')}</div>
 ${foot(a ? '发布新版本' : '发布量表')}</form>`,
    'large',
  )
  renumber()
}
actions['add-question'] = () => {
  $('.q-list').insertAdjacentHTML('beforeend', questionRow())
  renumber()
  $('.q-editor:last-child input').focus()
}
actions['remove-question'] = (b) => {
  if ($$('.q-editor').length < 2) throw Error('至少保留一个题目')
  b.closest('.q-editor').remove()
  renumber()
}
actions['add-opt'] = (b) => $('.opts', b.closest('.q-editor')).insertAdjacentHTML('beforeend', optionRow())
actions['add-band'] = () => $('.bands').insertAdjacentHTML('beforeend', bandRow())
actions['add-alert'] = () => $('.alerts').insertAdjacentHTML('beforeend', alertRow())
actions['remove-editor-row'] = (b) => b.closest('.editor-line').remove()
function editorRows(selector, root) {
  return $$(selector, root).map((line) =>
    Object.fromEntries(
      $$('[data-key]', line).map((input) => [
        input.dataset.key,
        input.type === 'checkbox' ? input.checked : input.value,
      ]),
    ),
  )
}
forms['scale-form'] = async (f) => {
  const questions = $$('.q-editor', f).map((q) => ({
    label: $('input', q).value,
    options: editorRows('.option-line', q),
  }))
  const result = await post('asset-save', {
    ...values(f),
    ref: f.dataset.ref,
    current: asset?.current,
    kind: 'scale',
    questions,
    bounds: editorRows('.band-line', f),
    alerts: editorRows('.alert-line', f),
  })
  close()
  go(base('scale') + '/' + result.ref)
  toast('量表 v' + result.current + ' 已发布')
}
