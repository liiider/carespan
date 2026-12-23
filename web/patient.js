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
  fileData,
  url,
  format,
} from './ui.js'
import { consult, disconnect } from './chat.js'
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
  const joined = programs.filter((p) => !pending.includes(p))
  const unread = notices.filter((n) => !n.opened).length
  function programTile(p) {
    const enrolled = active.filter((e) => e.program === p.ref)
    const can = people.some((m) => available(m, p.ref))
    return `<article class="family-plan">
  <div class="between"><h3>${esc(p.title)}</h3>${enrolled.length ? badge('进行中', 'good') : badge('v' + p.current)}</div>
  <p class="muted">${esc(p.disease)} · ${p.stages} 个阶段</p>
  ${enrolled.map((x) => `<div class="joined-person"><a href="#${careLink(x.member, x.id)}">${esc(x.name)} ${icon('next', 14)}</a>${button('leave', '退出', 'plain danger', `data-id="${x.id}"`)}</div>`).join('')}
  ${!enrolled.length || can ? button('enroll-start', enrolled.length ? '入组新成员' : '加入方案', 'btn small', `data-ref="${p.ref}"`) : ''}</article>`
  }
  app.innerHTML = `<main class="gateway home"><header class="between"><div class="tenant"><span class="tenant-mark">${icon('plus', 27)}</span><span><b>默认租户</b><small>患者服务中心</small></span></div>
 <div class="actions">${button('notices', icon('bell', 19) + (unread ? `<i>${unread}</i>` : ''), 'plain round', 'aria-label="通知"')}${button('logout', '退出登录', 'plain sign-out')}</div></header>
 <section class="family-overview"><h1>家庭健康档案</h1><div class="family-counts">${chip('家庭成员', people.length)}${chip('已入组', active.length)}${chip('管理方案', programs.length)}</div></section>
 <section class="family-section"><div class="between"><h2>家庭成员</h2>${button('member-add', icon('plus', 16) + '添加患者', 'plain')}</div>
 ${people.map((m) => `<article class="member-tile"><div class="member-info"><span class="member-icon">${esc(m.name[0])}</span><div><b>${esc(m.name)}</b><p>${esc(m.sex)} · MRN ${esc(m.mrn)}</p></div></div><div class="between"><a href="#${careLink(m.id, active.find((x) => x.member === m.id)?.id)}" class="btn primary small">疾病管理 ${icon('arrow', 16)}</a>${button('member-remove', '删除', 'plain sign-out', `data-id="${m.id}"`)}</div></article>`).join('') || `<div class="family-empty">${icon('people', 32)}<p>暂无家庭成员</p><small>请先添加患者，再选择健康管理方案。</small></div>`}</section>
 <section class="family-section"><h2>健康管理方案</h2>
 <details ${joined.length ? 'open' : ''}><summary>已加入的方案 <span>${joined.length}</span></summary>${joined.map(programTile).join('') || empty('暂无已加入的方案')}</details>
 <details id="joinable"><summary>可加入的方案 <span>${pending.length}</span></summary>${pending.map(programTile).join('') || empty('已加入全部方案')}</details>
 </section><p class="gateway-foot">仅供本机虚构档案演练</p></main>`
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
 <div class="muted">请使用虚构测试资料。同一账号下院内 MRN 不可重复。</div>
 ${field('患者姓名', 'name', '', 'required maxlength="60" placeholder="请输入姓名"')}
 ${field('院内 MRN', 'mrn', '', 'required maxlength="80" placeholder="请输入病历号"')}
 <label class="field"><span>性别</span><select name="sex">${options(['男', '女', '其他'], '其他')}</select></label>
 ${field('出生日期（选填）', 'birth', '', `max="${state.today}"`, 'date')}
 ${field('联系电话（选填）', 'phone', '', 'placeholder="请输入测试电话"', 'tel')}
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
    `确定删除“${member(b.dataset.id).name}”的本地空档案？`,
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
 <div class="answer-list">${people.map((m) => `<label class="answer"><input type="radio" name="member" value="${m.id}" ${id === m.id ? 'checked' : ''} required><span>${esc(m.name)}<small>MRN ${esc(m.mrn)}</small></span></label>`).join('')}</div>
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
          `<a class="notice" href="#${careLink(n.member, n.eid)}"><b>${esc(n.name)} · ${esc(n.content)}</b><small>${esc(n.created)}</small></a>`,
      )
      .join('') || empty('暂无通知'),
    'small',
  )
}

