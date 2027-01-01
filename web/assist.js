import {
  $, actions, area, badge, button, esc, field, get, icon, later, options, post, state, toast, url,
} from './ui.js'
import { filePath, fileLabel, readingInfo } from './file-links.js'
import { bindReuse } from './reuse.js'
import { bindComparison } from './comparison.js'
import { caseSource, preview } from './records.js'

const instances = new WeakMap()
const instance = el => instances.get(el.closest('.assist'))
const fmt = x => esc(x?.slice(0, 16) || '时间待核对')
const modes = { private: 'AI 草稿', records: '按记录整理', cloud: '云端编排 · 本地填入事实' }
const oneLine = s => esc(s || '暂无')

function sourceList(data, label = '') {
  const items = data.sources || []
  const actual = items.filter(x => x.kind !== 'personal' && x.kind !== 'literature')
  const files = items.filter(x => x.kind === 'literature')
  const refs = data.knowledge || []
  const notes = data.skipped || []
  return `<details class="assist-sources"><summary>${label ? label + ' · ' + actual.length : '核对个案来源 · ' + actual.length + '　专业依据 · ' + refs.length}${files.length ? '　原文参考 · ' + files.length : ''}</summary>
    <template><div class="source-grid">
    ${readingInfo(data)}
    ${(data.file_gaps || []).map(gap => `<p class="needs-check">${esc(gap)}</p>`).join('')}
    ${files.map(x => `<details class="assist-original"><summary>${esc(fileLabel(x))}</summary>
      <p class="prose">${esc(x.body)}</p>
      <a href="#${esc(filePath(x.ref,x.place,x.version,x.section))}" target="_blank" rel="noopener">核对这版原文 ↗</a></details>`).join('')}
    ${actual.map(x => `<details><summary>${esc(x.title)}${x.created ? ' · ' + fmt(x.created) : ''}</summary>
      <p class="prose">${oneLine(x.body)}</p>
      ${x.basis ? `<small>依据　${esc(x.basis)}</small>` : ''}
      ${x.file ? `<a href="${url('attachment', { id: x.file, preview: 1 })}" target="_blank" rel="noopener">核对原件 ↗</a>` : ''}</details>`).join('')}
    ${refs.map(x => `<details class="assist-ref"><summary>${esc(x.title)} · v${x.version}${x.conflict ? ' · 有冲突' : ''}</summary>
      <p class="prose">${esc(x.body)}</p><small>${esc([x.source, x.applies, x.exceptions, x.limits].join(' · '))}</small>
      <a href="#knowledge/personal/${x.ref}/${x.version}" target="_blank" rel="noopener">核对该版本 ↗</a></details>`).join('')}
    ${!refs.length && !files.length && !label ? '<p class="muted">暂无匹配的专业依据</p>' : ''}
    ${notes.map(x => `<small>未用「${esc(x.title)}」 · ${esc(x.reason)}</small>`).join('')}
    </div></template></details>`
}

export function todoFacts({ course: c, eid }) {
  const source = x => {
    const file = c.reports.find(r => r.id === x.document)?.file
    return file ? preview(file, '档案 ' + x.document + ' 原件') : caseSource(eid, x.document, x.todo)
  }
  const changes = c.changes.slice(0, 3).map(v => {
    const point = x => `${fmt(x.observed)}　${esc(x.value ?? '未测')} ${esc(v.unit)} · ${esc(x.category)} · ${source(x)}`
    return `<p><strong>${esc(v.label)}</strong><br>${v.previous ? point(v.previous) + '<br>→ ' : ''}${point(v.current)}</p>`
  })
  const previous = c.recent.find(x => x.todo !== c.focus?.todo)
  const note = c.notes[0]
  const reply = c.feedback.find(x => x.visible_to_patient)
  return `<div class="assist-facts">
    <h3>${c.changes.some(v => v.previous) || previous ? '上次以来' : '近期记录'}</h3>
    ${changes.join('')}
    ${previous ? `<p>${source(previous)} · ${fmt(previous.created)}　${esc((previous.question || previous.summary || previous.title).slice(0, 130))}</p>` : ''}
    ${note ? `<p>${esc(note.category || '待核对')} · ${caseSource(eid, note.id)}　${esc(note.content.slice(0, 160))}</p>` : ''}
    ${!previous && !note && !changes.length ? '<p class="muted">缺少可对照的上次记录</p>' : ''}
    ${reply ? `<p>本次已公开　${esc(reply.content.slice(0, 140))}</p>` : ''}
    ${c.missing.slice(0, 3).map(x => `<p class="needs-check">待核实　${esc(x.text)}${x.document || x.todo ? ' · ' + source(x) : ''}</p>`).join('')}
    <p>待处理 ${c.open.length} 项　待患者提交 ${c.pending.length} 项</p>
    <p>下一步　${c.plans.map(p => p.due + ' ' + esc(p.content)).join('、') || '暂未安排'}</p></div>`
}

