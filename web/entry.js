import { esc } from './common.js'
import { taskBody, picker, attachments, monitorForm } from './patient-forms.js'
import { icon } from './icons.js'

const root = document.querySelector('#entry')
const doctor = document.body.dataset.doctor
const consult = location.pathname === '/consult'
const taskPage = location.pathname.startsWith('/t/')
const token = location.pathname.slice(taskPage ? 3 : '/invite/'.length)
const confirmSheet = document.querySelector('#handoff-dialog')
let clearFiles = () => {}
let claimTimer
const assistant = doctor + '的 AI 助手'
const unbindButton = '<button type="button" class="text-action" id="unbind">解除本机绑定</button>'
const errorLine = '<p class="error" role="alert" hidden></p>'
const dialog = document.querySelector('#unbind-dialog')
const main = (content, cls = '') => {
  clearTimeout(claimTimer)
  clearFiles()
  confirmSheet.close()
  confirmSheet.replaceChildren()
  root.className = cls
  root.innerHTML = content
  root.removeAttribute('aria-busy')
}
const contact = data => `<footer class="contact"><span>${esc(data.doctor_contact)}</span><span>${esc(data.doctor_hours)}</span></footer>`
const identity = data => `<header class="identity"><span>${icon('user', 24)}</span>
  <div><b>${esc(data.doctor_name)}</b><small>${esc(data.doctor_dept)}</small></div></header>`

