import {
  $, actions, area, badge, button, close, detailHeader, empty, esc, field, foot, forms, get, go, icon,
  later, modal, options, post, searchBox, state, toast, values,
} from './ui.js'

const base = 'knowledge/personal'
const link = (id, page = '') => '#' + base + '/' + id + (page ? '/' + page : '')
const select = (label, name, choices, v = '') =>
  `<label class="field"><span>${label}</span><select name="${name}">${options(choices, v)}</select></label>`
const programs = () => state.home.programs.filter(p => !p.archived).map(p => [p.ref, p.title])
const label = (v, k) => v.version === k.active ? (v.expired ? '已过期' : '使用中') : v.reviewed ? '历史审核版' : '草稿'
let catalog, current, editing, query = '', filter = '', kind = '', request

function visibleList() {
  const start = $('.knowledge-start')
  if (start) start.hidden = !!catalog.items.length || !!query
  $('#personal-list').hidden = start && !start.hidden
  const rows = catalog.items.filter(v => (!kind || v.kind === kind) &&
    (!filter || (filter === 'draft' ? v.draft : filter === 'off' ? !v.active || v.expired :
      v.active && !v.expired && !v.held && (filter === 'approved' ? v.approved : !v.approved))))
  $('#knowledge-count').textContent = rows.length + ' 条'
  $('#personal-list').innerHTML = rows.length
    ? rows.map(v => `<a class="knowledge-row" href="${link(v.id)}">
        <div><div class="row"><strong>${esc(v.title)}</strong>${v.draft ? badge('草稿 v' + v.head) : ''}</div>
        <p>${esc(catalog.kinds[v.kind])} · ${esc(v.applies || v.preview)}</p></div>
        <div>${v.held ? badge('差异待复核', 'bad') : v.active && !v.expired ? badge(v.approved ? '患者可引用' : '仅本人', v.approved ? 'good' : '') +
          `<span>v${v.active} 使用中</span>` : badge(v.expired ? '已过期' : v.draft ? '待审核' : '已停用')}</div>
        <time>${esc(v.updated.slice(0, 10))}</time>${icon('next', 16)}</a>`).join('')
    : empty('没有符合条件的条目')
}

function listView() {
  const start = `<div class="card knowledge-start stack"><h2>从一份常用说明开始</h2>
      <p class="prose">打开文献或患教文章，选择「整理为知识」保留出处。也可以直接写下常见问题、处理经验或回复偏好。</p>
      <div class="row"><a href="#knowledge/literature" class="btn">选择文献页区</a>
      <a href="#knowledge/article" class="btn">选择患教文章</a></div></div>`
  return `<div class="scroll-pane"><div class="catalog library-catalog knowledge-board">
    <div class="between"><div class="row"><h1>我的数字医生</h1><span class="muted" id="knowledge-count"></span></div>
    <div class="row">${button('knowledge-trial', '试问') }<a href="${link('new')}" class="btn primary">${icon('plus', 16)}新建条目</a></div></div>
    <p class="muted mt8">审核后仅供本人参考。患者只会看到单独批准的说明。</p>
    <div class="row knowledge-filters">${searchBox('knowledge-search', '搜索标题、内容或出处', query)}
    <select id="knowledge-kind" aria-label="知识类别">${options([['', '全部类别'], ...Object.entries(catalog.kinds)], kind)}</select>
    <select id="knowledge-filter" aria-label="可用范围">${options([['', '全部范围'], ['private', '仅本人'], ['approved', '患者可引用'],
      ['draft', '有草稿'], ['off', '未启用或过期']], filter)}</select></div>
    <div id="personal-list" class="card" ${!catalog.items.length && !query ? 'hidden' : ''}></div>
    ${start}</div></div>`
}

