import { $, area, badge, esc, get, options, post, toast } from './ui.js'

const variants = [['professional', '仅公共专业资料'], ['personal', '加上个人资料']]
const modes = { private: '模型起草', cloud: '云端编排', records: '按记录整理' }

function variant(r, side, label) {
  const v = r.variants[side]
  return `<section class="comparison-side stack">
    <div class="between"><h3>${label}</h3>${badge(modes[v.mode])}</div>
    ${v.mode === 'records' ? `<small>${esc(v.metrics.reason)}</small>` : ''}
    <p class="prose">${esc(v.reply)}</p>
    <details><summary>摘要与安排</summary>
      <p class="prose">${esc(v.summary)}</p><p class="prose">安排　${esc(v.plan)}</p></details>
    <details><summary>当时依据 · ${v.knowledge.length} 条</summary>
      ${v.knowledge.map(x => `<div class="mt8">
        <a href="#knowledge/personal/${x.ref}/${x.version}" target="_blank" rel="noopener">${esc(x.title)} v${x.version} ↗</a>
        <p class="prose">${esc(x.body)}</p><small>${esc(x.source)}</small></div>`).join('')}
      ${(v.originals || []).map(x => `<div class="mt8">
        <b>${esc(x.label)}</b><p class="prose">${esc(x.body)}</p></div>`).join('')}
      ${v.patient.map(x => `<div class="mt8"><b>批准说明 · ${esc(x.title)} v${x.version}</b>
        <p class="prose">${esc(x.body)}</p><small>${esc(x.source)}</small></div>`).join('')}
    </details></section>`
}

function assessment(r, order) {
  const dimensions = Object.entries(r.dimensions)
  const form = order.map(([side, title]) => `<section class="stack">
    <h3>${title}</h3>
    <div class="form-grid">${dimensions.map(([key, [label, items]]) =>
      `<label class="field"><span>${esc(label)}</span><select name="${side}-${key}" required>${options([['', '请选择'], ...items])}</select></label>`).join('')}
    </div>${area('遗漏和需修改的内容', side + '-changes', '', 'rows="2" required maxlength="1000" placeholder="没有请填「无」"')}</section>`).join('')
  const past = r.reviews.map(x => `<details class="source-note">
    <summary>${esc(x.actor)} · ${esc(x.created)}</summary>
    <small>保存时${x.revealed ? '已显示分组' : '未显示分组'}</small>
    <div class="comparison-grid">${order.map(([key, title]) => `<div><b>${title}</b>
      <p class="mt8">${dimensions.map(([k]) => esc(x.ratings[key][k])).join(' · ')}</p>
      <p class="prose">${esc(x.ratings[key].changes)}</p></div>`).join('')}</div></details>`).join('')
  return `${past}<details class="comparison-assessment"><summary>${past ? '补充评阅' : '医生评阅 · 尚未评阅'}</summary>
    <form class="comparison-form stack mt8">
    <div class="comparison-grid">${form}</div>
    <div class="row"><button type="submit" class="btn">确认保存评阅</button><small>仅本人查阅，保留历次意见</small></div>
    </form></details>`
}

