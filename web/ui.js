import { esc, cancel, watchVisible } from './common.js'
export { esc, escape, cancel, submit, foot, fileData, format } from './common.js'
import { icon } from './icons.js'
export { icon }
export const $ = (s, root = document) => root.querySelector(s)
export const $$ = (s, root = document) => Array.from(root.querySelectorAll(s))
export const state = {
  role: location.pathname.startsWith('/patient') ? 'patient' : 'doctor',
  home: null,
  today: '',
  generation: 0,
}
export const app = $('#app'),
  dialog = $('#popup')
export const mark = `<img src="/mark.svg" class="brand-mark" width="34" height="34" alt="">`
export const actions = {},
  forms = {}
export const values = (f) => Object.fromEntries(new FormData(f))
export const route = () =>
  location.hash
    .replace(/^#\/?/, '')
    .split('/')
    .map((v) => decodeURIComponent(v))
export const fmtDate = (s, week = false) => {
  if (!s) return '—'
  const date = new Date(s.slice(0, 10) + 'T12:00:00')
  return `${date.getMonth() + 1}月${date.getDate()}日${week ? ' 周' + '日一二三四五六'[date.getDay()] : ''}`
}
export function url(name, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
  if (state.home?.specialties?.length) query.set('_workspace',state.home.specialty || 'base')
  return '/api/' + state.role + '/' + name + (query.size ? '?' + query : '')
}
export function patientUrl(path) {
  const address = new URL(path, state.home?.public_url || location.origin)
  if (state.home?.patient_port) address.port = state.home.patient_port
  return address.href
}
export async function get(name, params) {
  return api(url(name, params))
}
export async function post(name, data = {}) {
  const result = await api(url(name), data)
  if (state.role === 'doctor') wakeCare()
  return result
}
export async function api(address, data) {
  const r = await fetch(
    address,
    data === undefined
      ? {}
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) },
  )
  const result = await r.json()
  if (!r.ok) {
    if (r.status === 401 && state.home) {
      state.home = null
      location.replace(location.pathname + location.search)
    }
    const e = new Error(result.error || '请求失败')
    e.status = r.status
    throw e
  }
  return result
}
export const services = { openai: 'OpenAI 官方', local: '内网服务器', custom: '自定义' }
function serviceName(ai) {
  if (state.home?.demo_cloud && ai.provider === 'openai') return 'OpenAI 兼容服务'
  if (ai.provider === 'disabled') return ai.model
  return ai.provider === 'local' ? services.local : services[ai.provider] + '服务'
}
export function modelLabel() {
  return `<span data-model-service>${serviceName(state.home.ai)}</span>`
}
export function updateModel(ai) {
  if (!state.home) return
  state.home.ai = ai
  for (const el of $$('[data-model-service]')) el.textContent = serviceName(ai)
}
window.addEventListener('focus', async () => {
  if (!$('[data-model-service]')) return
  try {
    updateModel((await api('/local-status')).ai)
  } catch {
    for (const el of $$('[data-model-service]')) el.textContent = '所选模型服务'
  }
})
export async function refresh() {
  const gen = state.generation
  const data = await get('home')
  if (gen === state.generation) {
    state.home = data
    state.today = data.today
  }
  return data
}

