import {
  $, actions, area, badge, button, close, empty, esc, field, fileData, foot, format, forms, get,
  go, icon, later, modal, post, state, toast, url, values,
} from './ui.js'

import { filePath } from './file-links.js'
export { filePath }

export const address = (part) => {
  if (!part) return {}
  const [, page, version, section] = /^(\d+)(?:-v(\d+))?(?:-s(\d+))?$/.exec(part) || []
  if (!page) throw Error('没有找到这个原文位置')
  return { page, version, section }
}
const scope = (a) => a ? `data-ref="${esc(a.ref)}" data-version="${a.version}"` : ''
export const askBox = (a) => `<form id="book-ask" ${scope(a)}>
    <textarea name="question" required rows="2" maxlength="1600" aria-label="查阅问题"
      placeholder="${a ? '想查这份资料的哪一部分？' : '复查前要核对哪些材料？笔记和指南有什么不同？'}"></textarea>
    <div><span class="muted">${a ? '仅查当前文件 · v' + a.version : '仅本人可见 · 不读取患者记录'}</span>
    <button class="btn primary">${icon('assistant',16)}${a ? '问这份资料' : '问我的知识库'}</button></div>
    </form><div id="book-results" aria-live="polite"></div>`

function originalWithFocus(body, highlight) {
  return body.split(/(?<=[。！？])|(\n+)/).filter(Boolean).map(line => {
    if (!highlight.some(x => x.quote === line.trim())) return format(line)
    return '<strong class="book-focus">' + format(line) + '</strong>'
  }).join('')
}
function evidence(r) {
  const groups = new Map()
  r.sources.forEach((s,i) => {
    if (!groups.has(s.ref)) groups.set(s.ref, [])
    const highlight = r.focus.filter(x => x.source === i)
    const link = filePath(s.ref, s.place, s.version, s.section)
    groups.get(s.ref).push(`<div><a class="book-source link" href="#${esc(link)}">${esc(s.label)} ↗</a>
      ${s.body.length > 1200
        ? highlight.map(x => `<blockquote>${esc(x.quote)}</blockquote>`).join('') +
          `<details class="book-full" open><summary>核对原文 · ${s.body.length} 字</summary><p class="prose">${originalWithFocus(s.body,highlight)}</p></details>`
        : `<div class="prose">${originalWithFocus(s.body,highlight)}</div>`}</div>`)
  })
  return `<div class="card book-answer stack"><div class="between"><h2>${esc(r.mode)}</h2>
    <span class="muted">${esc(r.reason || r.metrics.model)}</span></div>
    <p>${esc(r.summary)}</p>
    ${r.gaps.map(g => `<p class="book-gap">${esc(g)}</p>`).join('')}
    ${r.choices.map(c => `<a class="link" href="#${esc(filePath(c.ref,1,c.version))}">${esc(c.filename)} · v${c.version} · ${esc(c.created)} · ${esc(c.ref.slice(-5))} ↗</a>`).join('')}
    ${groups.size ? `<div class="book-comparison">${Array.from(groups.values()).map(group => `<section>${group.join('')}</section>`).join('')}</div>` : ''}
    <details class="book-log"><summary>${esc(r.trace.stop)} · ${r.trace.calls.length} 次查阅 · ${r.trace.elapsed_ms} 毫秒</summary>
      <p>每轮读取 ${r.trace.rounds.join(' / ')} 字</p>
      ${r.trace.calls.map(t => `<div>${esc(t.name)}　${esc(Object.entries(t.result).map(([k,v]) => k + ' ' + v).join(' · '))} · ${t.duration_ms} 毫秒</div>`).join('')}</details></div>`
}
forms['book-ask'] = async (f) => {
  const pane = $('#book-results')
  if (f.dataset.pending) return
  const d = values(f)
  if (f.dataset.ref) Object.assign(d, {ref:f.dataset.ref, version:Number(f.dataset.version)})
  f.dataset.pending = '1'
  pane.textContent = '正在核对原文和例外…'
  try {
    const r = await post('file-query', d)
    if (f.isConnected && f.elements.question.value === d.question) {
      pane.innerHTML = evidence(r)
      pane.scrollIntoView({block:'nearest'})
    } else pane.textContent = '问题有改动，请重新提问。'
  } catch (error) {
    pane.textContent = error.message
  } finally {
    delete f.dataset.pending
  }
}