export function assistPanel(course, e, todo) {
  const active = e.state === '在管'
  const selected = todo || course.open[0]?.todo || course.recent[0]?.todo
  const choices = [...new Map([...course.open, ...course.recent].map(x => [x.todo, x])).values()]
  return `<section class="assist ${todo ? 'todo-assist' : 'case-assist card'}" data-eid="${e.id}" data-name="${esc(e.name)}" data-todo="${todo || ''}">
    ${active ? `<div class="assist-tools row">
    <strong class="row">${icon('assistant', 17)}随访助手</strong>
    ${!todo && choices.length ? `<select aria-label="起草对象" data-target>${options([
      ...choices.map(x => [x.todo, '回执 ' + x.todo + ' · ' + (x.question || x.title).slice(0, 40)]), ['', '只回顾个案']
    ], selected)}</select>` : ''}
    ${button('start-draft', '起草回复', 'btn small primary')}
    ${button('draft-more', '补充要求', 'plain')}
    <button type="button" class="plain toggle-comparison" aria-expanded="false">同题对照</button>
    <span class="draft-history"></span></div>
    <div class="draft-instruction" hidden>${area('补充要求（选填）', 'request', '', 'rows="2" maxlength="1000" placeholder="如 先核对上次以来的变化"')}</div>` :
      '<div class="row"><div class="draft-history"></div><button type="button" class="plain toggle-comparison" aria-expanded="false">历史对照</button></div>'}
    <div class="assist-basis"></div>
    <p class="assist-message muted" role="status" hidden></p>
    <div class="comparison-box stack" hidden></div>
    <div class="draft-content" hidden></div>
  </section>`
}

function viewDraft(d) {
  const applied = part => d.uses.find(x => x.part === part)
  const disabled = part => d.stale || applied(part) ? 'readonly' : ''
  const by = d.mode === 'records' ? d.metrics.reason : d.model
  return `<div class="draft-review stack">
    <div class="between"><div class="row">${badge(modes[d.mode])}
      <small>${esc(by)} · <span data-version>v${d.version}</span> · ${fmt(d.created)} · ${d.todo ? '回执 ' + d.todo : '个案回顾'}</small></div>
      ${button('hide-draft', '收起', 'plain')}</div>
    ${d.stale ? `<p class="needs-check">${d.discarded ? '已放弃，保留当时依据。' : '病程、知识或管理状态已变化。仅供回查，请重新起草。'}</p>` : ''}
    <div class="draft-summary"><strong>${d.mode === 'private' ? 'AI 摘要 · 待核对' : '记录摘要'}</strong><p class="prose">${esc(d.summary)}</p></div>
    ${d.conflict ? '<p class="needs-check">专业资料有不同说明，请并列核对后再编辑。</p>' : ''}
    ${d.metrics?.check_only ? '<p class="needs-check">暂无适用的患者清单。AI 整理了摘要并选择核对方向，回复与下次随访先填入核对提示。</p>' : ''}
    ${sourceList(d)}
    <div class="reply-block stack">
      ${area('患者回复草稿', 'reply', d.reply, 'rows="4" required maxlength="4000" ' + disabled('reply'))}
      ${applied('reply') ? `<p class="muted">已保存 · ${applied('reply').visible ? '患者入口公开' : '未公开'}</p>` :
        !d.todo ? '<p class="muted">未关联回执，可复制后手动联系。</p>' : d.stale ? '' :
          `<div class="row"><label class="check-line"><input type="checkbox" name="publish">患者入口公开</label>
          ${button('preview-draft', '预览回复', 'btn small', 'data-part="reply"')}</div>`}
      ${!d.todo && !d.stale ? button('copy-draft', '复制回复草稿', 'btn small') : ''}
    </div>
    <div class="plan-block stack">
      ${area('下次随访草稿', 'plan', d.plan, 'rows="2" required maxlength="1000" ' + disabled('plan'))}
      <div class="row">${field('随访日期', 'due', d.due, `min="${state.today}" ${disabled('plan')}`, 'date')}
      ${applied('plan') ? badge('安排已保存', 'good') : d.stale ? '' : button('preview-draft', '预览安排', 'btn small', 'data-part="plan"')}</div>
      ${!applied('plan') && !d.stale && Array.isArray(d.facts['个人随访安排']) ? '<small>已有随访安排，请留意日期和内容，避免重复。</small>' : ''}
    </div>
    <div class="draft-confirm" hidden></div>
    <div class="draft-accumulate"></div>
    <div class="between"><div class="row">${d.stale || d.uses.length === 2 ? '' :
      button('save-draft', '仅保存草稿', 'btn small') + button('discard-draft', '放弃草稿', 'plain')}</div>
      <small class="draft-saved">v${d.version} 已保存 · 仅本次</small></div>
    ${draftLog(d)}</div>`
}

