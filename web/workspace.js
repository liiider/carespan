import { $, runWorkspace, actions, button, esc, forms, get, go, post, toast, watchCare } from './ui.js'
import { artifact, badge, chevron, dates, recordText, sourceRef, time } from './artifact.js'
import { launch } from './followup.js'
import { todoRows } from './today.js'

const pending = x => ['机读待核对','留空待补填'].includes(x.status)
const casePath = eid => 'case/'+eid


export function promptBar(id, prompts) {
  const hint = id==='ws-query'?'针对本次就诊提问…':'输入需要查证或整理的内容…'
  return `<form id="${id}" class="ws-card ws-composer">
    <textarea rows="3" aria-label="${hint}" name="prompt" placeholder="${hint}" maxlength="3000" required></textarea>
    <div class="ws-row">${prompts.map(x=>button('ws-prompt',x,'ws-chip')).join('')}
    <button class="ws-btn-primary" type="submit">发送</button></div></form>`
}
// Older WebKit versions lack field-sizing: content.
export function fitPrompt(form) {
  const input = form.elements.prompt
  if (CSS.supports('field-sizing','content')) return
  input.addEventListener('input', () => {
    input.style.height = 'auto'
    input.style.height = input.scrollHeight+'px'
  })
}

actions['ws-prompt'] = b => {
  b.form.elements.prompt.value = b.textContent
  b.form.elements.prompt.dispatchEvent(new Event('input'))
  b.form.elements.prompt.focus()
}

function query(eid,current) {
  let result, prompt
  async function ask(question) {
    const root = $('#ws-answer')
    if (root.hasAttribute('aria-busy')) return
    const previous = root.innerHTML
    root.setAttribute('aria-busy','true')
    root.textContent = '正在整理…'
    try {
      const answer = await runWorkspace({eid,mode:'quick_query',prompt:question},root)
      if (!current()) return
      result = answer
      prompt = question
      root.innerHTML = artifact(answer,eid)+button('ws-save','保存整理','ws-btn')
    } catch (err) {
      root.innerHTML = previous
      throw err
    } finally {
      root.removeAttribute('aria-busy')
    }
  }
  forms['ws-query'] = f => ask(f.elements.prompt.value)
  actions['ws-update'] = () => ask(prompt)
  actions['ws-save'] = async () => {
    const {snapshot,signature} = result
    const saved = await runWorkspace({eid,mode:'delegation',prompt,snapshot,signature})
    if (current()) go('delegations/'+saved.id)
  }
  return promptBar('ws-query',['调出上次同类报告对比','还有哪些缺项或异常？'])+'<div id="ws-answer" class="ws-list"></div>'
}

function decision(e,todos) {
  return `<article class="ws-card ws-row"><h3 class="ws-grow">随访记录（仅医生可见）</h3>
    ${button('write-note','记录随访','ws-btn',`data-eid="${e.id}"`)}</article>
    <article class="ws-card ws-row"><h3 class="ws-grow">随访与复查任务</h3>${launch(e.id)}</article>
    <article class="ws-card"><h3>待办与公开回复</h3>${todoRows(todos) || '<p>暂无待办</p>'}</article>`
}

function fieldRow(x) {
  const blank = x.status==='留空待补填'
  const reason = x.blank_reason?.replace(/，请查看原件第 *\d+ *页后补填$/,'')
  return `<div class="ws-field ${blank?'ws-blank':''}" data-id="${x.id}">
    <div class="ws-row ws-field-head"><b>${esc(x.title)}</b>${badge(x.status)}
      ${blank?`<small>· 第 ${x.page} 页</small>`:`
      <span class="ws-field-actions">${pending(x)?button('ws-field','确认','ws-btn','data-action="confirm"'):'<small>'+time(x.confirmed_at)+'</small>'}
      ${button('ws-edit','修改','ws-link-btn','aria-expanded="false"')}</span>`}</div>
    ${blank?`<small>${esc(reason)}</small>`:`<div class="ws-field-val">${esc(x.value)} ${esc(x.unit)}</div>`}
    <div class="ws-row ws-editor" ${blank?'':'hidden'}>
      <input class="ws-grow" aria-label="${esc(x.title)}" name="value" type="${['exam_date','report_date'].includes(x.field_key)?'date':'text'}" value="${esc(x.value)}">
      <input class="ws-unit" aria-label="单位" name="unit" placeholder="单位" value="${esc(x.unit)}">
      ${button('ws-field','保存',blank?'ws-btn-primary':'ws-btn-primary',`data-action="${blank?'fill':'correct'}"`)}
      ${blank?'':button('ws-edit','取消','ws-link-btn')}</div></div>`
}

