const root = document.querySelector('#stage')
const alertBox = document.querySelector('#problem')
const esc = s => String(s ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;')
const options = items => '<option value="">请选择</option>' +
  items.map(x => `<option>${esc(x)}</option>`).join('')
const field = (key, title, items) =>
  `<label>${esc(title)}<select name="${key}" required>${options(items)}</select></label>`
const area = (key, label, value = '', n = 3, max = 1000) =>
  `<label>${esc(label)}<textarea required rows="${n}" name="${key}" maxlength="${max}">${esc(value)}</textarea></label>`
const count = (key, label) =>
  `<label>${label}<input type="number" min="0" max="500" required inputmode="numeric" placeholder="没有请填 0" name="${key}"></label>`
const save = (label, hint) => `<div class="actions"><small>${hint}</small><button type="submit">${label}</button></div>`
const accounting = () => `<div class="fields">${count('edits', '必要的事实修改数')}${count('repeated', '重复录入次数')}</div>
  <small>一处错误事实按一项计。重复录入指再次填写病例或材料里已提供的内容。</small>
  ${field('interrupted', '本步用时', ['正常', '受打断'])}`
const seconds = n => n == null ? '尚无可比记录' : (n / 1000).toFixed(1) + ' 秒'
let hiddenBefore = false
let alarm
document.addEventListener('visibilitychange', () => { if (document.hidden) hiddenBefore = true })

function problem(e) {
  alertBox.hidden = false
  alertBox.textContent = e.message || '请核对本机服务后重试。'
  clearTimeout(alarm)
  alarm = setTimeout(() => { alertBox.hidden = true }, 5500)
}

async function call(route, payload = {}) {
  const response = await fetch('/review/' + route, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    cache: 'no-store', credentials: 'same-origin'
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error)
  return data
}

function records(s) {
  return `<section class="stack card"><h2>本次随访</h2>
    ${s.business.map(x => `<div class="source"><small>${esc(x.title)}</small><p>${esc(x.body)}</p></div>`).join('') ||
      '<small>没有可核对的病程资料。</small>'}</section>`
}

function sources(s) {
  const items = Object.entries(s.catalog)
  return `<section class="card"><h2>核对依据</h2><small>${items.length ? '展开可读当时的原文及版本。' : '没有额外的资料来源。'}</small>
    ${items.map(([id,x]) => `<details><summary>${esc(id)}　${esc(x.title)}</summary><p>${esc(x.body)}</p></details>`).join('')}
    </section>`
}

function candidate(d, label) {
  return `<section class="stack card">
    <h2>回答${label}</h2>
    <p>${esc(d.reply)}</p>
    <div class="source"><small>医生摘要</small><p>${esc(d.summary)}</p></div>
    <div class="source"><small>下次随访草稿</small><p>${esc(d.plan)}</p></div>
    <small>${esc(d.references.join('、') || '仅本次记录')}</small></section>`
}

function intro(s) {
  return `<form class="card intro stack">
    <div class="line"><span class="pill">${s.pairs} 组对照</span><span class="pill">${s.tasks} 次办理</span></div>
    <h1>评阅随访回复</h1>
    <p>${s.practice ? '这是操作演练，所有选择都不会计入医生评阅。' : '仅供参加评阅的医生本人操作。全部病例为虚构，填写内容仅保存在这台电脑。'}</p>
    <ul>
      <li>依次核对同一问题的两份草稿。分别保存意见后再比较，可以选平局。全部办理完再显示分组。</li>
      <li>再交替手写和核对已有草稿。看到内容后开始计时，确认即可结束本步。中途离开请标记受打断。</li>
      <li>每步只保存一次，已保存的意见不能改写。如需休息，请在下一题开始前暂停。请勿填写真实患者信息。</li>
    </ul>
    <label>评阅代号<input name="reviewer" autocomplete="off" required maxlength="40" placeholder="不用姓名或联系方式"></label>
    <label class="affirm"><input name="consent" type="checkbox" required>${s.practice ? '我了解本次只演练操作。' : '我是本轮评阅医生，同意在本机记录评阅意见、改稿和用时。'}</label>
    ${save('开始评阅', '所有操作仅用于评阅，不会发给患者。')}</form>`
}

function independent(s) {
  return `<div class="columns"><div class="stack sticky">
    ${candidate(s.candidate,s.label)}${records(s)}${sources(s)}
    </div>
    <form class="card stack"><h2>独立核对回答${s.label}</h2>
    <div class="fields">${Object.entries(s.dimensions).map(([k,[label,items]]) => field(k,label,items)).join('')}</div>
    ${area('changes','遗漏和需修改的内容，没有请填「无」')}
    ${area('final','修改至可确认的回复',s.candidate.reply,4,4000)}
    ${accounting()}
    ${save('锁定本份意见', s.step==='first' ? '保存后再看另一份草稿。' : '保存后再比较两份回答。')}
    </form></div>`
}

function preference(s) {
  return `<div class="twin">${candidate(s.candidates[0],'甲')}${candidate(s.candidates[1],'乙')}</div>
    <div class="columns"><div class="stack">${records(s)}${sources(s)}</div>
      <form class="card stack"><h2>哪一份更适合本次随访？</h2>
      ${field('choice','选择',['甲','乙','平局'])}
      ${field('basis','哪条资料改善了回答？只看病程或没有改善可选「无」',['无',...Object.keys(s.catalog)])}
      ${area('reason','说明选择理由和依据带来的具体帮助')}
      ${save('确认本题选择', '两份独立意见已锁定。')}
      </form></div>`
}

function work(s) {
  const write = s.step === 'write'
  return `<div class="columns"><div class="stack sticky">${records(s)}${sources(s)}</div>
    <form class="card stack"><h2>${write ? '手工起草' : s.assisted ? '核对辅助草稿' : '核对手工初稿'}</h2>
      ${area('final',write ? '根据记录写出第一份完整回复' : '修改至可确认的回复',s.initial,7,4000)}
      ${write ? field('interrupted', '手写初稿用时', ['正常', '受打断']) : accounting()}
      ${save(write ? '写好初稿，开始核对' : '确认本次办理', write ? '起草和核对用时合并记录。' : '只保存评阅记录，不发送回复。')}
    </form></div>`
}

function result(r) {
  const card = (label,o) => `<section class="card result"><h2>${label}</h2>
    <b>${seconds(o.median_ms)}</b><small>用时中位数 · 可比 ${o.n} 组</small>
    <p>改稿 ${o.changed}/${o.total} · 受打断 ${o.interrupted} 次</p>
    <p>事实修改 ${o.edits} 处 · 重复录入 ${o.repeated} 次</p></section>`
  return `<div class="stack"><h1>${r.practice ? '演练已完成' : '评阅已完成'}</h1>
    <p>${r.practice ? '本次演练不能作为医生结果。' : '全部选择已保存。B 组用公开依据和本次病程，C 组增加医生个人资料。'}</p>
    <section class="card stack"><h2>${esc(r.model)}</h2>
      <p>选择 B ${r.tally.B} 题　选择 C ${r.tally.C} 题　平局 ${r.tally['平局']} 题</p>
      <p>选 C 且指明新增依据 ${r.claims} 题，请核对理由。事实有误的题数为 B ${r.errors.B} 题，C ${r.errors.C} 题。</p>
      <p>每份评阅中位用时为 B ${seconds(r.review_time.B.median_ms)}，C ${seconds(r.review_time.C.median_ms)}。</p>
      ${r.decisions.map((x,i) => `<details><summary>第 ${i+1} 题 · ${esc(x.id)}　${esc(x.answer)}</summary>
        <p>回答${x.personal?'乙':'甲'}加入了个人资料。${esc(x.basis)}</p><p>${esc(x.reason)}</p></details>`).join('')}
    </section>
    <div class="twin">${card('手工办理',r.timing.manual)}${card('辅助办理',r.timing.private)}</div>
    <small>用时中位数只取双方均未受打断的配对。改稿按初稿与最终文字不同计。结果仅供核对，未判定医生收益。</small>
    <div><button type="button" id="download">保存评阅记录</button></div></div>`
}

async function next() {
  const s = await call('page')
  const scope = document.querySelector('#scope')
  scope.textContent = s.practice ? '演练 · 不计入评阅' : '本机 · 虚构病例'
  scope.classList.toggle('practice',s.practice)
  if (s.step === 'done') {
    root.innerHTML = result(s.report)
    document.querySelector('#download').onclick = () => {
      const link = document.createElement('a')
      const url = URL.createObjectURL(new Blob([JSON.stringify(s.report,null,2)],{type:'application/json'}))
      link.href = url
      link.download = s.practice ? '操作演练.json' : '随访评阅记录.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url),2000)
    }
    window.scrollTo(0,0)
    return
  }
  const rating = ['first','second'].includes(s.step)
  const pair = rating || s.step === 'choice'
  root.innerHTML = s.step === 'start' ? intro(s) : `<div class="stack">
    <div class="lead">${pair ? '盲评' : '办理'} ${s.index} / ${pair ? s.pairs : s.tasks}　·　${rating ? '先独立核对' : pair ? '选择与说明' : s.assisted ? '辅助' : '手工'}</div>
    <h1>${esc(s.question)}</h1>
    ${rating ? independent(s) : pair ? preference(s) : work(s)}
  </div>`
  hiddenBefore = document.hidden
  window.scrollTo(0,0)
  const form = root.querySelector('form')
  const button = form.querySelector('button')
  button.disabled = true
  let send
  form.onsubmit = async event => {
    event.preventDefault()
    if (button.disabled) return
    button.disabled = true
    alertBox.hidden = true
    const fields = Object.fromEntries(new FormData(form))
    if (fields.consent) fields.consent = true
    if (hiddenBefore && fields.interrupted) fields.interrupted='受打断'
    const content = JSON.stringify(fields)
    if (send?.content !== content) send={content,request:crypto.randomUUID()}
    try {
      await call('save',{ticket:s.ticket,fields,request:send.request,confirmed:true})
      const pause = (s.step === 'choice' || s.step === 'check') &&
        !(s.step === 'check' && s.index === s.tasks)
      if (pause) {
        root.innerHTML = `<section class="card intro stack">
          <h1>本题已保存</h1><p>可以稍作休息。打开下一题后开始计时。</p>
          <div><button type="button">继续下一题</button></div></section>`
        window.scrollTo(0,0)
        root.querySelector('button').onclick = () => next().catch(problem)
      } else {
        await next()
      }
    } catch (error) {
      button.disabled = false
      problem(error)
    }
  }
  await new Promise(resolve => requestAnimationFrame(()=>requestAnimationFrame(resolve)))
  await call('open',{ticket:s.ticket})
  button.disabled=false
}

try {
  const key = location.hash.slice(1)
  history.replaceState(null,'','/')
  if (key) await call('access',{key})
  await next()
} catch (error) {
  root.innerHTML = `<section class="card stack intro"><h1>未能打开评阅</h1><p>${esc(error.message)}</p></section>`
}
