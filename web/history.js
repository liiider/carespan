import { $, esc, options } from './ui.js'

const pageSize = 20
const normalize = text => text.normalize('NFKC').toLowerCase().replace(/\s+/g, '')

export function historyFilter(key, label, values, all) {
  return `<select data-field="${key}" aria-label="${esc(label)}">${options([['', all], ...values], '')}</select>`
}

export function historyControls(placeholder, label, filters) {
  return `<div class="history-controls">
    <input type="search" placeholder="${esc(placeholder)}" aria-label="${esc(label)}" autocomplete="off">
    ${filters}
    </div><div class="history-pages" role="group" aria-label="翻页">
      <span role="status"></span>
      <button type="button" class="btn small" data-page="-1">上一页</button>
      <button type="button" class="btn small" data-page="1">下一页</button>
    </div>`
}

// 仅同一入组的原位更新沿用当前筛选。离开页面后不保存搜索词。
const selections = new WeakMap()
export function carryHistory(from, to) {
  if (to && selections.has(from)) selections.set(to, selections.get(from))
}

export function bindHistory(root, rows, rowHTML, describe, matches, project) {
  const list = $('.history-rows', root)
  const query = $('input[type=search]', root)
  const fields = [...root.querySelectorAll('[data-field]')]
  const pages = $('.history-pages', root)
  const searchable = query ? rows.map(x => normalize(describe(x).filter(v => v != null).join(' '))) : []
  const previous = selections.get(root)
  if (query && previous) {
    query.value = previous.query
    for (const select of fields) {
      const value = previous.filters[select.dataset.field]
      if (Array.from(select.options).some(o => o.value === value)) select.value = value
    }
  }
  let page = previous?.page || 0
  const render = () => {
    const filters = Object.fromEntries(fields.map(x => [x.dataset.field, x.value]))
    const term = query && normalize(query.value)
    const data = rows.filter((x, i) => (!project?.value || x.eid === Number(project.value)) &&
      (!term || searchable[i].includes(term)) && matches(x, filters))
    const count = pages ? Math.ceil(data.length / pageSize) : 1
    page = Math.min(page, Math.max(0, count - 1))
    if (query) selections.set(root, { page, query: query.value, filters })
    const visible = pages ? data.slice(page * pageSize, (page + 1) * pageSize) : data
    list.innerHTML = visible.map(rowHTML).join('')
    $('.history-none', root).hidden = !!data.length
    if (!pages) return
    $('[role=status]', pages).textContent = count > 1 ?
      `第 ${page + 1} / ${count} 页 · 共 ${data.length} 条` : `共 ${data.length} 条`
    for (const button of pages.querySelectorAll('button')) {
      button.hidden = count <= 1
      button.disabled = page + Number(button.dataset.page) < 0 || page + Number(button.dataset.page) >= count
    }
  }
  const reset = () => { page = 0; render() }
  if (project) project.onchange = reset
  if (query) query.oninput = reset
  for (const field of fields) field.onchange = reset
  for (const button of pages?.querySelectorAll('button') || []) {
    button.onclick = () => { page += Number(button.dataset.page); render() }
  }
  render()
}