// 一个页面只查一次工作库版本。每个视图只重读原先有权打开的资源，
// 已离开的个案、关闭的弹窗和本次保存前发出的请求均不能回写。
const careViews = new WeakMap()
let careWatch, writes = 0
export function watchCare(root, initial, read, paint) {
  root.dataset.careView = ''
  careViews.set(root, {
    read, paint, generation: state.generation, revision: state.home.care_revision,
    snapshot: JSON.stringify(initial),
  })
  careWatch ||= watchVisible(syncCare, () => toast('暂未同步到最新随访记录，正在重试'))
}
function wakeCare() {
  writes++
  careWatch?.wake()
}
async function syncCare() {
  const nodes = $$('[data-care-view]')
  if (!nodes.length) {
    careWatch.stop()
    careWatch = null
    return
  }
  const start = writes
  const current = (node, view) => node.isConnected && view === careViews.get(node) &&
    view.generation === state.generation && start === writes && !document.hidden && !$('[data-busy]')
  const revision = await get('care-revision')
  const pending = nodes.map(node => [node, careViews.get(node)])
    .filter(([node, view]) => view && current(node, view) && view.revision !== revision)
  if (!pending.length) return
  // 同一屏的列表与详情一起替换。跨请求又有写入时，放弃这批结果，重新读取。
  const results = await Promise.all(pending.map(([, view]) => view.read()))
  if (pending.length > 1 && revision !== await get('care-revision')) {
    careWatch.wake()
    return
  }
  pending.forEach(([node, view], i) => {
    if (!current(node, view)) return
    const data = results[i]
    const snapshot = JSON.stringify(data)
    if (snapshot !== view.snapshot) view.paint(data)
    view.snapshot = snapshot
    view.revision = revision
  })
}
// 到期、跨日和会话中的确认操作也沿用同一条重读路径。
export function invalidateCare() {
  for (const root of $$('[data-care-view]')) careViews.get(root).revision = null
  wakeCare()
}
window.addEventListener('care-changed', invalidateCare)
export function go(path, replace = false) {
  if (replace) history.replaceState(null, '', '#' + path)
  else if (location.hash !== '#' + path) {
    location.hash = path
    return
  }
  return state.render()
}
export function close() {
  if (dialog.open) dialog.close()
  dialog.replaceChildren()
}
export function modal(title, body, size = '') {
  close()
  dialog.className = size
  dialog.innerHTML = `<div class="dialog-title"><h2 id="popup-title">${esc(title)}</h2><button class="plain close" type="button" data-act="close" aria-label="关闭">${icon('close')}</button></div>${body}<div role="alert" class="error" hidden></div>`
  dialog.showModal()
  dialog.scrollTop = 0
}
export function confirmAction(title, description, callback, label = '确认') {
  modal(
    title,
    `<div class="prose confirm-text">${esc(description)}</div><div class="dialog-footer">${cancel()}<button type="button" data-act="confirmed" class="btn primary">${esc(label)}</button></div>`,
    'small',
  )
  actions.confirmed = async (b) => {
    await callback()
    if (b.isConnected) close()
  }
}
let timer
export function toast(text) {
  const t = $('#toast')
  clearTimeout(timer)
  t.textContent = text
  t.hidden = false
  timer = setTimeout(() => (t.hidden = true), 3200)
}
export function fail(err) {
  const message =
    err.message === 'Failed to fetch' ? '连接失败，请重试' : err.message || '操作失败'
  const el = dialog.open ? $('.error', dialog) : $('.form-error')
  if (el) {
    el.textContent = message
    el.hidden = false
    el.scrollIntoView({ block: 'nearest' })
  } else toast(message)
}
export function button(act, label, classes = 'btn', attrs = '') {
  return `<button type="button" class="${classes}" data-act="${act}" ${attrs}>${label}</button>`
}
export function field(title, name, value = '', attrs = '', kind = 'text') {
  return `<label class="field"><span>${esc(title)}</span><input name="${name}" value="${esc(value)}" type="${kind}" ${attrs}></label>`
}
export function area(title, name, value = '', attrs = '') {
  return `<label class="field"><span>${esc(title)}</span><textarea name="${name}" ${attrs}>${esc(value)}</textarea></label>`
}
export function options(items, v) {
  return items
    .map((x) => {
      const [key, name] = Array.isArray(x) ? x : [x, x]
      return `<option value="${esc(key)}" ${String(v) === String(key) ? 'selected' : ''}>${esc(name)}</option>`
    })
    .join('')
}
export function pills(items, current, act) {
  return `<div class="pills">${items
    .map((x) => {
      const [key, label] = Array.isArray(x) ? x : [x, x]
      return button(act, esc(label), key === current ? 'pill active' : 'pill', `data-key="${esc(key)}"`)
    })
    .join('')}</div>`
}
export function empty(msg) {
  return `<p class="empty">${esc(msg)}</p>`
}
export function badge(label, cls = '') {
  return `<span class="badge ${cls}">${esc(label)}</span>`
}
export function detailHeader(back, title, backLabel = '返回') {
  return `<header class="detail-head"><a href="#${esc(back)}" class="btn back">‹ ${esc(backLabel)}</a><h1>${esc(title)}</h1></header>`
}
export function searchBox(id, placeholder, query = '') {
  return `<label class="search">${icon('search', 18)}<input id="${id}" type="search" placeholder="${esc(placeholder)}" aria-label="${esc(placeholder)}" value="${esc(query)}"></label>`
}
export function table(headers, body, cls = '') {
  return `<div class="table-wrap"><table class="${cls}"><thead><tr>${headers.map((x) => `<th>${x}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`
}
export const later =
  (fn) =>
  async (...args) => {
    try {
      await fn(...args)
    } catch (e) {
      fail(e)
    }
  }
async function busy(el, fn) {
  if (el?.disabled || el?.dataset.busy) return
  if (el) {
    el.dataset.busy = '1'
    el.setAttribute('aria-busy', 'true')
  }
  try {
    await fn()
  } finally {
    if (el) {
      el.removeAttribute('aria-busy')
      delete el.dataset.busy
    }
  }
}
actions.close = close
dialog.addEventListener('cancel', close)
document.addEventListener(
  'click',
  later(async (ev) => {
    const b = ev.target.closest('[data-act]')
    if (!b || !actions[b.dataset.act]) return
    ev.preventDefault()
    await busy(b, () => actions[b.dataset.act](b, ev))
  }),
)
document.addEventListener(
  'submit',
  later(async (ev) => {
    const f = ev.target
    ev.preventDefault()
    if (!forms[f.id]) return
    await busy(ev.submitter, () => forms[f.id](f, ev.submitter))
  }),
)
dialog.addEventListener('click', (ev) => {
  if (ev.target === dialog) {
    const b = dialog.getBoundingClientRect()
    if (ev.clientX < b.left || ev.clientX > b.right || ev.clientY < b.top || ev.clientY > b.bottom) close()
  }
})

// 已发出的委托不能因断流自动重发。
export async function runWorkspace(data, target) {
  if (!target || !window.ReadableStream || !window.TextDecoder) return post('workspace-run',data)
  const response = await fetch(url('workspace-run-stream'), {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data),
  })
  if (!response.ok) {
    if (response.status===401 && state.home) location.reload()
    const failure = await response.json().catch(()=>({}))
    throw new Error(failure.error || '暂时无法查阅资料')
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  const initial = target.textContent
  let buffer = ''
  target.classList.add('ws-progress')
  target.setAttribute('aria-live','polite')
  try {
    while (true) {
      const {done,value} = await reader.read()
      buffer += decoder.decode(value,{stream:!done})
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()
      for (const frame of frames) {
        const event = /^event: (.+)$/m.exec(frame)?.[1]
        const payload = /^data: (.+)$/m.exec(frame)?.[1]
        if (!payload) continue
        const result = JSON.parse(payload)
        if (event==='error') throw new Error(result.error)
        if (event==='done') {
          wakeCare()
          return result
        }
        if (event==='progress' && target.isConnected) {
          target.textContent = result.step
          target.scrollIntoView({block:'nearest',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'})
        }
      }
      if (done) throw new Error('连接中断，请刷新查看整理结果')
    }
  } finally {
    reader.cancel().catch(()=>{})
    target.classList.remove('ws-progress')
    target.removeAttribute('aria-live')
    target.textContent = initial
  }
}