actions['ws-edit'] = b => {
  const row = b.closest('.ws-field')
  const editor = $('.ws-editor',row)
  const toggle = $('[aria-expanded]',row)
  editor.hidden = !editor.hidden
  toggle.setAttribute('aria-expanded',String(!editor.hidden))
  if (editor.hidden) {
    editor.querySelectorAll('input').forEach(input=>input.value=input.defaultValue)
    toggle.focus()
  } else $('input',editor).focus()
}

function viewer(x, options, fields) {
  const image = /\.(png|jpe?g|webp)$/i.test(x.name)
  const file = x.attachment_id && x.url
  return `<section class="ws-card ws-viewer">
    <div class="ws-row"><select class="ws-grow" aria-label="选择原件">${options.map(o=>
      `<option value="${esc(o.ref)}" ${o.ref===x.ref?'selected':''}>${esc(o.title)} · ${time(o.exam_date || o.created || o.received_at)}</option>`).join('')}</select>
      ${file?`${button('ws-extract','重新识别','ws-link-btn',`data-id="${x.id}"`)}
      <a class="ws-link-btn" href="${esc(x.url)}" target="_blank" rel="noopener">新窗口打开 ↗</a>`:''}</div>
    ${dates(x)}
    ${file ? `${image ? `<a href="${esc(x.url)}" target="_blank" rel="noopener"><img class="ws-preview" alt="${esc(x.name)}" src="${esc(x.url)}"></a>`
        : /\.pdf$/i.test(x.name) ? `<iframe title="报告" src="${esc(x.url)}"></iframe>` : ''}
      ${fields.filter(f=>f.attachment_id===x.id).map(fieldRow).join('')}`
      : `<div class="ws-text">${esc(recordText(x))}</div>`}</section>`
}

function compare(data, fields, ref, current) {
  const {originals,records,brief,enrollment:{id:eid}} = data
  const options = [...originals,...records]
  const byRef = key => options.find(o=>o.ref===key) || options.find(o=>o.id && o.doc && 'D:'+o.doc===key)
    || originals.find(o=>o.id===fields.find(f=>f.ref===key)?.attachment_id)
  const pair = brief?.blocks?.find(b=>b.type==='conflict') || brief?.blocks?.find(b=>b.type==='source_compare')
  const requested = ref ? ref.split(',').map(byRef) : pair?.items.map(x=>byRef(sourceRef(x))) || []
  if (ref && requested.some(x=>!x)) {
    $('#ws-content').innerHTML = `<a href="#case/${eid}">← 返回简报</a><p>该来源已变更，暂无法查看。</p>`
    return
  }
  const chosen = [...new Set([...requested.filter(Boolean),...options])].slice(0,2)
  let dual = chosen.length>1 && (!ref || requested.length>1)
  const path = () => casePath(eid)+'/compare/'+encodeURIComponent(chosen.slice(0,dual?2:1).map(x=>x.ref).join(','))
  function draw() {
    const root = $('#ws-viewers')
    root.classList.toggle('ws-pair',dual)
    root.innerHTML = chosen.slice(0,dual?2:1).map(x=>viewer(x,options,fields)).join('')
    const save = $('[data-action="fill"]',root)
    if (save) save.className = 'ws-btn-primary'
    root.querySelectorAll('select').forEach((el,i)=> {
      el.onchange = () => {
        const next = byRef(el.value)
        if (chosen[1-i]===next) chosen[1-i]=chosen[i]
        chosen[i]=next
        draw()
      }
    })
    $('#ws-mode').innerHTML = [true,false].map(mode=>button('ws-mode',mode?'并排':'单页',
      mode===dual?'on':'',mode && chosen.length<2?'disabled':'')).join('')
  }
  actions['ws-mode'] = b => {
    dual = b.textContent==='并排'
    draw()
  }
  actions['ws-extract'] = async b => {
    const result = await post('extract-run',{eid,attachment_id:+b.dataset.id})
    if (!current()) return
    await go(path(),true)
    if (result.engine==='deterministic_fallback') toast('未读到新字段，请查看原件')
  }
  actions['ws-field'] = async b => {
    const row = b.closest('.ws-field')
    const action = b.dataset.action
    const field = fields.find(x=>x.id===+row.dataset.id)
    const value = action==='confirm' ? field.candidate_value : $('[name=value]',row).value
    const unit = action==='confirm' ? field.unit : $('[name=unit]',row).value
    await post('extract-confirm',{eid,extract_id:+row.dataset.id,action,value,unit})
    if (!current()) return
    await go(path(),true)
    const target = $('.ws-field[data-id="'+row.dataset.id+'"]')
    target?.scrollIntoView({block:'center'})
  }
  $('#ws-content').innerHTML = `<div class="ws-row"><a class="ws-grow" href="#case/${eid}">← 返回简报</a>
    <div class="ws-tabs" id="ws-mode"></div></div><div id="ws-viewers"></div>`
  if (chosen.length) draw()
  else $('#ws-viewers').textContent='暂无原件'
  if (ref?.startsWith('E:')) $('.ws-field[data-id="'+Number(ref.slice(2))+'"]')?.scrollIntoView({block:'center'})
}

