import { $, actions, area, badge, button, close, confirmAction, dialog, empty, esc, field, foot,
  forms, get, modal, options, post, state, toast, values, later } from './ui.js'
import { filePath } from './file-links.js'

const source = r => `<a class="link" href="#${esc(filePath(r.ref,r.page,r.version,r.section))}">${esc(r.filename || r.title)} · v${r.version} · 页区 ${r.page} · 第 ${r.paragraph} 段 ↗</a>`
const choose = (label, name, choices, value) => `<label class="field"><span>${label}</span>
  <select name="${name}">${options(choices,value)}</select></label>`
let book, reload

// 经验短卡、文件差异与外部修订共用仅本人审核表单，不接受患者授权字段。
export function privateFields(v, meta, kinds = Object.entries(meta.kinds)) {
  const conditions = Object.entries(meta.conditions)
  const programs = state.home.programs.filter(p=>!p.archived).map(p=>[p.ref,p.title])
  return `<div class="stack wiki-fields">
    <div class="form-grid">${field('标题','title',v.title,'required maxlength="200"')}
    ${choose('类别','kind',kinds,v.kind)}</div>
    ${area('通用做法','body',v.body,'rows="3" required maxlength="6000"')}
    <div class="form-grid">${field('适用情况','applies',v.applies,'required maxlength="400"')}
      ${field('例外情况','exceptions',v.exceptions,'required maxlength="400"')}</div>
    ${field('使用限制','limits',v.limits,'required maxlength="400"')}
    <details class="knowledge-more" ${v.exceptions!=='无' && !v.exclude && (!v.unless || v.unless==='all')?'open':''}>
      <summary>匹配词、排除条件与有效期</summary>
      <div class="stack mt8"><div class="form-grid">${field('匹配词','keywords',v.keywords,'maxlength="300" placeholder="可留空，由系统从原文整理"')}
         ${field('例外关键词','exclude',v.exclude,'maxlength="300" placeholder="如 外院、模糊"')}</div>
        <div class="form-grid">${choose('适用条件','when',conditions,v.when)}
         ${choose('排除条件','unless',conditions,v.unless)}</div>
        <div class="form-grid">${choose('限定方案','program',[['','全部方案'],...programs],v.program)}
         ${field('有效期至','expires',v.expires,'','date')}</div>
        ${field('互斥主题','group',v.group,'maxlength="80"')}</div>
    </details>
  </div>`
}

function statement(record, heading) {
  return `<section><div>${heading}　${source(record)}</div>
    ${record.path?`<small>${esc(record.path)}</small>`:''}<blockquote>${esc(record.body)}</blockquote></section>`
}
function row(r) {
  const id = `data-id="${r.id}"`
  const pending = r.state === '待审核'
  const conflict = r.kind === '冲突'
  const impact = r.impact.map(x=>`<div class="wiki-impact"><a class="link" href="#knowledge/personal/${x.item}/${x.version}">${esc(x.title)} · v${x.version} ↗</a>
      <span>${x.patient?'含患者说明 · ':''}${esc(x.state)}</span><p>${esc(x.body)}</p></div>`).join('')
  return `<article class="wiki-row card" data-change="${r.id}">
    <header class="between"><div class="row">
       ${badge(r.kind,conflict && pending?'bad':'')}<a class="wiki-name" href="#knowledge/wiki/${r.topic}">${esc(r.topic_title)}</a>
       ${r.state!=='重复'?badge(r.state,r.active?'good':''):''}</div></header>
    <div class="wiki-compare">${r.previous && r.kind!=='重复'?statement(r.previous,'原依据'):''}
        ${statement(r, r.kind==='重复'?'相同原文':r.previous?'本版':'来源')}</div>
    ${r.kind==='重复' && r.previous?`<small>已有同文　${source(r.previous)}</small>`:''}
    ${impact ? `<div class="wiki-affected"><strong>影响的知识与说明</strong>${impact}</div>`:''}
    ${r.state==='仅索引'?'<p class="muted">原文较长。请先查阅完整章节，再按需要整理。</p>':''}
    <footer class="row">
      ${r.item?`<a class="link" href="#knowledge/personal/${r.item}/${r.edition}">查看已采纳版本 ↗</a>`:''}
      ${r.active?button('wiki-disable','停用此版','btn small',id):''}
      ${pending ? button('wiki-reject','拒绝','btn small',id)+button('wiki-open','核对并采纳','btn primary small',id):''}
    </footer></article>`
}

