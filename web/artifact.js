import { $, actions, button, esc, get, modal, table, toast } from './ui.js'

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
  const text = b.dataset.message ?? (root.hasAttribute('data-copy') ? [root] : [...root.querySelectorAll('[data-copy]')]).map(el=>el.dataset.copy).join('\n\n')
  try {
    await navigator.clipboard.writeText(text)
    toast('已复制')
  } catch {
    modal('复制文稿',`<textarea readonly rows="10">${esc(text)}</textarea>`)
    $('dialog textarea').select()
  }
}

export function reference(m) {
  const {ref_low:l,ref_high:h,ref_text:t} = m
  const range = l!=null && h!=null ? l+'–'+h : l!=null ? '≥'+l : h!=null ? '≤'+h : ''
  return [...new Set([range,t].filter(Boolean))].join(' · ')
}
const flag = x => ({H:'偏高',L:'偏低','↑':'偏高','↓':'偏低'})[x.abnormal_flag] || ''

export function renderTrendChart(group) {
  const {points,ref_low:low,ref_high:high} = group
  if (group.comparable===false) return '<div class="ws-note">'+esc(group.comparability_note)+'</div>'
  if (!group.chart_ready || points.length<2) return ''
  const numbers = points.map(p=>p.normalized_value)
  const bounds = [...numbers,low,high].filter(Number.isFinite)
  const min = Math.min(...bounds), max = Math.max(...bounds)
  const y = n => max===min ? 78 : 116-76*(n-min)/(max-min)
  const x = i => (i+.5)*100/points.length+'%'
  const band = low!=null || high!=null
  const top = high==null ? 26 : y(high), bottom = low==null ? 126 : y(low)
  const line = (at,attrs) => `<line x2="100%" y1="${at}" y2="${at}" ${attrs}/>`
  return `<div class="ws-plot"><svg width="100%" height="148" style="min-width:${points.length*92}px" role="img" aria-label="${esc(group.label)}趋势，按检查日顺序排列">
    <text y="13">${esc(group.canonical_unit)}</text>
    ${band?`<text x="100%" y="13" text-anchor="end" fill="#28764a">参考区间</text>
      <rect y="${top}" width="100%" height="${bottom-top}" fill="#34c759" fill-opacity=".09"/>
      ${[low,high].filter(Number.isFinite).map(n=>line(y(n),'stroke="#83bf96" stroke-dasharray="4 4"')).join('')}`:''}
    ${line(126,'stroke="currentColor" opacity=".25"')}
    <line y1="26" y2="126" stroke="currentColor" opacity=".25"/>
    ${numbers.slice(1).map((n,i)=>`<line x1="${x(i)}" y1="${y(numbers[i])}" x2="${x(i+1)}" y2="${y(n)}" stroke="#0071e3" stroke-width="2"/>`).join('')}
    ${points.map((p,i)=>{
      const color = flag(p)?'#d93829':'#0071e3', cy=y(numbers[i])
      return `<circle cx="${x(i)}" cy="${cy}" r="4" stroke="${color}" stroke-width="2" fill="${p.status==='机读待核对'?'white':color}"/>
        <text x="${x(i)}" y="${cy-10}" text-anchor="middle" class="ws-number">${numbers[i]}</text>
        <text x="${x(i)}" y="143" text-anchor="middle">${esc(p.exam_date)}</text>`
    }).join('')}</svg></div>`
}

function quick(x,eid) {
  if (!x.ref?.startsWith('E:')) return ''
  const attrs = `data-eid="${eid}" data-id="${x.id}" data-unit="${esc(x.unit)}"`
  if (x.status==='机读待核对') return button('ws-confirm','核实','ws-link-btn',attrs+` data-value="${esc(x.value)}"`)
  if (x.status==='留空待补填') return button('ws-fill','快捷补填','ws-link-btn',
    attrs+` data-title="${esc(x.field_label || x.title)}" data-key="${esc(x.field_key)}" data-reason="${esc(x.blank_reason)}"`)
  return ''
}

export function seriesCards(groups,eid) {
  return groups.map(g=>`<section class="ws-series ws-list">
    <div class="ws-row"><h3>${esc(g.label)}</h3><small class="ws-grow">${esc([g.specimen,reference(g) && '参考 '+reference(g)+' '+g.canonical_unit].filter(Boolean).join(' · '))}</small>
      ${badge(g.comparable===false?'不可比':g.trend_summary)}</div>
    ${renderTrendChart(g)}
    ${table(['检查日','原值与单位','标记','状态','来源'],g.points.map(p=>{
      const converted = p.normalized_value!=null && p.unit!==p.normalized_unit
      return `<tr><td>${esc(p.exam_date || '—')}</td><td>${value(p)}${converted?'（'+esc(p.normalized_value)+' '+esc(p.normalized_unit)+'）':''}</td>
        <td class="ws-flag">${flag(p)}</td><td>${badge(p.status)} ${quick(p,eid)}</td><td>${source(p,eid)}</td></tr>`
    }).join(''))}</section>`).join('')
}

