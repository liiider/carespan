import { $, runWorkspace, actions, button, close, confirmAction, state, esc, fmtDate, get, go, modal, patientUrl, post, route, watchCare } from './ui.js'
import { bindComposer, bubble, composer, motion, reply } from './delegations.js'
import { badge, time, chevron, displayText } from './artifact.js'
import { qrSvg } from './qr.js'

export function demoBar(compact=false) {
  const switcher = state.home.specialties?.length ? button('switch-specialty','切换科室','ws-link-btn')+' · ' : ''
  const links = `${switcher}${button('demo-mobile','手机体验','ws-link-btn')} · ${button('demo-reset','重置','ws-link-btn')}`
  return compact ? `<span>${links}</span>` : `<div class="ws-demo-card">线上体验 · 虚构数据<div>${links}</div></div>`
}
actions['switch-specialty'] = async () => {
  const specialty = state.home.specialties.find(key=>key!==state.home.specialty)
  await post('switch-specialty',{specialty})
  history.replaceState(null,'','#today')
  location.reload()
}
actions['demo-reset'] = () => confirmAction('重置演示','本次演示的提交和修改将被清除。', async () => {
  await post('demo-reset')
  await go('today', true)
}, '重置演示')

actions['demo-mobile'] = async b => {
  const { cases } = await get('today')
  if (!b.isConnected) return
  const [path, id] = route()
  const people = cases.filter(c=>['林安','周晴'].includes(c.enrollment.name))
  const links = await Promise.all(people.map(c=>post('demo-upload-link',{eid:c.eid})))
  if (!b.isConnected) return
  modal('手机体验', `<div class="invitation">
    ${people.length ? `<select aria-label="演示患者" id="demo-person">${people.map((c,i)=>
      `<option value="${i}" ${path==='case' && +id===c.eid?'selected':''}>${esc(c.enrollment.name)} · ${links[i].title}</option>`).join('')}</select>
      <div id="demo-qr"></div>` : ''}
    <details class="demo-more"><summary>换绑邀请 / 邀请建档</summary>
    <div class="ws-list">${cases.map(({enrollment:e}) =>
      button('invite-create', esc(e.name)+' · 换绑邀请','btn',`data-member="${e.member}"`)).join('')}</div>
    ${button('invite-create','邀请建档','plain')}
    <input readonly id="invite-link" aria-label="咨询链接" value="${esc(patientUrl('/consult'))}">
    ${button('invite-copy','复制咨询链接')}</details></div>`, 'small')
  const picker = $('#demo-person')
  if (!picker) return
  picker.onchange = () => {
    const path = links[picker.value].link
    const link = patientUrl(path)
    $('#demo-qr').innerHTML = `${qrSvg(link) || `<input readonly aria-label="上传链接" value="${esc(link)}">`}
      <p class="muted">扫码上传虚构图片 · 1 小时内限用一次</p>
      ${/localhost|127\.0\.0\.1/.test(link)?'<p class="muted">当前仅本机可用，手机扫码需配置公开地址。</p>':''}
      <a class="btn primary" href="${esc(state.home.patient_port ? link : path)}" target="_blank" rel="noopener">新标签页模拟手机上传 ↗</a>`
  }
  picker.onchange()
}

actions['demo-refresh'] = async b => {
  const eid = +b.dataset.eid
  b.textContent = '正在更新…'
  try {
    await runWorkspace({eid,mode:'visit_brief'},b)
    if (b.isConnected) await go('case/'+eid)
  } finally { b.textContent = '立即增量更新简报' }
}

export function todoRows(items) {
  return items.map(t => button('open-todo',esc([t.patient_name || t.name,t.title].filter(Boolean).join(' · '))+chevron,
    'ws-line',`data-id="${t.id}"`)).join('')
}

function alertLink(a) {
  const path = '#case/'+a.eid
  if (a.kind==='conflict') return path+'/compare/'+encodeURIComponent(a.refs.slice(0,2).join(','))
  if (a.kind==='blank' && a.refs?.[0]?.startsWith('E:')) return path+'/compare/'+a.refs[0]
  return path
}

function morning({cases,alerts}, count) {
  const intro = count ? `早上好，已为您整理今日 ${count} 位在管患者${alerts.length ?
    '，其中 '+alerts.length+' 项建议优先核对：' : '，目前没有需要优先核对的事项。'}` : '早上好，暂无在管患者。'
  return `<p>${intro}</p>${cases.length ? `<div class="ws-card ws-group">
    ${alerts.length ? `<h2>优先核对</h2>${alerts.map(a =>
      `<a class="ws-line" href="${alertLink(a)}">
        <span class="ws-dot ${a.kind==='conflict'?'bad':'warn'}"></span><b>${esc(a.patient_name)}</b>
        <span class="ws-grow ws-summary">${esc(displayText(a.kind==='conflict'?a.title:a.summary))}</span>${chevron}</a>`).join('')}` : ''}
    <h2>在管患者</h2>${cases.map(({eid,enrollment:e,brief}) =>
      `<a href="#case/${eid}" class="ws-line"><span class="ws-avatar">${esc(e.name[0])}</span>
        <span class="ws-grow"><b>${esc(e.name)}</b><small>${esc(e.title)}</small></span>
        ${badge(brief?.state || '未整理')}<small>${time(brief?.updated || e.started)}</small>${chevron}</a>`
    ).join('')}</div>` : ''}`
}