function useList() {
  let lookup = 0
  visibleList()
  $('#knowledge-kind').onchange = e => { kind = e.target.value; visibleList() }
  $('#knowledge-filter').onchange = e => { filter = e.target.value; visibleList() }
  $('#knowledge-search').oninput = later(async e => {
    query = e.target.value
    const sequence = ++lookup
    const result = await get('knowledge', { q: query })
    if (e.target.isConnected && e.target.value === query && sequence === lookup) {
      catalog = result
      visibleList()
    }
  })
}

const cite = origin => origin
  ? `<a class="link" href="#knowledge/${esc(origin.kind)}/${esc(origin.ref)}${origin.kind === 'literature' ? '/' + origin.page + '-v' + origin.version + (origin.section ? '-s' + origin.section : '') : ''}">${esc(origin.title)} · v${origin.version}${origin.kind === 'literature' ? ' · 第 ' + origin.page + ' 页区' : ''} ↗</a>`
  : ''
function originNote(origin) {
  return !origin ? '' : `<details class="source-note"><summary>核对原文 · ${esc(origin.title)}</summary>
    ${cite(origin)}<div class="prose">${esc(origin.excerpt)}${origin.chars > origin.excerpt.length ? '\n仅展示前 6000 字' : ''}</div></details>`
}

