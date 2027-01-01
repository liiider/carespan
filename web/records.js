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

// 原件始终由医生端鉴权的附件地址提供，预览不改写文件。
export const preview = (file, label = '查看原件') =>
  `<a target="_blank" rel="noopener" href="${url('attachment', { id: file, preview: 1 })}">${esc(label)}</a>`

export function caseSource(eid, doc, receipt) {
  if (doc) return `<a target="_blank" rel="noopener" href="#case/${eid}/document/${doc}">档案 ${doc}</a>`
  if (receipt) return `<a target="_blank" rel="noopener" href="#case/${eid}/receipt/${receipt}">回执 ${receipt}</a>`
  return '未关联依据'
}

export function recordList(items, doctor = false) {
  function source(doc) {
    const entry = button(
      doctor ? 'case-doc' : 'view-record',
      `<span class="record-meta">${badge(doc.kind)}<span>${esc(doc.created.slice(0, 16))}</span>${icon('next', 14)}</span>
       <span>${esc(doc.headline)}</span>`,
      doctor ? 'case-item' : 'record-item',
      `data-id="${doc.id}"`,
    )
    return doctor && doc.file ? `<div class="record-file">${entry}${preview(doc.file)}</div>` : entry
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

export function recordBasis(x, data) {
  if (!x.source_document) return ''
  const doc = data.documents.find(d => d.id === x.source_document && d.eid === x.eid)
  if (!doc) return ''
  return doc.file ? preview(doc.file, '查看依据原件') :
    button('source-doc', '查看依据', 'plain', `data-eid="${x.eid}" data-id="${doc.id}"`)
}

export function showDocument(x, data) {
  const writable = data?.enrollment.state === '在管'
  let basis = ''
  if (data && x.kind === '随访记录') {
    const doc = data.documents.find(d => d.id === x.source_document)
    const link = recordBasis(x, data)
    basis = `<div class="space">${link ? link + '　' + esc(doc.headline) :
      '<span class="muted">未关联依据档案</span>'}</div>`
  }
  modal(
    x.kind + ' · ' + fmtDate(x.created),
    `<p class="muted">${esc(x.created)} 登记${x.occurred ? ' · ' + esc(x.occurred) + ' 发生' : ''}</p>
 <p class="muted mt8">${esc([x.category, x.author, x.basis, x.version && 'v' + x.version, x.superseded && '已有新版'].filter(Boolean).join(' · '))}</p>
 <div class="prose space">${esc(['随访记录','监测记录','随访阶段'].includes(x.kind) ? x.content : x.headline)}</div>
 ${basis}
 ${data && x.task ? button('case-task', '查看当时任务', 'plain space', `data-eid="${x.eid}" data-id="${x.task}"`) : ''}
 ${writable && x.kind === '随访记录' && !x.superseded && x.category ? button('write-note', '修正记录', 'btn space', `data-eid="${x.eid}" data-previous="${x.id}"`) : ''}
 ${x.file ? `<div class="row space">${data ? preview(x.file) : ''}<a class="btn" href="${url('attachment', { id: x.file })}">${icon('download')}下载原件</a></div>` : ''}`,
    'small',
  )
}
