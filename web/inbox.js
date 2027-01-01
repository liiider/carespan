import {
  $, actions, area, badge, button, empty, esc, field, forms, get, icon, modal, options, post, state, submit,
  route, toast, url, values, watchCare,
} from './ui.js'
import { forwarding } from './followup.js'
import { kinds, preview } from './records.js'
import { assistPanel, bindAssist, refreshAssistContext, todoFacts } from './assist.js'
import { candidates } from './extraction.js'
import { bindHistory, historyControls, historyFilter } from './history.js'
import { noteFields } from './course.js'

const labels = { read: '已阅', internal_note: '内部备注', public_reply: '患者回复',
  contact_log: '登记联系', schedule_next: '安排下次随访', complete: '处理结果' }
const tag = x => badge(x.state, x.state === '已办结' ? 'good' : x.state === '待反馈' ? 'due' : 'warn')
const docLink = id => url('attachment', { id })
const openTodo = (id, text) => button('open-todo', text, 'plain', `data-id="${id}"`)

const locked = `<span class="badge">${icon('lock', 13)} 仅医生</span>`
const visibility = x => x.visible_to_patient ? badge('已公开', 'good') : badge('未公开')

function eventList(events) {
  const kinds = [...new Set(events.map(x => x.kind))]
  return `${events.length > 8 ? historyControls('日期、原话、文件名或档案号', '在病程中查找',
      historyFilter('kind', '按病程类型筛选', kinds, '全部类型')) : ''}
    <ol class="history-rows"></ol>
    <p class="muted history-none" id="no-events" hidden>暂无匹配的病程记录</p>`
}

export function timeline(person) {
  if (!person.timeline.length) return ''
  return `<section class="course card space"><div class="between"><h2>长期病程</h2>
    <select id="course-project" aria-label="按入组筛选">${options([['', '全部入组'], ...person.enrollments.map(x =>
      [x.id, x.title + ' · ' + x.started.slice(0, 10) + ' #' + x.id])])}</select></div>
    ${eventList(person.timeline)}</section>`
}

export function bindTimeline(person) {
  const root = $('.profile .course')
  if (root) bindEvents(root, person.timeline)
}

export function bindJourney(eid) {
  const panel = $('.case-journey')
  const root = $('.journey-events', panel)
  let reading = false
  const load = async () => {
    if (!panel.open || reading) return
    reading = true
    const loading = document.createTextNode('正在读取本次入组记录…')
    root.replaceChildren(loading)
    try {
      const events = await get('case-timeline', { eid })
      if (!loading.isConnected || !panel.open) return
      root.innerHTML = eventList(events)
      bindEvents(root, events)
    } catch {
      loading.textContent = '未能读取旅程，请收起后重新打开。'
    } finally { reading = false }
  }
  panel.ontoggle = load
  load()
}

function bindEvents(root, events) {
  const files = new Map(events.filter(x => x.file).map(x => [x.document, x.file]))
  const basis = x => files.has(x.source_document) ? preview(files.get(x.source_document), '查看依据原件') :
    button('source-doc', '查看依据', 'plain', `data-eid="${x.eid}" data-id="${x.source_document}"`)
  const row = x => `<li data-eid="${x.eid}">
      <small>${x.kind === '报告' ? '报告日期　' : ''}${esc(x.occurred || (x.kind === '报告' ? '待补充' : '发生时间待补充'))} · ${esc(x.program)} · #${x.eid}</small>
      <div class="row"><b>${esc(x.kind)}</b>${badge(x.category, x.category === '医生确认' ? 'good' : x.category === 'AI 提取待核对' ? 'warn' : '')}
      ${x.kind === '患者回复' ? visibility(x) : x.kind === '内部备注' ? locked : x.status && x.status !== x.category ? badge(x.status) : ''}
      ${x.receipt_state ? badge('回执 · ' + x.receipt_state) : ''}
      ${x.superseded ? badge('已修正') : ''}
      ${x.todo ? openTodo(x.todo, '查看详情') : ''}
      ${x.task ? button('case-task', '当时任务', 'plain', `data-eid="${x.eid}" data-id="${x.task}"`) : ''}
      ${x.file ? `${preview(x.file)} <a href="${docLink(x.file)}">下载原件</a>` : ''}</div>
      <p>${esc(x.content)}</p>
      <small>${esc([x.author, x.version && 'v' + x.version, x.basis, x.document && '档案 ' + x.document,
        x.registered && x.registered !== x.occurred && x.registered + ' 登记'].filter(Boolean).join(' · '))}</small>
      ${x.document ? button('source-doc', '查看档案', 'plain', `data-eid="${x.eid}" data-id="${x.document}"`) : ''}
      ${x.source_document ? basis(x) : ''}</li>`
  bindHistory(root, events, row,
    x => [x.content, x.kind, x.category, x.author, x.occurred, x.registered, x.program, x.status, x.receipt_state, x.basis,
      x.document && '档案 ' + x.document, x.todo && '回执 ' + x.todo],
    (x, { kind }) => !kind || kind === x.kind, $('#course-project', root))
}

