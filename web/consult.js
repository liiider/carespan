import { esc, watchVisible } from './common.js'
import { icon } from './icons.js'
import { handoff } from './handoff.js'
import { attachments, picker } from './patient-forms.js'

function progress(data) {
  const { statuses = [], replies = [], plans = [] } = data
  if (!statuses.length && !replies.length && !plans.length) return ''
  return `<section class="card progress" aria-label="我的随访">
    ${statuses.slice(0, 2).map(x => `<div class="receipt between"><div><b>${esc(x.title)}</b>
      <small>${x.created.slice(5, 16)}${x.report ? ' · 含报告' : ''} · 回执 ${x.receipt}</small></div>
      <span class="badge good">${esc(x.status)}</span></div>`).join('')}
    ${replies.slice(0, 1).map(x => `<div><h3>${esc(data.doctor_name)}回复</h3><p>${esc(x.content)}</p>
      <small>${x.created.slice(5, 16)} · 回执 ${x.receipt} · ${esc(x.title)}</small></div>`).join('')}
    ${plans.length ? `<div><h3>随访安排</h3>${plans.slice(0, 2).map(x => `<p>${x.due}　${esc(x.content)}</p>`).join('')}
      ${plans.length > 2 ? '<small>可在下方询问全部安排</small>' : ''}</div>` : ''}
  </section>`
}

function answer(node, result, onTransfer, onChoice) {
  node.removeAttribute('aria-busy')
  node.replaceChildren()
  if (result.parts) {
    node.classList.add('combined')
    for (const [i, item] of result.parts.entries()) {
      const section = document.createElement('section')
      section.className = 'reply-part'
      const title = document.createElement('h3')
      title.textContent = (i + 1) + '．' + item.question
      section.append(title)
      fillReply(section, item, () => onTransfer(item.question), onChoice, true)
      node.append(section)
    }
    return
  }
  fillReply(node, result, () => onTransfer(), onChoice, false)
}

function fillReply(node, result, onTransfer, onChoice, multiple) {
  const sources = result.sources || []
  const text = document.createElement('p')
  text.textContent = result.choices?.length ? '您想查哪一份？' : result.answer
  node.append(text)
  for (const choice of result.choices || []) {
    const b = document.createElement('button')
    b.type = 'button'
    b.className = 'receipt-choice'
    b.textContent = choice.title
    const detail = document.createElement('small')
    detail.textContent = '回执 ' + choice.receipt + ' · ' + choice.time.slice(0, 16)
    b.append(detail)
    b.onclick = () => onChoice(choice.prompt)
    node.append(b)
  }
  const label = source => {
    const line = document.createElement('small')
    line.className = 'reply-source'
    line.textContent = source
    node.append(line)
  }
  for (const x of sources) label('出处　' + x.title + ' · ' + x.source + ' · 第 ' + x.version + ' 版')
  if (result.record) label('来自本次随访记录')
  if (result.urgent) node.classList.add('urgent')
  if (result.transfer || multiple) {
    const b = document.createElement('button')
    b.type = 'button'
    b.className = 'text-action reply-transfer'
    b.textContent = result.transfer ? '请医生核对' : '转交此问'
    b.onclick = onTransfer
    node.append(b)
  }
}

const suggestions = [
  ['交上了吗', '我提交的资料收到了吗？'], ['医生回复', '医生怎么回复的？'], ['下次安排', '下次随访有什么安排？'],
]