function detailView(k, v) {
  const scope = programs().find(x => x[0] === v.program)?.[1] || (v.program ? '原方案已归档' : '全部方案')
  const usage = k.usage.find(x => x.version === v.version)
  const origin = k.origins.find(x => x.version === v.version)
  const pair = (title, value) => `<dt>${title}</dt><dd>${esc(value || '—')}</dd>`
  const versions = k.versions.map(x => `<a href="${link(k.id, x.version)}" class="${x.version === v.version ? 'viewing' : ''}">
    <strong>v${x.version}　${label(x, k)}</strong><span>${esc(x.created)}</span></a>`).join('')
  return `${detailHeader(base, v.title, '全部条目')}<div class="detail-body">
    <div class="knowledge-board knowledge-columns"><div class="stack">
      <section class="card stack"><div class="between"><div class="row">${badge(catalog.kinds[v.kind])}
        ${badge('v' + v.version + ' · ' + label(v, k), v.version === k.active && !v.expired ? 'good' : '')}</div>
        <div class="row">${k.active ? button('knowledge-stop', '停用 v' + k.active) : ''}
        <a href="${link(k.id, 'edit')}" class="btn primary">${k.head !== v.version ? '编辑最新 v' + k.head : k.versions[0].reviewed ? '修订新版' : '继续编辑'}</a></div></div>
        <div class="prose">${esc(v.body)}</div>
        <dl class="knowledge-meta">${pair('适用', v.applies)}${pair('例外', v.exceptions)}${pair('限制', v.limits)}
          ${pair('匹配', v.keywords || (v.kind === 'preference' ? '起草时应用' : ''))}
          ${pair('范围', [scope, v.when !== 'all' && catalog.conditions[v.when]].filter(Boolean).join(' · '))}
          ${pair('排除', [v.exclude, v.unless !== 'all' && catalog.conditions[v.unless]].filter(Boolean).join(' · '))}
          ${v.group ? pair('互斥主题', v.group) : ''}${pair('有效期至', v.expires || '未设期限')}
          ${pair('出处', v.source)}${pair('审核', v.reviewer ? v.reviewer + ' · ' + v.reviewed : '待审核')}</dl>
        ${originNote(v.origin)}
        ${origin ? `<a class="link" href="#case/${origin.eid}/draft/${origin.draft}">回查改稿 #${origin.draft} · v${origin.edit} ↗</a>` : ''}
      </section>
      <section class="card stack"><div class="row"><h2>患者咨询</h2>
        ${v.approved && k.active === v.version && !v.expired && !k.held ? badge('允许引用', 'good') : badge('当前不可引用')}</div>
        ${k.held && k.active === v.version ? '<p class="book-gap">新资料与这版内容有差异，已暂停患者引用。<a class="link" href="#knowledge/review">核对差异 ↗</a></p>' : ''}
        ${v.approved ? `<div><strong>${esc(v.patient.title)}</strong><p class="prose mt8">${esc(v.patient.body)}</p>
          <p class="muted mt8">出处　${esc(v.patient.source)}</p></div>` : '<p class="muted">未批准患者说明，医生要点仅本人可用。</p>'}
      </section></div>
      <aside class="card stack"><div class="between"><h2>版本与操作</h2>${button('knowledge-trial', '试问', 'btn small')}</div>
        <nav class="knowledge-history">${versions}</nav>
        <div class="source-note usage-note">
          <strong>v${v.version} 参与起草 ${usage?.drafts || 0} 次</strong>
          ${usage ? `<p class="mt8">其中 ${usage.applied} 份确认了回复或安排，${usage.revised} 份修改了回复再确认。</p>
            <p class="muted mt8">按草稿计数。列为依据不代表该条内容被采纳。</p>` : ''}
        </div>
        ${k.actions.map(x => `<p class="muted">${esc(x.created)}<br>${esc(x.actor)} · ${esc(x.action)} v${x.version}${x.reason ? ' · ' + esc(x.reason) : ''}</p>`).join('')}
      </aside>
    </div></div>`
}

export function knowledgeFields(meta, v = {}, reuse = false) {
  const patient = v.patient || {}
  const kinds = Object.entries(meta.kinds).filter(([k]) => !reuse || ['experience','reply','preference'].includes(k))
  const choices = Object.entries(meta.conditions)
  return `<div class="stack knowledge-fields">
    <div class="${reuse ? '' : 'form-grid'}">${reuse ? `<input type="hidden" name="kind" value="${esc(v.kind)}">` : select('类别', 'kind', kinds, v.kind || 'experience')}
      ${field('标题', 'title', v.title, 'required maxlength="200" placeholder="如 复查材料核对"')}</div>
    ${area('医生要点', 'body', v.body, 'rows="4" maxlength="6000" required placeholder="记录可重复使用的做法，去除个案信息"')}
    ${reuse ? '' : field('出处或出版信息', 'source', v.source, 'maxlength="400" placeholder="如 个人复盘、文献作者与出版日期"')}
    ${originNote(v.origin)}
    <div class="form-grid">${field('适用范围', 'applies', v.applies, 'maxlength="400" placeholder="用在什么情形"')}
    ${field('问题关键词', 'keywords', v.keywords, 'maxlength="300" placeholder="如 准备材料、要带什么"')}</div>
    <div class="form-grid">${field('例外情况', 'exceptions', v.exceptions, 'maxlength="400" placeholder="没有例外请填「无」"')}
    ${field('例外关键词', 'exclude', v.exclude, 'maxlength="300" placeholder="如 异地、院外"')}</div>
    ${field('使用限制', 'limits', v.limits, 'maxlength="400" placeholder="如 仅核对材料，不推断个人安排"')}
    <details class="knowledge-more" ${v.program || v.group || v.expires || (v.when && v.when !== 'all') || (v.unless && v.unless !== 'all') ? 'open' : ''}>
      <summary>限定方案、病例条件与有效期</summary>
      <div class="stack mt8">
        <div class="form-grid">${select('限定方案', 'program', [['', '全部方案'], ...programs()], v.program)}
          ${field('有效期至', 'expires', v.expires, '', 'date')}</div>
        <div class="form-grid">${select('适用条件', 'when', choices, v.when)}
          ${select('排除条件', 'unless', choices, v.unless)}</div>
        ${field('互斥主题', 'group', v.group, 'placeholder="同一主题存在不同答案时，交由医生核对" maxlength="80"')}
      </div></details>
    <label class="check-line"><input type="checkbox" name="approved">单独批准患者可引用的说明</label>
    <div class="stack source-note patient-release" hidden>
      ${v.approved ? '<p class="muted">已带入上次的说明。本版需重新勾选批准，未勾选时仅本人可用。</p>' : ''}
      ${field('患者看到的标题', 'patient_title', patient.title, 'maxlength="100"')}
      ${area('患者可读说明', 'patient_body', patient.body, 'rows="3" maxlength="1500"')}
      ${field('患者可见出处', 'patient_source', patient.source, 'maxlength="120" placeholder="如 门诊材料清单"')}</div>
  </div>`
}

export function bindKnowledge(f) {
  const e = f.elements
  const update = () => {
    const pref = e.kind.value === 'preference'
    if (pref) e.approved.checked = false
    e.approved.disabled = pref
    e.keywords.placeholder = pref ? '留空则每次起草时使用' : '如 准备材料、要带什么'
    $('.patient-release', f).hidden = pref || (!e.approved.checked && !e.patient_body.value)
  }
  e.kind.addEventListener('change', update)
  e.approved.addEventListener('change', update)
  update()
}

function editorView(v) {
  return `${detailHeader(current ? base + '/' + current.id : base, current ? '修订条目' : '新建条目', '取消')}
    <div class="detail-body"><form id="knowledge-edit" class="knowledge-board knowledge-columns">
      <section class="card stack">${knowledgeFields(catalog, v)}</section>
      <aside class="card stack"><h2>使用范围</h2>
        <p class="prose">默认仅本人参考。问题包含任一关键词才匹配，多个词用顿号分隔。例外关键词或排除条件优先。</p>
        <p class="muted">草稿不参与回答。审核后启用新版，原版保留供追溯。</p>
        ${v.origin ? `<div class="source-note stack">${cite(v.origin)}${current ? button('knowledge-sync', '核对来源最新版', 'btn small') : ''}</div>` : ''}
        <div class="row" data-release-status></div>
        <label class="check-line"><input name="checked" type="checkbox"><span class="flex">已核对内容、授权和适用范围，已去除个案信息</span></label>
        <p role="alert" class="form-error error" hidden></p>
        <div class="row"><button class="btn" type="submit" value="draft">存草稿</button><button class="btn primary" type="submit" value="review">审核并启用</button></div>
      </aside>
    </form></div>`
}

async function fromAsset(ref, page) {
  const a = await get('asset', { ref, page })
  const article = a.kind === 'article'
  const body = (article ? a.versions?.[0]?.content : a.page?.body) || ''
  if (!['已就绪','已发布'].includes(a.state) || !body.trim()) throw new Error('当前资料没有可用的正文')
  return { title: a.title, body: body.slice(0, 6000), kind: article ? 'article' : 'literature',
    source: a.title + ' v' + a.current + (article ? '' : ' · 第 ' + page + ' 页区'),
    origin: { ref, version: a.current, page: Number(page || 1), title: a.title, kind: a.kind, excerpt: body.slice(0, 6000), chars: body.length } }
}

export async function personalView(tab, ref, page, ok, frame) {
  const creating = ref === 'new' || ref?.startsWith('from-')
  const [meta, saved, initial] = await Promise.all([get('knowledge', { q: query }),
    ref && !creating ? get('knowledge-detail', { id: ref }) : null,
    ref?.startsWith('from-') ? fromAsset(ref.slice(5), page) : {}])
  if (!ok()) return
  catalog = meta
  current = saved
  editing = current?.versions[0] || initial
  const v = current && (current.versions.find(x => x.version === Number(page)) || current.versions[0])
  frame('knowledge', tab + (!ref ? listView() : creating || page === 'edit' ? editorView(editing) : detailView(current, v)), 'knowledge')
  if (!ref) return useList()
  const f = $('#knowledge-edit')
  if (!f) return
  bindKnowledge(f)
  const access = () => {
    $('[data-release-status]', f).innerHTML = f.elements.approved.checked ? badge('本版包含患者说明', 'good') : badge('本版仅本人可用')
  }
  access()
  f.addEventListener('change', access)
  request = null
  f.addEventListener('input', e => {
    if (e.target !== f.elements.checked) f.elements.checked.checked = false
    $('.form-error', f).hidden = true
  })
}

actions['knowledge-sync'] = async () => {
  const updated = await fromAsset(editing.origin.ref, editing.origin.page)
  const f = $('#knowledge-edit')
  editing = updated
  $('.source-note', f).outerHTML = originNote(updated.origin)
  $('details.source-note', f).open = true
  f.elements.source.value = updated.source
  f.elements.checked.checked = false
  $('.source-note', f).scrollIntoView({ block: 'center' })
  toast('来源已更新，请对照原文修订要点和患者说明')
}

export function reviewedValues(f) {
  const fields = values(f)
  delete fields.checked
  fields.approved = f.elements.approved.checked
  return fields
}

forms['knowledge-edit'] = async (f, b) => {
  const review = b?.value === 'review'
  if (review && !f.elements.checked.checked) throw new Error('请先勾选核对声明')
  const data = { ...reviewedValues(f), review, confirmed: true, origin: editing.origin,
    id: current?.id, revision: current?.revision }
  const key = JSON.stringify(data)
  if (request?.key !== key) request = { key, id: crypto.randomUUID() }
  const result = await post('knowledge-save', { ...data, request_id: request.id })
  if (!f.isConnected) return
  query = filter = kind = ''
  toast(review ? '已启用 v' + result.version : '已保存草稿')
  go(base + '/' + result.id)
}

actions['knowledge-stop'] = () => {
  modal('停用 v' + current.active, `<form id="knowledge-disable" class="stack">
    <p class="muted">停止用于新的起草与问答，保留历史版本和已派发原文。</p>
    ${field('停用原因', 'reason', '', 'required maxlength="300"')}${foot('确认停用')}</form>`)
}
forms['knowledge-disable'] = async f => {
  await post('knowledge-disable', { ...values(f), id: current.id, revision: current.revision,
    request_id: f.dataset.request ||= crypto.randomUUID(), confirmed: true })
  close()
  toast('已停用')
  state.render()
}

actions['knowledge-trial'] = async () => {
  const people = await get('recipients')
  modal('试问', `<form id="knowledge-trial-form" class="stack">
    <p class="muted">按当前使用中的版本匹配，不调用模型，不保存问题。</p>
    ${field('问题', 'question', '', 'required maxlength="2000"')}
    ${select('核对病例条件', 'eid', [['', '不选患者，仅匹配通用条目'], ...people.map(p => [p.eid, p.name + ' · ' + p.program + ' · 入组 ' + p.eid])])}
    <button class="btn primary" type="submit">查看匹配结果</button><div id="knowledge-result" aria-live="polite"></div></form>`)
}
forms['knowledge-trial-form'] = async f => {
  const snapshot = values(f)
  const panels = await Promise.all(['doctor', 'patient'].map(async audience => {
    const result = await post('knowledge-preview', { ...snapshot, audience })
    return `<section class="stack"><h3>${audience === 'doctor' ? '医生可参考' : '患者可引用'}</h3>
      ${result.conflict ? '<p class="danger">同一主题说明不一致，需要医生核对。</p>' : ''}
      ${result.refs.map(x => `<div class="source-note"><strong>${esc(x.title)} v${x.version}</strong>
        <p class="prose">${esc(x.body)}</p><small>${esc(x.source)}</small></div>`).join('') || '<p class="muted">没有匹配的说明</p>'}
      ${result.skipped.map(x => `<small>未采用「${esc(x.title)}」 · ${esc(x.reason)}</small>`).join('')}</section>`
  }))
  if (!f.isConnected) return
  $('#knowledge-result').innerHTML = panels.join('')
  $('#knowledge-result').scrollIntoView({ block: 'nearest' })
}