export function projectTodos(items) {
  if (!items.length) return ''
  const sorted = [...items].sort((a,b) => !!a.resolved_at - !!b.resolved_at || b.created.localeCompare(a.created) || b.id - a.id)
  const row = x => button('open-todo', `<span>${esc(x.question || x.title)}<small>${x.created.slice(0, 16)} · 回执 ${x.id}</small></span>${tag(x)}`,
    'case-todo between', `data-id="${x.id}"`)
  return `<section class="card span-2"><div class="row"><h2>处理记录</h2>${badge(items.length)}</div>
    ${sorted.slice(0,5).map(row).join('')}${sorted.length > 5 ? `<details class="mt8"><summary>另外 ${sorted.length - 5} 条处理记录</summary>
    ${sorted.slice(5).map(row).join('')}</details>` : ''}</section>`
}

const elapsed = n => n < 1 ? '刚刚' : n < 60 ? n + ' 分钟' : n < 1440 ? Math.floor(n / 60) + ' 小时' : Math.floor(n / 1440) + ' 天'
const next = x => ({ 已办结: '查看', 待反馈: '反馈', 待补充: '跟进', 待办结: '办结' })[x.state] || '处理'
export function todoRow(x) {
  const wait = x.resolved_at ? x.resolved_at.slice(5, 16) : elapsed(x.wait_minutes)
  return button('open-todo', `<span class="todo-person"><b>${esc(x.name)}</b><small>${esc(x.code)}</small></span>
    <span class="todo-project">${esc(x.program)}<small>入组 #${x.eid} · ${x.enrollment_state}</small></span>
    <span class="todo-source"><b>${esc(x.title)}</b>
      <small>${esc((x.question || x.summary).slice(0, 75))}${x.score != null ? ' · ' + x.score + ' 分' : ''}</small>
      <span class="row">${x.reasons.map(r => badge(r, r === '测评提醒' ? 'bad' : '')).join('')}${x.reminder ? badge(x.reminder, 'warn') : ''}</span></span>
    <span class="todo-wait">${wait}<small>${x.resolved_at ? '办结时间' : x.next_due && x.enrollment_state === '在管' ?
      (x.next_due.slice(0, 4) === state.today.slice(0, 4) ? x.next_due.slice(5) : x.next_due) + ' 跟进' : x.created.slice(5, 16)}</small></span>
    <span class="todo-state">${tag(x)}<small>${x.read_at ? '已阅' : '未阅'}</small></span>
    <span class="todo-go">${next(x)} ${icon('next', 14)}</span>`, 'todo-row', `data-id="${x.id}"`)
}

function source(item) {
  const t = item.original, score = item.assessment
  const summary = item.handoff ? `<h3>患者问题</h3><p class="prose">${esc(item.question)}</p>
    ${item.summary ? `<p class="muted mt8">摘要　${esc(item.summary)}</p>` : ''}` :
    `<h3>${esc(item.title)} ${badge(kinds[t.kind])} ${t.revision ? badge('v' + t.revision) : ''}</h3>
    ${t.response?.length ? t.response.map((r, i) =>
      `<p class="mt8">${r.observed ? esc(r.observed.slice(0,16)) + ' · ' : (i + 1) + '. '}${esc(r.label)}　<b>${esc(r.answer)}</b></p>`).join('') : esc(item.summary)}
    ${score ? `<p class="mt8"><b>${score.score} 分 · ${esc(score.band)}</b></p>
      <p class="danger">${esc(score.alerts.join('、'))}</p>` : ''}
    <details class="mt8"><summary>派发内容与转发记录</summary>
      ${t.payload.questions?.map(q => `<p class="mt8">${esc(q.label)}<br>${q.options.map(o =>
        esc(o.label) + (o.score != null ? ' (' + o.score + ')' : '')).join(' / ')}</p>`).join('') ||
        `<p class="prose">${esc(t.payload.body)}</p>`}
      <p class="prose mt8">${esc(t.payload.rule || '')}</p><p>${esc(t.upload_hint)}</p>${forwarding(item.links)}
    </details>`
  return `<div class="todo-evidence">${summary}
    ${item.files.map(f => `<div class="between todo-file"><div><div class="row">${icon('file', 18)}${esc(f.name)}</div>
      <small class="muted">报告日期　${esc(item.course.reports.find(x => x.file === f.id)?.occurred || '待补充')}</small></div>
      <div class="row">${preview(f.id, '预览')}
      <a href="${docLink(f.id)}">下载原件</a></div></div>`).join('')}</div>`
}

