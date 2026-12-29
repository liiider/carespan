import {
  $,
  app,
  actions,
  forms,
  state,
  get,
  post,
  mark,
  icon,
  esc,
  options,
  button,
  badge,
  field,
  values,
  fmtDate,
  modal,
  foot,
  toast,
  confirmAction,
  empty,
} from './ui.js'
import { consult, disconnect } from './chat.js'
import { taskBody, reportForm, readReport } from './patient-forms.js'
import { kinds, stopped, groupRecords, recordList, showDocument } from './records.js'
let currentCare = null
const member = (id) => state.home.people.find((x) => x.id === Number(id))
const careLink = (mid, eid, tab = 'tasks') => `care/${mid}/${eid || 0}/${tab}`
const available = (human, ref) =>
  !state.home.enrollments.some((e) => e.member === human.id && e.program === ref && e.state === '在管')
const chip = (title, count) => `<div><strong>${count}</strong><span>${title}</span></div>`
function household() {
  const { people, enrollments, notices, programs } = state.home
  const active = enrollments.filter((e) => e.state === '在管')
  const pending = programs.filter((p) => !active.some((e) => e.program === p.ref))
  const joined = [...new Map(active.map((e) => [e.program, { ...e, ref: e.program }])).values()]
  const unread = notices.filter((n) => !n.opened).length
  function programTile(p) {
    const enrolled = active.filter((e) => e.program === p.ref)
    const can = !p.archived && people.some((m) => available(m, p.ref))
    return `<article class="family-plan">
  <div class="between"><h3>${esc(p.title)}</h3>${p.archived ? badge('方案已归档') : enrolled.length ? badge('进行中', 'good') : badge('v' + p.current)}</div>
  <p class="muted">${esc(p.disease)} · ${enrolled.length ? '在管 ' + enrolled.length + ' 人' : p.stages + ' 个阶段'}</p>
  ${enrolled.map((x) => `<div class="joined-person"><a href="#${careLink(x.member, x.id)}">${esc(x.name)} · ${x.title !== p.title ? esc(x.title) + ' ' : ''}v${x.ver} ${icon('next', 14)}</a>${button('leave', '退出', 'plain danger', `data-id="${x.id}"`)}</div>`).join('')}
  ${!enrolled.length || can ? button('enroll-start', enrolled.length ? '入组新成员' : '加入方案', 'btn small', `data-ref="${p.ref}"`) : ''}</article>`
  }
  app.innerHTML = `<main class="gateway home"><header class="between"><div class="tenant"><span class="tenant-mark">${icon('plus', 27)}</span><span><b>随桥</b><small>患者服务中心</small></span></div>
 <div class="actions">${button('notices', icon('bell', 19) + (unread ? `<i>${unread}</i>` : ''), 'plain round', 'aria-label="通知"')}${button('logout', '退出登录', 'plain sign-out')}</div></header>
 <section class="family-overview"><h1>家庭健康档案</h1><div class="family-counts">${chip('家庭成员', people.length)}${chip('已入组', active.length)}${chip('管理方案', programs.length)}</div></section>
 <section class="family-section"><div class="between"><h2>家庭成员</h2>${button('member-add', icon('plus', 16) + '添加患者', 'plain')}</div>
 ${people.map((m) => `<article class="member-tile"><div class="member-info"><span class="member-icon">${esc(m.name[0])}</span><div><b>${esc(m.name)}</b><p>${esc(m.sex)} · ${esc(m.mrn || m.code)}</p></div></div><div class="between"><a href="#${careLink(m.id, active.find((x) => x.member === m.id)?.id)}" class="btn primary small">疾病管理 ${icon('arrow', 16)}</a>${button('member-remove', '删除', 'plain sign-out', `data-id="${m.id}"`)}</div></article>`).join('') || `<div class="family-empty">${icon('people', 32)}<p>暂无家庭成员</p></div>`}</section>
 <section class="family-section"><h2>健康管理方案</h2>
 <details ${joined.length ? 'open' : ''}><summary>已加入的方案 <span>${joined.length}</span></summary>${joined.map(programTile).join('') || empty('暂无已加入的方案')}</details>
 <details id="joinable"><summary>可加入的方案 <span>${pending.length}</span></summary>${pending.map(programTile).join('') || empty('已加入全部方案')}</details>
 </section></main>`
  const ref = new URLSearchParams(location.search).get('join')
  if (ref) {
    history.replaceState(null, '', location.pathname + '#family')
    if (programs.some((x) => x.ref === ref)) chooseEnrollment(ref)
    else toast('该方案不存在或已归档')
  }
}
function addMember(ref = '') {
  modal(
    '添加患者',
    `<form id="member-form" data-ref="${esc(ref)}" class="patient-form">

 ${field('患者姓名', 'name', '', 'required maxlength="60" placeholder="请输入姓名"')}
 ${field('院内病历号（选填）', 'mrn', '', 'maxlength="80" placeholder="请输入病历号"')}
 <label class="field"><span>性别</span><select name="sex">${options(['男', '女', '其他'], '其他')}</select></label>
 ${field('出生日期（选填）', 'birth', '', `max="${state.today}"`, 'date')}
 ${field('联系电话（选填）', 'phone', '', 'placeholder="请输入电话"', 'tel')}
 ${foot('保存')}</form>`,
    'small',
  )
}
actions['member-add'] = () => addMember()
forms['member-form'] = async (f) => {
  const { id } = await post('member-add', values(f))
  const ref = f.dataset.ref
  await state.render()
  if (ref) chooseEnrollment(ref, id)
  else toast('已添加患者')
}
actions['member-remove'] = (b) =>
  confirmAction(
    '删除患者',
    `确定删除“${member(b.dataset.id).name}”的空档案？`,
    async () => {
      await post('member-remove', { id: b.dataset.id })
      await state.render()
    },
    '删除',
  )