function draftLog(d) {
  return `<details class="draft-log"><summary>起草与修订 · ${d.versions.length} 版</summary>
      ${d.versions.map(v => `<div><small>v${v.version} · ${esc(v.author)} · ${fmt(v.created)}</small>
        <p class="prose">${esc(v.reply)}\n${esc(v.due)} ${esc(v.plan)}</p></div>`).join('')}
    </details>`
}


const read = (s, name) => $('[name="' + name + '"]', s.host)
const getValue = (s, name) => read(s, name)?.value.trim() || ''
const edited = s => ['reply','plan','due'].some(k => getValue(s, k) !== s.draft[k])
const message = (s, text = '') => {
  const el = $('.assist-message', s.host)
  el.hidden = !text
  el.textContent = text
}
const payload = s => ({ id: s.draft.id, eid: s.eid, version: s.draft.version, confirmed: true })
const target = s => ({ eid: s.eid, todo: s.todo || Number($('[data-target]', s.host)?.value) || undefined })

async function run(s, fn) {
  if (!s || s.wait) return
  s.wait = true
  message(s)
  try { await fn() } catch (e) {
    message(s, e.message === 'Failed to fetch' ? '连接失败。请重试，已保存的内容不会重复写入。' : e.message)
    $('.assist-message', s.host).scrollIntoView({ block: 'nearest' })
  } finally { s.wait = false }
}

async function loadList(s) {
  const list = await get('draft-list', { eid: s.eid, todo: s.todo || undefined })
  if (!s.host.isConnected) return
  $('.draft-history', s.host).innerHTML = !list.length ? '' :
    `<select aria-label="查看历史草稿">${options([['', '草稿记录 · ' + list.length], ...list.map(d => [d.id,
    '#' + d.id + ' · ' + d.created.slice(5, 16) + (d.discarded ? ' · 已放弃' : d.used ? ' · 已采用' : ' · 草稿')])])}</select>`
  const picker = $('.draft-history select', s.host)
  if (picker) picker.onchange = later(async () => {
    const id = picker.value
    picker.value = ''
    if (id) await openDraft(s, id)
  })
}

