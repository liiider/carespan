import { workspace } from './workspace.js'
import {
  $,
  actions,
  forms,
  confirmAction,
  esc,
  icon,
  button,
  detailHeader,
  field,
  area,
  values,
  options,
  empty,
  badge,
  modal,
  foot,
  get,
  post,
  toast,
  format,
  state,
  watchCare,
  searchBox,
  pills,
} from './ui.js'
import { launch, manage } from './followup.js'
import { carryHistory } from './history.js'
import { timeline, projectTodos, bindTimeline, bindJourney, showTodo } from './inbox.js'
import { courseBoard, bindMeasurements } from './course.js'
import { assistPanel, bindAssist, refreshAssistContext } from './assist.js'
import { stagePicker, stagePlan, journeyContext, decisionText, bindStage } from './case-stage.js'
import { openDrawer } from './chat.js'
import { kinds, stopped, groupRecords, recordList, showDocument } from './records.js'
let data,
  term = '',
  activePerson
const stageName = (e) => esc(e.stage_title || '未记录')
let taskFilter = '全部',
  cohortKey = ''
function peopleCards(records) {
  const query = term.trim().toLowerCase()
  return records.map(m=>{
    if (![m.name,m.code,m.mrn].some(x=>(x || '').toLowerCase().includes(query))) return ''
    const hit = m.cohort_tags.find(t=>t.key===cohortKey)
    if (cohortKey && !hit) return ''
    const reason = hit && (m.active>1?'#'+hit.eid+' · ':'')+hit.reason
    return `<a class="pm-patient-card ${m.id===activePerson?.id?'active':''}" href="#people/${m.id}">
      <span class="profile-icon">${esc(m.name[0])}</span>
      <span class="flex"><b>${esc(m.name)}</b><small>${esc([m.code,m.mrn].filter(Boolean).join(' · '))}</small></span>
      ${hit?`<small class="cohort-reason" title="${esc(reason)}">${esc(reason)}</small>`:
        m.active?badge('在管 '+m.active,'good'):''}</a>`
  }).join('') || empty('暂无匹配的患者')
}

