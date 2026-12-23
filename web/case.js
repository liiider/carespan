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
  table,
  empty,
  badge,
  modal,
  foot,
  route,
  get,
  post,
  toast,
  format,
  state,
  searchBox,
  later,
  pills,
} from './ui.js'
import { openDrawer } from './chat.js'
import { showDocument } from './patient.js'
let data,
  term = '',
  activePerson
const kinds = { survey: '量表', scale: '量表', instruction: '嘱托', article: '患教' }
const tr = (cells) => '<tr>' + cells.map((x) => `<td>${x}</td>`).join('') + '</tr>'
const stageName = (e) => esc(e.stage_title || '未记录')
const decisionText = (raw) =>
  esc(raw).replace(/\{\{muted\|([^|{}]+)\|[^{}]+\}\}/g, '<span class="muted">$1</span>')
let taskFilter = '全部',
  querySeq = 0
function peopleCards(records) {
  return (
    records
      .map(
        (m) =>
          `<a class="pm-patient-card ${m.id === activePerson?.id ? 'active' : ''}" href="#people/${m.id}"><span class="profile-icon">${esc(m.name[0])}</span><span class="flex"><b>${esc(m.name)}</b><small>${esc(m.mrn)}</small></span>${m.active ? badge('在管 ' + m.active, 'good') : ''}</a>`,
      )
      .join('') || empty('暂无匹配的患者')
  )
}
function profile(m) {
  return `<div class="profile"><div class="card">
 <div class="between"><div class="row"><span class="profile-icon big">${esc(m.name[0])}</span><div><h2>${esc(m.name)}</h2><p class="muted mt8">${esc(m.sex)} · 病历号 ${esc(m.mrn)}</p></div></div>
 <div class="row">${badge('入组 ' + m.enrollments.length)}</div></div>
 <div class="row mt8 muted"><span>出生日期　${esc(m.birth || '未填写')}</span><span>联系电话　${esc(m.phone || '未填写')}</span></div></div>
 <div class="between space"><h2>入组记录</h2></div>
 ${
   m.enrollments
     .map(
       (x) => `<a href="#case/${x.id}" class="card enrollment-card">
 <div class="between"><h3>${esc(x.title)}</h3>${badge(x.state, x.state === '在管' ? 'good' : '')}</div>
 <div class="between mt8"><p class="subtle">v${x.ver} · 当前阶段　${stageName(x)}</p>${icon('next')}</div>
 <div class="muted mt8">演示医生 · ${esc(x.started.slice(0, 16))} 入组</div></a>`,
     )
     .join('') || empty('暂无入组记录')
 }</div>`
}
export async function peopleView(id, ok, frame) {
  const [list, m] = await Promise.all([get('people', { q: term }), id ? get('person', { id }) : null])
  if (!ok()) return
  activePerson = m
  frame(
    'people',
    `<div class="patient-management ${m ? 'profile-selected' : ''}"><aside class="pm-picker"><div><h1>患者管理</h1>${searchBox('pm-search', '搜索姓名 / 病历号', term)}</div><nav id="pm-patient-list">${peopleCards(list)}</nav></aside>
 <section class="profile-content">${m ? `${detailHeader('people', '患者详情', '返回列表')}<div class="detail-body" id="pm-content">${profile(m)}</div>` : `<div class="pm-empty">${icon('people', 36)}<h2>请选择患者</h2><p>从左侧列表查看患者档案与入组记录</p></div>`}</section></div>`,
  )
  $('#pm-search').oninput = later(async (e) => {
    term = e.target.value
    const seq = ++querySeq,
      records = await get('people', { q: term })
    if (seq === querySeq && ok()) $('#pm-patient-list').innerHTML = peopleCards(records)
  })
}
function head(label, n, action = '') {
  return `<div class="between case-section-head"><div class="row"><h2>${label}</h2>${Number.isInteger(n) ? badge(n) : ''}</div>${action}</div>`
}
const countBtn = (label, id, n) =>
  button('case-list', esc(label) + (n ? badge(n) : ''), 'btn', `data-kind="${id}"`)
