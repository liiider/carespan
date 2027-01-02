import {
  $, app, actions, state, esc, icon, mark, button, empty, route, go, searchBox,
} from './ui.js'
import { workbench } from './workbench.js'
import { openSettings } from './settings.js'
import { planView, editProgram } from './programs.js'
import { peopleView, caseView } from './case.js'
import { knowledgeView } from './library.js'
import { assistantView, openDrawer, disconnect } from './chat.js'
import { today, demoBar } from './today.js'
const hubTabs = [
  ['programs','随访方案'], ['metrics','指标模板'], ['personal','个人经验'], ['literature','文献资料'], ['scale','量表'], ['article','患教'],
]
function hubNav(selected) {
  const kind = route()[1]
  const active = selected === 'programs' ? selected :
    ['metrics','personal','scale','article'].includes(kind) ? kind : 'literature'
  return `<nav class="ws-tabs" aria-label="方案与知识">${hubTabs.map(([id,label]) =>
    `<a href="#${id === 'programs' ? id : 'knowledge/'+id}" ${active === id ? 'class="on" aria-current="page"' : ''}>${label}</a>`
  ).join('')}</nav>`
}
const channels = [
  ['today', 'assistant', '助手'],
  ['people', 'people', '患者'],
  ['hub', 'book', '方案与知识'],
]
let filter = 'all'
let lastSearch = ''
export function histories() {
  if (!state.home.threads.length) return ''
  const items = state.home.threads.filter((t) => filter === 'all' || (filter === 'case' ? t.eid : !t.eid))
  return `<div class="history-head"><span>历史会话</span>${button('new-general', icon('plus', 17), 'plain', 'aria-label="新建通用会话" title="新建通用会话"')}</div>
 <div class="history-filters">${[
   ['all', '全部'],
   ['common', '通用'],
   ['case', '患者'],
 ]
   .map(([key, label]) =>
     button('thread-filter', label, filter === key ? 'selected' : '', `data-value="${key}"`),
   )
   .join('')}</div>
 <div class="history-list">${items.map((t) => button('open-session', `${icon(t.eid ? 'user' : 'chat', 15)}<span>${esc(t.title)}</span>`, 'history-link', `data-id="${t.id}" data-eid="${t.eid || ''}" title="${esc(t.title)}"`)).join('') || '<p>暂无会话</p>'}</div>`
}
export function frame(selected, content, classes = '') {
  const hub = ['programs', 'knowledge'].includes(selected)
  const active = hub ? 'hub' : selected === 'workbench' ? 'today' : selected
  const nav = channels
    .map(
      ([id, i, title]) =>
        `<a href="#${id}" class="channel-btn ${active === id ? 'active' : ''}" ${active === id ? 'aria-current="page"' : ''}>${icon(i, 19)}${title}</a>`,
    )
    .join('')
  app.innerHTML = `<main class="layout">
 <aside class="sidebar" id="sidebar">
 <div class="sidebar-brand brand">${mark}随桥 <span>${state.home.legacy_qa ? '本机回归' : '医生端'}</span></div>
 <nav class="sidebar-nav" aria-label="功能频道">${nav}</nav>
 ${state.home.demo_cloud === true ? demoBar() : ""}
 <footer class="sidebar-footer">
 <button type="button" class="doctor-settings" data-act="settings" aria-haspopup="dialog">
 <span class="doctor-avatar">${icon('user', 19)}</span><span class="flex"><b data-doctor-name>${esc(state.home.doctor.doctor_name)}</b><small>${state.home.specialty?esc(state.home.doctor.doctor_dept)+' · ':''}系统设置</small></span>${icon('next', 16)}
 </button>
 ${button('logout', icon('exit'), 'plain', 'aria-label="退出登录" title="退出登录"')}</footer>
 </aside>
 ${button('menu', '', 'sidebar-shade', 'aria-label="收起菜单"')}
 <section class="work">
 <header class="compact-top">${button('menu', icon('menu', 21), 'plain', 'aria-label="打开菜单"')}<div class="brand">${mark}随桥</div>${state.home.demo_cloud === true ? demoBar(true) : state.home.legacy_qa ? "本机回归" : ""}</header>
 ${hub ? hubNav(selected) : ''}
 <div id="pane" class="${classes}">
 ${selected === 'assistant' ? '<details class="ws-threads"><summary>历史会话</summary><section class="sidebar-conv">' + histories() + '</section></details>' : ''}
 ${content}</div>
 </section></main>`
}
export function renderThreads() {
  const el = $('.sidebar-conv')
  if (el) el.innerHTML = histories()
}
actions.menu = () => $('.layout')?.classList.toggle('expanded')
actions.settings = openSettings
actions['thread-filter'] = (b) => {
  filter = b.dataset.value
  renderThreads()
}
actions['new-general'] = () => go('assistant')
actions['open-session'] = async (b) => {
  const { eid, id } = b.dataset
  b.closest('details')?.removeAttribute('open')
  if (eid) {
    $('.layout').classList.remove('expanded')
    await openDrawer(Number(eid), Number(id))
  } else await go('assistant/' + id)
}
actions['new-program'] = () => editProgram(null)
function cards() {
  const query = lastSearch.toLowerCase().trim()
  const found = state.home.programs.filter((p) =>
    [p.title, p.disease, p.code].some((v) => v.toLowerCase().includes(query)),
  )
  const list = found.filter((p) => !p.archived)
  const archived = found.filter((p) => p.archived)
  $('#program-count').textContent = list.length + ' 个方案'
  const card = (p) => `<button class="dm-program-card" data-act="program" data-id="${p.ref}" type="button">
 <div class="dm-program-head"><span class="dm-program-mark">${esc(p.disease[0])}</span><div class="dm-program-head-text"><span class="dm-program-name">${esc(p.title)}</span><span class="dm-program-disease">${esc(p.disease)} · ${esc(p.code)}</span></div><span class="card-arrow">→</span></div>
 <p class="dm-program-desc">${esc(p.description || '暂无方案说明')}</p>
 <div class="dm-program-foot"><span class="dm-program-stat"><strong>${p.active}</strong>在管</span><span class="dm-program-stat"><strong>${p.local_total}</strong>累计入组</span><span class="dm-program-version">${p.archived ? '已归档 · ' : ''}v${p.current}</span></div></button>`
  $('#program-cards').innerHTML =
    (list.length
      ? `<div class="dm-grid">${list.map(card).join('')}</div>`
      : empty(query ? '未找到匹配方案' : '暂无管理方案')) +
    (archived.length
      ? `<details class="space"><summary>已归档（${archived.length}）</summary><div class="dm-grid space">${archived.map(card).join('')}</div></details>`
      : '')
}
actions.program = (b) => go('program/' + b.dataset.id)
function programList() {
  frame(
    'programs',
    `<section class="catalog">
 <div class="catalog-head"><div><h1>随访方案</h1></div><span id="program-count"></span></div>
 <div class="toolbar">${searchBox('program-search', '搜索方案名称、病种或编号', lastSearch)}${button('new-program', icon('plus', 16) + '新建方案', 'btn primary big')}</div>
 <div id="program-cards"></div></section>`,
    'scroll-pane',
  )
  cards()
  $('#program-search').oninput = (e) => {
    lastSearch = e.target.value
    cards()
  }
}
export async function desktop([path, a, b, c], current) {
  disconnect()
  if (path === 'program') return planView(a, b, c, current, frame)
  if (path === 'people') return peopleView(a, current, frame)
  if (path === 'case') return caseView(a, b, c, current, frame)
  if (path === 'knowledge') return knowledgeView(a, b, c, current, frame)
  if (path === 'assistant') return assistantView(a, current, frame)
  if (path === 'delegations') return today(current, frame, a)
  if (path === 'hub' || path === 'programs') return programList()
  if (path === 'workbench') return workbench(current, frame)
  return today(current, frame)
}