function topics(list, selected) {
  return `<nav class="wiki-nav" aria-label="知识主题">
    <a href="#knowledge/wiki" ${!selected?'aria-current="page"':''}>全部主题 <small>${list.length}</small></a>
    ${list.map(t=>`<a href="#knowledge/wiki/${t.id}" ${t.id===selected?'aria-current="page"':''}>
      ${esc(t.title)}<small>${t.source_count} 份${t.conflicts?' · '+t.conflicts+' 项冲突':''}</small></a>`).join('')}</nav>`
}
function body(data, params, review) {
  const selected = data.topics.find(x=>x.id===Number(params.topic))
  const name = review ? (params.ref?'核对本版差异':'待审核') : selected?.title || '知识主题'
  const lines = data.changes.map(row).join('')
  const paging = data.count > 30 ? `<nav class="row">
    ${data.offset?button('wiki-page','上一页','btn','data-step="-30"'):''}
    <span>${data.offset+1}–${data.offset+data.changes.length} / ${data.count}</span>
    ${data.count>data.offset+30?button('wiki-page','下一页','btn','data-step="30"'):''}</nav>`:''
  const related = selected?.links.length ? `<div class="row wiki-links"><small>同一来源</small>
      ${selected.links.map(x=>`<a class="link" href="#knowledge/wiki/${x.id}">${esc(x.title)}</a>`).join('')}</div>`:''
  const filter = ['全部','待审核','冲突','重复','已采纳','已拒绝']
  const goBack = params.ref?`<a class="link" href="#knowledge/review">所有待审核 ↗</a>`:''
  return `<header class="book-head"><h1>${esc(name)}</h1><div class="actions">
    ${selected ? button('wiki-rename','修改主题名','btn small',`data-id="${selected.id}"`) : goBack}
    <a class="link" href="#knowledge/history">更新记录 ↗</a></div></header>
    <div id="review-inbox"></div>
    <div class="wiki-layout ${review?'review':''}">${review?'':topics(data.topics,selected?.id)}
      <div class="stack wiki-main">${related}
        <form id="wiki-search"><input type="search" name="q" aria-label="搜索主题与原文" maxlength="160"
           placeholder="搜索主题与原文" value="${esc(params.q)}">
          <select name="state" aria-label="筛选建议">${options(filter,params.state)}</select>
          <button class="btn">查找</button></form>
        <p class="muted">${data.count} 条原文 · 采纳后仅本人使用。患者说明须另行批准。</p>
        ${data.warnings.map(x=>`<p class="book-gap">${esc(x.title)}　${esc(x.warning)}</p>`).join('')}
        ${lines||empty(params.q?'没有匹配的原文':review?'没有待核对的资料':'暂无主题，上传笔记或文献后会按原文整理')}
        ${paging}</div>
    </div>`
}

export async function wikiView(type, id, current, frame, nav) {
  const review = type==='review'
  const params = { q:'', state: review && !id?'待审核':'全部', offset:0 }
  if (id) params[review?'ref':'topic'] = id
  let run = 0
  reload = async (changes = {}) => {
    if (!current()) return
    const token = ++run
    Object.assign(params, changes)
    const data = await get('wiki',params)
    if (!current() || token!==run) return
    if (!data.changes.length && data.offset && data.offset>=data.count) return reload({offset:0})
    book=data
    frame('knowledge',`${nav}<div class="scroll-pane"><div class="catalog bookcase wiki">${body(data,params,review)}</div></div>`)
    $('#wiki-search select').onchange = later(()=>reload({...values($('#wiki-search')),offset:0}))
  }
  await reload()
}

forms['wiki-search'] = f => reload({...values(f),offset:0})
actions['wiki-page'] = b => reload({offset:book.offset+Number(b.dataset.step)})
const find = b => book.changes.find(x=>x.id===Number(b.dataset.id))
const payload = x => ({id:x.id, revision:x.revision, confirmed:true, request_id:crypto.randomUUID()})

actions['wiki-rename'] = b => {
  const entry = book.topics.find(x=>x.id===Number(b.dataset.id))
  modal('修改主题名',`<form id="wiki-rename" class="stack">${field('主题名','title',entry.title,'maxlength="160" required')}
    <p class="muted">只修改目录中的名称，保留文件和已审核内容。</p>${foot('确认修改')}</form>`)
  $('#wiki-rename').request = payload(entry)
}
forms['wiki-rename'] = async f => {
  await post('wiki-rename',{...f.request, ...values(f)})
  close()
  await reload()
}

actions['wiki-open'] = async b => {
  const item=find(b)
  modal('核对原文', '<p id="preparing-change" role="status">正在整理适用情况与例外…</p>')
  const pending = $('#preparing-change')
  const {fields, row:r, mode, reason, notes} = await post('wiki-suggest', {id:item.id})
  if (!pending.isConnected || !dialog.open) return
  modal('采纳为个人知识',`<form id="wiki-accept" class="stack">
    <div>${source(r)}<p class="muted mt8">${esc(mode)} · ${esc(reason)}</p></div>
    ${notes.length?`<details class="book-log" open><summary>另有 ${notes.length} 处限制，请一并核对</summary>
      ${notes.map(x=>`<p class="prose">页区 ${x.page}　${esc(x.body)}</p>`).join('')}</details>`:''}
    ${privateFields(fields,book)}
    ${r.kind==='冲突' || notes.length ? field('采纳依据或适用差异','reason','','maxlength="500" '+(r.kind==='冲突'?'required':'')):''}
    <p class="muted">确认前请核实原文并移除个案信息。患者不会看到这份内容。</p>
    ${foot('确认仅本人使用')}</form>`,'wide')
  $('#wiki-accept').request = payload(r)
}
forms['wiki-accept'] = async f => {
  const {reason='',...fields} = values(f)
  await post('wiki-review',{...f.request,action:'adopt',fields,reason})
  close()
  toast('已保存，仅本人使用')
  await reload()
}
for (const action of ['reject','disable']) actions['wiki-'+action] = b => {
  const item = find(b), disable = action==='disable', request = payload(item)
  confirmAction(disable?'停用这版知识？':'拒绝这项建议？',
    disable?'以后回答和起草将不再引用这版知识，历史版本保留。':'不采纳这条建议，保留原文和审核记录。',
    async () => {
      await post('wiki-review',{...request, action})
      await reload()
    },disable?'确认停用':'确认拒绝')
}
