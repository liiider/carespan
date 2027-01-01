import {
  actions, area, badge, button, esc, field, foot, forms, get, modal, options, post, state, toast, url, values,
} from './ui.js'
import { preview, recordBasis, showDocument } from './records.js'
import { journeyContext, stagePlan } from './case-stage.js'
import { bindHistory, historyControls, historyFilter } from './history.js'

const item = (x, label) => button('open-todo', esc(label), 'plain', `data-id="${x.todo}"`)
const time = value => esc(value?.slice(0, 16) || '日期待补充')
const source = (eid, id, label) => button('source-doc', esc(label), 'plain', `data-eid="${eid}" data-id="${id}"`)

function point(eid, x) {
  const ref = x.document ? source(eid, x.document, '档案 ' + x.document) : item(x, '回执 ' + x.todo)
  return `<span class="point"><b>${esc(x.value ?? '未测')}</b><small>${time(x.observed)} · ${esc(x.category)}　${ref}</small></span>`
}

export function changesPanel(c, eid) {
  const items = c.changes.map(x => `<div class="course-change"><strong>${esc(x.label)} ${esc(x.unit)}</strong>
    ${x.previous ? point(eid, x.previous) + '<span aria-label="到">→</span>' : ''}
    ${point(eid, x.current)}</div>`)
  return items.slice(0, 3).join('') + (items.length > 3 ?
    `<details><summary>另有 ${items.length - 3} 项记录</summary>${items.slice(3).join('')}</details>` : '')
}

function summary(data) {
  const { course: c, enrollment: { id: eid }, submissions } = data
  const [latest, previous] = submissions
  const compare = changesPanel(c, eid)
  const missing = c.missing.filter(m => m.document || m.todo)
  const evidence = m => {
    if (!m.document) return item(m, '查看详情')
    const report = c.reports.find(r => r.id === m.document)
    return report?.file ? preview(report.file) : source(eid, m.document, '查看来源')
  }
  const describe = x => {
    const link = x.todo ? item(x, x.title) :
      button('case-task', esc(x.title), 'plain', `data-eid="${eid}" data-id="${x.task}"`)
    return `<div class="quick-fact submission">${link}<small>${time(x.at)} ${x.kind === 'handoff' ? '转交' : '提交'}</small>
      ${x.summary ? `<p>${esc(x.summary.slice(0, 180))}${x.summary.length > 180 ? '…' : ''}</p>` : ''}</div>`
  }
  return `<div class="course-overview"><div>
    <h3>${c.changes.some(x => x.previous) || previous ? '上次以来' : '近期情况'}</h3>
    ${latest ? describe(latest) : '<p class="muted">暂无患者提交</p>'}
    ${compare}
    ${!compare && previous ? `<details><summary>对照上次提交</summary>${describe(previous)}</details>` : ''}
    ${c.reports.slice(0, 2).map(x => `<div class="quick-fact">${x.file ? preview(x.file, x.headline) : source(eid, x.id, x.headline)}
      <small>报告日期　${time(x.occurred)} · ${source(eid, x.id, '档案详情')}</small></div>`).join('')}
  </div><div><h3>医生记录与反馈</h3>
    ${c.notes.slice(0, 2).map(x => `<div class="quick-fact">${badge(x.category || '待核对')}
      ${source(eid, x.id, x.headline)}<small>${time(x.occurred || x.created)}${x.occurred ? '' : ' 登记'}　${recordBasis(x, data)}</small></div>`).join('')}
    ${c.feedback.slice(0, 1).map(x => `<div class="quick-fact"><small>上次反馈 · ${time(x.created)} · ${x.visible_to_patient ? '已公开' : '未公开'}</small>
      ${item(x, x.content.slice(0, 100))}</div>`).join('')}
    ${!c.notes.length && !c.feedback.length ? '<p class="muted">暂无记录或反馈</p>' : ''}
  </div><div><h3>待处理 ${badge(c.open.length, c.open.length ? 'warn' : '')}</h3>
    ${c.open.slice(0, 3).map(x => `<p>${item(x, (x.question || x.title).slice(0, 65))} · ${esc(x.state)}</p>`).join('') ||
      '<p class="muted">暂无待处理事项</p>'}
    ${missing.slice(0, 3).map(m => `<small>${esc(m.text)} ${evidence(m)}</small>`).join('')}
    ${c.pending.length ? `<small>另有 ${c.pending.length} 项待患者提交</small>` : ''}
  </div></div>`
}