function history(item) {
  return `<details class="mt8"><summary>同项目近期记录</summary>
    ${item.recent.map(x => `<p class="mt8">${x.created.slice(0, 16)} · ${esc(x.kind)}　${esc(x.headline)}
    ${x.file ? `${preview(x.file)}　<a href="${docLink(x.file)}">下载原件</a>` : ''}</p>`).join('') || empty('暂无记录')}</details>${actionLog(item)}`
}

function actionLog(item) {
  const lastReply = item.actions.find(x => x.kind === 'public_reply')
  return `<section class="action-log"><h3>处理记录</h3>
    ${item.actions.map(a => `<div class="log-entry">
      <div class="row"><b>${labels[a.kind]}</b>
      ${a.kind === 'public_reply' ? visibility(a) : a.kind === 'internal_note' ? locked : ''}
      <small>${esc(a.meta.doctor)} · ${a.created}</small></div>
      <p>${esc(a.content)}</p><small>${esc(a.meta.contacted_at || a.meta.due || a.meta.next_due || '')}</small>
      ${a.meta.draft ? button('open-draft', '起草依据 · v' + a.meta.draft_version, 'plain', `data-id="${a.meta.draft}"`) : ''}
      ${a.kind === 'public_reply' ? `<div class="row reply-tools">${button('copy-answer', '复制回复', 'plain')}
        ${a === lastReply ? button('register-contact', '登记已联系', 'plain', `data-reply="${a.id}"`) : ''}</div>` : ''}
    </div>`).join('') || '<p class="muted mt8">暂无处理记录</p>'}</section>`
}

// 未提交的手写内容仅保留到这次关闭待办，不跨患者或回执。
const pending = new WeakMap()
function preserve(detail, saved) {
  const writing = pending.get(detail) || new Map()
  const form = $('#todo-form', detail)
  if (form) writing.set(form.dataset.kind, form)
  writing.delete(saved)
  writing.delete('complete')
  return writing
}

const lastAction = item => item.actions.find(x => x.kind !== 'read')?.id || 0

function todoHeading(item) {
  return `<div class="todo-heading"><div class="row"><h2>${esc(item.name)}</h2><span class="muted">${esc(item.code)}</span>${tag(item)}${item.reminder ? badge(item.reminder, 'warn') : ''}</div>
      <p class="muted">${esc(item.program)} · 入组 #${item.eid} · ${item.created.slice(0, 16)}
        ${route()[0] === 'case' ? '' : `　<a target="_blank" rel="noopener" href="#case/${item.eid}${route()[0] === 'people' ? '' : '/workbench'}">查看个案 ↗</a>`}</p>
      ${item.read_at ? badge('已阅', 'good') : button('mark-read', '标记已阅', 'plain')}</div>`
}

