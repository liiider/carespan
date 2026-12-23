import { icon } from './icons.js'
export { icon }
export const $ = (s, root = document) => root.querySelector(s)
export const $$ = (s, root = document) => Array.from(root.querySelectorAll(s))
export const escape = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )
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
export const esc = escape
export const fmtDate = (s, week = false) => {
  if (!s) return '—'
  const date = new Date(s.slice(0, 10) + 'T12:00:00')
  return `${date.getMonth() + 1}月${date.getDate()}日${week ? ' 周' + '日一二三四五六'[date.getDay()] : ''}`
}
export function url(name, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
  return '/api/' + state.role + '/' + name + (query.size ? '?' + query : '')
}
export async function get(name, params) {
  return api(url(name, params))
}
export async function post(name, data = {}) {
  return api(url(name), data)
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
export function cancel(label = '取消') {
  return `<button type="button" data-act="close" class="btn">${label}</button>`
}
export function submit(label = '保存') {
  return `<button type="submit" class="btn primary">${label}</button>`
}
export function foot(label = '保存') {
  return `<footer class="dialog-footer">${cancel()}${submit(label)}</footer>`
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
    err.message === 'Failed to fetch' ? '无法连接本机服务，请检查服务是否启动。' : err.message || '操作失败'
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
export async function fileData(file) {
  if (!file?.size) throw new Error('请选择非空文件')
  if (file.size > 20 * 1024 * 1024) throw new Error('请选择 20 MB 以内的文件')
  const data = await new Promise((ok, bad) => {
    const r = new FileReader()
    r.onload = () => ok(r.result.split(',')[1])
    r.onerror = () => bad(new Error('读取失败'))
    r.readAsDataURL(file)
  })
  return { name: file.name, data }
}
export function format(body) {
  return esc(body)
    .replace(/\*\*([^\n*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/^#{1,5} (.+)$/gm, '<strong class="md-title">$1</strong>')
    .replace(/^[*-] /gm, '• ')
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