export function overview(count) {
  return `<header class="book-head"><div class="row"><h1>文献资料</h1><span class="muted" id="library-count">${count} 份文档</span></div><div class="actions">
    ${button('book-note',icon('plus',16)+'写笔记')}
    ${button('new-asset',icon('upload',16)+'上传文档','btn primary')}</div></header>`
}
export function management() {
  return `<div class="book-bar">
    <details class="book-manage"><summary>资料管理</summary>
      <div class="row"><a href="#knowledge/wiki">主题</a><a href="#knowledge/review">待审核</a>
        <a href="#knowledge/history">更新记录</a>
        ${button('book-export',icon('download',16)+'导出','btn small')}
        ${button('book-import','导入修订','btn small')}</div>
    </details></div>`
}
export function dropZone(blank) {
  return `<div id="book-drop" class="${blank ? 'blank' : ''}">${icon('upload',blank ? 28 : 17)}
    <div>${blank ? '<h2>从一份笔记或指南开始</h2>' : ''}<p>拖入文件，或${button('new-asset','选择文件','plain link')}<span>MD、TXT、PDF、DOCX、PPTX · 每份 20 MB 以内</span></p></div></div>`
}
export function bindDrop() {
  const el = $('#book-drop')
  if (!el) return
  const board = el.closest('.library-catalog')
  board.ondragover = e => { e.preventDefault(); el.classList.add('active') }
  board.ondragleave = e => { if (!board.contains(e.relatedTarget)) el.classList.remove('active') }
  board.ondrop = later(async e => {
    e.preventDefault()
    el.classList.remove('active')
    const list = Array.from(e.dataTransfer.files)
    if (list.length) documentForm(list)
  })
}
export function documentForm(list = []) {
  modal('上传文档',
    `<form id="library-file" class="stack"><p class="muted">仅本人可查阅。请确认有权使用原件，避免上传患者资料。</p>
      <label class="field"><span>MD、TXT、PDF、DOCX、PPTX · 每份最大 20 MB</span>
        <input name="file" type="file" accept=".md,.txt,.pdf,.docx,.pptx" required multiple></label>
      ${field('文档标题', 'title', '', 'placeholder="留空使用文件名" maxlength="240"')}
      <div id="file-selection" class="muted"></div>
      ${foot('上传文档')}</form>`)
  const f = $('#library-file')
  const input = f.elements.file
  input.onchange = () => {
    f.elements.title.closest('label').hidden = input.files.length > 1
    $('#file-selection').textContent = input.files.length > 1 ? Array.from(input.files, v=>v.name).join('、') : ''
  }
  if (list.length) {
    const transfer = new DataTransfer()
    list.forEach(v => transfer.items.add(v))
    input.files = transfer.files
    input.onchange()
  }
}
actions['book-note'] = () => modal('写笔记', `<form class="stack" id="book-note">
  ${field('标题','title','','required maxlength="100"')}
  ${area('正文','body','','rows="10" required maxlength="200000" placeholder="写下常用的核对方法、适用情况和例外。支持 Markdown。"')}
  <p class="muted">仅本人查阅。患者说明需要单独审核。</p>${foot('保存笔记')}</form>`, 'large')