function cohortBar(filters) {
  if (!filters.length) return ''
  return `<div class="cohort-bar" role="group" aria-label="专病队列">
    ${[{key:'',label:'全部'},...filters].map(x=>button('cohort-filter',esc(x.label),'plain',
      `aria-pressed="${x.key===cohortKey}" data-key="${esc(x.key)}"`)).join('')}</div>`
}
function profile(m) {
  return `<div class="profile"><div class="card">
 <div class="between"><div class="row"><span class="profile-icon big">${esc(m.name[0])}</span><div><h2>${esc(m.name)}</h2><p class="muted mt8">${esc([m.sex, m.code, m.mrn && '病历号 ' + m.mrn].filter(Boolean).join(' · '))}</p></div></div>
 <div class="row">${badge('入组 ' + m.enrollments.length)}</div></div>
 <div class="row mt8 muted">${m.birth ? '<span>出生日期　' + esc(m.birth) + '</span>' : ''}<span>联系电话　${esc(m.phone || '未填写')}</span></div>
 <div class="between binding-tools"><div class="row">${icon('phone')}浏览器${badge(m.bound ? '已绑定' : m.awaiting_claim ? '待领取' : '未绑定', m.bound ? 'good' : '')}</div>
 <div class="row">${button('invite-create', '发起换绑', 'btn', `data-member="${m.id}"`)}
 ${m.bound || m.awaiting_claim ? button('binding-revoke', '解除绑定', 'btn danger', `data-member="${m.id}"`) : ''}</div></div></div>
 <div class="between space"><h2>入组记录</h2></div>
 ${
   m.enrollments
     .map(
       (x) => `<a href="#case/${x.id}" class="card enrollment-card">
 <div class="between"><h3>${esc(x.title)}</h3>${badge(x.state, x.state === '在管' ? 'good' : '')}</div>
 <div class="between mt8"><p class="subtle">v${x.ver} · 当前阶段　${stageName(x)}</p>${icon('next')}</div>
 <div class="muted mt8"><span data-doctor-name>${esc(state.home.doctor.doctor_name)}</span> · ${esc(x.started.slice(0, 16))} 入组 #${x.id}</div></a>`,
     )
     .join('') || empty('暂无入组记录')
 }${timeline(m)}</div>`
}
export async function peopleView(id, ok, frame) {
  const [{people:list,cohort_filters:filters}, m, invites] = await Promise.all([get('cohort'), id ? get('person', { id }) : null, get('invites')])
  const waiting = invites.filter(x => x.state === 'submitted' && !x.expired).length
  if (!ok()) return
  activePerson = m
  if (!filters.some(x=>x.key===cohortKey)) cohortKey = ''
  frame(
    'people',
    `<div class="patient-management ${m ? 'profile-selected' : ''}"><aside class="pm-picker"><div><div class="between pm-heading"><h1>患者管理</h1>${button('invite-create', icon('plus', 15) + '邀请建档', 'btn primary')}</div>
 ${searchBox('pm-search', '姓名、编号或病历号', term)}${cohortBar(filters)}
 ${button('invite-list', icon('qr', 16) + '邀请记录' + (waiting ? badge(waiting + ' 待确认', 'warn') : '') + icon('next', 14), 'plain invite-log wide')}</div><nav id="pm-patient-list">${peopleCards(list)}</nav></aside>
 <section class="profile-content">${m ? `${detailHeader('people', '患者详情', '返回列表')}<div class="detail-body" id="pm-content">${profile(m)}</div>` : `<div class="pm-empty">${icon('people', 36)}<h2>请选择患者</h2></div>`}</section></div>`,
  )
  if (m) bindTimeline(m)
  const paint = () => { $('#pm-patient-list').innerHTML = peopleCards(list) }
  $('#pm-search').oninput = e => {
    term = e.target.value
    paint()
  }
  actions['cohort-filter'] = b => {
    cohortKey = b.dataset.key
    for (const el of b.parentNode.children) el.setAttribute('aria-pressed',String(el===b))
    paint()
  }
}
function head(label, n, action = '') {
  return `<div class="between case-section-head"><div class="row"><h2>${label}</h2>${Number.isInteger(n) ? badge(n) : ''}</div>${action}</div>`
}
const countBtn = (label, id, n) =>
  button('case-list', esc(label) + (Number.isInteger(n) ? badge(n) : ''), 'btn', `data-kind="${id}"`)

function recentDocuments() {
  const records = groupRecords(data)
  return `<section class="card recent-documents">${head('最近档案', records.length, countBtn('查看全部', 'documents'))}<p class="muted">共 ${data.documents.length} 份来源</p>${recordList(records.slice(0, 5), true) || empty('暂无档案文档')}</section>`
}

function stageSaved(next) {
  if (!$('#dm-content') || data.enrollment.id !== next.enrollment.id) return
  data = next
  const old = $('.case-stage')
  old.outerHTML = stagePicker(data, measurementSummary().total)
  $('.stage-plan').outerHTML = stagePlan(data)
  $('.journey-context').outerHTML = journeyContext(data)
  $('.recent-documents').outerHTML = recentDocuments()
  bindStage(data, stageSaved)
  bindJourney(data.enrollment.id)
  refreshAssistContext($('.case-assist'))
  $('.case-progress').focus({ preventScroll: true })
}

function measurementSummary() {
  const recorded = new Map()
  const verified = new Set()
  const ids = new Set(data.course.changes.map(x => x.current.id))
  const latest = new Set(data.course.readings.filter(r => ids.has(r.id)))
  const undated = data.observations.filter(x => !x.measured_at)
  for (const x of [...data.course.readings, ...undated]) {
    if (x.category !== '医生确认' || x.value === null) continue
    const metric = data.metrics.find(m => m.key === x.key && m.label === x.label && (m.unit || '') === (x.unit || ''))
    if (!metric) continue
    verified.add(x.key)
    if (latest.has(x)) recorded.set(x.key, x)
  }
  return { recorded, undated, total: verified.size + '/' + data.metrics.length }
}

function detailBody() {
  const e = data.enrollment
  const active = e.state === '在管'
  const { recorded, undated, total } = measurementSummary()
  return `<div class="detail-inner patient-detail-body">
 <section class="card dm-patient-hero"><div class="between"><div><div class="row"><h2>${esc(e.title)}</h2>${badge(e.state, active ? 'good' : '')}${badge('v' + e.ver)}</div>
 <p class="muted mt8">${esc([e.name, e.member_code, e.mrn].filter(Boolean).join(' · '))} · <span data-doctor-name>${esc(state.home.doctor.doctor_name)}</span> · ${esc(e.started.slice(0, 16))} 入组 #${e.id}</p></div>
 <div class="row">${button('case-ai', icon('assistant', 17) + 'AI 助手')}${active ? launch(e.id) : ''}${active ? button('end-care', '结束入组', 'btn danger') : ''}</div></div>
 ${stagePicker(data, total)}
