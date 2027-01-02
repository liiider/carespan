import { $, runWorkspace, actions, button, esc, forms } from './ui.js'
import { chevron, artifact, copyButton, refreshButton } from './artifact.js'
import { fitPrompt } from './workspace.js'

export const motion = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
export function bubble(prompt,name,stamp) {
  return `<div class="feed-question"><small>${esc(name)} · ${esc(stamp)}</small>
    <div>${esc(prompt)}</div></div>`
}

export function reply(a) {
  if (a.output==='mdt_sheet') return `<section class="ws-card feed-reply ws-row" data-artifact-id="${a.id}">
    <h3 class="ws-grow">${esc(a.title)} · ${esc(a.patient_name)}</h3>
    <small>${esc(a.state)}</small>${button('mdt-open','查看留档','ws-link-btn',`data-id="${a.id}"`)}
    <a class="ws-link-btn" href="#case/${a.eid}">进入个案 ›</a></section>`
  return `<section class="ws-card feed-reply" data-artifact-id="${a.id}" data-manuscript>
    <header class="ws-row"><h3 class="ws-grow">${esc(a.title || '整理记录')}</h3>
      ${a.state==='已失效'?'':copyButton+refreshButton(a)}
      <a class="ws-link-btn" href="#case/${a.eid}">进入个案 ›</a></header>
    ${artifact(a,a.eid,true)}</section>`
}

const commands = ['整理明日 MDT 讨论材料','汇总复诊变化与缺项']
export const composer = `<footer class="feed-foot"><form id="ws-delegate" class="ws ws-card ws-composer">
  <div id="ws-options" class="ws-mention" role="listbox" aria-label="患者或常用整理" hidden></div>
  <button type="button" class="ws-person" hidden></button>
  <textarea rows="1" maxlength="3000" required name="prompt" aria-label="给助手的消息"
    aria-controls="ws-options" aria-autocomplete="list"
    placeholder="输入问题，输入 @ 搜索患者，/ 选择常用整理"></textarea>
  <div class="ws-row"><button type="button" class="ws-at" title="选择患者" aria-label="选择患者">@</button>
    <button type="submit" class="ws-btn-primary">发送</button></div>
</form></footer>`

function assistantCard(a) {
  const rows = a.kind==='clarify' ? a.candidates.map(c=>
    button('ws-continue',esc(c.name+' · '+c.title),'ws-line',`data-eid="${c.eid}"`))
    : a.alerts.map(x=>`<a class="ws-line" href="#case/${x.eid}">
      <strong>${esc(x.patient_name)}</strong><span class="ws-grow">${esc(x.summary || x.title)}</span>${chevron}</a>`)
  return `<section class="ws-card feed-reply"><h3>${esc(a.answer)}</h3>${rows.join('')}</section>`
}

