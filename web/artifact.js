import { $, actions, button, esc, modal, table, toast } from './ui.js'

export const time = value => esc(value?.slice(0,16).replace('T',' ') || '—')
export const chevron = '<svg class="ws-chevron" aria-hidden="true" width="12" height="16" viewBox="0 0 12 16"><path d="M4 3l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
const labels = {
  已准备:'已整理', 未生成:'未整理', 机读待核对:'待核对', 留空待补填:'待补填',
  医生已核实:'已核实', 医生已订正:'已订正', 原件记载:'原件', 有新增资料:'有更新'
}
const statusPattern = new RegExp(Object.keys(labels).join('|'),'g')
export const displayText = text => (text || '').replace(statusPattern,key=>labels[key])
export function badge(status) {
  const label = displayText(status)
  const tone = ['已整理','已核实','已订正'].includes(label) ? 'good'
    : ['需要复核','待补填','待核对'].includes(label) ? 'warn'
    : ['正在更新','有更新'].includes(label) ? 'blue' : label==='冲突' ? 'bad' : ''
  return `<span class="ws-status ${tone}">${esc(label)}</span>`
}
export const sourceRef = x => x.attachment_id || x.file ? 'A:'+(x.attachment_id || x.file) : x.ref
export const dates = x => `<small class="ws-dates"><span>检查日 ${esc(x.exam_date || '—')}</span><span>报告日 ${esc(x.report_date || '—')}</span><span>收件日 ${time(x.received_at || x.created).slice(0,10)}</span></small>`
export const recordText = x => {
  const parts = [x.content,x.response,x.question,x.summary,x.body,x.stage,
    x.value != null ? (x.value+(x.unit ? ' '+x.unit : '')).trim() : '',x.evidence_text?.trim()===String(x.value).trim() ? '' : x.evidence_text]
    .map(v => typeof v === 'string' ? v.trim() : '')
    .filter(Boolean)
  return [...new Set(parts)].join('\n') || x.title
}
const compare = (eid, refs) => '#case/'+eid+'/compare/'+encodeURIComponent(refs.join(','))
function source(x,eid) {
  const label = esc(x.title || x.name || x.ref)
  if (x.attachment_id || x.file)
    return `<a class="ws-link-btn" href="${compare(eid,[sourceRef(x)])}">${label} · 第 ${x.page || 1} 页</a>`
  return `<details class="ws-source"><summary class="ws-link-btn">${label}</summary><div class="ws-text">${esc(recordText(x))}</div></details>`
}
const value = x => esc(x.value ?? '—')+' '+esc(x.unit)
export const copyButton = button('ws-copy','复制','ws-link-btn')
actions['ws-copy'] = async b => {
  const root = b.closest('[data-manuscript]')
  const text = (root.hasAttribute('data-copy') ? [root] : [...root.querySelectorAll('[data-copy]')]).map(el=>el.dataset.copy).join('\n\n')
  try {
    await navigator.clipboard.writeText(text)
    toast('已复制')
  } catch {
    modal('复制文稿',`<textarea readonly rows="10">${esc(text)}</textarea>`)
    $('dialog textarea').select()
  }
}

function block({type,title,text,items},eid,primary,detail) {
  title = displayText(title)
  text = displayText(text)
  if (type==='longitudinal_table') {
    const lines = text.split(/\r?\n/)
    const row = line => line && /\S.*\|.*\S/.test(line.trim())
    text = lines.filter((line,i) => !row(line) || !(row(lines[i-1]) || row(lines[i+1]))).join('\n').trim()
  }
  if (['检查日与收件日分别列示。','请结合原件核对。','请按页码查看原件后补填。','核对提交及待办。','核对原件与字段来源。','离线匹配，仅列出可查证的记录。','按检查日排列，请留意核实标记。'].includes(text)) text = ''
  const pair = type==='conflict' || type==='source_compare'
  const draft = type==='structured_draft'
  const refs = [...new Set(items.map(sourceRef))]
  const manuscript = [title,text,...items.map(x=>[x.exam_date,x.title,recordText(x),displayText(x.status)].filter(Boolean).join(' · '))].join('\n')
  let body
  if (type==='longitudinal_table') {
    body = table(['检查日','项目','数值与单位','状态','来源'], items.map(x=>
      `<tr><td>${esc(x.exam_date || '—')}</td><td>${esc(x.title)}</td><td>${value(x)}</td>
       <td>${badge(x.status)}</td><td>${source(x,eid)}</td></tr>`).join(''))
  } else if (pair) {
    body = `<div class="ws-comparison">${items.map(x=>{
      const date = x.exam_date || x.occurred || x.report_date || x.received_at || x.created
      const content = recordText(x)
      return `<div><div class="ws-meta">${esc(x.title)}${date?' · '+esc(date.slice(0,10)):''}
        ${x.status==='原件记载'?'':badge(x.status)}</div>
        ${content && content!==x.title?`<p>${esc(content)}</p>`:''}
        <a class="ws-link-btn" href="${compare(eid,[sourceRef(x)])}">${x.file || x.attachment_id?'查看第 '+(x.page || 1)+' 页':'查看记录'} ›</a></div>`
    }).join('')}</div>
    <a class="${primary?'ws-btn-primary':'ws-btn'}" href="${compare(eid,refs.slice(0,2))}">并排看原件</a>`
  } else if (['checklist','evidence_point','structured_draft'].includes(type)) {
    body = items.map(x=>{
      const blank = x.status==='留空待补填' || (x.candidate_value===null && x.doctor_value==null)
      return `<div class="ws-row">${badge(x.status)}${source(x,eid)}
        ${blank ? `<span class="ws-grow">${esc(x.blank_reason)}</span>
        <a class="ws-link-btn" href="${compare(eid,[x.ref])}">补填</a>`
        : draft ? `<span class="ws-text">${esc(recordText(x))}</span>` : x.value != null ? value(x) : ''}</div>`
    }).join('')
  } else return ''
  return `<article class="ws-card ws-list ${type==='conflict'?'ws-conflict':''}" data-copy="${esc(manuscript)}" ${draft && !detail?'data-manuscript':''}>
    <div class="ws-row"><h3 class="ws-grow">${esc(title)}</h3>${draft && !detail?copyButton:''}</div>
    ${text?'<div class="ws-text">'+esc(text)+'</div>':''}${body}</article>`
}

export const refreshButton = a => button('ws-update','刷新','ws-link-btn',a.state==='正在更新'?'disabled':'')
export function artifact(a,eid,detail=false) {
  if (a.state==='已失效') return badge(a.state)
  const updated = a.updated || a.covered_until
  const firstConflict = a.blocks.find(b=>b.type==='conflict')
  return `<section class="ws-list"><header class="ws-row">${badge(a.state)}
    <small class="ws-grow" title="${time(updated)}">· 更新于 ${esc(updated?.slice(11,16) || '—')}</small>
    ${detail?'':refreshButton(a)}</header>
    ${a.delta_items?.length ? `<div class="ws-row ws-delta">${a.delta_items.map(x=>
      `<a href="${compare(eid,[x.ref])}">${esc(x.change)} · ${esc(x.title)}</a>`).join('')}</div>`:''}
    ${a.answer ? `<div class="ws-text">${esc(displayText(a.answer))}</div>` : ''}
    ${a.blocks.map(b=>block(b,eid,!detail && b===firstConflict && !a.answer,detail)).join('')}</section>`
}