function draftColumns(notes,message) {
  return `<div class="ws-draft">
    <section><div class="ws-row"><b>医生核对</b><small>仅医生可见</small></div><div class="ws-text">${esc(notes || '—')}</div></section>
    <section><div class="ws-row"><b class="ws-grow">拟发患者</b>${message?button('ws-copy','复制消息','ws-link-btn','data-message="'+esc(message)+'"'):''}</div>
      <div class="ws-text">${esc(message || '—')}</div></section></div>`
}

function block({type,title,text,items,groups,doctor_notes,patient_message,profile,matrices},eid,primary,detail) {
  if (type==='clinical_profile') return profileCard(profile,eid)
  if (type==='clinical_matrix') return matrices.map(m=>matrixCard(m,eid)).join('')
  if (type==='decision_options') return `<article class="ws-card ws-list"><h3>${esc(title)}</h3>
    <ol type="A">${text.split(/\n/).filter(Boolean).map(line=>'<li>'+esc(line)+'</li>').join('')}</ol>
    ${items.map(x=>source(x,eid)).join('')}</article>`
  title = displayText(title)
  text = displayText(text)
  if (type==='longitudinal_table' && !groups?.length) {
    const lines = text.split(/\r?\n/)
    const row = line => line && /\S.*\|.*\S/.test(line.trim())
    text = lines.filter((line,i) => !row(line) || !(row(lines[i-1]) || row(lines[i+1]))).join('\n').trim()
  }
  if (['检查日与收件日分别列示。','请结合原件核对。','请按页码查看原件后补填。','核对提交及待办。','核对原件与字段来源。','离线匹配，仅列出可查证的记录。','按检查日排列，请留意核实标记。'].includes(text)) text = ''
  const pair = type==='conflict' || type==='source_compare'
  const draft = type==='structured_draft'
  const refs = [...new Set(items.map(sourceRef))]
  const split = draft && (doctor_notes || patient_message)
  const manuscript = [title,text,...(split?[doctor_notes,patient_message]:[]),...items.map(x=>[x.exam_date,x.title,recordText(x),displayText(x.status)].filter(Boolean).join(' · '))].join('\n')
  let body
  if (type==='longitudinal_table') {
    if (groups?.length) text = ''
    body = groups?.length ? seriesCards(groups,eid) : table(['检查日','项目','数值与单位','状态','来源'], items.map(x=>
      `<tr><td>${esc(x.exam_date || '—')}</td><td>${esc(x.title)}</td><td>${value(x)}</td>
       <td>${badge(x.status)} ${quick(x,eid)}</td><td>${source(x,eid)}</td></tr>`).join(''))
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
        <a class="ws-link-btn" href="${compare(eid,[x.ref])}">查看原件</a> ${quick(x,eid)}`
        : draft ? `<span class="ws-text">${esc(recordText(x))}</span>` : x.value != null ? value(x) : ''}</div>`
    }).join('')
    if (split) body = draftColumns(doctor_notes,patient_message)+body
  } else return ''
  return `<article class="ws-card ws-list ${type==='conflict'?'ws-conflict':''}" data-copy="${esc(manuscript)}" ${draft && !detail?'data-manuscript':''}>
    <div class="ws-row"><h3 class="ws-grow">${esc(title)}</h3>${draft && !detail && !split?copyButton:''}</div>
    ${text?'<div class="ws-text">'+esc(text)+'</div>':''}${body}</article>`
}

