import { $, badge, button, empty, esc, fmtDate, get, icon, searchBox, state, watchCare, invalidateCare } from './ui.js'
import { launch } from './followup.js'
import { todoRow } from './inbox.js'
import { applications } from './invites.js'
import { kinds } from './records.js'

// 保持列表条件，方便医生从个案回到原来的筛选结果。不持久化搜索内容。
let filter = 'pending'
let search = ''
let chip = '全部'
let onDate = ''
let reminderTimer
const chips = {
  全部: () => true,
  优先: x => x.priority,
  随访: x => x.kind === 'submission',
  转交: x => x.kind === 'handoff',
  待反馈: x => x.state === '待反馈',
  需跟进: x => x.reminder,
}

// 到期或跨日没有数据库写入，主动让本页的版本失效。
function revisitAtDue(current, today, todos) {
  clearTimeout(reminderTimer)
  const localTime = x => Date.parse(x.replace(' ', 'T') + '+08:00')
  const midnight = localTime(today + 'T00:00:00') + 86400000
  const next = todos.reduce((t, x) => x.remind_at ? Math.min(t, localTime(x.remind_at)) : t, midnight)
  reminderTimer = setTimeout(() => {
    if (current()) invalidateCare()
  }, Math.max(5000, next - Date.now() + 500))
}

function planRow(x) {
  return `<div class="between plan-row"><div><b>${esc(x.name)} · ${esc(x.code)}</b>　${esc(x.program)}
    <p class="mt8">${x.due}　${esc(x.content)}</p></div>${launch(x.eid, x.id)}</div>`
}

function row(t) {
  const received = t.bucket === 'submitted'
  const overdue = t.bucket === 'overdue'
  const status = received ? badge('已提交', 'good') : overdue ? badge('已逾期', 'bad')
    : t.forwarded_at ? badge('等患者提交', 'due') : badge(t.link_expires ? '待转发' : '需生成链接', 'warn')
  const date = received ? t.submitted.slice(0, 16) : t.due || '未指定'
  return `<a class="follow-row" href="#case/${t.eid}/workbench" data-task="${t.id}">
    <span class="follow-patient"><b>${esc(t.name)}</b><small>${esc(t.mrn || t.code)}</small></span>
    <span class="follow-program">${esc(t.program)}<small>入组 #${t.eid}</small></span>
    <span class="follow-title">${esc(t.title)}<small>${esc(kinds[t.kind])}</small></span>
    <span class="follow-date">${esc(date)}<small>${received ? '提交时间' : t.bucket === 'upcoming' && t.due ? '开始填写' : '任务日期'}</small></span>
    <span class="follow-state">${status}</span>
    <span class="follow-go">查看个案 ${icon('next', 14)}</span>
  </a>`
}

export async function workbench(current, frame) {
  const read = () => get('workbench')
  const data = await read()
  if (!current()) return
  frame('workbench', `<section class="catalog workbench">
    <header class="between follow-header"><div>
      <h1>今日工作台</h1><p></p>
    </div><div class="row bench-actions">${button('consult-copy', icon('assistant', 16) + '复制咨询地址')}${launch()}</div></header>
    <div class="follow-counters" role="group" aria-label="按随访状态筛选"></div>
    <section class="card follow-list">
      <div class="follow-tools"><div class="row"><h2 id="follow-heading"></h2>
        <div class="todo-filter" role="group" aria-label="待办筛选"></div></div>
        ${searchBox('follow-search', '姓名、编号、方案、任务或状态', search)}
      </div>
      <div class="follow-history">
        <label>日期 <input type="date" aria-label="按事项日期筛选" value="${esc(onDate)}"></label>
      </div>
      <div id="follow-results"></div>
      <footer class="follow-footer"><span id="follow-count" role="status"></span></footer>
    </section>
  </section>`, 'scroll-pane')
  const paint = next => updateWorkbench(next, current)
  paint(data)
  watchCare($('.workbench'), data, read, paint)
}