async function request(path, body) {
  const response = await fetch('/api/' + path, body === undefined ? { cache: 'no-store' } : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const data = await response.json()
  if (!response.ok) throw Object.assign(new Error(data.error), { status: response.status })
  return data
}

function notice(title, message, symbol = 'lock', extra = '') {
  document.title = title
  main(`<section class="card status-panel"><span class="status-icon">${icon(symbol, 32)}</span>
    <h1>${esc(title)}</h1><p>${esc(message)}</p>${extra}${errorLine}</section>`, 'centered')
}

function failure(error) {
  if (taskPage && error.status === 410) return finishTask(false)
  if (taskPage && error.status === 401) return notice(doctor, error.message)
  if (error.status === 401) return notice(assistant, '请先联系医生完成身份绑定')
  if (error.status === 410) return notice(doctor, '邀请已失效，请联系医生', 'clock')
  if (consult && [404, 409].includes(error.status)) {
    return notice(assistant, '本次随访已结束，请联系医生', 'info')
  }
  const message = error instanceof TypeError ? '连接失败，请稍后重试' : error.message
  const alert = root.querySelector('.error')
  if (alert) {
    alert.textContent = message
    alert.hidden = false
  } else notice(doctor, message, 'info', '<button class="btn wide" id="retry">重试</button>')
}

async function run(control, action) {
  if (control?.disabled) return
  if (control) control.disabled = true
  const alert = root.querySelector('.error')
  if (alert) alert.hidden = true
  try {
    await action()
  } catch (error) {
    failure(error)
  } finally {
    if (control) control.disabled = false
  }
}

function register(data) {
  const rebind = data.kind === 'rebind'
  const title = rebind ? '更换绑定设备' : '随访建档'
  document.title = title + ' · ' + doctor
  main(`${identity(data)}<h1>${title}</h1>
    <form id="register" autocomplete="off">
      <section class="card field-group">
        <label>姓名<input name="name" required maxlength="60" placeholder="请输入姓名"></label>
        <label>联系电话<input name="phone" required maxlength="24" type="tel" inputmode="tel" placeholder="请输入电话"></label>
        <label>院内病历号<input name="mrn" maxlength="80" placeholder="选填"></label>
      </section>
      <section class="card consent-group">
        <label><input type="checkbox" name="consent" required>
          <span>同意${esc(doctor)}核验身份并开展随访</span></label>
        <label><input type="checkbox" name="remember" checked><span>在这台设备上记住我</span></label>
      </section>${errorLine}
      <button type="submit" class="btn primary wide">提交${rebind ? '换绑' : '建档'}申请</button>
    </form>${contact(data)}`)
  const form = document.querySelector('#register')
  form.onsubmit = event => {
    event.preventDefault()
    run(form.querySelector('button'), async () => {
      const result = await request('public/invite-submit', {
        token, ...Object.fromEntries(new FormData(form)),
        consent: form.elements.consent.checked, remember: form.elements.remember.checked,
      })
      form.reset()
      waiting(result)
    })
  }
}

function waiting(data) {
  document.title = '等待医生确认'
  main(`${identity(data)}<section class="card status-panel">
    <span class="status-icon">${icon('clock', 32)}</span><h1>等待医生确认</h1>
    <p>核对码</p><strong class="pair-code">${esc(data.pair_code)}</strong>
    <button class="btn wide" id="retry">刷新确认状态</button>${errorLine}</section>${contact(data)}`)
  const retry = document.querySelector('#retry')
  // 保留前台自动领取和弱网手动重试，避免在两次刷新之间重复领取凭证。
  async function check() {
    if (!retry.isConnected) return
    if (document.visibilityState === 'visible') await run(retry, invite)
    if (retry.isConnected) claimTimer = setTimeout(check, 4000)
  }
  claimTimer = setTimeout(check, 4000)
}

async function invite() {
  const data = await request('public/invite?token=' + encodeURIComponent(token))
  if (data.state === 'pending') return register(data)
  if (data.state === 'submitted') return waiting(data)
  await request('public/invite-claim', { token })
  document.title = '绑定成功'
  main(`${identity(data)}<section class="card status-panel">
    <span class="status-icon success">${icon('check', 32)}</span><h1>绑定成功</h1>
    <p>固定咨询地址</p><a href="/consult" class="fixed-address">${esc(location.origin)}/consult</a>
    <a href="/consult" class="btn primary wide">进入咨询</a></section>${contact(data)}`)
}


const readTask = () => request('public/task?token=' + encodeURIComponent(token))
let expiresTimer
function finishTask(done) {
  clearTimeout(expiresTimer)
  document.title = done ? '资料已提交' : '随访已结束'
  main(`<section class="card status-panel"><span class="status-icon ${done ? 'success' : ''}">
    ${icon(done ? 'check' : 'clock', 32)}</span><h1>${done ? '资料已提交，您可以关闭页面了' : '本次随访已结束。如需补充，请联系医生'}</h1></section>`, 'centered')
}

async function task() {
  const t = await readTask()
  document.title = doctor + ' · 本次随访'
  const reading = ['article', 'instruction'].includes(t.kind)
  const future = t.due > t.today
  const deadline = `${Number(t.expires.slice(5, 7))}月${Number(t.expires.slice(8, 10))}日 ${t.expires.slice(11, 16)}`
  main(`${identity(t)}<h1>${esc(t.title)}</h1>
    <div class="task-info">${future ? t.due + ' 开始' : '截止 ' + deadline}</div>
    <form id="single-task" autocomplete="off">
      ${t.kind === 'monitor' ? '<div id="measurements"></div><button class="text-action" id="add-time" type="button">＋ 再填一次测量</button>' :
        t.kind === 'report' ? '' : taskBody(t)}
      ${reading ? '<label class="check-line space"><input type="checkbox" name="read" required>我已阅读</label>' : ''}
      ${t.allow_upload ? `<section class="card report-picker"><h2>上传报告</h2>
        <p>${esc(t.upload_hint)}</p><small>图片或 PDF，每份不超过 20 MB</small>
        <div id="files"></div>${picker}</section>` : ''}
      ${errorLine}<button class="btn primary wide" type="submit" ${future ? 'disabled' : ''}>提交给${esc(doctor)}</button>
    </form>${contact(t)}`, 'single')
  const form = root.querySelector('form')
  const readings = t.kind === 'monitor' && monitorForm(form, t.payload.fields)
  const button = form.querySelector('[type=submit]')
  const alert = form.querySelector('.error')
  const uploads = t.allow_upload ? attachments(body => request('public/task-upload', { token, ...body }),
    busy => { button.disabled = busy || future; alert.hidden = true }, failure) : null
  function expire() {
    const left = Date.parse(t.expires.replace(' ', 'T') + '+08:00') - Date.now()
    if (left <= 0) return finishTask(false)
    expiresTimer = setTimeout(expire, Math.min(left, 2147483647))
  }
  expire()
  clearFiles = () => {
    clearTimeout(expiresTimer)
    form.reset()
    uploads?.clear()
  }
  let uncertain = false
  const request_id = crypto.randomUUID()
  const wasSaved = async () => (await request('public/task-receipt', { token, request_id })).state === 'submitted'
  form.onsubmit = e => {
    e.preventDefault()
    if (button.disabled) return
    if (uploads && !uploads.items.size) {
      failure(new Error('请上传报告'))
      return root.querySelector('#choose-file').focus()
    }
    run(button, async () => {
      const answers = Object.fromEntries(new FormData(form))
      const files = uploads ? [...uploads.items.keys()] : []
      form.inert = true
      try {
        if (uncertain) {
          if (await wasSaved()) return finishTask(true)
          await readTask()
        }
        const file_dates = Object.fromEntries(files.map(id => [id, uploads.items.get(id).date || '']))
        await request('public/task-submit', { token, request_id, files, file_dates, answers, readings: readings ? readings() : undefined,
          read: reading && answers.read === 'on' })
        finishTask(true)
      } catch (error) {
        if (error.status) throw error
        uncertain = true
        try {
          if (await wasSaved()) return finishTask(true)
          await readTask()
          uncertain = false
        } catch (check) {
          if ([401, 410].includes(check.status)) return failure(check)
          throw new Error('连接中断，请联网后重试')
        }
        throw new Error('尚未提交，请重试')
      } finally {
        form.inert = false
      }
    })
  }
}

function progress(data) {
  const { statuses = [], replies = [], plans = [] } = data
  if (!(statuses.length || replies.length || plans.length)) return ''
  return `<section class="card progress">
    ${statuses.slice(0, 3).map(x => `<div class="receipt between"><div><b>${esc(x.title)}</b>
      <small>${x.created.slice(5, 16)}${x.report ? ' · 含报告' : ''}</small></div>
      <span class="badge good">${x.status}</span></div>`).join('')}
    ${replies.slice(0, 2).map(x => `<div><h3>${esc(doctor)}回复</h3><p>${esc(x.content)}</p><small>${x.created.slice(0, 16)} · ${esc(x.title)}</small></div>`).join('')}
    ${plans.length ? `<div><h3>随访安排</h3>${plans.map(x => `<p>${x.due}　${esc(x.content)}</p>`).join('')}</div>` : ''}
    </section>`
}

function conversation(data) {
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
    <section class="dialogue" aria-live="polite"></section>
    <footer class="ask-bar">${errorLine}
      <div id="files"></div>
      <form id="ask"><textarea aria-label="咨询问题" name="content" placeholder="输入随访问题" rows="1" maxlength="4000" required></textarea>
      <button type="submit" aria-label="发送" class="btn primary">${icon('up', 24)}</button></form>
      <div class="between ask-tools">${picker}<button class="text-action" id="handoff">提交给医生</button></div>
      <p>回答由 AI 生成。紧急情况请拨打 120。</p>
    </footer>`, 'consult')
  const form = document.querySelector('#ask')
  const project = document.querySelector('#project')
  if (project && requested) project.value = requested
  const menu = document.querySelector('#more-dialog')
  document.querySelector('#more').onclick = () => menu.showModal()
  document.querySelector('#unbind-device').onclick = () => {
    menu.close()
    unbind()
  }
  document.querySelector('#contact-doctor').onclick = () => {
    menu.close()
    confirmSheet.innerHTML = `<h2 id="handoff-title">${esc(doctor)}</h2>
      <p class="space">${esc(data.doctor_dept)} · ${esc(data.doctor_hours)}</p>
      <p class="mt8">${esc(data.doctor_contact)}</p>
      <form method="dialog" class="dialog-footer"><button class="btn">关闭</button></form>`
    confirmSheet.showModal()
  }
  const input = form.elements.content
  const send = form.querySelector('button')
  const chat = document.querySelector('.dialogue')
  const hand = document.querySelector('#handoff')
  const choose = document.querySelector('#choose-file')
  let round, uploads, lastQuestion
  function syncFiles(busy = false) {
    const attached = uploads.items.size > 0
    hand.disabled = busy || !round.eid
    hand.classList.toggle('btn', attached)
    hand.classList.toggle('primary', attached)
    send.hidden = busy || attached
  }
  function start() {
    clearFiles()
    chat.innerHTML = `<div class="chat-intro"><span class="status-icon">${icon('assistant', 32)}</span>
      <h2>有什么想问的？</h2></div>`
    input.value = lastQuestion = ''
    round = { round: crypto.randomUUID(), eid: single ? data.projects[0].eid : project.value }
    const current = round
    send.disabled = input.disabled = choose.disabled = hand.disabled = !round.eid
    root.querySelector('.error').hidden = true
    uploads = attachments(body => request('consult/upload', { ...current, ...body }),
      busy => { syncFiles(busy); root.querySelector('.error').hidden = true }, failure)
    syncFiles()
    clearFiles = uploads.clear
    const show = session => {
      if (current !== round || !chat.isConnected) return
      const info = progress(session)
      if (info) {
        chat.querySelector('.chat-intro')?.remove()
        chat.insertAdjacentHTML('afterbegin', info)
      }
    }
    if (single) show(data)
    else if (round.eid) request('consult/session?eid=' + round.eid).then(show, err => {
      if (current === round && chat.isConnected) failure(err)
    })
  }
  const exit = () => {
    if (round.eid) request('consult/exit', round).catch(() => {})
  }
  if (project) project.onchange = () => {
    exit()
    history.replaceState(null, '', '/consult')
    start()
  }
  start()
  const bubble = (text, who) => {
    const p = document.createElement('p')
    p.className = 'bubble ' + who
    p.textContent = text
    chat.append(p)
    chat.scrollTop = chat.scrollHeight
    return p
  }
  hand.onclick = () => {
    const key = crypto.randomUUID()
    const files = [...uploads.items.values()]
    confirmSheet.innerHTML = `<form class="stack" id="handoff-form">
      <h2 id="handoff-title">提交给${esc(doctor)}</h2>
      <label class="field"><span>问题内容</span><textarea required name="question" rows="4" maxlength="4000">${esc(input.value.trim() || lastQuestion)}</textarea></label>
      ${files.length ? `<div class="send-files"><h3>随附材料</h3>${files.map(x => `<div class="between">
        <label class="check-line"><input type="checkbox" name="file" value="${x.id}" checked><span>${esc(x.name)}</span></label>
        <button type="button" class="text-action" data-drop="${x.id}">移除</button></div>`).join('')}</div>` : ''}
      ${errorLine}<footer class="dialog-footer"><button type="button" class="btn" id="cancel-hand">取消</button>
      <button type="submit" class="btn primary">确认提交</button></footer></form>`
    const sheet = confirmSheet.querySelector('form')
    const cancel = sheet.querySelector('#cancel-hand')
    cancel.onclick = () => confirmSheet.close()
    const confirm = sheet.querySelector('[type=submit]')
    const save = async fn => {
      if (confirm.disabled) return
      sheet.inert = confirm.disabled = true
      confirmSheet.oncancel = event => event.preventDefault()
      try {
        await fn()
      } catch (e) {
        if ([401, 404, 409].includes(e.status)) return failure(e)
        const error = sheet.querySelector('.error')
        error.textContent = e.status ? e.message : '连接失败，请重试'
        error.hidden = false
      } finally {
        sheet.inert = confirm.disabled = false
        confirmSheet.oncancel = null
      }
    }
    for (const b of sheet.querySelectorAll('[data-drop]')) b.onclick = () => save(async () => {
      const id = Number(b.dataset.drop)
      await request('consult/upload', { ...round, delete: id })
      uploads.remove(id)
      syncFiles()
      b.parentElement.remove()
      if (!uploads.items.size) sheet.querySelector('.send-files').remove()
    })
    sheet.onsubmit = event => {
      event.preventDefault()
      const values = new FormData(sheet)
      const selected = values.getAll('file').map(Number)
      save(async () => {
        const question = values.get('question').trim()
        await request('consult/handoff', { ...round, request_id: key, confirmed: true, question, files: selected })
        for (const id of selected) uploads.remove(id)
        syncFiles()
        confirmSheet.close()
        confirmSheet.replaceChildren()
        input.value = lastQuestion = ''
        chat.querySelector('.chat-intro')?.remove()
        bubble('已提交给' + doctor + ' · 已收到', 'receipt')
      })
    }
    confirmSheet.showModal()
  }
  form.onsubmit = event => {
    event.preventDefault()
    const content = input.value.trim()
    if (!content || send.disabled || send.hidden) return
    const current = round
    run(send, async () => {
      lastQuestion = content
      input.value = ''
      if (project) project.disabled = true
      chat.querySelector('.chat-intro')?.remove()
      bubble(content, 'mine')
      const pending = bubble('正在回复…', 'reply')
      try {
        const { answer } = await request('consult/chat', { ...current, content })
        pending.textContent = answer
        chat.scrollTop = chat.scrollHeight
      } catch (error) {
        if (!pending.isConnected) return
        pending.remove()
        if (error.status === 503 || !error.status) {
          bubble('AI 暂不可用。' + data.doctor_contact + ' · ' + data.doctor_hours, 'reply')
        } else throw error
      } finally {
        if (project) project.disabled = false
      }
    })
  }
}

async function open() {
  if (taskPage) return task()
  if (!consult) return invite()
  const eid = new URLSearchParams(location.search).get('eid')
  const data = await request('consult/session' + (eid ? '?eid=' + encodeURIComponent(eid) : ''))
  if (!data.projects) return notice(assistant, data.message, 'info', unbindButton)
  conversation(data)
}

root.onclick = event => {
  const b = event.target.closest('button')
  if (b?.id === 'retry') run(b, open)
  if (b?.id === 'unbind') unbind()
}
function unbind() {
  dialog.returnValue = ''
  dialog.showModal()
}
dialog.onclose = () => {
  if (dialog.returnValue === 'unbind') run(document.querySelector('#unbind') || document.querySelector('#more'), async () => {
    await request('consult/unbind', {})
    notice(assistant, '已解除本机绑定')
  })
}
window.addEventListener('pagehide', () => main(''))
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && taskPage && root.querySelector('#single-task')) {
    readTask().catch(error => {
      if ([401, 410].includes(error.status) && root.querySelector('#single-task')) failure(error)
    })
  }
})
window.addEventListener('pageshow', event => { if (event.persisted) run(null, open) })
run(null, open)
