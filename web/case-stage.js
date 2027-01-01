import { $, badge, button, esc, field, forms, get, later, options, post, toast, values } from './ui.js'

const controllers = new WeakMap()

const confirmation = data => data.documents.find(x =>
  x.kind === '随访阶段' && x.category === '医生确认' && !x.superseded)

// 旧推荐属于导入时的旅程。医生后来标记或撤回阶段时，不再把它们列入当前计划。
const originalStage = data => data.enrollment.snapshot && data.enrollment.stage && !confirmation(data)
export const decisionText = raw =>
  esc(raw).replace(/\{\{muted\|([^|{}]+)\|[^{}]+\}\}/g, '<span class="muted">$1</span>')

function recommendations(data) {
  if (!data.decisions.length) return ''
  return `<div class="case-recommendations">
    <div class="row"><h3>历史推荐</h3>${badge(data.decisions.length)}<small>${esc(data.journey?.source || '历史记录')} · 仅保留依据数量</small></div>
    <div class="decision-grid decision-head"><span>推荐决策</span><span>推荐原因</span><span>依据</span></div>
    ${data.decisions.map(x => `<div class="decision-grid decision-row">
      <div>${decisionText(x.title)}</div><div class="decision-reason">${decisionText(x.reason)}</div>
      <div>${x.basis ? button('decision-basis', esc(x.basis), 'plain', `data-eid="${x.eid}" data-id="${x.id}"`) : ''}
        <small>未关联依据档案</small></div></div>`).join('')}
  </div>`
}

export function journeyContext(data) {
  const { enrollment: e, journey: j } = data
  const history = j?.version || j?.source || j?.note
  return `<div class="journey-context">
    <div>方案 v${e.ver}　·　当前阶段　${esc(e.stage_title || '未记录')}</div>
    ${history ? `<div class="journey-step"><b>历史旅程 ${esc(j.version || '版本未记录')}</b>　${esc(j.source)}
      <p>${esc(j.note)}</p><small>历史记录标注关键信息 ${j.key_info} 项、已溯源 ${j.traced} 项。未保存逐项引用。</small></div>` : ''}
    ${!originalStage(data) ? recommendations(data) : ''}
  </div>`
}

export function stagePlan(data) {
  const e = data.enrollment
  const stage = data.stages.find(x => x.position === e.stage)
  const body = stage?.body?.trim()
  const text = `<p class="stage-excerpt">${esc(body)}</p>`
  const requirements = body && (body.length > 150 || body.split('\n').length > 3)
    ? `<details><summary>展开本阶段要求</summary>${text}</details>` : text
  const last = confirmation(data)
  const source = last ? `<span>${e.stage ? '医生确认' : '医生已撤回'} · ${esc(last.occurred)}</span>
    ${button('source-doc', '查看依据', 'plain', `data-id="${last.id}" data-eid="${e.id}"`)}`
    : e.stage ? '历史标记 · 无医生确认记录' : ''
  const plans = data.course.plans.map(x => `<p><b>${esc(x.due)}</b>　${esc(x.content)}</p>`).join('')
  return `<section class="stage-plan">
    <div class="between"><h2>当前阶段计划</h2><div class="row stage-origin">${source}</div></div>
    <div class="plan-columns"><div>
      <h3>方案要求 · v${e.ver}　${stage ? `<a target="_blank" rel="noopener" href="#program/${esc(e.program)}/full/${e.ver}-${stage.position}">阶段原文 ↗</a>` : ''}</h3>
      ${body ? requirements :
        `<p class="muted">${!e.stage ? '阶段未记录，暂无阶段计划' : stage ? '本阶段没有补充说明' : '未找到本版阶段原文'}</p>`}
    </div><div class="personal-plan"><h3>个人随访安排</h3>
      ${plans || '<p class="muted">暂未安排</p>'}
      ${!plans && data.journey?.plan ? `<p class="muted">历史旅程安排　${esc(data.journey.plan)}</p>` : ''}
    </div></div>
    ${originalStage(data) ? recommendations(data) : ''}
  </section>`
}

export function stagePicker(data, total) {
  const e = data.enrollment
  const line = `<span>当前阶段 <b>${esc(e.stage_title || '未记录')}</b></span>
    ${data.metrics.length ? `<span class="stage-metrics">医生核实过的指标 <b>${esc(total)}</b></span>` : ''}`
  if (!data.stages.length) return `<div class="case-progress">${line}</div>`
  const label = e.state !== '在管' ? '查看阶段' : e.stage ? '核对阶段' : '选择阶段'
  return `<details class="case-stage"><summary class="case-progress">${line}
    <span class="stage-link">${label}</span></summary><div class="stage-editor"></div></details>`
}

