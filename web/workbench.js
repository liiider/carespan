import { $, badge, button, empty, esc, fmtDate, get, icon, searchBox } from './ui.js'
import { launch } from './followup.js'
import { todoRow } from './inbox.js'
import { applications } from './invites.js'
import { kinds } from './records.js'

// 保持列表条件，方便医生从个案回到原来的筛选结果。不持久化搜索内容。
let filter = 'pending'
let search = ''
let chip = '全部'
const chips = {
  全部: () => true,
  优先: x => x.priority,
  随访: x => x.kind === 'submission',
  转交: x => x.kind === 'handoff',
}

function planRow(x) {
  return `<div class="between plan-row"><div><b>${esc(x.name)} · ${esc(x.code)}</b>　${esc(x.program)}
    <p class="mt8">${x.due}　${esc(x.content)}</p></div>${launch(x.eid, x.id)}</div>`
}

function row(t) {
  const received = t.bucket === 'submitted'
  const overdue = t.bucket === 'overdue'
  const status = received ? badge('已提交', 'good') : overdue ? badge('已逾期', 'bad') : badge('今日待交', 'due')
  const date = received ? t.submitted.slice(0, 16) : t.due
  return `<a class="follow-row" href="#case/${t.eid}/workbench" data-task="${t.id}">
    <span class="follow-patient"><b>${esc(t.name)}</b><small>${esc(t.mrn || t.code)}</small></span>
    <span class="follow-program">${esc(t.program)}<small>入组 #${t.eid}</small></span>
    <span class="follow-title">${esc(t.title)}<small>${esc(kinds[t.kind])}</small></span>
    <span class="follow-date">${esc(date)}<small>${received ? '提交时间' : '任务日期'}</small></span>
    <span class="follow-state">${status}</span>
    <span class="follow-go">查看个案 ${icon('next', 14)}</span>
  </a>`
}

export async function workbench(current, frame) {
  const { today, tasks, invites, todos, due_plans } = await get('workbench')
  if (!current()) return
  const since = new Date(today)
  since.setUTCDate(since.getUTCDate() - 6)
  const cutoff = since.toISOString().slice(0, 10)
  // 有对应待办时只按处理状态归类，旧版无待办的提交仍可回看。
  const linked = new Set(todos.map(x => x.task))
  const groups = {
    pending: ['待处理', todos.filter(x => !x.resolved_at)],
    today: ['今日应发', [...due_plans, ...tasks.filter(x => x.bucket === 'today')]],
    overdue: ['已逾期', tasks.filter(x => x.bucket === 'overdue')],
    submitted: ['已办结', [
      ...todos.filter(x => x.resolved_at >= cutoff),
      ...tasks.filter(x => x.bucket === 'submitted' && !linked.has(x.id)),
    ].sort((a, b) => (b.resolved_at || b.submitted).localeCompare(a.resolved_at || a.submitted))],
  }
  const counters = Object.entries(groups).map(([key, [label, items]]) =>
    `<button type="button" class="card follow-counter" data-filter="${key}">
      <span>${label}</span><strong>${items.length}</strong></button>`)
  frame('workbench', `<section class="catalog workbench">
    <header class="between follow-header"><div>
      <h1>今日工作台</h1><p>${today.slice(0, 4)}年${fmtDate(today, true)}</p>
    </div><div class="row bench-actions">${button('consult-copy', icon('assistant', 16) + '复制咨询地址')}${launch()}</div></header>
    ${applications(invites)}
    <div class="follow-counters" role="group" aria-label="按随访状态筛选">${counters.join('')}</div>
    <section class="card follow-list">
      <div class="follow-tools"><div class="row"><h2 id="follow-heading"></h2>
        <div class="todo-filter" role="group" aria-label="待办筛选">${Object.keys(chips).map(k =>
          `<button type="button" data-chip="${k}">${k}</button>`).join('')}</div></div>
        ${searchBox('follow-search', '姓名、编号、方案或任务', search)}
      </div>
      <div id="follow-results"></div>
      <footer class="follow-footer"><span id="follow-count" role="status"></span></footer>
    </section>
  </section>`, 'scroll-pane')

  $('.workbench').addEventListener('todo-read', ({ detail }) => {
    const item = todos.find(x => x.id === detail.id)
    if (item) item.read_at = detail.read_at
    update()
  })
  const filters = document.querySelectorAll('.workbench [data-filter]')
  const buttons = document.querySelectorAll('.todo-filter button')
  const input = $('#follow-search')
  function update() {
    const [label, items] = groups[filter]
    for (const b of filters) b.setAttribute('aria-pressed', filter === b.dataset.filter)
    for (const b of buttons) b.setAttribute('aria-pressed', chip === b.dataset.chip)
    $('.todo-filter').hidden = filter !== 'pending' || !items.length
    $('#follow-heading').textContent = label
    const q = search.trim().toLowerCase()
    const results = items.filter(x => (filter !== 'pending' || chips[chip](x)) &&
      [x.name, x.mrn, x.code, x.title, x.program, x.content, x.question].some(v => v?.toLowerCase().includes(q)))
    $('#follow-results').innerHTML = results.map(x => x.bucket ? row(x) : x.reasons ? todoRow(x) : planRow(x)).join('') ||
      empty(q ? '无匹配结果' : '暂无' + label + '事项')
    $('#follow-count').textContent = '共 ' + results.length + ' 项'
  }
  input.oninput = () => { search = input.value; update() }
  for (const b of filters) b.onclick = () => { filter = b.dataset.filter; chip = '全部'; update() }
  for (const b of buttons) b.onclick = () => { chip = b.dataset.chip; update() }
  update()
}
