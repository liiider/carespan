import { $, actions, badge, button, esc, field, get, options, post, toast, values } from './ui.js'
import { todoFacts } from './assist.js'

export function candidates(item) {
  if (!item.can_extract && !item.candidates?.length) return ''
  return `<div class="measurement-candidates" data-eid="${item.eid}" data-todo="${item.id}">
    ${item.can_extract && !item.candidates.length ? button('extract-values', '从转交原话提取监测值', 'plain') : ''}
    ${item.candidates.map(r => {
      const m = r.metric
      const choice = m.type === 'enum' ? `<label class="field"><span>核对结果</span><select name="value">${options(m.options, r.value)}</select></label>` :
        field('核对结果 ' + m.unit, 'value', r.value, 'required')
      const pending = r.method.startsWith('AI') ? 'AI 提取待核对' : '原话匹配待核对'
      return `<section class="source-note ${!r.decision ? 'pending' : ''}">
        <div class="row">${badge(r.decision || pending, r.decision === '已核实' ? 'good' : r.decision ? '' : 'warn')}<strong>${esc(m.label)}</strong></div>
        <p class="prose">“${esc(r.quote)}”</p>
        ${r.decision ? `<small>${esc(r.actor)} · ${esc(r.reviewed)}　${esc(r.reason)}</small>` : !item.can_extract ? '' : `<details>
          <summary>核对这条数据</summary>
          <form id="candidate-review-${r.id}" class="stack mt8" data-candidate="${r.id}">
            ${field('测量时间', 'observed', '', 'required', 'datetime-local')}
            ${choice}${field('核对依据', 'basis', '', 'required maxlength="500"')}
            <div class="row">${button('verify-value', '确认并记入监测', 'btn primary small')}
            ${button('reject-value', '不采用', 'btn small')}</div>
          </form></details>`}
      </section>`
    }).join('')}</div>`
}

function refresh(root, item) {
  root.outerHTML = candidates(item)
  const detail = $('#todo-detail')
  $('.assist-facts', detail).outerHTML = todoFacts(item.course)
}

actions['extract-values'] = async b => {
  const root = b.closest('.measurement-candidates')
  b.textContent = '正在核对原话…'
  try {
    const result = await post('extract-readings', { ...root.dataset, confirmed: true, request_id: b.dataset.request ||= crypto.randomUUID() })
    if (!b.isConnected) return
    if (!result.candidates.length) {
      b.dataset.request = ''
      return toast('没有可对照的项目、数值和单位，请手动核对')
    }
    const item = await get('todo', { id: root.dataset.todo })
    if (b.isConnected) refresh(root, item)
  } finally { b.textContent = '从转交原话提取监测值' }
}

async function save(f, decision) {
  const root = f.closest('.measurement-candidates')
  const payload = { ...root.dataset, ...values(f), decision, confirmed: true, id: f.dataset.candidate }
  await post('candidate-review', { ...payload, request_id: f.dataset.request ||= crypto.randomUUID() })
  const item = await get('todo', { id: root.dataset.todo })
  if (!f.isConnected) return
  refresh(root, item)
  toast(decision === '未采用' ? '未采用，保留核对记录' : '已记入监测，请按新记录起草')
  window.dispatchEvent(new CustomEvent('care-changed', { detail: +root.dataset.eid }))
}
actions['reject-value'] = b => save(b.closest('form'), '未采用')
actions['verify-value'] = b => {
  const form = b.closest('form')
  if (form.reportValidity()) return save(form, '已核实')
}
