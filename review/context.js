'use strict'
const el = id => document.getElementById(id)
const {summary, cases, stages, controls, details} = JSON.parse(el('data').textContent)
const byRef = new Map(cases.map(c => [c.ref, c]))
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
})[c])
const json = value => escapeHTML(JSON.stringify(value, null, 2))
const tally = x => `${x.passed}<em> / ${x.total}</em>`
const role = key => key.startsWith('D') ? '医生个案助手' : '患者咨询'
const group = [['P', '患者咨询'], ['D', '医生个案助手'], ['Q', '12 月 21 日的患者咨询']]
const toolChain = items => items.map(t => `<code class="${t.error ? 'miss' : ''}" title="${escapeHTML(t.state)}">${escapeHTML(t.name)}${t.error ? ' · 失败' : ''}</code>`).join(' <span class="arrow">→</span> ')
const steps = a => toolChain(a.map(name => ({name})))
const mark = (ok, text) => `<span class="tag ${ok ? 'hit' : 'miss'}">${ok ? '✓' : '×'} ${escapeHTML(text)}</span>`
const fold = (text, body, cls = '') => `<details class="${cls}"><summary>${escapeHTML(text)}</summary>${body}</details>`
const codeText = x => `<pre>${typeof x === 'string' ? escapeHTML(x) : json(x)}</pre>`
let version = 'new'
let round = 0
let key = 'D5'
el('score').innerHTML = `<div><small>调整前</small><b>${tally(summary.before)}</b></div><div class="now"><small>调整后</small><b>${tally(summary.after)}</b></div><a href="#limits">${summary.sources} 题 × ${summary.rounds} 轮　·　样例核对口径 ↘</a>`

function showNav() {
  el('nav').innerHTML = group.map(([letter, title]) => {
    const list = cases.filter(c => c.ref.startsWith(letter))
    return `<div class="group"><h3>${title} <span>${list.length}</span></h3>${list.map(c =>
      `<a href="#${c.ref}" aria-current="${c.ref === key ? 'true' : 'false'}"><small>${c.ref}</small><span>${escapeHTML(c.title)}</span></a>`).join('')}</div>`
  }).join('')
  const nav = el('nav')
  const active = nav.querySelector('[aria-current=true]')
  if (nav.scrollWidth > nav.clientWidth) nav.scrollLeft = active.offsetLeft - 10
}

function referenceDetails(c) {
  const n = c.network
  if (!n) {
    return `<p>12 月 21 日在患者端记录的原答。没有本轮的工具事件观测。</p><a href="../reference-20261221/case/patient-${c.ref.slice(1)}.json">打开归档问答 ↗</a>`
  }
  const post = n.post[0]
  return `<h4>REA 请求观察</h4>
    <p>${post ? `${escapeHTML(post.method)} · ${escapeHTML(post.http_status)} · ${escapeHTML(post.format)}<br>消息字段　${escapeHTML(post.request_fields.join('、'))}` : '未覆盖发送时刻，无法核实这次 POST 的字段。'}</p>
    <div class="links"><a href="source/${c.ref}-rea.json">REA 观察记录 ↗</a><a href="source/${c.ref}.json">可见原答与事件 ↗</a></div>
    <h4>独立记录的流式事件数量</h4>${codeText(n.events)}
    <p>仅凭前端事件，无法判定服务器最终发给大模型的内容。</p>`
}

