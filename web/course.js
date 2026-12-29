import {
  actions, area, badge, button, esc, field, foot, forms, get, modal, options, post, state, toast, url, values,
} from './ui.js'
import { showDocument } from './records.js'

const item = (x, label) => button('open-todo', esc(label), 'plain', `data-id="${x.todo}"`)
const time = value => esc(value?.slice(0, 16) || '日期待补充')
const source = (eid, id, label) => button('source-doc', esc(label), 'plain', `data-eid="${eid}" data-id="${id}"`)

function point(eid, x) {
  const ref = x.document ? source(eid, x.document, '档案 ' + x.document) : item(x, '回执 ' + x.todo)
  return `<span class="point"><b>${esc(x.value ?? '未测')}</b><small>${time(x.observed)} · ${esc(x.category)}　${ref}</small></span>`
}

export function changesPanel(c, eid) {
  return c.changes.map(x => `<div class="course-change"><strong>${esc(x.label)} ${esc(x.unit)}</strong>
    ${x.previous ? point(eid, x.previous) + '<span aria-label="到">→</span>' : ''}
    ${point(eid, x.current)}</div>`).join('')
}

function summary(c, eid) {
  const latest = c.recent[0], previous = c.recent[1]
  const compare = changesPanel(c, eid)
  const describe = x => `<div class="quick-fact">${item(x, x.title)}<small>${time(x.created)} 提交</small>
      <p>${esc((x.question || x.summary).slice(0, 180))}</p></div>`
  return `<div class="course-overview"><div>
    <h3>${c.changes.some(x => x.previous) || previous ? '上次以来' : '近期情况'}</h3>
    ${compare || (latest ? describe(latest) : '<p class="muted">暂无患者提交</p>')}
    ${!compare && previous ? `<details><summary>对照上次提交</summary>${describe(previous)}</details>` : ''}
    ${c.notes.slice(0, 2).map(x => `<div class="quick-fact">${badge(x.category || '待核对')}
      ${source(eid, x.id, x.headline)}<small>${time(x.occurred || x.created)}${x.occurred ? '' : ' 登记'}</small></div>`).join('')}
    ${c.reports.slice(0, 2).map(x => `<div class="quick-fact">${source(eid, x.id, x.headline)}
      <small>报告 · ${time(x.occurred)} · 未解析</small></div>`).join('')}
    ${c.count < 2 && !c.changes.some(x => x.previous) ? '<small>缺少可对照的上次记录</small>' : ''}
  </div><div><h3>待处理 ${badge(c.open.length, c.open.length ? 'warn' : '')}</h3>
    ${c.open.slice(0, 3).map(x => `<p>${item(x, (x.question || x.title).slice(0, 65))} · ${esc(x.state)}</p>`).join('') ||
      '<p class="muted">暂无待处理事项</p>'}
    ${c.missing.slice(0, 3).map(m => `<small>${esc(m.text)} ${m.document ? source(eid, m.document, '查看来源') : ''}</small>`).join('')}
    ${c.pending.length ? `<small>另有 ${c.pending.length} 项待患者提交</small>` : ''}
  </div><div><h3>下一步</h3>
    ${c.plans.map(x => `<p><b>${esc(x.due)}</b>　${esc(x.content)}</p>`).join('') || '<p class="muted">暂未安排</p>'}
    ${c.feedback.slice(0, 1).map(x => `<div class="quick-fact"><small>上次反馈 · ${time(x.created)} · ${x.visible_to_patient ? '已公开' : '未公开'}</small>
      ${item(x, x.content.slice(0, 100))}</div>`).join('')}
  </div></div>`
}

export function courseBoard(data) {
  const { course: c, enrollment: e } = data
  const active = e.state === '在管'
  return `<section class="card course-board">
    <div class="between"><h2>本次病程</h2><div class="row">
      ${active ? button('write-note', '记录随访', 'btn small', `data-eid="${e.id}"`) : ''}
      <a href="#people/${e.member}" class="plain">长期病程</a></div></div>
      ${c.count || c.notes.length || c.readings.length || c.reports.length || c.plans.length ?
        summary(c, e.id) : `<p class="muted mt8">${c.pending.length ?
          c.pending.length + ' 项待患者提交' : '暂无随访资料'}。可记录本次情况，或发起随访收集资料。</p>`}
      ${!c.plans.length && data.journey?.plan ? `<p class="muted mt8">历史旅程安排　${esc(data.journey.plan)}</p>` : ''}
      ${c.readings.length ? `<details open class="measurement-history"><summary>监测记录 · ${c.readings.length}</summary>
        ${c.readings.map(r => `<div class="reading-row">
          <span>${time(r.observed)}<small>${esc(r.label)}</small></span>
          <span><b>${r.value === null ? '未测' : esc(r.value) + ' ' + esc(r.unit)}</b><small>${esc(r.missing || r.basis)}</small></span>
          <span>${badge(r.category, r.category === '医生确认' ? 'good' : 'warn')} v${r.version}
          <small>${source(e.id, r.document, '档案 ' + r.document)}</small></span>
          ${active ? button('review-reading', r.category === '医生确认' ? '修正' : '核对', 'plain',
            `data-id="${r.id}" data-eid="${e.id}"`) : ''}
        </div>`).join('')}</details>` : ''}
    </section>`
}

actions['source-doc'] = async b => {
  const data = await get('overview', { eid: b.dataset.eid })
  if (!b.isConnected) return
  const doc = data.documents.find(x => x.id === Number(b.dataset.id))
  if (doc) showDocument(doc, data.enrollment.state === '在管')
}

actions['write-note'] = async b => {
  const { eid, previous, todo } = b.dataset
  const data = await get('overview', { eid })
  if (!b.isConnected) return
  const old = data.documents.find(x => x.id === Number(previous))
  const sources = data.documents.filter(x => x.kind !== '随访记录' && x.kind !== '打卡')
  modal(old ? '修正随访记录' : '记录随访', `<form id="course-note" class="stack" data-eid="${eid}" data-id="${previous || ''}" data-todo="${todo || ''}">
    <p>${esc(data.enrollment.name)} · ${esc(data.enrollment.title)} ${badge('仅医生可见')}</p>
    ${field('发生日期（不确定可留空）', 'occurred', old?.occurred?.slice(0, 10) || '', `max="${state.today}"`, 'date')}
    <label class="field"><span>依据档案</span><select name="source_document">
      ${options([['', '医生直接记录'], ...sources.map(x => [x.id, '#' + x.id + ' ' + x.headline.slice(0, 70)])], old?.source_document || '')}
    </select></label>
    ${area('已核实的记录', 'content', old?.content || '', 'required rows="4" maxlength="3500"')}
    ${field(old ? '修正依据' : '核对方式（选填）', 'basis', '', old ? 'required maxlength="500"' : 'maxlength="500"')}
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
    ${value}${field('核对依据', 'basis', '', 'required maxlength="500"')}
    ${foot('确认并保留原值')}</form>`)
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