function updateWorkbench({ today, tasks, upcoming, invites, todos, due_plans, counts }, current) {
  state.today = today
  const since = new Date(today)
  since.setUTCDate(since.getUTCDate() - 6)
  const cutoff = since.toISOString().slice(0, 10)
  // 有对应待办时只按处理状态归类，旧版无待办的提交仍可回看。
  const linked = new Set(todos.map(x => x.task))
  const waiting = [...tasks.filter(x => !x.submitted), ...upcoming]
  const visibleChips = Object.keys(chips).filter(k =>
    (k !== '待反馈' || counts.待反馈数) && (k !== '需跟进' || counts.应跟进数))
  if (!visibleChips.includes(chip)) chip = '全部'
  const groups = {
    pending: ['待处理', todos.filter(x => !x.resolved_at)],
    today: ['今日应发', [...due_plans, ...tasks.filter(x => x.bucket === 'today' && !x.forwarded_at)]],
    waiting: ['已发待交', waiting.filter(x => x.bucket !== 'overdue' && x.forwarded_at)],
    overdue: ['已逾期', tasks.filter(x => x.bucket === 'overdue')],
    submitted: ['近七天办结', todos.filter(x => x.resolved_at >= cutoff).sort((a,b) => b.resolved_at.localeCompare(a.resolved_at))],
    previous: ['历史提交', tasks.filter(x => x.bucket === 'submitted' && !linked.has(x.id))],
    outstanding: ['患者全部待交', waiting],
  }
  const counters = Object.entries(groups).slice(0, 4).map(([key, [label, items]]) =>
    `<button type="button" class="card follow-counter" data-filter="${key}">
      <span>${label}</span><strong>${items.length}</strong></button>`)
  $('.follow-header p').textContent = today.slice(0, 4) + '年' + fmtDate(today, true)
  $('.workbench .applications')?.remove()
  $('.follow-header').insertAdjacentHTML('afterend', applications(invites))
  $('.follow-counters').innerHTML = counters.join('')
  $('.todo-filter').innerHTML = visibleChips.map(k =>
    `<button type="button" data-chip="${k}">${k}${k === '需跟进' ? ' ' + counts.应跟进数 : k === '待反馈' ? ' ' + counts.待反馈数 : ''}</button>`).join('')
  const history = $('.follow-history')
  for (const b of history.querySelectorAll('button')) b.remove()
  history.insertAdjacentHTML('beforeend', `
    ${waiting.length ? `<button type="button" data-filter="outstanding">患者全部待交 <strong>${counts.患者待提交数}</strong></button>` : ''}
    <button type="button" data-filter="submitted">近七天办结 <strong>${groups.submitted[1].length}</strong></button>
    ${groups.previous[1].length ? `<button type="button" data-filter="previous">历史提交 ${groups.previous[1].length}</button>` : ''}`)
  const filters = document.querySelectorAll('.workbench [data-filter]')
  const buttons = document.querySelectorAll('.todo-filter button')
  const input = $('#follow-search')
  function update() {
    if (!groups.previous[1].length && filter === 'previous') filter = 'pending'
    if (!waiting.length && filter === 'outstanding') filter = 'pending'
    const [label, items] = groups[filter]
    for (const b of filters) b.setAttribute('aria-pressed', filter === b.dataset.filter)
    for (const b of buttons) b.setAttribute('aria-pressed', chip === b.dataset.chip)
    $('.todo-filter').hidden = filter !== 'pending' || !items.length
    $('#follow-heading').textContent = label
    const q = search.trim().toLowerCase()
    const results = items.filter(x => (filter !== 'pending' || chips[chip](x)) &&
      (!onDate || (x.resolved_at || x.submitted || x.due || x.created || '').slice(0, 10) === onDate) &&
      [x.name, x.mrn, x.code, x.title, x.program, x.content, x.question, x.state, x.reminder].some(v => v?.toLowerCase().includes(q)))
    $('#follow-results').innerHTML = results.map(x => x.bucket ? row(x) : x.reasons ? todoRow(x) : planRow(x)).join('') ||
      empty(q || onDate ? '无匹配结果' : '暂无' + label + '事项')
    $('#follow-count').textContent = '共 ' + results.length + ' 项'
  }
  input.oninput = () => { search = input.value; update() }
  $('.follow-history input').onchange = e => { onDate = e.target.value; update() }
  for (const b of filters) b.onclick = () => { filter = b.dataset.filter; chip = '全部'; update() }
  for (const b of buttons) b.onclick = () => { chip = b.dataset.chip; update() }
  update()
  revisitAtDue(current, today, todos)
}