function sync(s, d) {
  const host = s.host
  if (!host.isConnected) return
  s.draft = d
  const panel = $('.draft-content', host)
  const manual = $('.manual-actions', host.parentElement)
  if (manual) manual.hidden = !!d
  panel.hidden = !d
  $('.assist-basis', host).hidden = !!d
  const targetMenu = $('[data-target]', host)
  if (targetMenu) {
    targetMenu.disabled = !!d
    if (d) {
      if (d.todo && !targetMenu.querySelector('option[value="' + d.todo + '"]')) {
        targetMenu.add(new Option('回执 ' + d.todo, d.todo))
      }
      targetMenu.value = d.todo || ''
    }
  }
  if (!d) {
    panel.innerHTML = ''
    return
  }
  panel.innerHTML = viewDraft(d)
  const refreshReuse = bindReuse(host, d, {
    run: fn => run(s, fn), save: () => saveChanges(s), current: () => !!s.draft && !edited(s),
    reload: async id => {
      const published = read(s, 'publish')?.checked
      const next = await get('draft-detail', { eid: s.eid, id })
      if (!host.isConnected || !s.draft || edited(s)) return
      sync(s, next)
      if (published && read(s, 'publish')) read(s, 'publish').checked = true
      $('.draft-accumulate', host).scrollIntoView({ block: 'nearest' })
    },
  })
  panel.oninput = e => {
    if (!['reply','plan','due','publish'].includes(e.target.name)) return
    $('.draft-confirm', panel).hidden = true
    if (['reply','plan'].includes(e.target.name)) refreshReuse()
    $('.draft-saved', panel).textContent = edited(s) ? '修改尚未保存 · 仅本次' : 'v' + s.draft.version + ' 已保存 · 仅本次'
  }
}

function leaveDraft(s) {
  return !s.draft || !edited(s) || window.confirm('仍有未保存的修改。放弃修改并继续？')
}

async function openDraft(s, id) {
  await run(s, async () => {
    if (!leaveDraft(s)) return
    const d = await get('draft-detail', { eid: s.eid, id })
    sync(s, d)
    s.host.scrollIntoView({ block: 'start' })
  })
}

export function refreshAssistContext(host, { fresh, reason = '随访阶段' } = {}) {
  const s = instances.get(host)
  if (!s) return
  if (fresh && !s.draft) {
    const menu = $('[data-target]', host)
    const next = $('[data-target]', fresh)
    if (next) {
      if (menu && Array.from(next.options).some(o => o.value === menu.value)) next.value = menu.value
      next.onchange = s.load
      if (menu) menu.replaceWith(next)
      else $('.assist-tools strong', host)?.after(next)
    }
  }
  s.load()
  if (!s.draft || s.draft.stale) return
  // 保留正在编辑的文字，阻止把旧版依据对应的预览当成新草稿使用。
  const draft = $('.draft-review', host)
  if (!draft) return
  if (!$('.context-changed', draft)) {
    draft.insertAdjacentHTML('afterbegin', `<p class="needs-check context-changed">${esc(reason)}已更新。已保留当前文字供核对，请重新起草。</p>`)
  }
  $('.draft-confirm', draft).hidden = true
  for (const el of draft.querySelectorAll('button:not([data-act="hide-draft"]), input, select')) el.disabled = true
  for (const el of draft.querySelectorAll('textarea')) el.readOnly = true
}

export function bindAssist(host, after, resume) {
  if (!host) return
  const s = { host, eid: +host.dataset.eid, todo: +host.dataset.todo, after }
  instances.set(host, s)
  host.addEventListener('toggle', e => {
    if (e.target.open && e.target.matches('.assist-sources')) {
      const template = $('template', e.target)
      if (template) template.replaceWith(template.content)
    }
  }, true)
  const load = later(async () => {
    s.lookup = (s.lookup || 0) + 1
    const n = s.lookup
    const data = await get('case-brief', target(s))
    if (n === s.lookup && host.isConnected) $('.assist-basis', host).innerHTML = sourceList(data)
  })
  const menu = $('[data-target]', host)
  s.load = load
  if (menu) menu.onchange = load
  bindComparison(host, { active: !!$('.assist-tools', host), target: () => target(s),
    run: fn => run(s, fn), sourceList, initial: () => getValue(s, 'request') })
  if ($('.assist-tools', host)) load()
  later(loadList)(s)
  if (resume) openDraft(s, resume)
}

actions['draft-more'] = b => {
  const s = instance(b)
  const el = $('.draft-instruction', s.host)
  el.hidden = !el.hidden
  if (!el.hidden) read(s, 'request').focus()
}

actions['start-draft'] = b => {
  const s = instance(b)
  return run(s, async () => {
    if (!leaveDraft(s)) return
    const args = { ...target(s), question: getValue(s, 'request'), confirmed: true }
    const key = JSON.stringify(args)
    if (s.req?.key !== key) s.req = { key, id: crypto.randomUUID() }
    message(s, '正在核对本次病程和适用资料…')
    const picker = $('[data-target]', s.host)
    if (picker) picker.disabled = true
    try {
      const d = await post('case-draft', { ...args, request_id: s.req.id })
      if (!s.host.isConnected) return
      s.req = null
      message(s)
      sync(s, d)
      await loadList(s)
      s.host.scrollIntoView({ block: 'start' })
    } finally {
      if (picker) picker.disabled = !!s.draft
    }
  })
}