function notices({today,cases,alerts,todos,invites},count) {
  const rows = [[today+' 07:00','今日汇报',morning({cases,alerts},count)]]
  for (const t of todos.filter(t=>!t.resolved_at)) {
    if (state.home.demo_cloud && t.files?.length) {
      for (const f of t.files) {
        const ready = cases.find(c=>c.eid===t.eid)?.brief?.state==='已准备'
        rows.push([t.created,'收到新资料',`<section class="ws-card feed-reply">
          <p><b>${esc(t.name)}</b> · ${esc(f.name)}</p><div class="ws-row">
          <a class="ws-link-btn" href="/api/attachment/${f.id}" target="_blank" rel="noopener">看原件</a>
          ${ready ? `<a href="#case/${t.eid}">查看已更新简报 ›</a>` :
            button('demo-refresh','立即增量更新简报','ws-btn-primary',`data-eid="${t.eid}"`)}
          ${button('open-todo','查看待办','ws-link-btn',`data-id="${t.id}"`)}</div></section>`,f.id])
      }
      if (!t.question) continue
    }
    rows.push([t.created,t.question || t.title.includes('咨询')?'收到新咨询':'随访待办',
      button('open-todo',`<span class="ws-grow"><b>${esc(t.patient_name || t.name)}</b> · ${esc(t.title)}
        ${t.question ? '<p>'+esc(t.question)+'</p>' : ''}</span>${chevron}`,'ws-card ws-line',`data-id="${t.id}"`)])
  }
  for (const i of invites.filter(i=>!i.expired)) {
    rows.push([i.payload.submitted,'收到建档申请',button('invite-review',
      `<span class="ws-grow"><b>${esc(i.payload.name)}</b> · 待确认</span>${chevron}`,
      'ws-card ws-line',`data-id="${i.id}"`)])
  }
  return rows.map(([date,label,body,id])=>{
    const node = document.createElement('article')
    node.dataset.notice = ''
    node.innerHTML = `<small>随桥助手 · ${label}　${stamp(date,today)}</small>${body}`
    return {node,date,id}
  })
}

const stamp = (date,today) => date.startsWith(today) ? date.slice(11,16) : date.slice(0,16).replace('T',' ')

export async function today(current,frame,id) {
  const read = () => get('today')
  const [data,saved] = await Promise.all([read(),get('delegations')])
  if (!current()) return
  frame('today',`<header class="ws-lock ws-row feed-head"><h1>助手</h1><span id="feed-date"></span>
    ${button('invite-create','邀请建档','ws-btn')}</header>
    <section class="ws" id="ws-today" aria-label="助手会话"></section>${composer}`)
  const stream = $('#ws-today')
  const records = new Map()
  const names = new Map(data.cases.map(c=>[c.eid,c.enrollment.name]))
  for (const a of saved) {
    const node = document.createElement('article')
    node.innerHTML = (a.prompt ? bubble(a.prompt,names.get(a.eid) || '已结束入组',stamp(a.created,data.today)) : '') + reply(a)
    records.set(a.id,{node,data:a})
  }
  const updateCases = bindComposer(stream,records,current)
  let latestFile = null
  function paint(next) {
    const {cases,today} = next
    const count = new Set(cases.map(c=>c.enrollment.member)).size
    $('#feed-date').textContent = fmtDate(today,true)+' · '+count+' 位在管'
    updateCases(cases)
    const top = stream.scrollTop
    const events = notices(next,count)
    // 保留未变化的问答节点和已展开的原件，刷新只替换对应的回复。
    for (const a of next.delegations || []) {
      const record = records.get(a.id)
      if (!record || JSON.stringify(record.data) === JSON.stringify(a)) continue
      record.data = a
      if (a.state==='已失效') record.node.querySelector('.feed-question')?.remove()
      record.node.querySelector('[data-artifact-id]').outerHTML = reply(a)
    }
    for (const {node,data:a,position} of records.values()) {
      events.push({node,date:position || a.created || a.updated,id:a.id})
    }
    const morningCard = state.home.demo_cloud && events.shift()
    events.sort((a,b)=>a.date.replace('T',' ').localeCompare(b.date.replace('T',' ')) || (a.id || 0)-(b.id || 0))
    if (morningCard) events.unshift(morningCard)
    stream.querySelectorAll('[data-notice]').forEach(n=>n.remove())
    events.forEach(({node},index)=>{
      if (stream.children[index]!==node) stream.insertBefore(node,stream.children[index] || null)
    })
    const newest = Math.max(0,...events.filter(e=>e.node.hasAttribute('data-notice')).map(e=>e.id || 0))
    if (latestFile !== null && newest > latestFile) {
      if ($('#demo-qr')) close()
      stream.scrollTop = stream.scrollHeight
    } else stream.scrollTop = top
    latestFile = newest
  }
  paint(data)
  watchCare(stream,data,read,paint)
  const target = records.get(+id)?.node
  if (target) requestAnimationFrame(()=>target.scrollIntoView({behavior:motion(),block:'start'}))
}
