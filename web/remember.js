import { $, esc, later, post, toast, values } from './ui.js'
import { privateFields, reviewNote } from './private-card.js'

function card(data, source) {
  return `<form class="remember-card stack">
    <header><h3>记住这次修改</h3><small>${esc(data.mode)} · 依据本次改稿 v${source.version}</small></header>
    <p class="muted">${data.removed?'已排除 '+data.removed+' 处疑似个案内容。':''}${esc(data.reason)}</p>
    ${privateFields(data.fields,data)}${reviewNote}
    <div class="row"><button type="submit" class="btn primary" value="adopt">确认仅本人复用</button>
      <button class="btn" type="submit" value="stage" formnovalidate>稍后审核</button>
      <button class="plain" type="button" data-drop>放弃</button></div>
    <p role="alert" class="error" hidden></p></form>`
}

export async function rememberEdit({run, save, reload, box, remember, current, refresh}) {
  remember.disabled = true
  let draft
  await run(async () => { draft = await save() })
  if (!draft || !current()) {
    remember.disabled = false
    return
  }
  const source = { draft:draft.id, eid:draft.eid, version:draft.version }
  box.innerHTML = '<p class="muted" role="status">正在去除个案信息并整理改动，可先处理本次反馈…</p>'
  try {
    const data = await post('memory-suggest',source)
    if (!current()) return
    if (!data.fields) {
      box.innerHTML = `<p class="muted">${esc(data.reason)}</p>`
      if (data.prior?.state==='待审核') box.insertAdjacentHTML('beforeend',
        '<a href="#knowledge/review" class="link" target="_blank" rel="noopener">查看待审核 ↗</a>')
      remember.disabled = false
      return
    }
    box.innerHTML = card(data,source)
    const form = $('form',box), error = $('[role=alert]',form)
    const retry = new Map()
    $('[data-drop]',form).onclick = refresh
    form.onsubmit = later(async ev => {
      ev.preventDefault()
      if (!current() || form.inert) return
      const action = ev.submitter?.value
      if (!['adopt','stage'].includes(action)) return
      const request = { ...source, action, fields:values(form), confirmed:true, reviewed:action==='adopt' }
      const key = JSON.stringify(request)
      if (!retry.has(key)) retry.set(key,crypto.randomUUID())
      await run(async () => {
        error.hidden = true
        form.inert = true
        try {
          const saved = await post('memory-save',{...request,request_id:retry.get(key)})
          if (!current()) return
          if (saved.state==='待审核') {
            box.innerHTML = '<p>已暂存，尚未启用。<a class="link" href="#knowledge/review" target="_blank" rel="noopener">查看待审核 ↗</a></p>'
          } else {
            toast('已记住这条修改，仅本人复用')
            await reload(draft.id)
          }
        } catch (e) {
          form.inert = false
          error.textContent = e.message==='Failed to fetch'?'连接失败，请重试。相同请求只保存一次。':e.message
          error.hidden = false
          if (e.message.includes('例外')) $('details',form).open=true
          error.scrollIntoView({block:'nearest'})
        }
      })
    })
    form.scrollIntoView({block:'start'})
  } catch (e) {
    if (current()) {
      remember.disabled = false
      box.textContent = e.message==='Failed to fetch'?'整理未完成，请重新选择「记住这次修改」。':e.message
    }
  }
}