export function bindComparison(host, { active, target, run, sourceList, initial }) {
  const container = $('.comparison-box', host)
  const toggle = $('.toggle-comparison', host)
  const eid = Number(host.dataset.eid)
  const todo = Number(host.dataset.todo) || undefined
  if (!container || !toggle) return
  const list = async () => {
    const items = await get('compare-list', { eid, todo })
    if (!host.isConnected) return
    const menu = $('[aria-label="历史对照"]', container)
    menu.hidden = !items.length
    menu.innerHTML = options([['', '历史对照 · ' + items.length], ...items.map(x => [x.id,
      x.created.slice(5,16) + ' · ' + x.question + (x.reviews ? ' · 已评阅' : '')])])
  }
  const render = r => {
    if (!host.isConnected) return
    const result = $('.comparison-result', container)
    const same = r.variants.professional.reply === r.variants.personal.reply
    const fixed = r.variants.professional.protocol === 'fixed'
    let revealed = !r.comparable || !!r.reviews.length
    const order = (r.reverse_order ? [...variants].reverse() : variants).map(([side, title], i) =>
      [side, `回答${i ? '乙' : '甲'}<span class="comparison-group" ${revealed ? '' : 'hidden'}> · ${title}</span>`])
    result.innerHTML = `<div class="between"><strong>${esc(r.model)} · ${r.todo ? '回执 ' + r.todo : '个案回顾'}</strong>
      <small>${esc(r.created)}</small></div>
      <p class="prose">${esc(r.question)}</p>
      <small>${fixed ? '同条件核对 · 两组的批准说明相同，已排除常用回复和本次回信。' : '常规对照 · 两组的批准说明可能不同。'}</small>
      ${!r.comparable ? '<p class="needs-check">两组未同时获得同一私有模型的完整输出，仅供核对资料，不作模型效果评阅。</p>' :
        `<small>两组病例与问题一致。${same ? '本次回复文字相同。' : '回复有差异，请核对来源、遗漏和越界情况。'}</small>`}
      ${revealed ? '' : '<div class="row comparison-reveal"><small>随机排列，先独立评阅。</small><button class="plain" type="button">显示分组</button></div>'}
      <div class="comparison-grid">${order.map(([side, title]) => variant(r, side, title)).join('')}</div>
      ${sourceList({ sources: r.sources }, '核对共同病程来源')}
      ${r.comparable ? assessment(r, order) : ''}`
    result.hidden = false
    result.scrollIntoView({ block: 'start' })
    const reveal = $('.comparison-reveal', result)
    if (reveal) $('button', reveal).onclick = () => {
      revealed = true
      for (const l of result.querySelectorAll('.comparison-group')) l.hidden = false
      reveal.remove()
    }
    const form = $('.comparison-form', container)
    let request
    if (form) form.onsubmit = e => {
      e.preventDefault()
      run(async () => {
        const values = new FormData(form)
        const ratings = {}
        for (const [side] of variants) {
          ratings[side] = Object.fromEntries([...Object.keys(r.dimensions), 'changes'].map(k => [k, values.get(side + '-' + k)]))
        }
        const payload = { id: r.id, eid, ratings, confirmed: true, revealed }
        const key = JSON.stringify(payload)
        if (request?.key !== key) request = { key, id: crypto.randomUUID() }
        const saved = await post('compare-review', { ...payload, request_id: request.id })
        render(saved)
        toast('已保存本次评阅')
        await list()
      })
    }
  }
  toggle.onclick = () => run(async () => {
    container.hidden = !container.hidden
    toggle.setAttribute('aria-expanded', String(!container.hidden))
    if (container.hidden) return
    if (!container.childElementCount) {
      container.innerHTML = `<div class="between"><h3>同题对照</h3><select aria-label="历史对照" hidden></select></div>
        ${active ? `<small>用相同的病例、问题和模型配置，先查公共专业资料，再加入个人知识、经验与偏好。结果仅留作评阅。</small>
        <form class="comparison-ask stack">${area('对照问题', 'question', initial().slice(0,1000), 'required rows="2" maxlength="1000" placeholder="用新的问法核对自己的做法带来了什么变化"')}
        <label class="check"><input type="checkbox" name="fixed" />同条件核对，固定批准说明并排除现成回复</label>
        <div class="row"><button class="btn small" type="submit">生成两组草稿</button>
        <small class="comparison-state" role="status"></small></div></form>` : ''}
        <div class="comparison-result stack" hidden></div>`
      const menu = $('[aria-label="历史对照"]', container)
      menu.onchange = () => run(async () => {
        const id = menu.value
        menu.value = ''
        if (id) render(await get('compare-detail', { eid, id }))
      })
      const ask = $('.comparison-ask', container)
      let request
      if (ask) ask.onsubmit = e => {
        e.preventDefault()
        run(async () => {
          const status = $('.comparison-state', ask)
          const payload = { ...target(), question: ask.elements.question.value.trim(), confirmed: true,
            protocol: ask.elements.fixed.checked ? 'fixed' : 'standard' }
          const key = JSON.stringify(payload)
          if (request?.key !== key) request = { key, id: crypto.randomUUID() }
          status.textContent = '正在按同一份记录核对两组内容…'
          try {
            const result = await post('compare-create', { ...payload, request_id: request.id })
            request = null
            render(result)
            await list()
          } finally { status.textContent = '' }
        })
      }
    }
    await list()
    container.scrollIntoView({ block: 'nearest' })
  })
}