function detailBody() {
  const e = data.enrollment
  const active = e.state === '在管'
  const recorded = new Map()
  for (const x of data.observations)
    if (!recorded.has(x.key) && data.metrics.some((m) => m.key === x.key)) recorded.set(x.key, x)
  const stage = data.stages.find((x) => x.position === e.stage)
  return `<div class="detail-inner patient-detail-body">
 <section class="card dm-patient-hero"><div class="between"><div><div class="row"><h2>${esc(e.title)}</h2>${badge(e.state, active ? 'good' : '')}${badge('v' + e.ver)}</div>
 <p class="muted mt8">${esc(e.name)} · ${esc(e.mrn)} · 演示医生 · ${esc(e.started.slice(0, 16))} 入组</p></div>
 <div class="row">${button('case-ai', icon('assistant', 17) + 'AI 助手', 'btn primary')}${active ? button('end-care', '移出 / 结束', 'btn danger') : ''}</div></div>
 <div class="case-progress"><span>当前阶段 <b>${stageName(e)}</b></span><span>已评估 <b>${recorded.size}/${data.metrics.length}</b></span></div>
 <div class="row case-actions">${countBtn('档案文档', 'documents', data.documents.length)}${countBtn('管理任务', 'tasks', data.tasks.length)}${countBtn('后台作业', 'jobs', data.jobs.length)}${countBtn('测评记录', 'assessments', data.assessments.length)}${button('case-refresh', icon('refresh', 16) + '刷新', 'btn')}</div></section>
 <section class="plan-board"><div><h2>当前阶段计划</h2><p class="muted">基于方案 v${e.ver}</p></div>${stage ? badge('阶段 ' + stage.position + ' · ' + stageName(e), 'good') : badge('尚无阶段计划')}</section>
 <div class="case-grid">
 <section class="card span-2">${head('决策与依据', data.decisions.length)}
 ${data.decisions.length ? `<p class="muted">虚构成员原版展示快照，仅供交互核对。</p>${table(['推荐决策', '推荐原因', '依据'], data.decisions.map((r, i) => tr([decisionText(r.title), decisionText(r.reason), button('decision-basis', esc(r.basis), 'plain', `data-i="${i}"`)])).join(''), 'decision-table')}` : empty('尚无阶段计划')}</section>
 <section class="card span-2">${head('随访计划')}<p class="muted">${stage ? '当前阶段没有患者随访安排。' : '暂无随访安排。'}</p></section>
 <section class="card span-2">${head('观测指标', data.metrics.length, active ? button('reextract', '重新抽取', 'btn small') : '')}
 <p class="muted">有记录 ${recorded.size} 项 · 未记录 ${data.metrics.length - recorded.size} 项</p>
 <div class="obs-grid">${data.metrics.map((m) => `<div><span>${esc(m.label)}</span><b>${esc(recorded.get(m.key)?.value ?? '—')} <small>${esc(recorded.get(m.key)?.unit ?? m.unit)}</small></b></div>`).join('') || empty('暂无指标配置')}</div></section>
 <section class="card">${head('近期任务', data.tasks.length, countBtn('查看全部', 'tasks'))}<div id="recent-tasks"></div></section>
 <section class="card">${head('最近档案', data.documents.length, countBtn('查看全部', 'documents'))}<p class="muted">最新在前</p>${docs(data.documents.slice(0, 5))}</section>
 <details class="card span-2"><summary>方案阶段 · 共 ${data.stages.length} 个</summary>
 <ol class="case-stages">${data.stages.map((x) => `<li class="${x.position === e.stage ? 'here' : ''}">${esc(x.title)}</li>`).join('')}</ol></details>
 <section class="card span-2">${head('患者旅程', e.stage ? 1 : 0)}
 ${e.snapshot ? `<p class="muted">v7 · 基于方案 v${e.ver} · 关键信息 4 · 已溯源 4</p><div class="journey-step"><b>${stageName(e)}</b><p class="muted">入组后的阶段快照，原站生成机制未确认。</p></div>` : '<p class="muted">患者旅程为空</p>'}
 ${data.documents.length ? `<div class="journey-step"><b>原始文档</b>${docs(data.documents.slice(0, 4))}</div>` : ''}</section>
 </div></div>`
}