actions.leave = (b) =>
  confirmAction(
    '退出管理方案',
    '退出后将停止该项目下的任务和咨询，保留已有记录。',
    async () => {
      await post('end', { eid: b.dataset.id, state: '已退出' })
      await state.render()
    },
    '确认退出',
  )
actions['enroll-start'] = (b) => chooseEnrollment(b.dataset.ref)
function chooseEnrollment(ref, id) {
  const p = state.home.programs.find((x) => x.ref === ref)
  const people = state.home.people.filter((x) => available(x, ref))
  if (!people.length) {
    modal(
      '加入管理方案',
      `<p class="subtle">${state.home.people.length ? '已有成员均已加入该项目。' : '请先添加一位家庭成员。'}</p><div class="dialog-footer">${button('join-new-member', '添加患者', 'btn primary', `data-ref="${ref}"`)}</div>`,
      'small',
    )
    return
  }
  modal(
    '选择入组成员',
    `<form id="enroll-form" class="patient-form" data-ref="${ref}" data-ver="${p.current}">
 <section class="summary-card"><h3>${esc(p.title)}</h3><p>v${p.current} · ${p.stages} 个阶段</p><details><summary>方案说明</summary><p>${esc(p.description)}</p></details></section>
 <div class="answer-list">${people.map((m) => `<label class="answer"><input type="radio" name="member" value="${m.id}" ${id === m.id ? 'checked' : ''} required><span>${esc(m.name)}<small>${esc(m.mrn || m.code)}</small></span></label>`).join('')}</div>
 ${foot('确认入组')}</form>`,
    'small',
  )
}
actions['join-new-member'] = (b) => addMember(b.dataset.ref)
forms['enroll-form'] = async (f) => {
  await post('join', { ...values(f), ref: f.dataset.ref, ver: f.dataset.ver })
  await state.render()
  toast('入组成功')
}
actions.notices = async () => {
  const data = await post('read-notices')
  state.home.notices = data
  $('[data-act=notices] i')?.remove()
  modal(
    '通知',
    data
      .map(
        (n) =>
          `<a class="notice" href="#care/${n.member}/${n.eid || 'unavailable'}/tasks/${n.task || ''}"><span><b>${esc(n.name)} · ${esc(n.content)}</b>
          <small>${esc([n.program_title, n.enrollment_state, n.task_terminated ? '已终止' : n.task_submitted ? '已提交' : '', n.created].filter(Boolean).join(' · '))}</small></span></a>`,
      )
      .join('') || empty('暂无通知'),
    'small',
  )
}

