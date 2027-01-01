import {
  $,
  $$,
  dialog,
  esc,
  actions,
  forms,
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
  close,
  foot,
  go,
  get,
  post,
  toast,
  confirmAction,
  format,
  state,
  searchBox,
  pills,
} from './ui.js'

let plan = null
// 只保留刚查过的这个方案的名册条件。换方案或重新加载页面即清空。
let roster
const back = (p) => 'program/' + p.ref
const row = (...xs) => '<tr>' + xs.map((x) => `<td>${x}</td>`).join('') + '</tr>'
function stageList(stages) {
  return `<div class="stage-list">${stages
    .map(
      (t) => `<details class="stage" data-stage="${t.ver}-${t.position}"><summary><span>${t.position}</span>${esc(t.title)}</summary>
 <div class="prose">${t.sections?.length ? t.sections.map((s) => `${s.heading ? `<h3>${esc(s.heading)}</h3>` : ''}${esc(s.text)}`).join('') : format(t.body)}</div></details>`,
    )
    .join('')}</div>`
}
function full(p) {
  const [current, ...history] = p.versions
  const exists = p.total_base || p.people.length
  return `${detailHeader(back(p), '方案 · ' + p.title, '返回方案')}<div class="detail-body"><div class="detail-inner">
 <div class="card plan-intro"><div class="between"><h2>${esc(p.title)}</h2><div class="actions">
 ${badge(p.disease, 'pale')}${p.archived ? '' : button('edit-program', '编辑方案', 'btn primary')}
 ${button('program-archive', p.archived ? '恢复' : '归档', 'btn')}
 ${button('program-delete', '删除', 'btn', exists ? 'disabled title="已有入组记录，不可删除"' : '')}</div></div>
 <p class="prose">${esc(p.description || '暂无说明')}</p><p class="muted">编号 ${esc(p.code)} · 方案版本 v${p.current}</p></div>
 <details class="card version" open><summary>方案全文 (v${p.current} · ${current.stages.length} 个阶段)</summary>${stageList(current.stages)}</details>
 ${history.length ? `<details class="card version"><summary>历史版本 (${p.versions.length} 版)</summary>${history.map((v) => `<details class="version"><summary>${esc(v.label)}</summary>${stageList(v.stages)}</details>`).join('')}</details>` : ''}</div></div>`
}
function planPage(p) {
  const actionsHtml =
    button('open-full', '查看 / 编辑方案') +
    button('metrics', '观测指标') +
    button('stats', icon('chart', 16) + '统计') +
    (state.home.legacy_qa ? button('invite', icon('qr', 16) + '二维码', 'btn', p.archived ? 'disabled' : '') : '') +
    button('add-enrollment', icon('plus', 16) + '添加入组患者', 'btn primary', p.archived ? 'disabled' : '')
  const stages = p.versions[0].stages
  const used = new Set(p.people.map(x => x.ver + '/' + x.stage))
  const choices = p.versions.flatMap(v => v.stages
    .filter(x => x.ver === p.current || used.has(x.ver + '/' + x.position))
    .map(x => [x.ver + '/' + x.position, (p.versions.length > 1 ? 'v' + x.ver + ' · ' : '') + x.title]))
  return `${detailHeader('programs', p.title, '返回列表')}<div class="detail-body"><div class="detail-inner">
 <section class="card program-info"><div class="between"><div class="row"><h2>${esc(p.title)}</h2>${badge(p.disease, 'pale')}${badge(p.archived ? '已归档' : 'v' + p.current, p.archived ? 'warn' : 'good')}</div><span class="muted">${esc(p.code)}</span></div>
 <div class="muted mt8">共 ${stages.length} 个阶段 · ${p.metrics.length} 项观测指标</div><div class="row space">${actionsHtml}</div></section>
 <section class="card">
 <div class="between"><h2>入组患者</h2><span class="muted">共 ${new Set(p.people.map(x => x.member)).size} 人</span></div>
 <div class="toolbar space enrollment-filters">${searchBox('en-filter', '姓名、编号或病历号')}<select id="status-filter" aria-label="入组状态">${options(['在管', '全部', '已完成', '已退出'], '在管')}</select><select id="stage-filter" aria-label="当前阶段">${options([['', '全部阶段'], ['none', '未记录'], ...choices], '')}</select></div>
 <div id="members"></div></section></div></div>`
}
function filterPeople() {
  const q = $('#en-filter').value.toLowerCase()
  const status = $('#status-filter').value,
    stage = $('#stage-filter').value
  const people = plan.people.filter(
    (x) =>
      (status === '全部' || x.state === status) &&
      (!stage || (x.stage ? x.ver + '/' + x.stage : 'none') === stage) &&
      [x.name, x.member_code, x.mrn].some((t) => (t || '').toLowerCase().includes(q)),
  )
  $('#members').innerHTML = people.length
    ? table(
        ['患者', '编号 / 病历号', '状态', '当前阶段', '入组时间', ''],
        people
          .map((p) =>
            row(
              `<a href="#case/${p.id}/programs/${p.program}">${esc(p.name)}</a>`,
              esc(p.member_code) + (p.mrn ? '<br>' + esc(p.mrn) : ''),
              badge(p.state, p.state === '在管' ? 'good' : ''),
              badge('v' + p.ver) + ' ' + esc(p.stage_title || '未记录'),
              esc(p.started.slice(0, 16)) + ' · #' + p.id,
              `<a aria-label="查看 ${esc(p.name)}" href="#case/${p.id}/programs/${p.program}">查看 ›</a>`,
            ),
          )
          .join(''),
      )
    : empty('暂无符合条件的入组记录')
}
export async function planView(ref, sub, other, current, frame) {
  const p = await get('program', { ref })
  if (!current()) return
  plan = p
  if (roster?.ref !== p.ref) roster = { ref: p.ref }
  frame('programs', sub === 'full' ? full(p) : planPage(p))
  if (sub === 'full' && other && /^\d+-\d+$/.test(other)) {
    const hit = $('.stage[data-stage="' + other + '"]')
    if (hit) {
      for (let el = hit; el; el = el.parentElement) if (el.tagName === 'DETAILS') el.open = true
      hit.scrollIntoView({ block: 'center' })
    } else toast('未查到该版本的阶段原文')
  } else if (sub !== 'full') {
    for (const id of ['en-filter', 'status-filter', 'stage-filter']) {
      const field = $('#' + id)
      if (roster[id] && (!field.options || Array.from(field.options).some(o => o.value === roster[id])))
        field.value = roster[id]
      field.oninput = () => {
        roster[id] = field.value
        filterPeople()
      }
    }
    filterPeople()
  }
}
actions['open-full'] = () => go(back(plan) + '/full')
actions['edit-program'] = () => editProgram(plan)
actions['program-archive'] = () =>
  confirmAction(
    plan.archived ? '恢复方案' : '归档方案',
    plan.archived ? '恢复后可以再次入组。' : '归档后不再接受新入组，已入组成员继续管理。',
    async () => {
      await post('program-state', { ref: plan.ref, action: plan.archived ? 'restore' : 'archive' })
      await state.render()
    },
  )