function display() {
  const c = byRef.get(key)
  const series = c[version]
  if (!series[round]) round = 0
  const r = series[round]
  const ok = Object.values(r.checks).every(Boolean)
  const status = series.filter(v => Object.values(v.checks).every(Boolean)).length
  const attrs = [r.model, r.prompt && `本轮生成输入 ${r.prompt} tokens`, r.ms && `生成 ${r.ms} ms`].filter(Boolean)
  const localSource = `${r.selector ? `<p>模型选取</p><div class="chain">${steps(r.selected) || '未选取'}</div>${fold('选取工具时发送的请求', codeText(r.selector))}` : ''}
    <h4>回答时发送的资料和问题</h4>${codeText(r.context)}
    ${fold(`作为独立消息带入的历史（${r.history.length} 条）`, r.history.length ? codeText(r.history) : '<p>本次未带入独立历史消息。指代也可在查资料前先解析。</p>')}
    ${fold('本地应用的回答指令', codeText(r.system))}
    ${r.anchors ? `<h4>服务端补充的出处</h4>${codeText(r.anchors)}` : ''}
    <p class="metadata">${attrs.map(escapeHTML).join(' · ')}</p>`
  el('current').innerHTML = `<div class="question"><div class="ref">${key}　/　${role(key)}　·　${escapeHTML(c.title)}</div><h3>${escapeHTML(c.question)}</h3>
    <p>${escapeHTML(c.note)}</p></div>
    <div class="strip"><div class="tags">${Object.entries(r.checks).map(([l,v]) => mark(v,l)).join('')}</div>
    <div class="rounds" aria-label="选择模型运行轮次"><span>第</span>${series.map((v,i) =>
      `<button data-round="${i}" aria-label="第 ${i+1} 轮" aria-pressed="${round === i}">${i+1}</button>`).join('')}<span>轮</span></div></div>
    <div class="duo">
      <article><div class="cardhead"><h3>原版回答</h3><small>留存原文 · 已脱敏</small></div>
        <div class="reply">${escapeHTML(c.answer)}</div></article>
      <article><div class="cardhead"><h3>本地回答 <small>${version === 'new' ? '改动后' : '改动前'}</small></h3><small class="${ok ? 'pass' : 'warn'}">${status} / ${series.length} 轮符合</small></div>
        <div class="reply">${escapeHTML(r.answer)}</div></article>
    </div>
    <div class="duo routes">
      <article><h4>原版可见调用</h4><div class="chain">${toolChain(c.tools) || (c.network ? '本次只见文本流，后台取材方式未知。' : '仅保留归档原答。')}</div>
        ${fold('查看请求字段和证据', referenceDetails(c),'trace')}</article>
      <article><h4>本地实际调用</h4><div class="chain">${steps(r.steps) || (version === 'old' ? '旧版按问题直接组装资料。' : '按入组、阶段和患者可见范围组装。')}</div>
        ${fold('查看发给本地模型的上下文',localSource,'trace')}</article>
    </div>`
  el('vers').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed',String(version === b.dataset.key)))
}
function stage(n) {
  const selected = stages.find(s => s.number === n)
  el('matrix').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.stage) === n)))
  el('stageRead').innerHTML = `<b>第 ${n} 阶段 · ${escapeHTML(selected.name)}</b><br>${selected.headings.map(escapeHTML).join('　/　')}`
}
function navigate() {
  const hash = location.hash.slice(1)
  const isCase = byRef.has(hash)
  if (isCase) key = hash
  showNav()
  display()
  if (isCase) document.querySelector('.case-title').scrollIntoView()
  else if (['coverage','limits','controls','materials'].includes(hash)) {
    el(hash).open = true
    el(hash).scrollIntoView()
  }
}
el('vers').addEventListener('click', e => {
  if (!e.target.matches('button')) return
  version = e.target.dataset.key
  display()
})
el('current').addEventListener('click', e => {
  if (!e.target.matches('[data-round]')) return
  round = Number(e.target.dataset.round)
  display()
  el('current').querySelector('[aria-pressed=true]').focus({preventScroll:true})
})
el('matrix').innerHTML = stages.map(s => `<button data-stage="${s.number}" aria-pressed="false"><b>第 ${s.number} 阶段</b><span>${s.headings.length} 项匹配</span></button>`).join('')
el('matrix').addEventListener('click', e => {
  const btn = e.target.closest('button')
  if (btn) stage(Number(btn.dataset.stage))
})
el('ctitle').textContent = `资料改变后，回答会跟着变吗？　${summary.extra} / ${summary.controls} 组通过`
el('tests').innerHTML = controls.map(t => fold(`${t.ref}　${t.goal}　${t.passed?'✓':'×'}`,
  t.samples.map(i => `<h4>${escapeHTML(i.question)}</h4><div class="reply">${escapeHTML(i.answer)}</div>`).join(''))).join('')
el('matrixResults').innerHTML = [...new Set(details.map(row => row.ref))].map(ref => {
  const rows = details.filter(r => r.ref === ref)
  const records = rows.map(r => {
    const label = `${r.label}　${r.passed}/${r.n}　·　${r.tokens.toLocaleString('en-US')} tokens`
    const replies = r.answers.map((s,i) => `<h4>第 ${i+1} 轮</h4><div class="reply">${escapeHTML(s)}</div>`).join('')
    return fold(label, replies)
  })
  return `<div class="experiment"><a href="#${ref}">${ref}　${escapeHTML(rows[0].topic)} ↗</a>${records.join('')}</div>`
}).join('')
stage(stages[0].number)
window.addEventListener('hashchange', navigate)
document.addEventListener('click', e => {
  const a = e.target.closest('a')
  if (a && a.getAttribute('href') === location.hash && location.hash) {
    e.preventDefault()
    navigate()
  }
})
navigate()