function docs(items) {
  return (
    items
      .map((x) =>
        button(
          'case-doc',
          `<div class="between">${badge(x.kind)}<small>${esc(x.created.slice(0, 16))} ›</small></div><p>${esc(x.headline)}</p>`,
          'case-item',
          `data-id="${x.id}"`,
        ),
      )
      .join('') || empty('暂无档案文档')
  )
}
const overdue = (t) => !t.submitted && t.due < state.today
function tasks(items) {
  return (
    items
      .map((t) =>
        button(
          'case-task',
          `<div class="between">${badge(kinds[t.kind])}${badge(t.submitted ? '已完成' : overdue(t) ? '已逾期' : '待完成', t.submitted ? 'good' : overdue(t) ? 'bad' : 'warn')}</div><p>${esc(t.title)}</p><small>${esc(t.due)}${t.revision ? ' · v' + t.revision : ''}</small>`,
          'case-item',
          `data-id="${t.id}"`,
        ),
      )
      .join('') || empty('暂无符合条件的任务')
  )
}
function recentTasks() {
  const count = data.tasks.filter(overdue).length
  const visible = data.tasks
    .filter(
      (t) => taskFilter === '全部' || (taskFilter === '已逾期' ? overdue(t) : kinds[t.kind] === taskFilter),
    )
    .slice(0, 5)
  $('#recent-tasks').innerHTML =
    `<p class="muted">显示 ${visible.length} / ${data.tasks.length} 项 · ${count ? '逾期 ' + count + ' 项' : '暂无逾期'}</p>
 ${pills(['全部', '已逾期', '嘱托', '患教', '量表'], taskFilter, 'filter-task')}${tasks(visible)}`
}
actions['filter-task'] = (b) => {
  taskFilter = b.dataset.key
  recentTasks()
}
actions['case-doc'] = (b) => showDocument(data.documents.find((d) => d.id === +b.dataset.id))
actions['case-task'] = async (b) => {
  const t = await get('task', { id: b.dataset.id })
  modal(
    t.title,
    `<p class="subtle">${esc(t.due)} · ${kinds[t.kind]} · ${t.submitted ? '已完成' : '待完成'}${t.revision ? ' · v' + t.revision : ''}</p>
 ${t.payload.questions?.map((q, i) => `<section class="summary-card"><b>${i + 1}. ${esc(q.label)}</b><p>${q.options.map((o) => esc(o.label)).join(' / ')}</p>${t.response ? `<p>回答　${esc(t.response[i].answer)}</p>` : ''}</section>`).join('') || `<p class="prose space">${format(t.payload.body)}</p>`}`,
  )
}
actions['decision-basis'] = (b) => {
  const x = data.decisions[+b.dataset.i]
  modal(
    '决策与依据',
    `<p class="muted">授权虚构档案的原版可见内容。只看到依据数量，未取得隐藏引用详情。</p><p class="prose space">${decisionText(x.title)}</p><p class="prose space">${decisionText(x.reason)}</p><p class="muted space">${esc(x.basis)}</p>`,
  )
}
actions['end-care'] = () =>
  modal(
    '移出 / 结束',
    `<form id="end-form"><p class="subtle">停止本次入组的任务派发，保留历史记录。</p>
 <label class="field space"><span>入组状态</span><select name="state">${options(['已退出', '已完成'])}</select></label>${foot('确认')}</form>`,
    'small',
  )
forms['end-form'] = async (f) => {
  await post('end', { eid: data.enrollment.id, state: values(f).state })
  await state.render()
}
actions['case-ai'] = () => openDrawer(data.enrollment.id)
actions['case-refresh'] = () => state.render()
actions.reextract = () => {
  const eid = data.enrollment.id
  confirmAction(
    '重新抽取观测指标',
    '仅核对此次入组已经确认的本机随访文字。读取明确写出名称、数值和单位的字段，保留已有结果。',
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
  if (data.enrollment.id !== id) return
  data = next
  if (key === 'documents') modal('档案文档', docs(data.documents), 'large')
  if (key === 'tasks')
    modal(
      '管理任务',
      `<p class="muted">项目任务共 ${data.tasks.length} 项</p>${tasks(data.tasks)}${data.enrollment.state === '在管' ? `<div class="dialog-footer">${button('assign', '新建任务', 'btn primary')}</div>` : ''}`,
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
            `<div class="card space"><b>${esc(x.title)} · v${x.revision}</b><h3 class="space">${x.score} · ${esc(x.band)}</h3><p class="danger">${esc(x.alerts.join('、'))}</p><p class="muted">${esc(x.created)}</p></div>`,
        )
        .join('') || empty('暂无测评记录。分发计分量表后，患者提交的测评结果将在此显示。'),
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
 <label class="check-line space"><input type="checkbox" required>确认只向当前本地成员派发</label>${foot('确认派发')}</form>`,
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
  toast(result.duplicate ? '同一任务已存在，未重复派发' : '已派发')
}
export async function caseView(eid, channel, ref, ok, frame) {
  const next = await get('overview', { eid })
  if (!ok()) return
  data = next
  taskFilter = '全部'
  const back =
    channel === 'programs' ? 'program/' + data.enrollment.program : 'people/' + data.enrollment.member
  frame(
    channel === 'programs' ? 'programs' : 'people',
    detailHeader(back, data.enrollment.name, channel === 'programs' ? '返回方案' : '返回患者') +
      `<div id="dm-content" class="detail-body">${detailBody()}</div>`,
  )
  recentTasks()
}
window.addEventListener(
  'care-changed',
  later(async (ev) => {
    const eid = ev.detail
    const next = await get('overview', { eid })
    if (route()[0] === 'case' && +route()[1] === eid && $('#dm-content')) {
      data = next
      $('#dm-content').innerHTML = detailBody()
      recentTasks()
    }
  }),
)