function show(item, saved, resume, writing = new Map()) {
  const done = item.state === '已办结'
  const active = item.enrollment_state === '在管'
  const tabs = ['public_reply', ...(active ? ['course_note'] : []), 'internal_note', ...(active ? ['schedule_next'] : []), ...(!done ? ['complete'] : [])]
  modal('待办详情', `<div id="todo-detail" data-id="${item.id}" data-eid="${item.eid}" data-action="${lastAction(item)}">
    ${todoHeading(item)}
    <div class="todo-columns"><div class="todo-left"><div>${source(item)}${candidates(item)}${todoFacts(item)}</div>
    <div class="todo-history">${history(item)}</div></div>
    <div class="todo-right">${assistPanel(item.course, { id: item.eid, name: item.name, state: item.enrollment_state }, item.id)}
    <div class="manual-actions"><div class="todo-actions" role="group" aria-label="处理待办">${tabs.map(k => button('todo-step',
      ({ public_reply: '回复患者', course_note: '记录随访', schedule_next: '安排随访', complete: '办结' })[k] || labels[k],
      'segment', `data-kind="${k}" aria-pressed="false"`)).join('')}</div>
    <div id="step"></div></div></div></div></div>`, 'full todo-dialog')
  const title = document.createElement('small')
  title.textContent = item.name + ' · ' + item.program + ' · 回执 ' + item.id
  $('#popup-title').append(title)
  const detail = $('#todo-detail')
  pending.set(detail, writing)
  watchCare(detail, item, () => get('todo', { id: item.id }), next => {
    if (next.eid !== item.eid || next.id !== item.id) throw new Error('回执与本次入组不符')
    const changed = lastAction(next) !== lastAction(item) || next.enrollment_state !== item.enrollment_state
    const editing = $('[data-edited], #contact-form, .draft-review', detail)
    if (changed && !editing && ![...writing.values()].some(f => f.dataset.edited)) return show(next)
    // 只更新事实与处理记录。其他窗口也办理了这张回执时，不替正在填写的表单推进 expected_action。
    $('.todo-heading', detail).outerHTML = todoHeading(next)
    $('.assist-facts', detail).outerHTML = todoFacts(next)
    if (JSON.stringify(next.recent) !== JSON.stringify(item.recent) ||
        JSON.stringify(next.actions) !== JSON.stringify(item.actions)) {
      const log = $('.todo-history', detail)
      const opened = $('details', log).open
      const contact = $('#contact-form', log)
      log.innerHTML = history(next)
      $('details', log).open = opened
      if (contact) {
        const entry = $('[data-reply="' + contact.elements.reply.value + '"]', log)?.closest('.log-entry') || log
        entry.append(contact)
      }
    }
    if (changed) {
      toast('这条回执已有新的处理记录，已保留当前输入，请先核对')
      if (next.state === '已办结') {
        $('.todo-actions [data-kind=complete]', detail)?.remove()
        if ($('#todo-form', detail)?.dataset.kind === 'complete') $('#todo-form [type=submit]', detail).disabled = true
      }
    }
    if (JSON.stringify(next.course) !== JSON.stringify(item.course)) {
      refreshAssistContext($('.todo-assist', detail), { reason: '随访记录' })
    }
    item = next
  })
  detail.addEventListener('input', e => {
    if (e.target.form) e.target.form.dataset.edited = '1'
  })
  bindAssist($('.todo-assist'), async id => {
    const fresh = await get('todo', { id: item.id })
    if (!detail.isConnected) return
    const fields = preserve(detail)
    await state.render()
    show(fresh, 'draft', id, fields)
  }, resume)
  function step(kind) {
    const contacted = item.actions.find(x => ['contact_log', 'public_reply'].includes(x.kind))?.kind === 'contact_log'
    const previous = $('#todo-form')
    if (previous) writing.set(previous.dataset.kind, previous)
    for (const el of document.querySelectorAll('.todo-actions button'))
      el.setAttribute('aria-pressed', el.dataset.kind === kind)
    if (writing.has(kind)) return $('#step').replaceChildren(writing.get(kind))
    const picker = (name, label, items) => `<label class="field"><span>${label}</span><select name="${name}">${options(items)}</select></label>`
    let fields, label
    if (kind === 'public_reply' || kind === 'internal_note') {
      const reply = kind === 'public_reply'
      label = reply ? '保存回复' : '保存备注'
      const hint = reply ? (done ? '追加回复后需重新登记联系。' : '') : '内部备注仅供处理时查看，助手不引用。'
      fields = `${hint ? '<small>' + hint + '</small>' : ''}<textarea aria-label="${reply ? '回复内容' : '内部备注'}" name="content" rows="3" required maxlength="4000"></textarea>`
    } else if (kind === 'course_note') {
      label = '确认保存记录'
      fields = `<small>记入本次病程，供医生和个案助手回顾。患者不可见。</small>${noteFields(item.course.reports, item.note_metrics)}`
    } else if (kind === 'schedule_next') {
      label = '保存安排'
      fields = field('随访日期', 'due', '', `min="${state.today}" required`, 'date') +
        area('随访内容（患者可见）', 'content', '', 'rows="2" required maxlength="1000"')
    } else {
      label = '确认处理'
      const finish = '已联系，办结'
      fields = picker('outcome', '处理结果', [...(contacted ? [finish] : []), '无需反馈', ...(active ? ['待补充'] : []), ...(!contacted ? [finish] : [])]) +
        '<div id="outcome"></div>'
    }
    $('#step').innerHTML = `<form class="stack" id="todo-form" data-kind="${kind}">${fields}
      <div class="row step-footer">${kind === 'public_reply' && active ? '<label class="check-line"><input type="checkbox" name="visible_to_patient">患者入口公开</label>' : ''}${submit(label)}</div></form>`
    if (kind === 'course_note') {
      const select = $('#todo-form select[name=source_document]')
      const link = document.createElement('a')
      link.target = '_blank'
      link.rel = 'noopener'
      select.closest('label').after(link)
      select.onchange = () => {
        const doc = item.course.reports.find(x => x.id === Number(select.value))
        link.hidden = !doc
        if (!doc) return
        link.href = url('attachment', { id: doc.file, preview: 1 })
        link.textContent = '预览原件 · ' + doc.headline
      }
      select.onchange()
    }
    if (kind === 'public_reply') {
      const form = $('#todo-form')
      const preview = document.createElement('details')
      preview.innerHTML = '<summary>核对回复预览</summary><p class="prose"></p>'
      preview.hidden = true
      form.querySelector('textarea').after(preview)
      form.oninput = () => {
        const content = form.elements.content.value.trim()
        preview.hidden = !content
        $('summary', preview).textContent = form.elements.visible_to_patient?.checked ?
          '核对公开预览 · ' + item.name : '核对预览 · 仅保存，不公开'
        $('p', preview).textContent = content
      }
    }
    const outcome = $('#todo-form').elements.outcome
    if (outcome) {
      outcome.onchange = () => {
        $('#outcome').innerHTML = outcome.value === '待补充' ? field('跟进日期', 'next_due', '', `min="${state.today}" required`, 'date')
          : outcome.value === '无需反馈' ? area('无需反馈原因', 'reason', '', 'rows="2" required') : contacted ? '' : contactFields()
      }
      outcome.onchange()
    }
  }
  actions['todo-step'] = b => {
    if ($('#todo-form')?.dataset.kind !== b.dataset.kind) step(b.dataset.kind)
    $('#step').scrollIntoView({ block: 'nearest' })
  }
  if (!done && (!saved || saved === 'course_note')) step(item.state === '待办结' ? 'complete' : 'public_reply')
  if (saved && saved !== 'course_note') $('.log-entry')?.scrollIntoView({ block: 'nearest' })
}