export function bindComposer(stream,records,current) {
  const form = $('#ws-delegate')
  const {prompt} = form.elements
  const send = form.querySelector('[type=submit]')
  const chip = form.querySelector('.ws-person')
  const menu = $('#ws-options')
  let patients = [], selected, options = [], index = 0, token
  fitPrompt(form)

  function select(person) {
    selected = person
    chip.hidden = !person
    chip.textContent = person ? '@'+person.name+' ×' : ''
    chip.title = person ? '移除 '+person.name+' · '+person.title : ''
  }
  chip.onclick = () => { select(null); prompt.focus() }
  function close() {
    menu.hidden = true
    prompt.removeAttribute('aria-activedescendant')
  }
  function highlight(i) {
    if (!options.length) return
    index = (i+options.length)%options.length
    const row = menu.children[index]
    for (const el of menu.children) el.setAttribute('aria-selected',String(el===row))
    prompt.setAttribute('aria-activedescendant',row.id)
    row.scrollIntoView({block:'nearest'})
  }
  function search() {
    const before = prompt.value.slice(0,prompt.selectionStart)
    token = before.match(/@[^@\s]*$|^\/\S*$/u)
    close()
    if (!token || prompt.selectionStart!==prompt.selectionEnd) return
    const query = token[0].slice(1).toLowerCase()
    const matches = value => String(value ?? '').toLowerCase().includes(query)
    options = token[0][0]==='/' ? commands.filter(matches) :
      patients.filter(p=>[p.name,p.title,p.disease,p.stage_title,p.member_code,p.mrn].some(matches))
    menu.innerHTML = options.map((p,i)=>{
      const body = typeof p==='string' ? esc(p) :
        `<span class="ws-avatar">${esc(p.name[0])}</span><span><strong>${esc(p.name)}</strong>
        <small>${esc([p.title,p.disease,p.stage_title].filter(Boolean).join(' · '))}</small></span>
        <i aria-label="在管"></i>`
      return `<button type="button" role="option" tabindex="-1" id="ws-option-${i}" data-index="${i}">${body}</button>`
    }).join('') || '<small role="status">没有匹配结果</small>'
    menu.hidden = false
    highlight(0)
  }
  function choose(i) {
    const item = options[i]
    if (!item) return
    const command = typeof item==='string'
    if (!command) select(item)
    prompt.setRangeText(command ? item : '',token.index,token.index+token[0].length,'end')
    prompt.dispatchEvent(new Event('input'))
    close()
    prompt.focus()
  }
  menu.onmousedown = e => e.preventDefault()
  menu.onclick = e => {
    const row = e.target.closest('[data-index]')
    if (row) choose(+row.dataset.index)
  }
  form.onfocusout = e => { if (!form.contains(e.relatedTarget)) close() }
  form.querySelector('.ws-at').onclick = () => {
    prompt.focus()
    if (!prompt.value.slice(0,prompt.selectionStart).match(/@[^@\s]*$/u))
      prompt.setRangeText('@',prompt.selectionStart,prompt.selectionEnd,'end')
    prompt.dispatchEvent(new Event('input'))
  }
  prompt.addEventListener('input',search)
  prompt.onclick = search
  prompt.onkeydown = e => {
    if (e.isComposing || e.keyCode===229) return
    if (!menu.hidden) {
      if (e.key==='Escape') {
        e.preventDefault()
        if (token[0]==='@') {
          prompt.setRangeText('',token.index,token.index+1,'end')
          prompt.dispatchEvent(new Event('input'))
        }
        close()
        return
      }
      if (['ArrowDown','ArrowUp'].includes(e.key)) {
        e.preventDefault()
        highlight(index+(e.key==='ArrowDown'?1:-1))
        return
      }
      if (e.key==='Enter' && !e.shiftKey) {
        e.preventDefault()
        if (!e.repeat) choose(index)
        return
      }
      if (['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) close()
    }
    if (e.key==='Backspace' && selected && !prompt.selectionEnd) {
      e.preventDefault()
      select(null)
    }
    if (e.key==='Enter' && !e.shiftKey) {
      e.preventDefault()
      if (!e.repeat && !send.disabled) form.requestSubmit(send)
    }
  }
  function setText(value) {
    prompt.value = value
    prompt.dispatchEvent(new Event('input'))
  }
  forms['ws-delegate'] = () => ask(prompt.value.trim(),selected,true)
  actions['ws-continue'] = b => {
    const text = b.closest('article').querySelector('.feed-question div').textContent
    return ask(text,{eid:+b.dataset.eid,name:b.textContent})
  }
  async function ask(text,person,fromInput=false) {
    if (!text || send.disabled) return
    send.disabled = true
    const pending = document.createElement('article')
    pending.innerHTML = bubble(text,person?.name || '我',
      new Date().toTimeString().slice(0,5))+'<small role="status">正在查阅资料并整理…</small>'
    stream.append(pending)
    if (fromInput) { setText(''); select(null) }
    stream.scrollTo({top:stream.scrollHeight,behavior:motion()})
    try {
      const a = await runWorkspace({mode:'delegation',eid:person?.eid,prompt:text},pending.querySelector('[role=status]'))
      if (!current()) return
      if (['today_summary','clarify'].includes(a.kind)) {
        pending.querySelector('[role=status]').outerHTML = assistantCard(a)
        records.set(pending,{node:pending,data:{created:a.created}})
        pending.scrollIntoView({behavior:motion(),block:'start'})
        return
      }
      const existing = records.get(a.id)?.node
      records.set(a.id,{node:existing || pending,data:a})
      if (existing) {
        pending.remove()
        existing.querySelector('[data-artifact-id]').outerHTML = reply(a)
        existing.scrollIntoView({behavior:motion(),block:'start'})
      } else {
        pending.querySelector('[role=status]').outerHTML = reply(a)
        pending.scrollIntoView({behavior:motion(),block:'start'})
      }
    } catch (error) {
      pending.remove()
      if (fromInput && !prompt.value && !selected) { select(person); setText(text) }
      throw error
    } finally {
      send.disabled = false
    }
  }
  actions['ws-update'] = async b => {
    const card = b.closest('[data-artifact-id]')
    const id = +card.dataset.artifactId
    const record = records.get(id)
    const a = await runWorkspace(record.data.refresh,b)
    if (!current()) return
    if (a.id!==id) records.get(a.id)?.node.remove()
    records.delete(id)
    records.set(a.id,{node:record.node,data:a,position:record.position || record.data.created})
    card.outerHTML = reply(a)
  }
  return cases => {
    patients = cases.map(({eid,enrollment})=>({...enrollment,eid}))
    if (!menu.hidden) search()
  }
}
