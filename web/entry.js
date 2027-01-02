import { fileData, esc, watchVisible } from './common.js'
import { taskBody, picker, attachments, monitorForm } from './patient-forms.js'
import { icon } from './icons.js'
import { conversation } from './consult.js'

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
  clearFiles = () => {}
  root.inert = false
  dialog.close()
  document.querySelector('#more-dialog').close()
  confirmSheet.close()
  confirmSheet.replaceChildren()
  root.className = cls
  root.innerHTML = content
  root.removeAttribute('aria-busy')
}
const contact = data => `<footer class="contact"><span>${esc(data.doctor_contact)}</span><span>${esc(data.doctor_hours)}</span></footer>`
const identity = data => `<header class="identity"><span>${icon('user', 24)}</span>
  <div><b>${esc(data.doctor_name)}</b><small>${esc(data.doctor_dept)}</small></div></header>`

async function request(path, body, keepalive = false) {
  const response = await fetch('/api/' + path, body === undefined ? { cache: 'no-store' } : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), keepalive,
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
  if (consult && (error.status === 404 || (error.status === 409 && /已.*结束/.test(error.message)))) {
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
  if (t.due > t.today) {
    const [year, month, date] = t.due.split('-').map(Number)
    return main(`${identity(t)}<section class="card status-panel">
      <span class="status-icon">${icon('clock', 32)}</span><h1>${esc(t.title)}</h1>
      ${t.payload?.guidance ? taskBody(t)+'<p class="space">请从 '+esc(t.due)+' 起再打开链接提交。</p>' :
      `<p>这次随访还没开始。<br>请从 <b>${year}年${month}月${date}日</b> 起<br>再打开这个链接。</p>`}
      </section>${contact(t)}`, 'single')
  }
  const deadline = `${Number(t.expires.slice(5, 7))}月${Number(t.expires.slice(8, 10))}日 ${t.expires.slice(11, 16)}`
  main(`${identity(t)}<h1>${esc(t.title)}</h1>
    <div class="task-info">截止 ${deadline}${t.revision ? ' · 第 ' + t.revision + ' 版' : ''}</div>
    <form id="single-task" autocomplete="off">
      ${t.kind === 'monitor' ? '<div id="measurements"></div><button class="text-action" id="add-time" type="button">＋ 再填一次测量</button>' :
        t.kind === 'report' ? '' : taskBody(t)}
      ${reading ? '<label class="check-line space"><input type="checkbox" name="read" required>我已阅读</label>' : ''}
      ${t.allow_upload ? `<section class="card report-picker"><h2>上传报告</h2>
        <p>${esc(t.upload_hint)}</p><small>图片或 PDF，每份不超过 20 MB</small>
        <div id="files"></div>${picker}</section>` : ''}
      ${errorLine}<button class="btn primary wide" type="submit">提交给${esc(doctor)}</button>
    </form>${contact(t)}`, 'single')
  const form = root.querySelector('form')
  const readings = t.kind === 'monitor' && monitorForm(form, t.payload.fields)
  const button = form.querySelector('[type=submit]')
  const alert = form.querySelector('.error')
  const uploads = t.allow_upload ? attachments(body => request('public/task-upload', { token, ...body }),
    busy => { button.disabled = busy; alert.hidden = true }, failure) : null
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

async function demoUpload() {
  document.title = '随桥 · 补交报告'
  main(`<section class="card status-panel"><h1>补交报告</h1>
    <p>仅限虚构演示图片，请勿上传真实个人资料。图片可能交由已配置的模型识别。</p>
    <label class="btn wide demo-picker">拍照或从相册选择
      <input type="file" accept="image/*" aria-label="拍照或选择图片"></label>
    <p class="demo-filename">每次一张，最大 20 MB</p>
    <button class="btn primary wide" disabled>提交图片</button>${errorLine}</section>`, 'centered')
  const input = root.querySelector('input')
  const send = root.querySelector('button')
  input.onchange = () => {
    send.disabled = !input.files.length
    root.querySelector('.demo-filename').textContent = input.files[0]?.name || '每次一张，最大 20 MB'
  }
  send.onclick = () => run(send, async () => {
    let file = input.files[0]
    send.textContent = '正在上传…'
    try {
      if (!/\.(png|jpe?g|webp)$/i.test(file.name)) {
        const img = new Image()
        img.src = URL.createObjectURL(file)
        try {
          await img.decode()
          const canvas = document.createElement('canvas')
          canvas.width = img.naturalWidth
          canvas.height = img.naturalHeight
          canvas.getContext('2d').drawImage(img,0,0)
          const blob = await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.94))
          if (!blob) throw new Error()
          file = new File([blob],file.name+'.jpg')
        } catch {
          throw new Error('无法读取图片，请选择 PNG 或 JPEG')
        } finally { URL.revokeObjectURL(img.src) }
      }
      await request('public/demo-upload', {token:location.pathname.split('/').pop(), ...await fileData(file)})
      notice('报告已提交','电脑端助手将自动显示新资料，可以关闭此页。','check')
    } finally { send.textContent = '提交图片' }
  })
}

async function open() {
  if (location.pathname.startsWith('/demo-upload/')) return demoUpload()
  if (taskPage) return task()
  if (!consult) return invite()
  const eid = new URLSearchParams(location.search).get('eid')
  const data = await request('consult/session' + (eid ? '?eid=' + encodeURIComponent(eid) : ''))
  enter(data)
}

function enter(data) {
  if (!data.projects) {
    notice(assistant, data.message, 'info', unbindButton)
    const panel = root.querySelector('.status-panel')
    clearFiles = watchVisible(async () => {
      const next = await request('consult/session?watch=1')
      if (panel.isConnected && next.projects) enter(next)
    }, failure, 4000).stop
    return
  }
  clearFiles = conversation(data, { root, doctor, assistant, main, request, run, failure, unbind, dialog: confirmSheet, errorLine, enter })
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