function contactFields() {
  return `<select name="method" aria-label="联系方式">${options(['微信已回复', '电话已联系', '当面已沟通'])}</select>
    <input type="datetime-local" aria-label="联系时间" name="contacted_at" required
      value="${new Date(Date.now() + 28800000).toISOString().slice(0, 16)}">`
}
actions['register-contact'] = b => {
  const current = $('#contact-form')
  const entry = b.closest('.log-entry')
  const expanded = current && entry.contains(current)
  current?.remove()
  if (expanded) return
  entry.insertAdjacentHTML('beforeend', `<form id="contact-form" class="row" data-kind="contact_log">
    <input type="hidden" name="reply" value="${b.dataset.reply}">
    ${contactFields()}${$('#todo-detail .segment[data-kind=complete]') ?
      '<label class="check-line"><input type="checkbox" name="complete">同时办结</label>' : ''}
    ${submit('确认登记')}</form>`)
  $('#contact-form').scrollIntoView({ block: 'nearest' })
}

export async function showTodo(root, id, eid) {
  const item = await get('todo', { id })
  if (!root.isConnected) return
  if (eid && item.eid !== eid) throw new Error('回执与本次入组不符')
  show(item)
}
actions['open-todo'] = b => showTodo(b, b.dataset.id)
actions['copy-answer'] = async b => {
  await navigator.clipboard.writeText(b.closest('.log-entry').querySelector('p').textContent)
  b.textContent = '已复制'
}
async function save(data) {
  const detail = $('#todo-detail')
  const { id, eid, action } = detail.dataset
  let item
  if (data.kind === 'course_note') {
    await post('course-note', { todo: id, eid, ...data, confirmed: true })
    item = await get('todo', { id })
  } else {
    item = await post('todo-act', { id, expected_action: action, ...data })
  }
  if (!detail.isConnected) return
  const fields = preserve(detail, data.kind)
  await state.render()
  show(item, data.kind, null, fields)
  if (data.kind === 'course_note') toast('随访记录已保存，可从本次病程回查')
}
actions['mark-read'] = () => post('todo-act', { id: $('#todo-detail').dataset.id, kind: 'read' })
forms['contact-form'] = forms['todo-form'] = async f => {
  const data = values(f)
  const kind = data.method ? 'contact_log' : f.dataset.kind
  f.dataset.request ||= crypto.randomUUID()
  if (kind === 'course_note') return save({ ...data, kind, request_id: f.dataset.request })
  await save({ ...data, kind, request_id: f.dataset.request, visible_to_patient: kind === 'public_reply' && !!data.visible_to_patient,
    complete: !!data.complete || data.outcome === '已联系，办结', no_feedback: data.outcome === '无需反馈',
    state: data.outcome === '待补充' ? '待补充' : '已办结' })
}
