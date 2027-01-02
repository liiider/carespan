import { $, area, patientUrl, url, close, field, foot, modal, values, runWorkspace, actions, button, esc, forms, get, go, post, toast, watchCare } from './ui.js'
import { taskBody } from './patient-forms.js'
import { showMdt, clinicalCards, artifact, seriesCards, badge, chevron, dates, recordText, sourceRef, time } from './artifact.js'
import { checkReports, launch, reportHint } from './followup.js'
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
  // 核实后旧快照签名已过期。仅回读当前问题涉及的指标和缺项。
  actions['ws-query-refresh'] = async () => {
    const data = await get('case-workspace',{eid})
    if (!current()) return
    const refs = new Set(result.blocks.flatMap(b=>b.refs))
    const groups = data.series.filter(g=>g.points.some(p=>refs.has(p.ref)))
    const items = data.extracts.flatMap(g=>g.fields).filter(x=>refs.has(x.ref) && x.status==='留空待补填')
    const blocks = []
    if (groups.length) blocks.push({type:'longitudinal_table',title:'相关指标',groups,items:groups.flatMap(g=>g.points)})
    if (items.length) blocks.push({type:'checklist',title:'待补填',items})
    $('#ws-answer').innerHTML = artifact({blocks,state:'已更新',updated:new Date().toLocaleString('sv-SE')},eid)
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

function taskRow(t) {
  return button('case-task',`<span class="ws-grow">${esc(t.title)}</span><small>${esc(t.due)} · ${t.submitted?'已提交':'待提交'}</small>${chevron}`,
    'ws-line',`data-id="${t.id}" data-eid="${t.eid}"`)
}

function decision(e,todos,tasks) {
  return `<article class="ws-card ws-row"><h3 class="ws-grow">随访记录（仅医生可见）</h3>
    ${button('write-note','记录随访','ws-btn',`data-eid="${e.id}"`)}</article>
    <article class="ws-card"><div class="ws-row"><h3 class="ws-grow">随访与复查任务</h3>${launch(e.id)}</div>
      ${tasks.filter(t=>!t.terminated).map(taskRow).join('')}</article>
    <article class="ws-card"><h3>待办与公开回复</h3>${todoRows(todos) || '<p>暂无待办</p>'}</article>`
}

async function verify(b,action,extra) {
  const {eid,id} = b.dataset
  const hash = location.hash
  await post('extract-confirm',{eid:+eid,extract_id:+id,action,...extra})
  if (location.hash!==hash) return
  if (action==='fill') close()
  toast(action==='fill'?'已补填':'已核实')
  if ($('#ws-answer')) return actions['ws-query-refresh']()
  await go(hash.slice(1),true)
}
actions['ws-confirm'] = b => verify(b,'confirm',{value:b.dataset.value,unit:b.dataset.unit})
actions['ws-fill'] = b => {
  const {eid,id,title,key,reason,unit} = b.dataset
  const date = ['exam_date','report_date'].includes(key)
  modal('快捷补填',`<form id="ws-fill" class="stack">
    <div class="ws-row"><span class="ws-grow">${esc(reason)}</span>
    <a class="ws-link-btn" target="_blank" rel="noopener" href="#case/${eid}/compare/E:${id}">查看原件 ↗</a></div>
    ${field(title,'value','','required autofocus maxlength="500"',date?'date':'text')}
    ${date?'':field('单位','unit',unit,'maxlength="40"')}${foot('保存')}</form>`,'small')
  forms['ws-fill'] = f => verify(b,'fill',values(f))
}

function envelope(x) {
  const e = x.envelope || {}
  const meta = [e.institution,e.specimen,e.body_site].filter(Boolean)
  return `<small class="ws-dates">${meta.length?'<span>'+esc(meta.join(' · '))+'</span>':''}
    <span>检查日 ${esc(x.exam_date || '—')} / 报告日 ${esc(x.report_date || '—')}</span>
    <span>收件日 ${time(x.received_at).slice(0,10)}</span></small>
    ${e.notes?.length?'<div class="ws-note">'+esc(e.notes.join(' · '))+'</div>':''}`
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
    ${file?envelope(x):dates(x)}
    ${file ? `${image ? `<a href="${esc(x.url)}" target="_blank" rel="noopener"><img class="ws-preview" alt="${esc(x.name)}" src="${esc(x.url)}"></a>`
        : /\.pdf$/i.test(x.name) ? `<iframe title="报告" src="${esc(x.url)}"></iframe>` : ''}
      ${fields.filter(f=>f.attachment_id===x.id).map(fieldRow).join('')}`
      : `<div class="ws-text">${esc(recordText(x))}</div>`}</section>`
}

function compare(data, fields, ref, current) {
  const {originals,records,brief,enrollment:{id:eid}} = data
  for (const o of originals) o.envelope = data.envelopes?.[o.id] || o.envelope
  const options = [...originals,...records]
  const byRef = key => options.find(o=>o.ref===key) || options.find(o=>o.id && o.doc && 'D:'+o.doc===key)
    || originals.find(o=>o.id===fields.find(f=>f.ref===key)?.attachment_id)
  const conflict = data.checks?.find(x=>x.type==='conflict')
  const pair = brief?.blocks?.find(b=>b.type==='conflict') || brief?.blocks?.find(b=>b.type==='source_compare')
  const requested = ref ? ref.split(',').map(byRef) : conflict?.refs.map(byRef) || pair?.items.map(x=>byRef(sourceRef(x))) || []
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
    const draw = view => { root.innerHTML = decision(e,view.todos.filter(t=>!t.resolved_at),view.tasks) }
    draw(overview)
    watchCare(root,overview,()=>get('overview',{eid}),draw)
    return
  }
  const paint = next => {
    data = next
    const tab = $('.ws-lock a[href="#case/'+eid+'/compare"]')
    const todo = next.extracts.flatMap(g=>g.fields).filter(pending)
    tab.toggleAttribute('data-blank',todo.some(needsFill))
    tab.setAttribute('aria-label',todo.some(needsFill)?'原件，有待补填项':'原件')
    root.innerHTML = next.brief?.state==='已失效' ?
      badge('已失效')+button('ws-update','重新整理','ws-btn') : next.brief ? artifact({...next.brief,blocks:next.brief.blocks.filter(b=>
        !next.specialty || !['clinical_profile','clinical_matrix'].includes(b.type) &&
        !next.checks.some(c=>c.type==='conflict' && c.title===b.title))},eid) :
      next.series?.length ? `<article class="ws-card ws-list"><div class="ws-row"><h2 class="ws-grow">指标趋势</h2>
        ${button('ws-update','一键整理简报','ws-btn-primary')}</div>${seriesCards(next.series,eid)}</article>` :
      `<div class="ws-empty"><h2>暂无简报</h2>${button('ws-update','整理简报','ws-btn-primary')}</div>`
    const tasks = next.stats.pending_tasks
    if (tasks.length) root.insertAdjacentHTML('beforeend',
      `<article class="ws-card"><h3>待提交的随访任务</h3>${tasks.map(t=>taskRow({...t,eid})).join('')}</article>`)
    if (next.specialty) root.insertAdjacentHTML('afterbegin',clinicalCards(next,eid))
    root.insertAdjacentHTML('afterbegin',`<div class="case-outputs ws-row">
      ${button('case-mdt','MDT 讨论单','ws-link-btn')}
      ${button('case-guidance','复诊指导','ws-link-btn')}
      <a class="ws-link-btn" download href="${esc(url('case-export',{eid}))}">导出档案包</a></div>`)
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
  actions['case-mdt'] = async () => {
    const sheet = await post('mdt-sheet',{eid})
    if (current()) showMdt(sheet)
  }
  actions['case-guidance'] = async () => {
    const draft = await post('guidance-draft',{eid})
    if (current()) guidanceCard(e,draft)
  }
  paint(data)
  watchCare(root,data,read,paint)
}

function guidanceCard(e,draft) {
  modal('复诊指导 · '+e.name,`<form class="stack" id="guidance-send">
    <p class="muted">${esc(e.title)} · 入组 #${e.id}</p>
    <div class="guidance-fields">
      ${field('标题','title',draft.title,'required maxlength="160"')}
      ${field('复诊日期','due',draft.due,'required','date')}</div>
    ${area('患者须知','content',draft.content,'required rows="8" maxlength="3000"')}
    <label class="check-line"><input name="allow_upload" type="checkbox">提交时需上传报告</label>
    ${reportHint}
    <p class="muted">患者可提前阅读，复诊当天起可提交。请核对日期和内容后再生成链接。</p>
    ${foot('确认并生成患者任务')}</form>`)
  const form = $('#guidance-send')
  form.elements.allow_upload.onchange = ev => checkReports(form,ev.target.checked?e.id:'')
  forms['guidance-send'] = async f => {
    let item
    try {
      item = await post('guidance-send',{...values(f),eid:e.id,allow_upload:f.elements.allow_upload.checked,
        reviewed_report:f.latestReport,confirmed:true})
    } catch (error) {
      if (error.status===409 && f.reportTarget && f.isConnected) await checkReports(f,e.id)
      throw error
    }
    if (!f.isConnected) return
    if (item.duplicate) {
      modal('已有相同任务',`<p>未重复派发。如需新链接，请在任务中重发。</p>
        ${taskRow({...item.preview,id:item.task,eid:e.id})}`,'small')
      return
    }
    const link = patientUrl(item.url)
    const t = item.preview
    modal('已生成患者任务',`<div class="stack">
      <p>${esc(e.name)} · ${esc(t.title)} · ${esc(t.due)}</p>
      <input readonly id="guidance-link" aria-label="患者链接" value="${esc(link)}">
      <div class="ws-row">${button('guidance-copy','复制链接','btn primary')}
        ${button('guidance-preview','打开患者预览','btn','aria-expanded="false" aria-controls="guidance-preview"')}</div>
      <small class="muted">请转发给患者本人，使用已绑定的设备打开。提交一次后失效，截止 ${time(item.expires)}。</small>
      <section class="guidance-preview" id="guidance-preview" hidden>
        <h3>${esc(t.title)}</h3>${taskBody(t,true)}
        ${t.allow_upload?'<p class="space">'+esc(t.upload_hint)+'</p>':''}
        <small class="muted">${esc(t.due)} 起可提交 · 仅预览</small></section></div>`)
    actions['guidance-copy'] = async b => {
      try {
        await navigator.clipboard.writeText(link)
      } catch {
        $('#guidance-link').select()
        b.textContent = '已选中，请复制'
        return
      }
      b.textContent = '已复制'
      await post('link-mark',{id:item.link_id,action:'copied'})
    }
  }
}
actions['guidance-preview'] = b => {
  const panel = $('#guidance-preview')
  panel.hidden = !panel.hidden
  b.setAttribute('aria-expanded',String(!panel.hidden))
  b.textContent = panel.hidden?'打开患者预览':'收起患者预览'
}