actions['program-delete'] = () =>
  confirmAction(
    '删除方案',
    `确定删除“${plan.title}”？此操作不可恢复。`,
    async () => {
      await post('program-state', { ref: plan.ref, action: 'delete' })
      go('programs')
    },
    '删除',
  )
actions.invite = async () => {
  if (!state.home.legacy_qa) return
  const gen = state.generation
  const { qrSvg } = await import('./qr.js')
  if (gen !== state.generation) return
  const link = location.origin + '/patient?join=' + encodeURIComponent(plan.ref)
  modal(
    '入组二维码',
    `<div class="invitation"><h3>${esc(plan.title)}</h3>${qrSvg(link)}<a class="btn primary space" href="${esc(link)}" target="_blank" rel="noopener">打开入组链接 ${icon('arrow', 16)}</a></div>`,
    'small',
  )
}
actions['add-enrollment'] = async () => {
  const members = await get('people')
  const active = new Set(plan.people.filter((x) => x.state === '在管').map((x) => x.member))
  const available = members.filter((x) => !active.has(x.id))
  modal(
    '添加入组患者',
    `<form id="add-enrollment"><p class="subtle">${esc(plan.title)} · v${plan.current}</p>
 ${available.length ? `<label class="field space"><span>选择患者</span><select name="member" required>${options([['', '请选择患者'], ...available.map((x) => [x.id, x.name + ' · ' + x.code + (x.mrn ? ' · ' + x.mrn : '')])], '')}</select></label>${foot('确认入组')}` : empty('暂无可加入此方案的患者。')}</form>`,
    'small',
  )
}
forms['add-enrollment'] = async (f) => {
  await post('join', { member: values(f).member, ref: plan.ref, ver: plan.current })
  await state.render()
  toast('已添加入组患者')
}
async function stats(days) {
  const data = await get('statistics', { ref: plan.ref, days })
  const sum = (key) => data.people.reduce((a, b) => a + b[key], 0)
  const metrics = [
    ['总任务', 'tasks'], ['已完成', 'done'], ['当前待办', 'pending'],
    ['当前逾期', 'overdue'], ['历史逾期', 'historical_overdue'], ['已终止', 'terminated'],
  ]
  const headers = ['患者 / 入组', '阶段', ...metrics.map(([label]) => label), '完成率']
  const people = data.people.map((x) => {
    const cells = [
      `${esc(x.name)} · #${x.id}<br>${badge(x.state, x.state === '在管' ? 'good' : '')}`,
      esc(x.stage), ...metrics.map(([, key]) => x[key]),
      x.tasks ? Math.round((100 * x.done) / x.tasks) + '%' : '—',
    ]
    return `<tr>${cells.map((value, i) => `<td data-label="${headers[i]}">${value}</td>`).join('')}</tr>`
  }).join('')
  modal(
    '方案统计',
    `<div class="row between"><b>${esc(plan.title)}</b>${pills(
      [
        [0, '全部'],
        [30, '近 30 天'],
        [7, '近 7 天'],
      ],
      days,
      'period',
    )}</div>
 <div class="stats-row">${[
   ['入组', data.people.length],
   ['在管', data.people.filter((x) => x.state === '在管').length],
   ...metrics.map(([label, key]) => [label, sum(key)]),
 ]
   .map(([label, n]) => `<div><span>${label}</span><strong>${n}</strong></div>`)
   .join('')}</div>
 ${people ? table(headers, people, 'stats-table') : empty('暂无入组记录')}`,
    'full stats-dialog',
  )
}
actions.stats = () => stats(0)
actions.period = (b) => stats(+b.dataset.key)

