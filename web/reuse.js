import { $, esc, get, options, post, toast } from './ui.js'
import { rememberEdit } from './remember.js'
import { bindKnowledge, knowledgeFields, reviewedValues } from './knowledge.js'

// 仅在主动选择后使用本次改稿整理候选。不将个案表单与通用条目一起提交。
const choices = [['', '仅本次患者'], ['reply', '另存为常用回复'], ['experience', '补充个人经验'],
  ['update', '更新已有经验'], ['preference', '调整工作偏好']]
const completed = { reply: '另存为常用回复', experience: '补充个人经验', update: '更新经验', preference: '调整工作偏好' }

function editor(meta, p) {
  const v = { ...p.previous, kind: p.kind, body: p.body }
  return `<form class="reuse-editor stack">
    <div class="between"><h3>核对${esc(meta.kinds[p.kind])}</h3><small>单独审核 · 默认仅本人</small></div>
    <p class="muted">只取本次修改。${p.removed ? '已去除 ' + p.removed + ' 处疑似个案内容。' : ''}${!p.body ? '请用通用措辞重新填写。' : ''}请再核对姓名、原话、地点和个人安排。</p>
    ${p.previous ? `<div class="source-note">
      <strong>原要点 · v${p.previous.version}</strong><p class="prose">${esc(p.previous.body)}</p>
      <small>启用后替换此版，请将仍需保留的做法写入新版。</small></div>` : ''}
    ${knowledgeFields(meta, v, true)}
    <p class="muted">匹配任一问题关键词即可使用，例外优先。多个词用顿号分隔。</p>
    <label class="check-line"><input type="checkbox" name="checked" required><span class="flex">已去除个案信息，核对适用范围、例外与使用限制</span></label>
    <div class="row"><button type="submit" class="btn primary">审核并启用${p.previous ? '新版' : ''}</button>
      <button class="plain" type="button" data-cancel>取消另存</button></div>
    <p role="alert" class="error" hidden></p></form>`
}

export function bindReuse(host, draft, { run, save, current, reload }) {
  const area = $('.draft-accumulate', host)
  const log = draft.reused.map(v =>
    `<a class="link" href="#knowledge/personal/${v.item}/${v.version}" target="_blank" rel="noopener">改稿 v${v.edit} · 已${completed[v.action]} v${v.version} ↗</a>`).join('')
  area.innerHTML = log
  if (draft.stale) return () => {}
  area.insertAdjacentHTML('beforeend', `<div class="reuse-tools">
    <div class="row"><button class="btn small" type="button" data-remember>记住这次修改</button><select aria-label="修改的用途">${options(choices)}</select>
    <select aria-label="选择要修订的条目" hidden></select>
    <button type="button" class="btn small" hidden>核对通用内容</button></div>
    <small class="reuse-hint"></small><div class="reuse-preview"></div></div>`)
  const tools = $('.reuse-tools', area)
  const [mode, records] = tools.querySelectorAll('select')
  const next = $('button:not([data-remember])', tools)
  const remember = $('[data-remember]', tools)
  const box = $('.reuse-preview', tools)
  const hint = $('.reuse-hint', tools)
  const first = draft.versions.at(-1)
  let meta, seq = 0
  const clear = () => { seq++; box.replaceChildren(); remember.disabled=false }
  const refresh = () => {
    clear()
    tools.hidden = ['reply','plan'].every(k => $('[name="' + k + '"]', host).value.trim() === first[k])
    if (tools.hidden) mode.value = ''
    if (!mode.value) {
      records.hidden = next.hidden = true
      hint.textContent = ''
    }
  }
  refresh()
  remember.onclick = () => {
    mode.value = ''
    refresh()
    const n = seq
    rememberEdit({ run, save, reload, box, remember, refresh,
      current: () => n === seq && area.isConnected && current() })
  }
  records.onchange = clear
  mode.onchange = async () => {
    clear()
    next.hidden = records.hidden = true
    const action = mode.value
    hint.textContent = ''
    const n = seq
    if (!action) return
    try {
      meta = await get('knowledge')
      if (n !== seq || !area.isConnected) return
      if (['update', 'preference'].includes(action)) {
        const candidates = meta.items.filter(x => x.kind === (action === 'update' ? 'experience' : 'preference')
          && x.active === x.head && !x.expired && !x.linked)
        if (!candidates.length && action === 'update') {
          hint.textContent = '暂无可更新的手写经验。可选择「补充个人经验」。'
          return
        }
        records.innerHTML = options([['', action === 'update' ? '选择已启用的经验' : '新建偏好'],
          ...candidates.map(x => [x.id, x.title + ' · v' + x.active])])
        records.hidden = false
      }
      next.hidden = false
      hint.textContent = '先保存本次草稿，再核对去除个案信息后的内容。'
    } catch (err) { if (n === seq) hint.textContent = err.message }
  }
  next.onclick = () => run(async () => {
    const action = mode.value
    const existing = !records.hidden && meta.items.find(x => x.id === Number(records.value))
    if (!action || next.hidden) return
    if (action === 'update' && !existing) return records.focus()
    clear()
    const n = seq
    const d = await save()
    if (n !== seq || !area.isConnected || !current()) return
    const params = { action, draft: d.id, eid: d.eid, version: d.version,
      item: existing?.id, revision: existing?.revision }
    const p = await post('reuse-preview', params)
    if (n !== seq || !area.isConnected || !current()) return
    box.innerHTML = editor(meta, p)
    const form = $('form', box)
    bindKnowledge(form)
    const reviewed = form.elements.checked
    const status = $('[role="alert"]', form)
    let request
    form.oninput = e => {
      if (e.target !== reviewed) reviewed.checked = false
      status.hidden = true
    }
    $('[data-cancel]', box).onclick = () => {
      mode.value = ''
      refresh()
      mode.focus()
    }
    form.onsubmit = e => {
      e.preventDefault()
      if (!reviewed.checked || n !== seq) return
      if (!current()) {
        status.textContent = '本次草稿有变动，请重新核对通用内容。'
        status.hidden = false
        return
      }
      run(async () => {
        const payload = { ...params, confirmed: true, reviewed: true, fields: reviewedValues(form) }
        const key = JSON.stringify(payload)
        if (request?.key !== key) request = { key, id: crypto.randomUUID() }
        form.inert = true
        try {
          const saved = await post('reuse-save', { ...payload, request_id: request.id })
          if (!form.isConnected || !current()) return
          toast('已启用 v' + saved.version + (payload.fields.approved ? '，含患者说明' : '，仅本人参考'))
          await reload(d.id)
        } catch (err) {
          form.inert = false
          status.textContent = err.message === 'Failed to fetch' ? '连接失败，请重试。相同请求只保存一次。' : err.message
          status.hidden = false
          status.scrollIntoView({ block: 'nearest' })
        }
      })
    }
    form.scrollIntoView({ block: 'start' })
  })
  return refresh
}