actions['open-draft'] = b => openDraft(instances.get($('.assist', b.closest('#todo-detail') || document)), b.dataset.id)
actions['hide-draft'] = b => {
  const s = instance(b)
  if (leaveDraft(s)) sync(s, null)
}
actions['copy-draft'] = async b => {
  await navigator.clipboard.writeText(getValue(instance(b), 'reply'))
  toast('已复制，尚未联系患者')
}
actions['discard-draft'] = b => {
  const s = instance(b)
  return run(s, async () => {
    if (!window.confirm('放弃此草稿？已确认的回复或安排会保留。')) return
    await post('draft-discard', { ...payload(s), request_id: b.dataset.req ||= crypto.randomUUID() })
    sync(s, null)
    await loadList(s)
  })
}

export async function saveChanges(s) {
  if (!edited(s)) return s.draft
  const p = { ...payload(s), reply: getValue(s, 'reply'), plan: getValue(s, 'plan'), due: getValue(s, 'due') }
  const key = JSON.stringify(p)
  if (s.edit?.key !== key) s.edit = { key, id: crypto.randomUUID() }
  const d = await post('draft-edit', { ...p, request_id: s.edit.id })
  if (s.host.isConnected && s.draft?.id === d.id) {
    s.draft = d
    $('[data-version]', s.host).textContent = 'v' + d.version
    $('.draft-log', s.host).outerHTML = draftLog(d)
    $('.draft-saved', s.host).textContent = edited(s) ? '修改尚未保存 · 仅本次' : 'v' + d.version + ' 已保存 · 仅本次'
  }
  return d
}
actions['save-draft'] = b => {
  const s = instance(b)
  return run(s, async () => {
    const d = await saveChanges(s)
    if (!s.host.isConnected || !s.draft || edited(s)) return
    sync(s, d)
    toast('仅保存本次草稿')
  })
}

actions['preview-draft'] = b => {
  const s = instance(b)
  const part = b.dataset.part, plan = part === 'plan'
  return run(s, async () => {
    if (plan && (!getValue(s, 'due') || getValue(s, 'due') < state.today)) {
      read(s, 'due').focus()
      throw new Error('请先选择随访日期')
    }
    const d = await saveChanges(s)
    if (!s.host.isConnected || edited(s)) return
    const visible = plan || !!read(s, 'publish')?.checked
    const panel = $('.draft-confirm', s.host)
    panel.hidden = false
    panel.innerHTML = `<h3>${esc(s.host.dataset.name)} · ${plan ? '随访安排' : '患者回复'}预览</h3>
      <p class="muted mt8">${visible ? '患者入口可见' : '仅医生留存，不向患者公开'} · 不会自动发送微信</p>
      <p class="prose mt8">${plan ? esc(d.due) + '　' : ''}${esc(d[part])}</p>
      <div class="row mt8">${button('apply-draft', plan ? '确认保存安排' : visible ? '确认公开回复' : '确认仅保存回复',
        'btn primary', `data-part="${part}" data-visible="${visible}"`)}
      ${button('cancel-preview', '继续修改')}</div>`
    panel.scrollIntoView({ block: 'nearest' })
  })
}
actions['cancel-preview'] = b => { b.closest('.draft-confirm').hidden = true }
actions['apply-draft'] = b => {
  const s = instance(b)
  return run(s, async () => {
    if (edited(s) || b.closest('.draft-confirm').hidden) throw new Error('请重新核对预览')
    const result = await post('draft-apply', { ...payload(s), part: b.dataset.part,
      request_id: b.dataset.req ||= crypto.randomUUID(), visible_to_patient: b.dataset.visible === 'true' })
    if (!s.host.isConnected) return
    toast(result.part === 'plan' ? '已保存安排' : result.visible ? '已公开，尚未登记联系' : '已保存，未公开')
    await s.after(result.id)
  })
}