forms['book-note'] = async f => {
  const { title, body } = values(f)
  const name = title.trim().replace(/[\\/:*?"<>|]/g, '-') + '.md'
  await upload([{ file:new File([body],name), title }], f)
}
forms['library-file'] = async f => {
  const list = Array.from(f.elements.file.files)
  await upload(list.map(file => ({file, title:list.length === 1 ? f.elements.title.value : ''})), f)
}
async function upload(pending, f, resolve = {}, batch = pending.length > 1) {
  let last
  while (pending.length && f.isConnected) {
    const {file, title} = pending[0]
    const data = await fileData(file)
    const r = await post('asset-upload', { title, ...data, ...resolve })
    if (!f.isConnected) return
    if (r.collision) {
      modal('同名文件，内容不同',`<form id="book-collision" class="stack">
        <p class="prose">${esc(file.name)} 与以下文件同名。保存新版会保留旧版原件，已引用的经验和说明需重新审核。</p>
        ${r.collision.map((x,i)=>`<label class="check-line"><input type="radio" name="choice" value="${i}" ${i===0?'checked':''}>${esc(x.filename)} · v${x.head} · ${esc(x.ref.slice(-5))}</label>`).join('')}
        <footer class="dialog-footer">${button('close','取消')}<button class="btn" value="new">另存一份</button><button class="btn primary" value="update">保存为新版</button></footer></form>`)
      forms['book-collision'] = async (form,b) => {
        const x = r.collision[Number(values(form).choice)]
        await upload(pending, form, b?.value === 'new' ? {separate:true} : {replace:x.ref, head:x.head},batch)
      }
      return
    }
    pending.shift()
    last = r
    resolve = {}
  }
  if (!last || !f.isConnected) return
  close()
  if (last.duplicate) toast('相同内容已导入，已打开原版本')
  go(batch ? 'knowledge/literature' : filePath(last.ref,1,last.version))
}
actions['book-export'] = () => {
  modal('导出我的知识库', `<div class="stack">
    <p class="prose">导出可查阅的资料、主题、个人知识、偏好、说明副本、来源清单与更新记录。不会导出患者档案、聊天和登录配置。</p>
    <label class="check-line"><input id="with-originals" type="checkbox">已核实文件不含个案及隐私，允许同时带走可查阅原件</label>
    <p class="muted">疑似个案、含凭证或待复核的内容会跳过。请打开 INDEX.md 核对。完整恢复还需工作库备份。</p>
    <footer class="dialog-footer">${button('close','取消')}<a download class="btn primary" href="${url('file-export')}">下载知识库</a></footer></div>`)
  $('#with-originals').onchange = e => {
    $('dialog a[download]').href = url('file-export',e.target.checked ? {originals:1,confirmed:1} : {})
  }
}

actions['book-import'] = () => {
  modal('导入外部修订',`<form id="book-import" class="stack">
    <p class="prose">选择改好的 Markdown 或导出目录的 ZIP。编辑时请在正文标记内修改，保留标记以便核对版本。</p>
    <label class="field"><span>修订文件 · 最多 20 MB</span>
      <input type="file" name="file" required accept=".md,.zip"></label>
    <p class="muted">只读取 Markdown，忽略原件、索引、更新记录和文件中的权限声明。未识别的笔记会作为新稿。</p>
    <p class="book-gap">请先去除个案与凭证。导入只放入待审核，不会替换原文或批准患者说明。</p>
    ${foot('导入待审核')}</form>`)
  $('#book-import [name=file]').onchange = () => { $('#book-import').request = null }
}
forms['book-import'] = async f => {
  const file = f.elements.file.files[0]
  if (!file) return
  const input = await fileData(file)
  if (!f.isConnected || f.elements.file.files[0]!==file) return
  const data = await post('file-import',{...input,confirmed:true,request_id:f.request ||= crypto.randomUUID()})
  if (!f.isConnected) return
  modal('修订已核对',`<div class="stack">
    <p class="prose">新增 ${data.added} 项待审核，${data.unchanged} 项与原文一致，${data.duplicate} 项已处理或已暂存。${data.skipped?'另有 '+data.skipped+' 项正文为空，未导入。':''}</p>
    <p class="muted">现有版本与患者权限保持原样。</p>
    <footer class="dialog-footer">${button('close','关闭')}${button('review-changes','查看待审核','btn primary')}</footer></div>`)
}
actions['review-changes'] = () => { close(); return go('knowledge/review') }

export async function changes(current, frame, nav) {
  const [log, review] = await Promise.all([get('file-history'),get('wiki-history')])
  const items = [...review,...log].sort((a,b) => b.created.localeCompare(a.created))
  if (!current()) return
  const list = items.map(x => {
    const title = esc(x.title || '未引用的文件已删除')
    const link = x.ref ? esc(filePath(x.ref,x.page,x.version,x.section)) : 'knowledge/wiki/' + x.topic
    return `<li><time>${esc(x.created)}</time><div>${x.title?`<a class="link" href="#${link}">${title}${x.version?' · v'+x.version:''}</a>`:title}
       <p class="muted">${esc(x.detail || x.actor)}</p></div>${badge(x.action)}</li>`
  }).join('')
  frame('knowledge',`${nav}<div class="scroll-pane"><div class="catalog"><div class="book-head"><h1>更新记录</h1>
    <a href="#knowledge/literature" class="link">返回文件</a></div>
    ${list?`<ul class="book-history">${list}</ul>`:empty('暂无文件更新')}</div></div>`,'knowledge')
}
export function fileTag(a) {
  if (a.disabled) return badge('已停用')
  const label = a.parse_state || a.state
  return badge(label, label==='可查阅'?'good':label==='失败'?'bad':label==='部分可读'?'warn':'')
}
export function versions(a) {
  const active = a.current === a.version
  const head = a.head === a.version
  const v = a.versions.find(x=>x.version === a.version)
  const busy = v.job && !v.job.finished
  const status = !head && !active ? '历史版本' : active ? '当前版' : '待核对版本'
  const link = (i, label) => `<a class="link" href="#${filePath(a.ref,1,i)}">${esc(label)} ↗</a>`
  const action = (k,l, attrs='') => button('asset-state',l,'btn small',`data-state="${k}" ${attrs}`)
  return `<section class="card stack book-intro">
    <div class="between"><div class="row">${fileTag(a)}${badge(status)}
    <b>${esc(a.category)} · v${a.version}</b>
    ${a.supplements?link(a.supplements,'据 v'+a.supplements+' 补录'):''}</div>
    <div class="actions">
      ${active && !a.disabled && a.page?.body?.trim() && a.state==='已就绪'
        ?`<a class="btn" href="#knowledge/personal/from-${esc(a.ref)}/${a.page.page}">整理为知识</a>`:''}
      ${a.filename ? `<a href="${url('original', {ref:a.ref,version:a.version})}" class="btn primary">${icon('download',16)}下载原文件</a>`:''}
    </div></div>
    <div class="muted">${esc(a.filename || '原件未提供')} · ${esc(a.meta.size || '')}${a.meta.chars?' · '+a.meta.chars+' 字':''}
      ${a.meta.count && a.category!=='DOCX'?' · '+a.meta.count+(a.category==='PPTX'?' 张幻灯片':' 页区'):''}
      · ${esc(a.engine || a.parse_state)} · ${esc(v.author)}　${esc(v.created)}</div>
    ${a.error || a.missing.length?`<p class="book-gap">${esc(a.error || '提取内容不完整。')}${a.missing.length?' 请核对页区 '+a.missing.join('、')+'。':''}</p>`:''}
    ${v.job?.finished && v.job.error && v.job.error !== a.error ? `<p class="book-gap">重新解析未采用 · ${esc(v.job.error)}</p>`:''}
    ${busy?`<p role="status" class="muted">${v.job.started?'正在解析，请稍候…':'排队中…'} 可离开页面，完成后从列表查阅。</p>`:''}
    ${!active && a.current ? `<p>此版本不参与新回答。${link(a.current,'打开当前版 v'+a.current)}</p>`:''}
    ${active && !head ? `<p>新版本暂未替换当前原文。${link(a.head,'查看 v'+a.head)}</p>`:''}
    <div class="row book-actions">
      ${active && !a.disabled && a.state==='已就绪'?`<a href="#knowledge/review/${esc(a.ref)}" class="btn small">核对本版差异</a>`:''}
      ${head && !a.disabled && a.uploaded ? action('retry','重新解析',busy?'disabled':''):''}
      ${head && !a.disabled && ['失败','部分可读'].includes(a.parse_state) && !busy ?button('supplement','人工补录','btn small'):''}
      ${a.current && active? (a.disabled ? action('enable','恢复查阅'): action('disable','停用文件')):''}
      ${a.head===1 && !a.dependencies.length && !busy?action('delete','删除'):''}
    </div>
    <details class="book-log" ${a.versions.length>1?'open':''}><summary>版本与引用 · ${a.versions.length} 版 · ${a.dependencies.length} 条依赖</summary>
    ${a.versions.map(x=>`<div>${link(x.version,'v'+x.version+' '+x.title)} · ${esc(x.state)}　${esc(x.created)}
      ${x.version===a.current?' · 当前':''}</div>`).join('')}
    ${a.dependencies.map(x=>`<div><a class="link" href="#knowledge/personal/${x.item}/${x.version}">${esc(x.title)} · v${x.version}</a>
      源自文件 v${x.origin_version} · ${x.active?'使用中':'未生效'}</div>`).join('')}
    <p class="book-digest">${a.sha256?'SHA-256　'+esc(a.sha256):'旧版原件无校验值'}</p></details>
    </section>`
}
export function documentBody(a, pageContent) {
  const layout = a.page ? `<div class="book-reader">
    <nav class="book-outline" aria-label="文件目录"><h3>文件目录</h3>
    ${a.outline.map(x=>`<a href="#${filePath(a.ref,x.page,a.version,x.id)}"
      class="${a.section?Number(a.section)===x.id?'chosen':'':x.page===a.page.page?'chosen':''}">${esc(x.path || '第 '+x.page+' 页区')}
      <small>${a.category==='DOCX'?'第 '+x.paragraph+' 段':a.category==='PPTX'?'幻灯片 '+x.page:'页区 '+x.page}</small></a>`).join('')}</nav>
      ${pageContent(a)}</div>`
    : `<div class="card">${a.parse_state==='失败'?'<h3 class="danger">解析失败</h3><p class="muted mt8">未取得可靠正文，请核对原件或补录。</p>':'取得正文后可查阅。'}</div>`
  return versions(a)+(a.page && a.version===a.current && !a.disabled ? askBox(a) : '')+layout
}
export function originalText(a) {
  const parts = a.outline.filter(x=>x.page===a.page.page)
  const target = parts.find(x=>x.id===Number(a.section))
  if (!target) return esc(a.page.body) || empty('此页区没有正文。')
  const title = target.path.split(' / ').at(-1)
  let index = target.offset ?? (title ? a.page.body.indexOf(title) : 0)
  if (index<0) index=0
  const end = parts[parts.indexOf(target)+1]?.offset || a.page.body.length
  return esc(a.page.body.slice(0,index))+`<mark class="target">${esc(a.page.body.slice(index,end))}</mark>`+esc(a.page.body.slice(end))
}
export function watchFile(a, current) {
  if (a.section) $('.document-text .target')?.scrollIntoView({block:'nearest'})
  actions.supplement = () => {
    modal('人工补录',`<form id="book-supplement" class="stack">
      <p>请逐页核对原件，录入完整内容。确认后将保存为新版本，原文件 v${a.version} 保留。</p>
      ${area('完整正文','body',a.page && a.meta.count===1?a.page.body:'','required rows="12" maxlength="200000"')}
      ${foot('确认补录')}</form>`,'large')
    const id = crypto.randomUUID()
    forms['book-supplement'] = async f => {
      const r = await post('file-supplement',{ref:a.ref,head:a.head,confirmed:true,request_id:id,...values(f)})
      if (f.isConnected) go(filePath(a.ref,1,r.version))
    }
  }
  const v = a.versions.find(x=>x.version===a.version)
  if (!v.job || v.job.finished) return
  const tick = later(async () => {
    if (!current()) return
    const result = await get('asset',{ref:a.ref,version:a.version})
    if (!current()) return
    const fresh = result.versions.find(x=>x.version===a.version)
    if (!$('#popup').open && !$('#book-ask textarea')?.value && (fresh.job?.finished || fresh.state !== v.state)) {
      await state.render()
    } else setTimeout(tick,1400)
  })
  setTimeout(tick,900)
}