function stageEditor(stage = {}) {
  return `<section class="card stage-edit"><div class="between"><b class="stage-order"></b><div class="row">${['up', 'down', 'close'].map((i, k) => button('stage-move', icon(i, 17), 'plain', `data-dir="${i}" aria-label="${['上移阶段', '下移阶段', '移除阶段'][k]}"`)).join('')}</div></div>
 ${field('阶段名称', 'stage-name', stage.title || '', 'required maxlength="240"')}
 ${area('阶段内容（Markdown）', 'stage-body', stage.body || '', 'rows="5"')}</section>`
}
function numberStages() {
  const els = $$('.stage-edit', dialog)
  els.forEach((el, i) => {
    $('.stage-order', el).textContent = '阶段 ' + (i + 1)
    $('[data-dir=up]', el).disabled = !i
    $('[data-dir=down]', el).disabled = i === els.length - 1
    $('[data-dir=close]', el).disabled = els.length < 2
  })
}
export function editProgram(p) {
  const st = p?.versions[0].stages || [{}]
  modal(
    p ? '编辑方案' : '新建方案',
    `<form id="plan-form" data-ref="${p?.ref || ''}">
 <div class="form-grid">${field('项目名称', 'title', p?.title, 'required maxlength="120"')}${field('病种', 'disease', p?.disease, 'required maxlength="120"')}</div>
 <div class="space">${area('方案描述', 'description', p?.description, 'rows="3"')}</div>
 <div class="between space"><h3>管理阶段</h3><span class="muted">${p ? '保存将生成新版本，已入组成员仍使用入组时的版本。' : ''}</span></div>
 <div class="stage-edit-list stack space">${st.map(stageEditor).join('')}</div>
 ${button('stage-add', icon('plus', 16) + '添加阶段', 'btn space')}${foot(p ? '保存新版本' : '保存方案')}</form>`,
    'large',
  )
  numberStages()
}
actions['stage-add'] = () => {
  $('.stage-edit-list').insertAdjacentHTML('beforeend', stageEditor())
  numberStages()
  $('.stage-edit:last-child input').focus()
}
actions['stage-move'] = (b) => {
  const item = b.closest('.stage-edit')
  if (b.dataset.dir === 'close') item.remove()
  if (b.dataset.dir === 'up') item.previousElementSibling?.before(item)
  if (b.dataset.dir === 'down') item.nextElementSibling?.after(item)
  numberStages()
}
forms['plan-form'] = async (f) => {
  const { title, disease, description } = values(f)
  const stages = $$('.stage-edit', f).map((x) => ({
    title: $('input', x).value,
    body: $('textarea', x).value,
  }))
  const p = await post('program-save', {
    title,
    disease,
    description,
    stages,
    ref: f.dataset.ref,
    current: f.dataset.ref ? plan.current : null,
  })
  close()
  go(back(p) + '/full')
  toast('已保存 v' + p.ver)
}
function metricRow(m = {}, i = 0) {
  const cell = (name, placeholder = '', type = 'text') =>
    `<input aria-label="${name}" data-key="${name}" type="${type}" ${type === 'number' ? 'step="any"' : ''} value="${esc(m[name] ?? (name === 'position' ? i : ''))}" placeholder="${placeholder}">`
  return row(
    cell('key', '字段 key'),
    cell('label', '名称'),
    `<select aria-label="类型" data-key="type">${options(
      [
        ['number', '数值'],
        ['enum', '枚举'],
        ['text', '文本'],
      ],
      m.type || 'number',
    )}</select>`,
    cell('unit', 'mmHg'),
    cell('options', 'A / B'),
    `<div class="range">${cell('min', '下限', 'number')}${cell('max', '上限', 'number')}</div>`,
    cell('position', '', 'number'),
    `<input type="checkbox" data-key="enabled" aria-label="启用" ${m.enabled !== 0 ? 'checked' : ''}>`,
    button('metric-delete', '删除', 'btn'),
  )
}
function syncMetric(tr) {
  const type = $('select', tr).value
  $('[data-key=options]', tr).hidden = type !== 'enum'
  for (const el of $$('.range input', tr)) el.disabled = type !== 'number'
}
actions.metrics = () => {
  modal(
    '观测指标配置',
    `<p class="muted">${esc(plan.title)}</p>
 <form id="metrics-form" class="space">${table(['字段 key', '名称', '类型', '单位', '枚举值', '正常范围', '排序', '启用', ''], (plan.metrics.length ? plan.metrics : [{}]).map(metricRow).join(''), 'metric-table')}
 <div class="between space">${button('metric-add', icon('plus', 16) + '添加指标')}<div class="actions">${button('close', '取消')}<button class="btn primary" type="submit">保存</button></div></div></form>`,
    'full metric-dialog',
  )
  for (const tr of $$('.metric-table tbody tr')) syncMetric(tr)
  $('.metric-table').onchange = (e) => {
    if (e.target.tagName === 'SELECT') syncMetric(e.target.closest('tr'))
  }
}
actions['metric-add'] = () => {
  const body = $('.metric-table tbody')
  body.insertAdjacentHTML('beforeend', metricRow({}, body.children.length + 1))
  syncMetric(body.lastElementChild)
  $('input', body.lastElementChild).focus()
}
actions['metric-delete'] = (b) => b.closest('tr').remove()
forms['metrics-form'] = async (f) => {
  const metrics = $$('tbody tr', f).map((tr) =>
    Object.fromEntries(
      $$('[data-key]', tr).map((el) => [el.dataset.key, el.type === 'checkbox' ? el.checked : el.value]),
    ),
  )
  await post('metrics-save', { ref: plan.ref, metrics })
  await state.render()
  toast('指标配置已保存')
}