</section>
 ${courseBoard(data)}
 ${assistPanel(data.course, e)}
 <div class="case-grid">
 ${projectTodos(data.todos)}
 ${data.metrics.length || undated.length ? `<section class="card span-2">${head('观测指标', data.metrics.length)}
 <p class="muted">只列最近一次测量中医生已核实的数值。缺测、时间不明和有冲突的结果请核对原记录。</p>
 ${data.metrics.length ? `<details class="mt8" ${data.metrics.length <= 6 ? 'open' : ''}><summary>查看所有指标</summary><div class="obs-grid">${data.metrics.map(m => {
    const r = recorded.get(m.key)
    return `<div><span>${esc(m.label)}${r ? `<small>${esc(r.observed.slice(0, 16))}</small>` : ''}</span>
      <b>${esc(r?.value ?? '—')} ${esc(m.unit)}</b></div>`
  }).join('')}</div></details>` : ''}
 ${undated.length ? `<details class="mt8"><summary>未记测量时间 · ${undated.length} 条</summary>
   ${undated.map(x => `<p>${esc(x.label)}　${esc(x.value)} ${esc(x.unit)} · ${esc(x.category || '旧记录待核对')}　
     ${button('source-doc', '档案 ' + x.source, 'plain', `data-id="${x.source}" data-eid="${e.id}"`)}</p>`).join('')}</details>` : ''}</section>` : ''}
 <section class="card">${head('近期任务', data.tasks.length, `<div class="row">${countBtn('测评记录', 'assessments', data.assessments.length)}${countBtn('查看全部', 'tasks')}</div>`)}<div id="recent-tasks"></div></section>
 ${recentDocuments()}
 <details class="card span-2 case-extra"><summary>更多详情</summary>
 <div class="row mt8">${countBtn('后台作业', 'jobs', data.jobs.length)}
 ${active && data.metrics.length ? button('reextract', '重新抽取', 'btn') : ''}</div></details>
 </div></div>`
}

const terminated = (t) => stopped(t, t.recipient || data.enrollment)
const overdue = (t) => !t.submitted && !terminated(t) && t.due < state.today
function taskState(t) {
  if (t.submitted) return badge('已完成', 'good')
  if (terminated(t)) return badge('已终止')
  return overdue(t) ? badge('已逾期', 'bad') : badge('待完成', 'warn')
}
function tasks(items) {
  return (
    items
      .map((t) =>
        button(
          'case-task',
          `<div class="between">${badge(kinds[t.kind])}${taskState(t)}</div><p>${esc(t.title)}</p><small>${esc(t.due)}${t.revision ? ' · v' + t.revision : ''}</small>`,
          'case-item',
          `data-id="${t.id}" data-eid="${t.eid}"`,
        ),
      )
      .join('') || empty('暂无符合条件的任务')
  )
}
function recentTasks() {
  const count = data.tasks.filter(overdue).length
  const visible = data.tasks
    .filter(
      (t) => taskFilter === '全部' || kinds[t.kind] === taskFilter ||
        (taskFilter === '已逾期' && overdue(t)) || (taskFilter === '已终止' && terminated(t)),
    )
    .slice(0, 5)
  $('#recent-tasks').innerHTML =
    `<p class="muted">显示 ${visible.length} / ${data.tasks.length} 项 · ${count ? '逾期 ' + count + ' 项' : '暂无逾期'}</p>
 ${pills(['全部', '已逾期', '已终止', '嘱托', '患教', '问卷', '量表', '报告', '监测记录'], taskFilter, 'filter-task')}${tasks(visible)}`
}
actions['filter-task'] = (b) => {
  taskFilter = b.dataset.key
  recentTasks()
}
actions['case-doc'] = (b) => showDocument(data.documents.find((d) => d.id === +b.dataset.id), data)
actions['decision-basis'] = b => {
  const e = data.enrollment
  const x = data.decisions.find(r => r.id === +b.dataset.id && r.eid === e.id && e.id === +b.dataset.eid)
  if (!x) throw new Error('请重新打开本次入组核对推荐')
  modal('历史推荐 · 查看依据', `<div class="decision-detail">
    <p class="muted">${esc(e.name)} · 入组 #${e.id} · 方案 v${e.ver}${data.journey?.version ? ' · 历史旅程 ' + esc(data.journey.version) : ''}</p>
    <h3>推荐决策</h3><p>${decisionText(x.title)}</p>
    <h3>推荐原因</h3><p>${decisionText(x.reason)}</p>
    <div class="journey-step"><b>未关联依据档案</b><p>原记录只保留了「${esc(x.basis)}」的数量，未保存对应的档案、引文或方案段落。无法核对这条推荐的原始依据。</p></div>
  </div>`, 'small')
}
actions['case-task'] = async (b) => {
  const gen = state.generation
  const { id, eid } = b.dataset
  const read = async () => {
    const task = await get('task', { id })
    if (task.eid !== Number(eid) || task.id !== Number(id)) throw new Error('当前入组与任务不符，请重新打开个案')
    return task
  }
  const t = await read()
  if (gen !== state.generation || !b.isConnected) return
  modal(t.title, '<div id="case-task"></div>')
  const root = $('#case-task')
  root.innerHTML = taskDetail(t)
  watchCare(root, t, read, next => { root.innerHTML = taskDetail(next) })
}
function taskDetail(t) {
  return `<p>${esc(t.recipient.name)} · ${esc(t.recipient.program)} · 入组 ${t.eid}</p>
 <p class="subtle mt8">${esc(t.due)} · ${kinds[t.kind]} · ${taskState(t)}${t.revision ? ' · v' + t.revision : ''}</p>
 ${terminated(t) ? `<p class="muted mt8">${esc(t.terminated)} ${esc(t.termination_reason)}</p>` : ''}
 ${t.payload.questions?.map((q, i) => `<section class="summary-card"><b>${i + 1}. ${esc(q.label)}</b><p>${q.options.map((o) => esc(o.label)).join(' / ')}</p>${t.response ? `<p>回答　${esc(t.response[i].answer)}</p>` : ''}</section>`).join('') || `<p class="prose space">${format(t.payload.body)}</p>`}
 ${t.payload.fields?.map(x => `<p>${esc(x.label)} · ${esc(x.unit)}</p>`).join('') || ''}
 ${t.kind === 'monitor' && t.response ? t.response.map(r => `<p>${esc(r.observed)}　${esc(r.label)}　${esc(r.answer)}</p>`).join('') : ''}
 ${manage(t, !terminated(t) && t.recipient.state === '在管')}`
}
actions['end-care'] = () =>
  modal(
    '结束入组',
    `<form id="end-form"><p class="subtle">停止本次入组的任务派发，保留历史记录。</p>
 <label class="field space"><span>入组状态</span><select name="state">${options(['已退出', '已完成'])}</select></label>${foot('确认')}</form>`,
    'small',
  )
forms['end-form'] = async (f) => {
  await post('end', { eid: data.enrollment.id, state: values(f).state })
  await state.render()
}
actions['case-ai'] = () => openDrawer(data.enrollment.id)

actions.reextract = () => {
  const eid = data.enrollment.id
  confirmAction(
    '重新抽取观测指标',
    '从本次入组的随访记录重新抽取指标？',
    async () => {
      const result = await post('reextract', { eid })
      await state.render()
      toast(`已核对 ${result.documents} 份记录，新增 ${result.added} 项指标`)
    },
    '重新抽取',
  )
}
actions['case-list'] = async (b) => {
  let key = b.dataset.kind
  const id = data.enrollment.id
  const next = await get('overview', { eid: id })
  if (!b.isConnected || data.enrollment.id !== id) return
  data = next
  if (key === 'documents') modal('档案文档', recordList(groupRecords(data), true) || empty('暂无档案文档'), 'large')
  if (key === 'tasks')
    modal(
      '管理任务',
      `<p class="muted">项目任务共 ${data.tasks.length} 项</p>${tasks(data.tasks)}${data.enrollment.state === '在管' ? `<div class="dialog-footer">${state.home.legacy_qa ? button('assign', '新建任务', 'btn primary') : launch(id)}</div>` : ''}`,
    )
  if (key === 'jobs')
    modal(
      '后台作业',
      data.jobs
        .map(
          (x) =>
            `<details class="job card space"><summary>${esc(x.kind)}　${badge(x.state, 'good')} <span class="muted">${esc(x.created)}</span></summary><dl>${Object.entries(
              x.details,
            )
              .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(Array.isArray(v) ? v.join('、') : v)}</dd>`)
              .join('')}</dl></details>`,
        )
        .join('') || empty('暂无作业'),
    )
  if (key === 'assessments')
    modal(
      '测评记录',
      data.assessments
        .map(
          (x) =>
            `<div class="card space"><b>${esc(x.title)} · v${x.revision}</b><h3 class="space">${x.score} · ${esc(x.band)}</h3><p class="danger">${esc(x.alerts.join('、'))}</p><p class="muted">${esc(x.created)}</p>
              ${button('case-task', '查看当时题目与作答', 'plain', `data-eid="${id}" data-id="${x.task}"`)}</div>`,
        )
        .join('') || empty('暂无测评记录'),
    )
}
actions.assign = async () => {
  const library = await get('library')
  const { name, title } = data.enrollment
  modal(
    '新建任务',
    `<form id="assign-form">
 <p class="muted">${esc(name)} · ${esc(title)}</p>
 <div class="form-grid space"><label class="field"><span>类型</span><select name="kind">${options([
   ['scale', '量表'],
   ['article', '患教'],
   ['instruction', '嘱托'],
   ['survey', '单题问卷'],
 ])}</select></label>
 ${field('任务日期', 'due', state.today, 'required', 'date')}</div>
 <div id="assign-fields" class="stack space"></div>
 <label class="check-line space"><input type="checkbox" required>已核对患者、日期和任务内容</label>${foot('确认派发')}</form>`,
  )
  const form = $('#assign-form')
  function change() {
    const k = form.elements.kind.value
    const matches = library.filter((x) => x.kind === k && ['已发布', '启用'].includes(x.state))
    $('#assign-fields').innerHTML = ['scale', 'article'].includes(k)
      ? `<label class="field"><span>选择内容</span><select required name="version">${options([['', '请选择'], ...matches.map((x) => [x.ref + ':' + x.current, x.title + ' · v' + x.current])], '')}</select></label>`
      : field('标题', 'title', '', 'required') +
        (k === 'instruction'
          ? area('嘱托内容', 'body', '', 'required rows="4"')
          : field('题目', 'question', '', 'required') +
            area('选项（每行一个）', 'choices', '', 'required rows="4"'))
  }
  form.elements.kind.onchange = change
  change()
}
forms['assign-form'] = async (f) => {
  const d = values(f)
  if (d.version) [d.ref, d.ver] = d.version.split(':')
  if (d.choices)
    d.options = d.choices
      .split('\n')
      .map((x) => x.trim())
      .filter(Boolean)
  const result = await post('dispatch', { ...d, confirmed: true, eid: data.enrollment.id })
  await state.render()
  toast(result.duplicate ? '同一任务已存在，未重复派发' : '任务已创建')
}
export async function caseView(eid, channel, ref, ok, frame) {
  if (!channel || ['compare', 'query', 'decide'].includes(channel)) {
    try {
      return await workspace(+eid, channel, ref, ok, frame)
    } catch (err) {
      if (err.status !== 409) throw err
    }
  }
  const next = await get('overview', { eid })
  if (!ok()) return
  data = next
  taskFilter = '全部'
  const fromWorkbench = channel === 'workbench'
  const back = fromWorkbench ? 'workbench' :
    channel === 'programs' ? 'program/' + data.enrollment.program : 'people/' + data.enrollment.member
  frame(
    fromWorkbench ? 'workbench' : channel === 'programs' ? 'programs' : 'people',
    detailHeader(back, data.enrollment.name, fromWorkbench ? '返回工作台' : channel === 'programs' ? '返回方案' : '返回患者') +
      `<div id="dm-content" class="detail-body">${detailBody()}</div>`,
  )
  recentTasks()
  bindCaseDraft(channel === 'draft' ? ref : undefined)
  watchCare($('#dm-content'), data, () => get('overview', { eid }), syncCase)
  // 从待办的新标签页进入时，先在本次入组中核对编号，找不到就停在个案。
  if (channel === 'document') {
    const doc = data.documents.find(x => x.id === Number(ref))
    if (doc) showDocument(doc, data)
    else toast('本次入组未找到该档案')
  }
  if (channel === 'receipt') {
    const todo = data.todos.find(x => x.id === Number(ref))
    if (todo) await showTodo($('#dm-content'), todo.id, data.enrollment.id)
    else toast('本次入组未找到该回执')
  }
}
function bindCaseDraft(resume) {
  bindMeasurements(data)
  bindStage(data, stageSaved)
  const eid = data.enrollment.id
  bindJourney(eid)
  bindAssist($('.case-assist'), async id => {
    const next = await get('overview', { eid })
    if (data.enrollment.id !== eid || !$('#dm-content')) return
    data = next
    $('#dm-content').innerHTML = detailBody()
    recentTasks()
    bindCaseDraft(id)
  }, resume)
}
function syncCase(next) {
  if (data.enrollment.id !== next.enrollment.id) return
  const sameState = data.enrollment.state === next.enrollment.state
  const changed = JSON.stringify(data.course) !== JSON.stringify(next.course)
  data = next
  state.today = next.today
  const template = document.createElement('template')
  template.innerHTML = detailBody()
  const fresh = selector => $(selector, template.content)
  // 确认阶段、草稿和弹窗可能正在编辑。只替换展示区，保留原表单及其并发校验依据。
  if (sameState && $('.case-stage[open] form')) {
    $('.case-progress').innerHTML = fresh('.case-progress').innerHTML
  } else {
    $('.dm-patient-hero').replaceWith(fresh('.dm-patient-hero'))
    bindStage(data, stageSaved)
  }
  for (const selector of ['.case-journey', '.measurement-history', '.case-extra']) {
    if ($(selector) && fresh(selector)) fresh(selector).open = $(selector).open
  }
  for (const selector of ['.journey-events', '.measurement-history']) carryHistory($(selector), fresh(selector))
  $('.course-board').replaceWith(fresh('.course-board'))
  $('.case-grid').replaceWith(fresh('.case-grid'))
  recentTasks()
  if (!sameState) {
    $('.case-assist').replaceWith(fresh('.case-assist'))
    bindCaseDraft()
  } else {
    bindMeasurements(data)
    bindJourney(data.enrollment.id)
    if (changed) refreshAssistContext($('.case-assist'), { fresh: fresh('.case-assist'), reason: '随访记录' })
  }
}
