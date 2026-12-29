import { $, button, esc, field, forms, get, later, options, post, toast, values } from './ui.js'

const controllers = new WeakMap()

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
  const last = data.documents.find(x => x.kind === '随访阶段' && !x.superseded)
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
