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

// 使用本页已授权的数据，不向其他入组取材，不保存搜索词。
export function bindHistory(root, rows, rowHTML, describe, matches, project) {
  const list = $('.history-rows', root)
  const query = $('input[type=search]', root)
  const fields = [...root.querySelectorAll('[data-field]')]
  const pages = $('.history-pages', root)
  const searchable = query ? rows.map(x => normalize(describe(x).filter(v => v != null).join(' '))) : []
  let page = 0
  const render = () => {
    const filters = Object.fromEntries(fields.map(x => [x.dataset.field, x.value]))
    const term = query && normalize(query.value)
    const data = rows.filter((x, i) => (!project?.value || x.eid === Number(project.value)) &&
      (!term || searchable[i].includes(term)) && matches(x, filters))
    const count = pages ? Math.ceil(data.length / pageSize) : 1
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