function taskPage(data) {
  const tasks = data.tasks
  const today = data.today
  const current = tasks.filter((t) => t.due === today && !t.submitted)
  const overdue = tasks.filter((t) => t.due < today && !t.submitted)
  const upcoming = tasks.filter((t) => t.due > today && !t.submitted)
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
       const desc = survey ? '量表「' + t.title + '」填答' : t.kind === 'article' ? '患教阅读' : '医生嘱托'
       return `<button class="task-tile ${t.submitted ? 'done' : ''}" data-act="view-task" data-id="${t.id}"><span class="task-mark">${icon(survey ? 'tasks' : t.kind === 'article' ? 'book' : 'records', 22)}</span><span class="task-label"><b>${esc(t.title)}</b><span>${esc(desc)}${singleDate ? '' : ' · ' + fmtDate(t.submitted || t.due)}</span></span>
   ${t.submitted ? `<span class="done-round">${icon('check', 13)}</span>` : `<strong>${t.due > today ? '查看' : survey ? '填写' : '阅读'}</strong>`}</button>`
     })
     .join('')}</section>`
  }
  return `<section id="task-page"><div class="task-hero"><span id="task-date">${fmtDate(today, true)}</span>
 <h1 id="task-summary">${current.length ? '今天还有 ' + current.length + ' 项任务' : '今天没有待办任务'}</h1><img src="/calendar.svg" alt=""></div>
 ${group('今日待办', current)}${group('已逾期', overdue)}${group('即将到来', upcoming)}${group('已完成', done)}
 ${tasks.length ? '' : '<p class="empty">暂无任务</p>'}</section>`
}
export function answers(questions, saved = [], readonly = false) {
  return questions
    .map(
      (
        q,
        i,
      ) => `<fieldset class="question"><legend>${i + 1}. ${esc(q.label)} <span aria-label="必填">*</span></legend>
 <div class="answer-list">${q.options.map((o, k) => `<label class="answer"><input type="radio" name="${esc(q.key)}" value="${k}" ${saved[i]?.index === k ? 'checked' : ''} ${readonly ? 'disabled' : 'required'}><span>${esc(o.label)}</span></label>`).join('')}</div></fieldset>`,
    )
    .join('')
}
actions['view-task'] = async (b) => {
  const t = await get('task', { id: b.dataset.id })
  const locked = Boolean(t.submitted) || t.due > state.today
  const qs = t.payload.questions
  modal(
    t.title,
    `<form id="answer-form" data-id="${t.id}">
 <div class="between muted"><span>${fmtDate(t.due, true)}${t.revision ? ' · v' + t.revision : ''}</span>${badge(t.submitted ? '已完成' : locked ? '尚未开始' : '待完成', t.submitted ? 'good' : '')}</div>
 ${qs ? answers(qs, t.response || [], locked) : `<div class="prose space">${format(t.payload.body)}</div>`}
 ${locked ? '' : `<footer class="dialog-footer"><button type="submit" class="btn primary wide">${qs ? '提交' : '我已阅读'}</button></footer>`}</form>`,
    'small',
  )
}
forms['answer-form'] = async (f) => {
  const eid = currentCare.enrollment.id
  await post('submit', { id: f.dataset.id, answers: values(f), read: true })
  if (currentCare?.enrollment?.id === eid) {
    await state.render()
    toast('已提交')
  }
}
function recordPage(data) {
  const e = data.enrollment
  return `<section id="record-page"><h1>健康档案</h1><p class="page-sub">${esc(e?.title || '暂无在管项目')}</p>
 <section class="record-card"><h2>观测指标</h2>
 ${data.observations.map((o) => `<div class="between space"><b>${esc(o.label)}</b><span>${esc(o.value)} ${esc(o.unit)}</span></div>`).join('') || '<p class="record-empty">暂无观测指标数据</p>'}</section>
 <section class="record-card"><div class="between"><h2>档案文档</h2>${e ? button('upload-report', icon('plus', 16) + '上传报告', 'btn primary upload-btn') : ''}</div>
 <div class="record-list">${data.documents.map((x) => `<button data-act="view-record" data-id="${x.id}"><span class="record-meta">${badge(x.kind)}<span>${fmtDate(x.created)}</span><b>›</b></span><span>${esc(x.headline)}</span></button>`).join('') || '<p class="record-empty">暂无档案文档</p>'}</div></section></section>`
}
export function showDocument(x) {
  modal(
    x.kind + ' · ' + fmtDate(x.created),
    `<p class="muted">${esc(x.created)}</p><div class="prose space">${esc(x.kind === '随访记录' ? x.content : x.headline)}</div>
 ${x.file ? `<a class="btn space" href="${url('attachment', { id: x.file })}">${icon('download')}下载原件</a>` : ''}`,
    'small',
  )
}
actions['view-record'] = (b) => showDocument(currentCare.documents.find((x) => x.id === +b.dataset.id))
actions['upload-report'] = () => {
  modal(
    '上传报告',
    `<form id="report-form" data-eid="${currentCare.enrollment.id}"><p class="muted">请仅上传虚构测试报告。支持 PDF、PNG、JPG，最大 20 MB。原件仅保存在本机。</p>
 <label class="field space"><span>报告文件</span><input name="file" required type="file" accept=".pdf,.png,.jpeg,.jpg"></label>${foot('上传')}</form>`,
    'small',
  )
}
forms['report-form'] = async (f) => {
  const file = await fileData(f.elements.file.files[0])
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
export async function mobile([path, mid, eid, key], current) {
  disconnect()
  currentCare = null
  if (path !== 'care' || !member(mid)) return household()
  const m = member(mid)
  const active = state.home.enrollments.filter((e) => e.member === m.id && e.state === '在管')
  const e = active.find((x) => x.id === +eid) || active[0]
  const tab = ['tasks', 'record', 'consult'].includes(key) ? key : 'tasks'
  if (+eid !== (e?.id || 0)) history.replaceState(null, '', '#' + careLink(m.id, e?.id, tab))
  const data = e
    ? await get('overview', { eid: e.id })
    : { tasks: [], documents: [], observations: [], today: state.today }
  if (!current()) return
  currentCare = data
  const tabs = [
    ['tasks', 'tasks', '任务'],
    ['record', 'records', '档案'],
    ['consult', 'chat', 'AI 咨询'],
  ]
  app.innerHTML = `<div class="patient-shell ${tab === 'consult' ? 'chat-shell' : ''}"><header class="patient-head"><div><a class="brand" href="#family" aria-label="返回家庭档案">${mark}疾病管理</a><button id="patient-name" data-act="member-menu" title="切换成员或项目">${esc(m.name)}${active.length > 1 ? ' · ' + esc(e.title) : ''}</button></div></header>
 <main id="main" class="patient-main">${tab === 'tasks' ? taskPage(data) : tab === 'record' ? recordPage(data) : ''}</main>
 <nav class="tab-bar" id="tab-bar" aria-label="主导航">${tabs.map(([k, i, l]) => `<a role="tab" id="tab-${k}" class="${tab === k ? 'active' : ''}" aria-selected="${tab === k}" href="#${careLink(m.id, e?.id, k)}">${icon(i, 22)}<span>${l}</span></a>`).join('')}</nav></div>`
  if (tab === 'consult') await consult(e, current)
}
