import { esc } from './common.js'

const short = content => content.length > 90 ? content.slice(0, 88) + '…' : content

function reviewFiles(files, today) {
  if (!files.length) return ''
  return `<section class="send-files">
    <h3>随附材料</h3>
    ${files.map(x => `<div class="send-file">
      <div class="between"><label class="check-line">
        <input type="checkbox" name="file" value="${x.id}" checked><span>${esc(x.name)}</span>
      </label><button type="button" class="text-action" data-drop="${x.id}">移除</button></div>
      <label class="report-date">报告日期（选填）<input type="date" max="${today}" data-date="${x.id}" value="${esc(x.date)}"></label></div>`).join('')}
    <small>取消勾选的材料不会交给医生。</small>
  </section>`
}

function earlier(questions) {
  if (questions.length < 2) return ''
  return `<details class="choose-questions"><summary>选择本轮问过的问题</summary>
    ${questions.map((q, i) => `<label class="check-line"><input type="checkbox" value="${i}" name="earlier">
      <span>${esc(short(q))}</span></label>`).join('')}
    <button type="button" class="text-action" data-use-questions>用选中的问题替换正文</button></details>`
}

// 普通问答不需要提交。只有最后一次确认的正文、摘要、日期和勾选的附件进入病程。
export function handoff({ dialog, doctor, today, round, questions, initial, uploads, request, failure, finish, onFiles }) {
  const files = [...uploads.items.values()]
  const saved = round.pending
  const message = saved?.question || initial || (files.length ? '请帮我核对这次上传的报告。' : '')
  dialog.innerHTML = `<form id="handoff-form" class="stack" autocomplete="off">
    <h2 id="handoff-title">提交给${esc(doctor)}</h2>
    <p class="sheet-note">只提交下方确认的内容。其他对话不会交给医生。</p>
    <div class="handoff-content stack">
      <label class="field"><span>问题内容</span><textarea required name="question" rows="3" maxlength="4000"
        placeholder="想请医生核对什么？">${esc(message)}</textarea></label>
      ${earlier(questions)}
      <div class="optional-summary"></div>
      <details class="occurred" ${saved?.occurred ? 'open' : ''}>
        <summary>补充发生日期（选填）</summary>
        <input type="date" name="occurred" aria-label="发生日期" max="${today}" value="${esc(saved?.occurred)}">
      </details>
      ${reviewFiles(files, today)}
    </div>
    <p class="error" role="alert" hidden></p>
    <footer class="dialog-footer"><small class="file-count" aria-live="polite"></small>
      <button type="button" class="btn" id="cancel-hand">取消</button>
      <button type="submit" class="btn primary">确认提交</button></footer></form>`
  const f = dialog.querySelector('form')
  const content = f.querySelector('.handoff-content')
  const alert = f.querySelector('.error')
  const cancel = f.querySelector('#cancel-hand')
  const confirm = f.querySelector('[type=submit]')
  const question = f.elements.question
  const summary = f.querySelector('.optional-summary')
  let drawnFrom = ''
  const syncSummary = () => {
    const current = question.value.trim()
    if (current.length < 100) {
      drawnFrom = ''
      summary.replaceChildren()
    } else if (!f.elements.summary) {
      summary.innerHTML = `<label class="field"><span>问题摘要（可改写或清空）</span>
        <textarea name="summary" rows="2" maxlength="1000"></textarea></label>`
    }
    if (f.elements.summary && (!drawnFrom || f.elements.summary.value === drawnFrom)) {
      drawnFrom = short(current)
      f.elements.summary.value = drawnFrom
    }
  }
  syncSummary()
  if (saved && f.elements.summary) f.elements.summary.value = saved.summary
  question.oninput = () => {
    syncSummary()
    if (f.elements.summary && f.elements.summary.value !== drawnFrom && f.elements.summary.value.trim()) {
      f.elements.summary.previousElementSibling.textContent = '正文有改动，请核对摘要或清空'
    }
  }
  const use = f.querySelector('[data-use-questions]')
  if (use) use.onclick = () => {
    const selected = new FormData(f).getAll('earlier').map(i => questions[i]).join('\n')
    if (!selected || selected.length > 4000) {
      alert.textContent = selected ? '问题总共不能超过 4000 字，请少选一些。' : '请先勾选想提交的问题。'
      alert.hidden = false
      return
    }
    question.value = selected
    f.querySelector('.choose-questions').open = false
    alert.hidden = true
    // 替换问题后不得沿用未选择问题的摘要。
    drawnFrom = ''
    syncSummary()
    question.focus()
  }
  const showError = text => {
    alert.textContent = text
    alert.hidden = false
    if (f.isConnected) alert.scrollIntoView({ block: 'nearest' })
  }
  function uncertainty() {
    content.inert = !!round.pending
    confirm.textContent = round.pending ? '核对是否提交' : '确认提交'
    if (round.pending) showError('网络中断，请先核对医生是否已收到。')
  }
  const countFiles = () => {
    const count = f.querySelectorAll('[name="file"]:checked').length
    f.querySelector('.file-count').textContent = uploads.items.size ? '附件 ' + count + ' 份' : ''
  }
  for (const box of f.querySelectorAll('[name="file"]')) {
    const date = f.querySelector('[data-date="' + box.value + '"]')
    date.oninput = () => { uploads.items.get(+box.value).date = date.value }
    if (saved) box.checked = saved.files.includes(+box.value)
    box.onchange = () => {
      date.disabled = !box.checked
      date.parentElement.hidden = !box.checked
      countFiles()
    }
    box.onchange()
  }
  const save = async fn => {
    if (confirm.disabled) return
    alert.hidden = true
    f.inert = confirm.disabled = true
    dialog.oncancel = e => e.preventDefault()
    try {
      await fn()
    } catch (e) {
      if (!f.isConnected) return
      if ([401, 404].includes(e.status) || (e.status === 409 && /已.*结束/.test(e.message))) failure(e)
      else showError(e.status ? e.message : '连接失败，请重试')
    } finally {
      f.inert = confirm.disabled = false
      dialog.oncancel = null
    }
  }
  const scope = { eid: round.eid, round: round.round }
  for (const b of f.querySelectorAll('[data-drop]')) b.onclick = () => save(async () => {
    const id = Number(b.dataset.drop)
    await request('consult/upload', { ...scope, delete: id })
    if (!f.isConnected) return
    uploads.remove(id)
    onFiles()
    b.closest('.send-file').remove()
    countFiles()
    if (!uploads.items.size) f.querySelector('.send-files').remove()
  })
  function complete() {
    if (!f.isConnected) return
    for (const id of round.pending.files) if (uploads.items.has(id)) uploads.remove(id)
    round.pending = null
    round.lastRequest = null
    dialog.close()
    dialog.replaceChildren()
    finish()
  }
  async function recover() {
    try {
      const status = await request('consult/handoff-receipt', { ...scope, request_id: round.pending.request_id })
      if (status.state === 'received') return complete()
      round.pending = null
      uncertainty()
      showError('暂未收到，请核对后重试。')
    } catch (err) {
      if (err.status && err.status < 500) throw err
      uncertainty()
    }
  }
  cancel.onclick = () => dialog.close()
  f.onsubmit = e => {
    e.preventDefault()
    if (round.pending) return save(recover)
    const values = new FormData(f)
    const selected = values.getAll('file').map(Number)
    const params = { ...scope, confirmed: true, question: question.value.trim(),
      occurred: values.get('occurred'), summary: (values.get('summary') || '').trim(),
      files: selected, file_dates: Object.fromEntries(selected.map(id => [id, uploads.items.get(id).date || ''])) }
    if (!params.question) {
      question.focus()
      return showError('请填写希望医生核对的问题。')
    }
    const key = JSON.stringify(params)
    if (round.lastRequest?.key !== key) round.lastRequest = { key, id: crypto.randomUUID() }
    save(async () => {
      round.pending = { ...params, request_id: round.lastRequest.id }
      try {
        await request('consult/handoff', round.pending)
      } catch (err) {
        if (!err.status || err.status >= 500) return recover()
        round.pending = null
        throw err
      }
      complete()
    })
  }
  uncertainty()
  dialog.showModal()
  if (!message && !saved) question.focus()
}