function editor(data, last) {
  const e = data.enrollment
  const record = last ? `<p class="muted">${esc(last.author)} · ${esc(last.occurred)} · ${esc(last.basis)}　
    ${button('source-doc', '档案 ' + last.id, 'plain', `data-id="${last.id}" data-eid="${e.id}"`)}</p>` : ''
  const list = `<ol class="case-stages">${data.stages.map(x =>
    `<li class="${x.position === e.stage ? 'here' : ''}">${esc(x.title)}</li>`).join('')}</ol>`
  if (e.state !== '在管') return record + list
  const choices = [['', '请选择'], ...data.stages.map(x => [x.position, x.position + ' · ' + x.title])]
  if (e.stage) choices.push([0, '撤回阶段标记'])
  const min = last?.occurred || e.started.slice(0, 10)
  return `<form id="course-stage" class="stack">
    ${record}
    <div class="form-grid">
      <label class="field"><span>随访阶段 · 方案 v${e.ver}</span>
        <select name="position" required>${options(choices, e.stage || '')}</select>
      </label>
      ${field('生效日期', 'occurred', data.today, `required min="${esc(min)}" max="${data.today}"`, 'date')}
    </div>
    <div class="stage-preview" aria-live="polite" hidden></div>
    ${field('核对依据（选填）', 'basis', '', 'maxlength="500"')}
    <div class="between"><small>只记录随访进度，不发任务，也不更改个人安排。</small>
      <button class="btn small primary" type="submit" disabled>确认阶段</button></div>
    <p class="error" role="alert" hidden></p>
  </form>`
}

export function bindStage(data, after) {
  const root = $('.case-stage')
  if (!root) return
  const e = data.enrollment
  const last = confirmation(data)
  root.ontoggle = () => {
    if (!root.open || $('.stage-editor', root).childElementCount) return
    $('.stage-editor', root).innerHTML = editor(data, last)
    const f = $('form', root)
    if (!f) return
    const { position, basis } = f.elements
    const preview = $('.stage-preview', f)
    const submit = $('[type=submit]', f)
    const error = $('.error', f)
    const state = { eid: e.id, ver: e.ver, previous: last?.id || 0, after }
    controllers.set(f, state)
    let seq = 0
    position.onchange = later(async () => {
      const n = ++seq
      const value = position.value
      const clear = value === '0'
      error.hidden = true
      basis.required = clear
      $('span', basis.closest('label')).textContent = clear ? '撤回原因' : '核对依据（选填）'
      submit.textContent = clear ? '确认撤回标记' : '确认阶段'
      submit.disabled = true
      preview.hidden = !value
      if (!value) return
      if (clear) {
        preview.textContent = '撤回后显示为未记录，原阶段和核对依据仍保留在病程中。'
        submit.disabled = false
        return
      }
      preview.textContent = '正在查阅入组时的方案…'
      try {
        const material = await get('stage-material', { eid: e.id, position: value })
        if (seq !== n || !f.isConnected) return
        if (material.ver !== e.ver || material.position !== +value) throw new Error('请刷新后核对原方案')
        preview.innerHTML = `<strong>${esc(material.title)}</strong><p class="prose">${esc(material.body || '该阶段没有补充说明。')}</p>`
        submit.disabled = !!last && e.stage === +value
      } catch (err) {
        if (seq !== n || !f.isConnected) return
        preview.textContent = '未能读到该版本的说明，请重新选择。'
      }
    })
    position.onchange()
  }
}

forms['course-stage'] = async (f, submit) => {
  const state = controllers.get(f)
  if (!state || !submit || submit.disabled || state.writing) return
  const { eid, ver, previous, after } = state
  const args = { ...values(f), eid, ver, previous, confirmed: true }
  const key = JSON.stringify(args)
  if (state.request?.key !== key) state.request = { key, id: crypto.randomUUID() }
  const error = $('.error', f)
  error.hidden = true
  state.writing = true
  const controls = [...f.elements].filter(el => !el.disabled)
  for (const el of controls) el.disabled = true
  try {
    await post('course-stage', { ...args, request_id: state.request.id })
    const next = await get('overview', { eid })
    if (!f.isConnected) return
    after(next)
    toast(+args.position ? '已确认随访阶段' : '阶段标记已撤回，历史记录已保留')
  } catch (err) {
    error.textContent = err.message === 'Failed to fetch' ? '连接中断。原样重试可核对是否已保存。' : err.message
    error.hidden = false
  } finally {
    for (const el of controls) el.disabled = false
    state.writing = false
  }
}