export function courseBoard(data) {
  const { course: c, enrollment: e } = data
  const active = e.state === '在管'
  return `<section class="card course-board">
    <div class="between"><h2>本次病程</h2><div class="row">
      ${active ? button('write-note', '记录随访', 'btn small', `data-eid="${e.id}"`) : ''}
      <a href="#people/${e.member}" class="plain">长期病程</a></div></div>
      ${summary(data)}
      <details class="case-journey course"><summary>患者旅程 · 本次入组${data.journey?.version ? '　' + badge('历史旅程 ' + data.journey.version) : ''}</summary>
        ${journeyContext(data)}<div class="journey-events"></div></details>
      ${stagePlan(data)}
      ${c.readings.length ? `<details ${c.readings.length <= 4 ? 'open' : ''} class="measurement-history">
        <summary>监测记录 · ${c.readings.length}</summary>
        ${c.readings.length > 4 ? historyControls('指标、日期或核对依据', '在监测记录中查找',
          historyFilter('status', '按监测状态筛选', ['患者自述','医生确认','未测'], '全部记录')) : ''}
        <div class="history-rows"></div><p class="history-none muted" hidden>没有匹配的监测记录</p>
      </details>` : ''}
    </section>`
}

export function bindMeasurements(data) {
  const history = document.querySelector('.measurement-history')
  if (!history) return
  const e = data.enrollment
  const row = r => `<div class="reading-row">
          <span>${time(r.observed)}<small>${esc(r.label)}</small></span>
          <span><b>${r.value === null ? '未测' : esc(r.value) + ' ' + esc(r.unit)}</b><small>${esc(r.missing || r.basis)}</small></span>
          <span>${badge(r.category, r.category === '医生确认' ? 'good' : 'warn')} v${r.version}
          <small>${source(e.id, r.document, '档案 ' + r.document)}</small></span>
          ${e.state !== '在管' ? '' : r.origin === 'note'
            ? button('write-note', '修正原记录', 'plain', `data-previous="${r.document}" data-eid="${e.id}"`)
            : button('review-reading', r.category === '医生确认' ? '修正' : '核对', 'plain',
              `data-id="${r.id}" data-eid="${e.id}"`)}
        </div>`
  bindHistory(history, data.course.readings, row,
    r => [r.label, r.value, r.unit, r.observed, r.basis, r.missing, r.author, '档案 ' + r.document],
    (r, { status }) => !status || (status === '未测' ? r.value === null : r.category === status))
}

actions['source-doc'] = async b => {
  const data = await get('overview', { eid: b.dataset.eid })
  if (!b.isConnected) return
  const doc = data.documents.find(x => x.id === Number(b.dataset.id))
  if (!doc) throw new Error('未找到本次入组的依据档案')
  showDocument(doc, data)
}

export function noteFields(sources, metrics = [], old, measuredAt) {
  const title = x => [x.todo && '回执 ' + x.todo, x.occurred?.slice(0, 10), '#' + x.id, x.headline.slice(0, 70)].filter(Boolean).join(' · ')
  const numeric = metrics.filter(m => m.type === 'number')
  return `${field('发生日期（不确定可留空）', 'occurred', old?.occurred?.slice(0, 10) || '', `max="${state.today}"`, 'date')}
    <label class="field"><span>依据档案</span><select name="source_document">
      ${options([['', '医生直接记录'], ...sources.map(x => [x.id, title(x)])], old?.source_document || '')}
    </select></label>
    ${area('已核实的记录', 'content', old?.content || '', 'required rows="4" maxlength="3500"')}
    ${numeric.length || measuredAt ? `<details class="note-measurement" ${measuredAt ? 'open' : ''}>
      <summary>记录实测时间（选填）</summary>
      <small>点指标名插入格式，再填数值，每项一行。只合记同一时点的结果。时间留空时不作对照。</small>
      <div class="row">${numeric.map(m => button('note-metric', esc(m.label + ' ' + (m.unit || '')), 'btn small',
        `data-label="${esc(m.label)}" data-unit="${esc(m.unit || '')}"`)).join('')}</div>
      ${field('这组指标的测量时间', 'measured_at', measuredAt?.replace(' ', 'T') || '', 'step="1"', 'datetime-local')}
    </details>` : ''}
    ${field(old ? '修正依据' : '核对方式（选填）', 'basis', '', old ? 'required maxlength="500"' : 'maxlength="500"')}`
}