export async function workspace(eid, focus, ref, current, frame) {
  const read = () => get('case-workspace',{eid})
  let data = await read()
  const overview = focus==='decide' ? await get('overview',{eid}) : null
  if (!current()) return
  const e = data.enrollment
  const tabs = [['','简报'],['compare','原件'],['query','问助手'],['decide','随访'],['classic','档案']]
  const fields = data.extracts.flatMap(g=>g.fields)
  const needsFill = x => x.status==='留空待补填'
  frame('people',`<header class="ws-lock ws-row"><a class="ws-back" href="#today" aria-label="返回助手">← 助手</a>
    <b>${esc(e.name)}</b><span class="ws-grow">${esc(e.title)}</span>
    <nav class="ws-tabs">${tabs.map(([key,label])=>`<a href="#case/${eid}${key?'/'+key:''}"
      ${key===(focus||'')?'class="on" aria-current="page"':''}
      ${key==='compare' && fields.some(needsFill)?'data-blank aria-label="原件，有待补填项"':''}>${label}</a>`).join('')}</nav></header>
    <div class="scroll-pane"><section id="ws-content" class="ws ws-list ${focus==='compare'?'ws-wide':''}"></section></div>`)
  const root = $('#ws-content')
  if (focus==='compare') return compare(data, fields, ref, current)
  if (focus==='query') {
    root.innerHTML = query(eid,current)
    fitPrompt($('#ws-query'))
    return
  }
  if (overview) {
    root.innerHTML = decision(e,overview.todos.filter(t=>!t.resolved_at))
    return
  }
  const paint = next => {
    data = next
    const tab = $('.ws-lock a[href="#case/'+eid+'/compare"]')
    const todo = next.extracts.flatMap(g=>g.fields).filter(pending)
    tab.toggleAttribute('data-blank',todo.some(needsFill))
    tab.setAttribute('aria-label',todo.some(needsFill)?'原件，有待补填项':'原件')
    root.innerHTML = next.brief?.state==='已失效' ?
      badge('已失效')+button('ws-update','重新整理','ws-btn') : next.brief ? artifact(next.brief,eid) :
      `<div class="ws-empty"><h2>暂无简报</h2>${button('ws-update','整理简报','ws-btn-primary')}</div>`
    if (todo.length) root.insertAdjacentHTML('beforeend',
      `<a class="ws-line" href="#case/${eid}/compare/${todo.find(x=>!x.value)?.ref || todo[0].ref}"><span class="ws-grow">待核对或补填 · ${todo.length} 项</span>${chevron}</a>`)
  }
  actions['ws-update'] = async b => {
    b.textContent='正在更新…'
    try {
      await runWorkspace({eid,mode:'visit_brief'},b)
      if (current()) await go(casePath(eid),true)
    } finally {
      if (b.isConnected) paint(data)
    }
  }
  paint(data)
  watchCare(root,data,read,paint)
}