function taskPage(data) {
  const tasks = data.tasks
  const today = data.today
  const ended = data.enrollment && data.enrollment.state !== '在管'
  const pending = tasks.filter((t) => !t.submitted && !stopped(t, data.enrollment))
  const current = pending.filter((t) => t.due === today)
  const overdue = pending.filter((t) => t.due < today)
  const upcoming = pending.filter((t) => t.due > today)
  const terminated = tasks.filter((t) => stopped(t, data.enrollment))
  const done = tasks.filter((t) => t.submitted)
  function group(name, items) {
    if (!items.length) return ''
    const singleDate = items.every(
      (t) => (t.submitted || t.due).slice(0, 10) === (items[0].submitted || items[0].due).slice(0, 10),
    )
    return `<section class="task-group"><div class="between"><h2>${name}</h2><span>${singleDate ? fmtDate(items[0].submitted || items[0].due, true) : ''}</span></div>
   ${items
     .map((t) => {
       const survey = ['survey', 'scale'].includes(t.kind)
       const desc = survey ? kinds[t.kind] + '填答' : t.kind === 'article' ? '患教阅读' : '医生嘱托'
       return `<button class="task-tile ${t.submitted ? 'done' : ''}" data-act="view-task" data-id="${t.id}"><span class="task-mark">${icon(survey ? 'tasks' : t.kind === 'article' ? 'book' : 'records', 22)}</span><span class="task-label"><b>${esc(t.title)}</b><span>${esc(desc)}${singleDate ? '' : ' · ' + fmtDate(t.submitted || t.due)}</span></span>
   ${t.submitted ? `<span class="done-round">${icon('check', 13)}</span>` : stopped(t, data.enrollment) ? badge('已终止') : `<strong>${t.due > today ? '查看' : survey ? '填写' : '阅读'}</strong>`}</button>`
     })
     .join('')}</section>`
  }
  return `<section id="task-page"><div class="task-hero"><span id="task-date">${ended ? '本次入组' : fmtDate(today, true)}</span>
 <h1 id="task-summary">${ended ? '历史任务 ' + tasks.length + ' 项' : current.length ? '今天还有 ' + current.length + ' 项任务' : '今天没有待办任务'}</h1><img src="/calendar.svg" alt=""></div>
 ${group('今日待办', current)}${group('已逾期', overdue)}${group('即将到来', upcoming)}${group('已完成', done)}${group('已终止', terminated)}
 ${tasks.length ? '' : '<p class="empty">暂无任务</p>'}</section>`
}
function readOnlyBar(e) {
  if (!e || e.state === '在管') return ''
  return `<p class="care-ended" role="status"><b>本次入组${esc(e.state)} · 只读</b>
    ${e.ended ? esc(e.ended.slice(0, 10)) + ' 结束。' : ''}可查看历史任务和档案，已停止提交、上传和 AI 咨询。</p>`
}
function unavailable() {
  currentCare = null
  app.innerHTML = '<main class="center-error"><h1>该记录不可用或无权访问</h1><a href="#family" class="btn">返回家庭档案</a></main>'
}
async function readTarget(name, params) {
  try {
    return await get(name, params)
  } catch (error) {
    if ([403, 404].includes(error.status)) return null
    throw error
  }
}
async function viewTask(id) {
  const care = currentCare, gen = state.generation
  if (!care?.tasks.some((x) => String(x.id) === id)) return unavailable()
  const t = await readTarget('task', { id })
  if (care !== currentCare || gen !== state.generation) return
  if (t?.eid !== care.enrollment.id || String(t.id) !== id) return unavailable()
  const ended = stopped(t, care.enrollment)
  const locked = ended || Boolean(t.submitted) || t.due > state.today
  const qs = t.payload.questions
  modal(
    t.title,
    `<form id="answer-form" data-id="${t.id}">
 ${readOnlyBar(care.enrollment)}
 <p class="subtle">${esc(care.enrollment.name)} · ${esc(care.enrollment.title)}</p>
 <div class="between muted"><span>${kinds[t.kind]} · ${fmtDate(t.due, true)}${t.revision ? ' · v' + t.revision : ''}</span>${badge(t.submitted ? '已完成' : ended ? '已终止' : locked ? '尚未开始' : '待完成', t.submitted ? 'good' : '')}</div>
 ${ended && t.termination_reason ? `<p class="muted mt8">${esc(t.termination_reason)}</p>` : ''}
 ${taskBody(t, locked)}
 ${locked ? '' : `<footer class="dialog-footer"><button type="submit" class="btn primary wide">${qs ? '提交' : '我已阅读'}</button></footer>`}</form>`,
    'small',
  )
}
actions['view-task'] = (b) => viewTask(b.dataset.id)
forms['answer-form'] = async (f) => {
  const care = currentCare, gen = state.generation
  const { id, member } = care.enrollment
  await post('submit', { id: f.dataset.id, answers: values(f), read: true })
  if (care === currentCare && gen === state.generation) {
    history.replaceState(null, '', '#' + careLink(member, id))
    await state.render()
    toast('已提交')
  }
}
function recordPage(data) {
  const e = data.enrollment
  return `<section id="record-page"><h1>健康档案</h1><p class="page-sub">${esc(e?.title || '暂无在管项目')}</p>
 <section class="record-card"><h2>观测指标</h2>
 ${data.observations.map((o) => `<div class="between space"><b>${esc(o.label)}</b><span>${esc(o.value)} ${esc(o.unit)}</span></div>`).join('') || '<p class="record-empty">暂无观测指标数据</p>'}</section>
 <section class="record-card"><div class="between"><h2>档案文档</h2>${e?.state === '在管' ? button('upload-report', icon('plus', 16) + '上传报告', 'btn primary upload-btn') : ''}</div>
 <div class="record-list">${recordList(groupRecords(data)) || '<p class="record-empty">暂无档案文档</p>'}</div></section></section>`
}
actions['view-record'] = (b) => showDocument(currentCare.documents.find((x) => x.id === +b.dataset.id))
actions['upload-report'] = () => {
  modal(
    '上传报告',
    `<form id="report-form" data-eid="${currentCare.enrollment.id}">${reportForm('PDF、PNG、JPG，最大 20 MB')}</form>`,
    'small',
  )
}
forms['report-form'] = async (f) => {
  const file = await readReport(f)
  await post('upload', { eid: f.dataset.eid, ...file })
  await state.render()
  toast('报告已上传')
}
actions['member-menu'] = () => {
  const h = state.home
  modal(
    '家庭成员',
    `<div class="stack">${h.people
      .map((m) => {
        const list = h.enrollments.filter((e) => e.member === m.id && e.state === '在管')
        return `<div class="card"><b>${esc(m.name)}</b>${list.map((x) => `<a class="notice" href="#${careLink(m.id, x.id)}">${esc(x.title)} ›</a>`).join('') || `<a class="notice" href="#${careLink(m.id, 0)}">暂无在管项目 ›</a>`}</div>`
      })
      .join('')}<a class="btn" href="#family">返回家庭档案</a></div>`,
    'small',
  )
}
export async function mobile([path, mid, eid, key, taskId], current) {
  disconnect()
  currentCare = null
  if (path !== 'care') return household()
  const explicit = !!eid && eid !== '0'
  const m = member(mid)
  if (!m || String(m.id) !== mid || (taskId && (!explicit || key !== 'tasks'))) return unavailable()
  const enrollments = state.home.enrollments.filter((e) => e.member === m.id)
  const target = explicit
    ? enrollments.find((x) => String(x.id) === eid)
    : enrollments.find((x) => x.state === '在管')
  if (explicit && !target) return unavailable()
  const tab = ['tasks', 'record', 'consult'].includes(key) ? key : 'tasks'
  if (!explicit && target) history.replaceState(null, '', '#' + careLink(m.id, target.id, tab))
  const data = target
    ? await readTarget('overview', { eid: target.id })
    : { tasks: [], documents: [], observations: [], today: state.today }
  if (!current()) return
  const e = data?.enrollment
  if (target && (e?.id !== target.id || e.member !== m.id)) return unavailable()
  if (taskId && !data.tasks.some((x) => String(x.id) === taskId)) return unavailable()
  const ended = e && e.state !== '在管'
  currentCare = data
  const tabs = [
    ['tasks', 'tasks', '任务'],
    ['record', 'records', '档案'],
    ['consult', 'chat', 'AI 咨询'],
  ]
  app.innerHTML = `<div class="patient-shell ${tab === 'consult' && !ended ? 'chat-shell' : ''}"><header class="patient-head"><div><a class="brand" href="#family" aria-label="返回家庭档案">${mark}随桥</a><button id="patient-name" data-act="member-menu" title="切换成员或项目">${esc(m.name)}${e ? ' · ' + esc(e.title) : ''}</button></div></header>
 <main id="main" class="patient-main">${readOnlyBar(e)}${tab === 'tasks' ? taskPage(data) : tab === 'record' ? recordPage(data) : ''}</main>
 <nav class="tab-bar" id="tab-bar" aria-label="主导航">${tabs.map(([k, i, l]) => {
   const link = ended && k === 'consult' ? 'aria-disabled="true"' : `href="#${careLink(m.id, e?.id, k)}"`
   return `<a role="tab" id="tab-${k}" class="${tab === k ? 'active' : ''}" aria-selected="${tab === k}" ${link}>${icon(i, 22)}<span>${l}</span></a>`
 }).join('')}</nav></div>`
  if (taskId) await viewTask(taskId)
  if (tab === 'consult') {
    if (ended) $('#main').insertAdjacentHTML('beforeend', '<textarea id="ai-input" class="wide" aria-label="咨询问题" placeholder="本次入组已结束" disabled></textarea>')
    else {
      // 只有旧门户自动接续往次对话。新入口须显式指定允许加载的会话。
      const list = e ? await get('threads', { eid: e.id }) : []
      if (current()) await consult($('#main'), e, list[0]?.id)
    }
  }
}