actions['note-metric'] = b => {
  const field = b.form.elements.content
  const name = b.dataset.label + '：'
  const unit = b.dataset.unit ? ' ' + b.dataset.unit : ''
  const lines = field.value.split('\n')
  const line = lines.find(s => s.startsWith(name))
  if (!line) field.value += (field.value && !field.value.endsWith('\n') ? '\n' : '') + name + unit
  const start = line ? field.value.indexOf(line) + name.length : field.value.length - unit.length
  const value = line?.slice(name.length).trimEnd() || ''
  field.focus()
  field.setSelectionRange(start, start + (value.endsWith(unit) ? value.slice(0, value.length - unit.length) : value).length)
}

actions['write-note'] = async b => {
  const { eid, previous, todo } = b.dataset
  const data = await get('overview', { eid })
  if (!b.isConnected) return
  const old = data.documents.find(x => x.id === Number(previous))
  if (previous && (!old || old.superseded)) throw new Error('该记录已更新，请刷新后核对')
  const measuredAt = old && data.observations.find(x => x.source === old.id && x.measured_at)?.measured_at
  const sources = data.documents.filter(x => x.kind !== '随访记录' && x.kind !== '打卡')
  modal(old ? '修正随访记录' : '记录随访', `<form id="course-note" class="stack" data-eid="${eid}" data-id="${previous || ''}" data-todo="${todo || ''}">
    <p>${esc(data.enrollment.name)} · ${esc(data.enrollment.title)} ${badge('仅医生可见')}</p>
    ${noteFields(sources, data.metrics, old, measuredAt)}
    ${foot(old ? '确认修正并保留原记录' : '确认保存记录')}</form>`)
}

actions['review-reading'] = async b => {
  const { eid, id } = b.dataset
  const data = await get('overview', { eid })
  if (!b.isConnected) return
  const r = data.course.readings.find(x => x.id === +id)
  if (!r) throw new Error('该记录已更新，请刷新后核对')
  const value = r.type === 'enum' ?
    `<label class="field"><span>核对结果</span><select name="value" required>${options([['','请选择'], ...r.options], r.value)}</select></label>` :
    field('核对结果 ' + r.unit, 'value', r.value || '', 'required')
  const doc = data.documents.find(x => x.id === r.document)
  modal('核对监测记录', `<form id="reading-review" class="stack" data-eid="${eid}" data-id="${id}">
    <p>${esc(data.enrollment.name)} · ${esc(r.label)}　${badge(r.category)} v${r.version}</p>
    <p>${time(r.observed)}　${r.value === null ? esc(r.missing) : esc(r.value) + ' ' + esc(r.unit)}</p>
    <details><summary>核对来源 · 档案 ${r.document}</summary><p class="prose">${esc(doc?.content)}</p>
      ${doc?.file ? `<a target="_blank" rel="noopener" href="${url('attachment', { id: doc.file, preview: 1 })}">查看原件</a>` : ''}</details>
    ${field('测量时间', 'observed', r.observed?.replace(' ', 'T') || '', 'required step="1"', 'datetime-local')}
    <label class="check-line"><input type="checkbox" id="verified-missing" ${r.value === null ? 'checked' : ''}>核实为未测，不登记数值</label>
    ${field('未测原因', 'missing', r.missing || '', 'maxlength="200"')}
    ${value}${field('核对依据', 'basis', '', 'required maxlength="500"')}
    ${foot('确认并保留原值')}</form>`)
  const f = document.querySelector('#reading-review')
  const box = f.querySelector('#verified-missing')
  box.onchange = () => {
    for (const key of ['missing', 'value']) {
      const el = f.elements[key]
      el.required = key === 'missing' ? box.checked : !box.checked
      el.disabled = el.closest('label').hidden = !el.required
    }
  }
  box.onchange()
}

forms['course-note'] = forms['reading-review'] = async f => {
  const data = values(f)
  const { eid, id, todo } = f.dataset
  if (f.id === 'course-note') Object.assign(data, { previous: id, todo })
  else data.id = id
  f.dataset.request ||= crypto.randomUUID()
  await post(f.id, { ...data, eid, confirmed: true, request_id: f.dataset.request })
  await state.render()
  toast('已保存，可在长期病程回查')
}
