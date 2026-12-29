import { badge, button, esc, fmtDate, icon, modal, url } from './ui.js'

export const kinds = { survey: '问卷', scale: '量表', instruction: '嘱托', article: '患教', report: '报告', monitor: '监测记录' }
export const stopped = (task, enrollment) =>
  !task.submitted &&
  !!(task.terminated || task.termination_reason || (enrollment && enrollment.state !== '在管'))

export function groupRecords(data) {
  const tasks = new Map(data.tasks.map((task) => [task.id, task]))
  const groups = new Map()
  const items = []
  for (const doc of data.documents) {
    const task = tasks.get(doc.task)
    if (doc.kind === '报告' || !task?.submitted || !['survey', 'scale'].includes(task.kind)) {
      items.push({ sources: [doc] })
      continue
    }
    if (!groups.has(task.id)) {
      const group = { task, sources: [] }
      groups.set(task.id, group)
      items.push(group)
    }
    groups.get(task.id).sources.push(doc)
  }
  return items
}

export function recordList(items, doctor = false) {
  function source(doc) {
    return button(
      doctor ? 'case-doc' : 'view-record',
      `<span class="record-meta">${badge(doc.kind)}<span>${esc(doc.created.slice(0, 16))}</span>${icon('next', 14)}</span>
       <span>${esc(doc.headline)}</span>`,
      doctor ? 'case-item' : 'record-item',
      `data-id="${doc.id}"`,
    )
  }
  return items
    .map(({ task, sources }) => {
      if (!task) return source(sources[0])
      const answer = sources.find((x) => x.kind === '打卡') || sources[0]
      return `<details class="record-group">
      <summary><span class="record-meta">${badge(kinds[task.kind])}<span>${fmtDate(task.submitted)} · ${sources.length} 份来源</span>${icon('next', 14)}</span>
      <b>${esc(task.title)}</b><span class="record-answer">${esc(answer.content)}</span></summary>
      ${sources.map(source).join('')}</details>`
    })
    .join('')
}

export function showDocument(x, writable = false) {
  modal(
    x.kind + ' · ' + fmtDate(x.created),
    `<p class="muted">${esc(x.created)} 登记${x.occurred ? ' · ' + esc(x.occurred) + ' 发生' : ''}</p>
 <p class="muted mt8">${esc([x.category, x.author, x.basis, x.version && 'v' + x.version, x.superseded && '已有新版'].filter(Boolean).join(' · '))}</p>
 <div class="prose space">${esc(['随访记录','监测记录','随访阶段'].includes(x.kind) ? x.content : x.headline)}</div>
 ${writable && x.kind === '随访记录' && !x.superseded && x.category ? button('write-note', '修正记录', 'btn space', `data-eid="${x.eid}" data-previous="${x.id}"`) : ''}
 ${x.file ? `<a class="btn space" href="${url('attachment', { id: x.file })}">${icon('download')}下载原件</a>` : ''}`,
    'small',
  )
}