export function conversation(data, { root, doctor, assistant, main, request, run, failure, unbind, dialog, errorLine, enter }) {
  document.title = assistant
  const single = data.projects.length === 1
  const requested = new URLSearchParams(location.search).get('eid')
  const projects = single ? `<p class="project-name">${esc(data.projects[0].title)}</p>` :
    `<select id="project" aria-label="本次随访项目"><option value="">选择本次随访项目</option>
      ${data.projects.map(p => `<option value="${p.eid}">${esc(p.title)}</option>`).join('')}</select>`
  main(`<header class="consult-bar">
      <span class="consult-avatar">${icon('user', 22)}</span>
      <div><h1>${esc(assistant)}</h1>${projects}</div>
      <button type="button" id="more" aria-label="更多" aria-haspopup="dialog">•••</button></header>
    <section class="dialogue" aria-live="polite" aria-label="本轮咨询"></section>
    <footer class="ask-bar">${errorLine}
      <div id="files"></div>
      <form id="ask" autocomplete="off"><textarea aria-label="咨询问题" name="content" placeholder="输入随访问题" rows="1" maxlength="4000" required></textarea>
      <button type="submit" aria-label="发送" class="btn primary">${icon('up', 24)}</button></form>
      <div class="between ask-tools">${picker}<button class="text-action" id="handoff">提交给医生</button></div>
      <p>AI 辅助回答，非实时接诊。紧急情况请拨打 120。</p>
    </footer>`, 'consult')
  const form = root.querySelector('#ask')
  const project = root.querySelector('#project')
  if (project && requested) project.value = requested
  const input = form.elements.content
  const send = form.querySelector('button')
  const chat = root.querySelector('.dialogue')
  // 键盘弹出、输入框变高或屏幕旋转时仍看得到最新一条。向上回看时保留原位置。
  let atEnd = false
  const toEnd = () => {
    atEnd = true
    chat.scrollTop = chat.scrollHeight
  }
  chat.addEventListener('scroll', () => {
    atEnd = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 3
  }, { passive: true })
  const resize = new ResizeObserver(() => {
    if (atEnd && chat.querySelector('.bubble')) toEnd()
  })
  resize.observe(chat)
  const hand = root.querySelector('#handoff')
  const controls = root.querySelectorAll('.choose-tools button')
  const menu = document.querySelector('#more-dialog')
  let round, uploads, lastQuestion, questions, loading = false
  const params = () => ({ round: round.round, eid: round.eid })
  const active = current => current === round && chat.isConnected

  const info = (title, body) => {
    menu.close()
    dialog.innerHTML = `<h2 id="handoff-title">${esc(title)}</h2>${body}
      <form method="dialog" class="dialog-footer"><button class="btn">关闭</button></form>`
    dialog.showModal()
  }
  root.querySelector('#more').onclick = () => menu.showModal()
  menu.querySelector('#unbind-device').onclick = () => { menu.close(); unbind() }
  menu.querySelector('#contact-doctor').onclick = () => info(doctor,
    `<p class="space">${esc(data.doctor_dept)} · ${esc(data.doctor_hours)}</p><p class="mt8">${esc(data.doctor_contact)}</p>`)
  menu.querySelector('#data-use').onclick = () => info('资料如何使用',
    `<p class="space">本轮问答用于帮您查询随访记录和医生核准的说明。不会读取微信聊天，也不会把普通问答写进随访记录。</p>
     <p class="space">选中的文件会临时上传，供您确认。只有您确认提交的问题和勾选的材料会交给医生。</p>
     <p class="space">清空本轮咨询会移除对话和临时文件，已提交的内容仍会保留。</p>`)

  const bubble = (text, who) => {
    const el = document.createElement('div')
    el.className = 'bubble ' + who
    el.textContent = text
    chat.append(el)
    toEnd()
    return el
  }

  function syncFiles(busy = false) {
    loading = busy
    const attached = uploads.items.size > 0
    const disabled = !round.eid || busy
    const pending = !!round.pending
    hand.disabled = disabled
    hand.classList.toggle('btn', attached || pending)
    hand.classList.toggle('primary', attached || pending)
    hand.textContent = pending ? '核对是否提交' : '提交给医生'
    send.hidden = pending || busy || attached
    menu.querySelector('#clear-round').disabled = disabled || pending
    const quick = chat.querySelector('.quick-ask')
    if (quick) quick.hidden = attached || pending
    for (const b of controls) b.disabled = pending || disabled
    if (project) project.disabled = busy || pending
    root.querySelector('#files').inert = pending || busy
    root.querySelectorAll('.quick-ask button,.reply-transfer,.receipt-choice').forEach(b => { b.disabled = disabled || pending })
  }

  function show(session, current, initial = false) {
    if (!active(current)) return
    const prior = chat.querySelector('.progress')
    const panel = progress(session)
    if (!initial && current.lastPanel === panel) return
    current.lastPanel = panel
    prior?.remove()
    if (panel) {
      chat.querySelector('.chat-intro')?.remove()
      chat.insertAdjacentHTML('afterbegin', panel)
    }
  }

  async function refresh() {
    if (!round?.eid) return
    const current = round
    try {
      const fixed = single && !requested
      let session = await request('consult/session?watch=1' + (fixed ? '' : '&eid=' + current.eid))
      if (!active(current)) return
      // 固定入口结束旧入组后重新建会话，绝不把旧问题、临时文件带到新入组。
      if (fixed && !session.projects?.some(p => p.eid === current.eid)) {
        current.ended = true
        return enter(session)
      }
      if (fixed && session.projects.length > 1) session = await request('consult/session?watch=1&eid=' + current.eid)
      show(session, current)
    } catch (err) {
      if (!active(current)) return
      if ([401, 404, 409].includes(err.status)) current.ended = true
      failure(err)
    }
  }

  const exit = () => {
    if (round?.eid && !round.ended) request('consult/exit', params(), true).catch(() => {})
  }

  function start(first = false) {
    uploads?.clear()
    atEnd = false
    questions = []
    input.value = lastQuestion = ''
    round = { round: crypto.randomUUID(), eid: single ? data.projects[0].eid : Number(project.value) }
    const current = round
    const ready = !!round.eid
    chat.innerHTML = `<div class="chat-intro"><span class="status-icon">${icon('assistant', 32)}</span>
      <h2>${ready ? '有什么想问的？' : '请先选择随访项目'}</h2>
      <p>${ready ? '直接提问，或把问题和报告交给医生。' : '在上方选择后，就能查看回复和安排。'}</p></div>
      ${ready ? `<div class="quick-ask">${suggestions.map(([label], i) =>
        `<button type="button" data-quick="${i}">${label}</button>`).join('')}</div>` : ''}`
    send.disabled = input.disabled = !ready
    input.placeholder = ready ? '输入随访问题' : '请先选择随访项目'
    root.querySelector('.error').hidden = true
    const scope = params()
    uploads = attachments(body => request('consult/upload', { ...scope, ...body }), busy => {
      if (active(current)) {
        syncFiles(busy)
        if (busy) root.querySelector('.error').hidden = true
      }
    }, failure)
    syncFiles()
    if (first && single) show(data, current, true)
    else if (ready) watcher.wake()
    for (const b of chat.querySelectorAll('[data-quick]')) {
      b.onclick = () => ask(suggestions[Number(b.dataset.quick)][1])
    }
  }

  function confirmDiscard() {
    if (round.pending) {
      failure(new Error('请先核对刚才的问题是否已提交。'))
      return false
    }
    return !(uploads.items.size || input.value.trim()) || window.confirm('还有未提交的问题或附件，确认清空？')
  }

  if (project) project.onchange = () => {
    if (!confirmDiscard()) {
      project.value = round.eid || ''
      return
    }
    exit()
    history.replaceState(null, '', '/consult')
    start()
  }
  const clear = menu.querySelector('#clear-round')
  clear.onclick = () => {
    menu.close()
    if (!confirmDiscard() || loading || !round.eid) return
    const scope = params()
    const current = round
    run(clear, async () => {
      root.inert = true
      try {
        await request('consult/exit', scope)
        if (active(current)) start()
      } finally { root.inert = false }
    })
  }

  function transfer(content) {
    if (hand.disabled || !round.eid) return
    const current = round
    const priorInput = input.value
    const startedFromInput = priorInput.trim() === content
    handoff({ dialog, doctor, today: data.today, round, questions, initial: content, uploads,
      request, failure, onFiles: syncFiles, finish: () => {
        if (!active(current)) return
        syncFiles()
        if (startedFromInput) input.value = ''
        lastQuestion = ''
        chat.querySelector('.chat-intro')?.remove()
        chat.querySelector('.quick-ask')?.remove()
        bubble('已提交给' + doctor + ' · 已收到', 'receipt')
        watcher.wake()
      } })
    dialog.onclose = () => { if (active(current)) syncFiles() }
  }
  hand.onclick = () => transfer(input.value.trim() || lastQuestion)

  async function ask(content, typed = false) {
    if (!content || send.disabled || round.waiting || !round.eid || loading || round.pending) return
    const current = round
    current.waiting = true
    lastQuestion = content
    questions.push(content)
    if (typed) input.value = ''
    send.disabled = true
    root.querySelector('.error').hidden = true
    chat.querySelector('.chat-intro')?.remove()
    chat.querySelector('.quick-ask')?.remove()
    bubble(content, 'mine')
    const pending = bubble('正在核对…', 'reply')
    pending.setAttribute('aria-busy', 'true')
    try {
      const result = await request('consult/chat', { ...params(), content })
      if (!active(current)) return
      if (result.parts) questions.splice(-1, 1, ...result.parts.map(item => item.question))
      answer(pending, result, q => transfer(q || content), q => ask(q))
    } catch (err) {
      if (!active(current)) return
      if (err.status === 401 || err.status === 404 || (err.status === 409 && /已.*结束/.test(err.message))) {
        return failure(err)
      }
      const offline = !err.status
      const message = offline ? '连接中断，请联网后重试。' : err.status === 503 ?
        'AI 暂不可用。' + data.doctor_contact + ' · ' + data.doctor_hours : err.message
      answer(pending, { answer: message, transfer: !offline }, () => transfer(content))
      if (offline || err.status === 409) {
        const retry = document.createElement('button')
        retry.type = 'button'
        retry.className = 'text-action reply-transfer'
        retry.textContent = '重新提问'
        retry.onclick = () => ask(content)
        pending.append(retry)
      }
    } finally {
      if (active(current)) {
        current.waiting = send.disabled = false
        syncFiles(loading)
        if (pending.offsetHeight > chat.clientHeight) {
          atEnd = false
          pending.scrollIntoView({ block: 'start' })
        } else toEnd()
      }
    }
  }

  form.onsubmit = event => {
    event.preventDefault()
    if (!send.hidden) ask(input.value.trim(), true)
  }
  input.onkeydown = event => {
    if (event.key === 'Enter' && !event.isComposing && !event.shiftKey && !send.hidden && matchMedia('(pointer:fine)').matches) {
      event.preventDefault()
      ask(input.value.trim(), true)
    }
  }
  const watcher = watchVisible(refresh, failure, 4000)
  start(true)
  return () => {
    resize.disconnect()
    watcher.stop()
    menu.close()
    dialog.onclose = null
    uploads?.clear()
    exit()
    round = null
  }
}
