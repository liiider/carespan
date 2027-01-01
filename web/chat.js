import {
  $,
  $$,
  actions,
  state,
  esc,
  icon,
  button,
  route,
  get,
  post,
  toast,
  format,
  url,
  fileData,
  later,
  modelLabel,
} from './ui.js'
import { filePath, fileLabel, readingInfo } from './file-links.js'

const questions = ['我下次复诊是什么时候？', '我最近一次血压/血糖是多少？', '我现在的随访任务有哪些？']
let active = null,
  underlying = null
const belongs = (a) => (active === a || underlying === a) && a.node.isConnected
function doctorMarkup(drawer) {
  return `<div class="doctor-conversation"><div class="messages" aria-live="polite"></div>
 <div class="doctor-composer"><div class="stream-label" role="status"></div>
 <div class="file-list"></div>
 <textarea id="${drawer ? 'drawer-input' : 'doctor-input'}" aria-label="与 AI 助手对话" rows="${drawer ? 2 : 3}" placeholder="输入问题"></textarea>
 <div class="compose-actions"><div class="actions"><button class="attach-btn" title="上传文件（PDF / Word / Excel / 文本 / 图片）" aria-label="上传文件">${icon('paperclip', 20)}</button>
 <input type="file" hidden accept=".pdf,.doc,.docx,.xlsx,.xls,.jpg,.jpeg,.png,.csv,.txt"><small>${modelLabel()}</small></div>
 <button class="btn primary chat-send" id="${drawer ? 'drawer-send' : 'doctor-send'}">发送 ${icon('send', 15)}</button></div></div></div>`
}
function promptEmpty(a) {
  if (!a.doctor) return `<div class="chat-empty">暂时没有咨询记录</div>`
  const sample = a.eid ? '这个项目目前有哪些未完成的任务？' : '知识空间有哪些文献和量表？'
  return `<section class="assistant-empty"><div class="ai-emblem">${icon('assistant', 30)}</div><h2>${a.eid ? '个案助手' : '医生助手'}</h2>
 <div class="ai-prompts">${[...(a.eid ? ['回顾近期病程、上次以来的变化和随访安排'] : []), sample, a.eid ? '核对最近一次问卷的题目和选择' : '有哪些管理方案？', a.eid ? '请派发一份单题体验问卷' : '知识空间有哪些患教文章？'].map((q) => button('quick-ai', q, 'prompt', `data-q="${esc(q)}"`)).join('')}</div></section>`
}
const toolLabels = {
  search_knowledge_base: '搜索资料', get_knowledge_doc: '核对当前版本', outline: '查看目录',
  grep: '查找相关章节', read: '阅读原文', read_related: '核对关联内容', get_program_guideline: '核对方案',
  get_patient_profile: '核对个案', get_record_entry: '核对档案', get_patient_journey: '核对随访安排',
  review_due: '核对到期复查',
  search_health_articles: '查询患教文章',
}
function toolCard(call) {
  const pending = call.duration_ms == null
  const state = pending ? '执行中…' : (call.error ? '失败' : '完成') + ' · ' + call.duration_ms + 'ms'
  const panel = (title, value) =>
    '<details><summary>' + title + '</summary><pre>' + esc(JSON.stringify(value, null, 2)) + '</pre></details>'
  return `<div class="tool-card${call.error ? ' is-error' : ''}">
  <div class="tool-head"><span class="tool-name">${esc(toolLabels[call.name] || call.name)}</span>
  <span class="tool-state${call.error ? ' err' : pending ? '' : ' ok'}">${esc(state)}</span></div>
  ${panel('参数', call.args || {})}${pending ? '' : panel('结果', call.result || '本次查询未完成')}</div>`
}
function msgHtml(a, m) {
  const context = m.context || {}
  const docs = (m.files || [])
    .map(
      (f) =>
        `<a class="message-attachment" href="${url('attachment', { id: f.id })}">${icon('paperclip', 14)}${esc(f.name)}</a>`,
    )
    .join('')
  const sources = (context.sources || [])
    .map((x) => {
      if (x.kind === 'literature') {
        const href = filePath(x.ref, x.place, x.version, x.section)
        return `<a class="citation" href="#${esc(href)}">${icon('book', 13)}${esc(fileLabel(x))}</a>`
      }
      const link =
        x.kind === 'stage'
          ? 'program/' + x.ref + '/full/' + x.version + '-' + x.place
          : 'knowledge/' + x.kind + '/' + x.ref + (x.kind === 'personal' ? '/' + x.version : '')
      return `<a class="citation" href="#${esc(link)}">${icon('book', 13)}${esc(x.title)} · v${esc(x.version)}</a>`
    })
    .join('')
  const confirm =
    a.doctor && a.eid && m.who === 'assistant' && context.channel === 'draft' &&
    Number.isSafeInteger(context.confirm) && context.confirm > 0 && a.writable && !m.archived
      ? `<div class="draft-row">${button('confirm-survey', '确认派发', 'btn primary small', `data-id="${context.confirm}"`)}</div>`
      : ''
  const rendered = format(m.content)
  const body = `<div class="message-text">${context.boundary
    ? rendered.replace(/^((?:按记录整理|云端仅编排段落)[^\n]*)/, '<span class="boundary">$1</span>')
      .replace(/\n\n(待处理|已知记录|个人安排|专业依据)\n/g, '<strong class="fact-heading">$1</strong>')
    : rendered}</div>`
  const links = (a.doctor && a.eid ? context.case_sources || [] : []).filter(x => Number.isSafeInteger(x.id))
  const pointers = links.length ? `<details class="case-sources"><summary>核对病程来源（${links.length}）</summary>
    <div class="row">${links.map(x => button(x.kind === 'document' ? 'source-doc' : 'open-todo',
      (x.kind === 'document' ? '档案 ' : '回执 ') + x.id, 'btn small', `data-id="${x.id}" data-eid="${a.eid}"`)).join('')}</div>
    </details>` : ''
  const task = a.doctor && a.eid && !state.home.legacy_qa && context.channel === 'receipt' &&
    Number.isSafeInteger(context.task) && context.task > 0
    ? `<div class="draft-row">${button('case-task', a.writable ? '查看任务与转发' : '查看任务', 'btn small',
      `data-id="${context.task}" data-eid="${a.eid}"`)}</div>` : ''
  const steps = a.doctor && context.tools || []
  const tools = steps.length
    ? `<details class="read-log"><summary>查看核对过程（${steps.length} 次查询）</summary>${readingInfo(context)}${steps.map(toolCard).join('')}</details>` : ''
  return `${tools}<div class="ai-msg ai-${m.who}">${docs}${body}${confirm}${task}${pointers}${sources ? `<details class="sources"><summary>参考资料（${context.sources.length}）</summary>${sources}</details>` : ''}</div>`
}
function scroll(a) {
  a.messages.scrollTop = a.messages.scrollHeight
}
function status(a, value, error = false) {
  a.status.textContent = value
  a.status.classList.toggle('error-text', error)
}
function enable(a, allowed) {
  a.input.disabled = !allowed
  a.send.disabled = !allowed
  for (const b of $$('button[data-act=quick-ai],button[data-act=confirm-survey],.attach-btn', a.node))
    b.disabled = !allowed
}
async function history(a, cid) {
  if (!belongs(a)) return
  const token = ++a.historyToken
  enable(a, false)
  status(a, '')
  a.input.value = ''
  a.files = []
  renderFiles(a)
  const thread = cid ? await get('thread', { id: cid }) : null
  if (!belongs(a) || a.historyToken !== token) return
  if (thread && thread.conversation.eid !== (a.eid || null)) throw Error('会话归属不一致')
  a.cid = cid || null
  const messages = thread?.messages || []
  a.messages.innerHTML = messages.length
    ? messages.map((m, i) => msgHtml(a, { ...m, archived: i !== messages.length - 1 })).join('')
    : promptEmpty(a)
  const error = messages.at(-1)?.who === 'error'
  status(
    a,
    !a.writable
      ? a.eid
        ? '当前入组已结束'
        : '暂无在管项目'
      : error
        ? '上次回复未完成，请重试'
        : messages.length
          ? '回复已完成'
          : '',
    error,
  )
  enable(a, a.writable)
  scroll(a)
}
function renderFiles(a) {
  if (!a.doctor) return
  $('.file-list', a.node).innerHTML = a.files
    .map((f) => button('drop-attachment', esc(f.name) + ' ×', 'file-tag', `data-id="${f.id}"`))
    .join('')
}
async function mount(node, { doctor = false, eid = null, cid = null, writable = true }) {
  const a = {
    doctor,
    node,
    eid,
    cid,
    writable,
    input: $('textarea', node),
    send: $('.chat-send', node),
    messages: $('.messages', node),
    status: $('.stream-label', node),
    files: [],
    busy: false,
    historyToken: 0,
  }
  active = a
  a.input.onkeydown = later(async (ev) => {
    if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault()
      await send(a)
    }
  })
  a.send.onclick = later(() => send(a))
  if (doctor) {
    const file = $('input[type=file]', node)
    $('.attach-btn', node).onclick = () => file.click()
    file.onchange = later(async () => {
      if (!file.files.length) return
      const f = file.files[0]
      file.value = ''
      enable(a, false)
      status(a, '正在保存附件…')
      try {
        const r = await post('upload', { eid: a.eid, ...(await fileData(f)) })
        if (belongs(a)) {
          a.files.push(r)
          renderFiles(a)
          status(a, '附件已保存')
        }
      } finally {
        if (belongs(a)) enable(a, writable)
      }
    })
  }
  await history(a, cid)
}
async function streamMessage(a, packet, onText, onTool) {
  const res = await fetch(url('chat'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(packet),
  })
  if (!res.ok) throw new Error((await res.json()).error || '发送失败')
  const reader = res.body.getReader(),
    decoder = new TextDecoder()
  let carry = '',
    done = false,
    context = {}
  while (true) {
    const { value, done: ended } = await reader.read()
    carry += decoder.decode(value, { stream: !ended })
    const parts = carry.split(/\r?\n\r?\n/)
    carry = parts.pop()
    for (const part of parts) {
      const event = part.match(/^event: (.*)$/m)?.[1]
      const data = JSON.parse(part.match(/^data: (.*)$/m)?.[1] || '{}')
      if (event === 'delta') onText(data.text)
      if (a.doctor && (event === 'tool_start' || event === 'tool_end')) onTool(data)
      if (event === 'done') {
        done = true
        context = data.context
      }
      if (event === 'error') throw Error(data.error || '回复中断')
    }
    if (ended) break
  }
  if (!done) throw Error('回复中断，请重试')
  return context
}