export const refreshButton = a => button('ws-update','刷新','ws-link-btn',a.state==='正在更新'?'disabled':'')
export function artifact(a,eid,detail=false) {
  if (a.state==='已失效') return badge(a.state)
  if (a.output==='mdt_sheet') return mdtSheet(a,eid)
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

function evidence(eid,ref,label) {
  return ref ? `<a href="${compare(eid,[ref])}" class="clinical-source" title="查看原件">${esc(label)}</a>` : esc(label)
}

function profileCard(p,eid) {
  return `<article class="ws-card clinical"><div class="ws-row">
    <h2 class="ws-grow">${evidence(eid,p.source_ref,p.diagnosis)}</h2>
    <small>${esc([p.sex,p.age!=null?p.age+' 岁':'',p.stage].filter(Boolean).join(' · '))}</small></div>
    ${p.rows.length?`<div class="clinical-fields">${p.rows.map(x=>`<div><small>${esc(x.label)}</small>
      ${evidence(eid,x.source_ref,[x.value,x.unit].filter(Boolean).join(' '))}
      ${x.status==='机读待核对'?badge(x.status):''}</div>`).join('')}</div>`:''}</article>`
}

function matrixCard(m,eid) {
  const headers = m.dates ? ['项目',...m.dates] : Object.values(m.columns)
  const body = m.rows.map(row=>m.dates ?
    `<tr><th scope="row">${esc(row.label)}</th>${m.dates.map(date=>`<td>${row.cells[date]?.map(x=>
      evidence(eid,x.source_ref,[x.value || '待补填',x.unit].filter(Boolean).join(' '))+
      (x.status==='机读待核对'?badge(x.status):'')).join('<br>') || '—'}</td>`).join('')}</tr>` :
    `<tr>${Object.keys(m.columns).map(k=>`<td class="${k==='change' && row[k]?'clinical-change':''}">${k==='source_ref'?
      evidence(eid,row[k],'原件'):esc(row[k] || '—')}</td>`).join('')}</tr>`).join('')
  return `<article class="ws-card clinical"><h3>${esc(m.title)}</h3>
    ${m.entity_key?`<p>${esc(m.entity_key)} · ${esc(m.label)}</p>`:''}
    ${table(headers.map(x=>esc(x)),body,'clinical-table')}</article>`
}

export function clinicalCards(data,eid) {
  const conflicts = data.checks.filter(x=>x.type==='conflict')
  const review = conflicts.length ? `<article class="ws-card clinical"><h3>临床交叉核对</h3>
    ${conflicts.map(x=>`<div class="clinical-line"><strong class="clinical-alert">${esc(x.title)}</strong>
    <span class="ws-grow">${esc(x.text)}</span>${evidence(eid,x.refs.join(','),'并排核对')}</div>`).join('')}</article>` : ''
  const meds = data.medications.filter(x=>x.field_key==='drug')
  const list = (title,lines)=>lines.length?`<article class="ws-card clinical"><h3>${esc(title)}</h3>${lines.join('')}</article>`:''
  return profileCard(data.profile,eid)+review+data.lesions.map(m=>matrixCard(m,eid)).join('')+
    (data.joint_matrix?matrixCard(data.joint_matrix,eid):'')+
    list(data.medication_title,meds.map(x=>`<div class="clinical-line">${time(x.clinical_date)} ${evidence(eid,x.source_ref,x.value)}</div>`))+
    list('准备度清单',data.readiness.map(x=>`<div class="clinical-line ${x.pending?'clinical-alert':''}">
      <span class="ws-grow">${esc(x.title)}</span>${evidence(eid,x.refs[0],x.text)}</div>`))
}

function mdtSheet(a,eid) {
  const refs = keys => keys.map(key=>evidence(eid,key,'['+key+']')).join(' ')
  const section = (block,i) => {
    let body
    if (block.type==='decision_options') {
      body = `<table><thead><tr><th>讨论方向</th><th>病例依据</th><th>风险与局限</th><th>待确认事项</th></tr></thead>
        <tbody>${block.options.map(o=>`<tr class="mdt-option"><th scope="row">${esc(o.option)}　${esc(o.title)}</th>
          <td>${esc(o.evidence)} ${refs(o.basis)}</td><td>${esc(o.risks)}</td><td>${esc(o.pending)}</td>
        </tr>`).join('')}</tbody></table>`
    } else if (block.type==='final_decision') {
      body = '<p>最终决定　________________________________________________</p><p>医生签名　____________________　　日期　________________</p>'
    } else {
      body = block.items.map(x=>`<p>${esc(x.text)} ${refs(x.refs)}</p>`).join('') || '<p>暂无记录</p>'
    }
    return `<section><h3>${i+1}　${esc(block.title)}</h3>${body}</section>`
  }
  return `<article class="mdt-sheet"><header><h2>${esc(a.title)}</h2>
    <p>整理时间　${time(a.created)}　　 讨论日期　________________</p></header>
    ${a.blocks.map(section).join('')}
    <footer>来源索引　${a.citations.map(({ref,title})=>'['+esc(ref)+'] '+esc(title)).join('　')}</footer></article>`
}

export function showMdt(a) {
  if (a.state==='已失效') return toast('该讨论单已失效')
  modal('病例讨论 · 仅医生可见',`<div class="mdt-tools ws-row">
    <small class="ws-grow">${a.state==='已准备'?'已留档':esc(a.state)+' · 显示留档版本'}</small>
    ${button('mdt-copy','复制文稿','ws-link-btn')}${button('mdt-print','打印 / 存 PDF','ws-btn-primary')}
    </div>${artifact(a,a.eid,true)}`,'large mdt-dialog')
}

actions['mdt-open'] = async b => {
  const a = await get('artifact',{id:b.dataset.id})
  if (b.isConnected) showMdt(a)
}
actions['mdt-print'] = () => window.print()
actions['mdt-copy'] = async b => {
  const sheet = $('dialog .mdt-sheet')
  try {
    await navigator.clipboard.writeText(sheet.innerText)
    b.textContent = '已复制'
  } catch {
    window.getSelection().selectAllChildren(sheet)
    b.textContent = '已选中，请复制'
  }
}
// 原生 dialog 位于顶层，打印时移出滚动容器，允许跨页。
window.addEventListener('beforeprint',()=>{
  const sheet = $('dialog[open] .mdt-sheet')
  $('#mdt-print')?.remove()
  if (sheet) {
    const paper = sheet.cloneNode(true)
    paper.id = 'mdt-print'
    document.body.append(paper)
  }
})
window.addEventListener('afterprint',()=>$('#mdt-print')?.remove())