async function send(a, override, confirm) {
  if (!a || !belongs(a) || !a.writable || a.busy) return
  const content = (override ?? a.input.value).trim() || (a.files.length ? '已附上文件。' : '')
  if (!content) {
    a.input.focus()
    status(a, '请输入问题')
    return
  }
  a.busy = true
  enable(a, false)
  for (const row of $$('.draft-row', a.node)) row.remove()
  const files = [...a.files]
  a.input.value = ''
  a.files = []
  renderFiles(a)
  $('.assistant-empty, .chat-empty', a.messages)?.remove()
  a.messages.insertAdjacentHTML('beforeend', msgHtml(a, { who: 'user', content, files }))
  const reply = document.createElement('div')
  reply.className = 'ai-msg ai-assistant streaming'
  reply.textContent = '正在回复…'
  a.messages.append(reply)
  scroll(a)
  let answer = ''
  const rendered = new Map()
  const showTool = (call) => {
    if (!belongs(a)) return
    const prev = rendered.get(call.seq)
    const stick = a.messages.scrollHeight - a.messages.offsetHeight - a.messages.scrollTop < 95
    if (prev) {
      const open = $('details', prev)?.open
      prev.insertAdjacentHTML('afterend', toolCard(call))
      const updated = prev.nextElementSibling
      if (open) $('details', updated).open = true
      rendered.set(call.seq, updated)
      prev.remove()
    } else {
      reply.insertAdjacentHTML('beforebegin', toolCard(call))
      rendered.set(call.seq, reply.previousElementSibling)
    }
    if (stick) scroll(a)
  }
  status(a, '正在回复…')
  try {
    if (!a.cid) {
      const conv = await post('thread-create', { eid: a.eid })
      a.cid = conv.id
    }
    const meta = await streamMessage(
      a,
      {
        id: a.cid,
        eid: a.eid,
        content,
        request: crypto.randomUUID(),
        files: files.map((x) => x.id),
        confirm,
      },
      (token) => {
        answer += token
        if (!belongs(a)) return
        const stick = a.messages.scrollHeight - a.messages.offsetHeight - a.messages.scrollTop < 95
        reply.textContent = answer
        if (stick) scroll(a)
      },
      showTool,
    )
    if (!belongs(a)) return
    rendered.forEach(item => item.remove())
    reply.outerHTML = msgHtml(a, { who: 'assistant', content: answer, context: meta })
    status(a, '回复已完成')
    scroll(a)
    if (a.doctor) {
      const threads = await get('threads')
      if (!belongs(a)) return
      state.home.threads = threads
      const { renderThreads } = await import('./doctor.js')
      renderThreads()
      if (
        ['receipt', 'note-saved'].includes(meta.channel) &&
        route()[0] === 'case' &&
        +route()[1] === a.eid
      ) {
        window.dispatchEvent(new CustomEvent('care-changed', { detail: a.eid }))
      }
      if (!a.eid && route()[0] === 'assistant') window.history.replaceState(null, '', '#assistant/' + a.cid)
    }
  } catch (err) {
    if (!belongs(a)) return
    reply.className = 'ai-msg ai-error'
    reply.textContent = err.message
    status(a, '发送未完成，请检查后重试', true)
    if (!confirm) {
      a.input.value = content
      a.files = files
      renderFiles(a)
    }
    scroll(a)
  } finally {
    a.busy = false
    if (belongs(a)) {
      enable(a, a.writable)
      if (active === a && matchMedia('(pointer:fine)').matches) a.input.focus({ preventScroll: true })
    }
  }
}
actions['quick-ai'] = (b) => send(active, b.dataset.q)
actions['confirm-survey'] = (b) => send(active, '确认派发当前问卷', +b.dataset.id)
actions['drop-attachment'] = (b) => {
  active.files = active.files.filter((f) => f.id !== +b.dataset.id)
  renderFiles(active)
}
actions['new-chat'] = async () => {
  if (!active || active.busy) {
    toast('请等待本次回复结束')
    return
  }
  await history(active, null)
  active?.input.focus()
}
function closeDrawer() {
  ++opening
  active = underlying
  underlying = null
  $('#app').inert = false
  $('#layer').replaceChildren()
  document.body.classList.remove('drawer-open')
}
actions['drawer-close'] = closeDrawer
export function disconnect() {
  underlying = null
  closeDrawer()
}
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && !$('dialog[open]') && $('.patient-drawer')) closeDrawer()
})
export async function assistantView(id, current, frame) {
  frame(
    'assistant',
    `<header class="detail-head"><h1>医生助手</h1>${button('new-general', icon('plus', 16) + '新会话', 'btn')}</header>${doctorMarkup(false)}`,
  )
  await mount($('.doctor-conversation'), { doctor: true, cid: id ? Number(id) : null })
}
let opening = 0
export async function openDrawer(eid, cid = null) {
  const sequence = ++opening,
    gen = state.generation
  const [data, threads] = await Promise.all([get('overview', { eid }), get('threads', { eid })])
  if (sequence !== opening || gen !== state.generation) return
  const e = data.enrollment
  if (active && !active.eid) underlying = active
  $('#app').inert = true
  document.body.classList.add('drawer-open')
  $('#layer').innerHTML =
    `<button aria-label="收起对话" class="drawer-backdrop" data-act="drawer-close"></button>
 <aside class="patient-drawer" role="dialog" aria-label="个案助手" aria-modal="true">
 <header class="detail-head"><h1 id="drawer-title">AI 助手 · ${esc(e.name)} · ${esc(e.title)}
   <small>入组 #${e.id} · 方案 v${e.ver} · ${esc(e.state)}
   ${route()[0] === 'case' && +route()[1] === e.id ? '' : `　<a target="_blank" rel="noopener" href="#case/${e.id}">查看个案 ↗</a>`}</small></h1>
 ${e.state === '在管' ? button('new-chat', icon('plus', 16), 'plain', 'title="新建会话" aria-label="新建个案会话"') : ''}
 ${button('drawer-close', icon('close', 22), 'plain', 'title="收起（对话在后台继续）" aria-label="关闭个案助手"')}</header>${doctorMarkup(true)}</aside>`
  await mount($('.patient-drawer .doctor-conversation'), {
    doctor: true,
    eid: e.id,
    cid: cid || threads[0]?.id || null,
    writable: e.state === '在管',
  })
  if (active?.eid === e.id && matchMedia('(pointer:fine)').matches) active.input.focus()
}
export async function consult(root, e, cid = null) {
  root.innerHTML = `<section id="consult-page">
 <header class="consult-hero"><div class="flex"><h1>AI 咨询</h1>
 <p class="page-sub" id="ai-context">${e ? esc(e.title) + (e.stage_title ? ' · ' + esc(e.stage_title) : '') : '暂无在管项目'}</p></div>
 ${button('new-chat', icon('plus', 15) + '新咨询', 'btn', e ? '' : 'disabled')}</header>
 <p class="advice">AI 回答仅供参考。紧急情况请拨打 120。</p>
 <div class="messages" id="ai-messages" aria-live="polite"></div>
 <div class="quick-list">${questions.map((q) => button('quick-ai', q, 'prompt', `data-q="${q}"`)).join('')}</div>
 <div class="patient-composer"><textarea id="ai-input" aria-label="咨询问题" placeholder="${e ? '输入您想咨询的问题…' : '暂无在管项目'}" rows="2"></textarea><button class="btn primary chat-send" id="ai-send">发送</button></div>
 <p class="stream-label" id="ai-status" role="status"></p></section>`
  await mount($('#consult-page', root), { eid: e?.id || null, cid, writable: !!e })
}
