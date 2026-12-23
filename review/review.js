const $ = (selector) => document.querySelector(selector)
const data = JSON.parse($('#raw').textContent)
$('#raw').remove()
const { entries, summary, pairs, goals, steps, gallery, modes } = data
const pages = ['核对结果', '原版与本地', '本地交互', '同题问答', '输入对照', '数据清单']
const questions = ['入组后查随访', '医生问功能', '医生确认派卷', '提交后查数量', '核对填答', '查个人预约']
const refs = Object.keys(goals)
const tagLabel = {
  Q1: '随访任务',
  Q2: '任务数',
  Q3: '最近问卷',
  Q4: '个人预约',
  C1: '尚未提交',
  C2: '仍待完成',
  C3: '更换选择',
  C4: '同家庭换成员',
  C5: '同成员换项目',
  C6: '医生查档案和测评',
  C7: '仅返回数字',
}
const s = { page: 0, pair: 0, screen: 0, step: 0, mode: 0, ref: 0, trial: 0 }
const e = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (x) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[x],
  )
const pick = (key, index, label) =>
  `<button data-key="${key}" data-idx="${index}" aria-pressed="${s[key] === index}">${e(label)}</button>`
const choices = (key, items) => items.map((v, i) => pick(key, i, v)).join('')
const menu = (key, items, label) =>
  `<select data-key="${key}" aria-label="${label}">${items.map((v, i) => `<option value="${i}" ${s[key] === i ? 'selected' : ''}>${e(v)}</option>`).join('')}</select>`
const jump = (page, text) => `<button data-key="page" data-idx="${page}">${text}　→</button>`
const intro = (title, desc) =>
  `<section class="intro"><small>疾病管理　/　${pages[s.page]}</small><h1>${title}</h1><p>${desc}</p></section>`
const score = (x) => x.hits + ' / ' + x.total
const tag = (text, good = true) => `<span class="chip ${good ? '' : 'warn'}">${text}</span>`
const localTests = summary.controls
const answer = (label, content, other = '') =>
  `<article class="card answer"><h3 class="row spread">${label}</h3><pre>${e(content)}</pre>${other}</article>`
const primary = Object.entries(modes)
const outcome = (x) => (x.error ? tag('连接失败', false) : tag(x.passed ? '命中' : '需复核', x.passed))
function overview() {
  const flow = [
    ['新成员加入肺癌全病程管理 v1', '首个后台作业完成，患者旅程为空，任务数为 0。'],
    ['医生核对功能后确认派发', '单题问卷只进当前成员的任务清单。重复确认没有增加任务。'],
    ['患者提交选择，医生查看结果', '已完成 1 项，新增打卡和量表各 1 份。体验问卷不计分，测评记录仍为 0。'],
    ['同一会话继续核对', '查任务、复述原题和所选项、明确未登记个人预约。没有生成额外任务。'],
  ]
  return (
    intro(
      '医患双端与 AI 交互核对',
      '基于 12 月 21 日授权试用记录，使用独立工作库重走建档、入组、派卷、填答和咨询。页面交互与模型回答分开核对。',
    ) +
    `<section class="grid summary"><article class="card"><div class="row spread"><h2>同一个案的两端流转</h2>${tag('浏览器实测')}</div>
 <ol class="story">${flow.map(([h, t], i) => `<li><span class="dot">${i + 1}</span><span><b>${h}</b>${t}</span></li>`).join('')}</ol>
 <div class="cta">${jump(1, '对照 ' + gallery.length + ' 组界面')}${jump(2, '查看实测截图')}</div></article>
 <article class="card"><div class="row spread"><h2>同一模型，改变输入数据</h2>${tag('4 题 × ' + data.trials + ' 轮')}</div>
 <p>柱长表示命中预设事实核对点的次数。</p><div class="bars">${primary.map(([k, v]) => `<div class="bar"><span>${v}</span><div class="track ${k === 'combined' ? 'highlight' : ''}"><span style="width:${(summary[k].hits / summary[k].total) * 100}%"></span></div><strong>${score(summary[k])}</strong></div>`).join('')}</div>
 <p>结构化记录能提供任务数和填答。随访分组需要匹配入组版本的方案原文。另有 ${score(localTests)} 项合成对照命中。</p>
 <div class="cta">${jump(3, '对照原答与本地回复')}${jump(4, '逐轮查看输入')}</div></article></section>
 <div class="callout block">这组实验只说明本机复刻在这些题上的表现。原版是否使用 0.7B 模型、每轮是否检索或如何调用工具，现有页面证据均无法确定。第 4 题在缺数据时也可能命中，不能单靠这道题证明读到了预约记录。</div>
 <section class="card block"><h2>证据与差异</h2><div class="scroll"><table><thead><tr><th>范围</th><th>可核对的事实</th><th>仍有差异的地方</th></tr></thead><tbody>
 <tr><td>页面</td><td>${gallery.length} 组原图与本地图，${data.windows} 组视口检查</td><td>图标和插画本地绘制。短信、滑块、实名与历史会话使用本地替代或留空。</td></tr>
 <tr><td>医患状态</td><td>单份虚构档案、1 次入组、1 份单选问卷</td><td>归档状态显示原站阶段和 3 条推荐。新填卷不会自动判定疾病阶段。</td></tr>
 <tr><td>AI</td><td>${e(data.model)}，实际请求 ${entries.length} 次，按回答核对事实</td><td>派发由本机程序校验后执行。只对已授权样本负责，未做临床准确率测试。</td></tr>
 <tr><td>资料</td><td>${data.signatures} 份来源文件校验，原件和界面页区独立保留</td><td>原站解析失败的 1 份文献无正文，未补写。可见汇总人数不对应可访问的病历。</td></tr></tbody></table></div>
 <details><summary>展开浏览器核验项目（${data.checks.length} 组）</summary><ol>${data.checks.map((t) => `<li>${e(t)}</li>`).join('')}</ol></details></section>`
  )
}
function figure(x, k, label) {
  return `<figure><figcaption><b>${label}</b></figcaption><button class="visual" data-img="${k}" title="点击放大"><img src="${x[k]}" alt="${e(x.title + ' ' + label)}"></button></figure>`
}
function visual(single = false) {
  const key = single ? 'step' : 'screen'
  const items = single ? steps : gallery,
    x = items[s[key]],
    mobile = single
      ? ['患者'].includes(x.title.slice(0, 2))
      : x.key.startsWith('p-') && x.key !== 'p-task-wide'
  const controls = `<div class="row tabs spread"><div class="row">${pick(key, (s[key] + items.length - 1) % items.length, '上一张')}${menu(
    key,
    items.map((a, i) => `${i + 1} / ${items.length}　${a.title}`),
    '选择界面',
  )}${pick(key, (s[key] + 1) % items.length, '下一张')}</div>
 ${single ? '' : `<div class="row">${choices('mode', ['并排', '叠加拖动'])}</div>`}</div>`
  const body = single
    ? `<div class="${mobile ? 'mobile' : ''}">${figure(x, 'current', x.title)}</div>`
    : s.mode === 0
      ? `<div class="grid ${mobile ? 'pair-mobile' : ''}">${figure(x, 'old', '原版 · 12 月 21 日')}${figure(x, 'current', '本地复刻 · 12 月 22 日')}</div>`
      : `<div class="range"><b>原版</b><input id="slide" type="range" aria-label="原版占比" min="0" max="100" value="50"><b>本地复刻</b></div>
 <div class="viewer stage ${mobile ? 'mobile' : ''}"><img alt="本地复刻" src="${x.current}"><div class="layer" style="clip-path: inset(0 50% 0 0)"><img alt="原版" src="${x.old}"></div><div id="handle"></div></div>`
  return (
    intro(
      single ? '医患交互实测' : '逐页对照界面',
      single
        ? '仅展示本机测试截图。页面出现的成员、测试题和上传资料均为虚构。'
        : '原版图片已遮挡身份与共享会话。并排时点击图片放大，叠加时拖动滑杆核对位置。',
    ) +
    controls +
    body +
    (single ? '' : `<p class="callout note block">${e(x.note)}</p>`)
  )
}
function dialogues() {
  const pair = pairs[s.pair]
  const detail =
    pair.check === null
      ? tag(pair.tag === 'D-确认' ? '本地校验回执' : '真实模型')
      : tag(pair.check ? '事实命中' : '需复核', pair.check)
  return (
    intro(
      '同题回答，按实际顺序回放',
      '左侧保留授权归档中的回答，右侧来自浏览器在本地同一患者会话或同一医生个案会话的实际操作。原答只用于对照。',
    ) +
    `<div class="row tabs">${choices(
      'pair',
      questions.map((x, i) => i + 1 + '　' + x),
    )}</div>
 <div class="card question"><small>${pair.tag.startsWith('Q') ? '患者 AI 咨询' : '医生个案助手'}　/　${questions[s.pair]}</small>${e(pair.question)}</div>
 <div class="grid block">${answer('原版回复', pair.original)}${answer('本地回复' + detail, pair.local)}</div>
 <div class="callout block">${e(pair.note)}</div>`
  )
}

function experiments() {
  const ref = refs[s.ref]
  const rows = entries.filter((x) => x.ref === ref && x.trial === s.trial + 1)
  const question = rows[0].question
  const cards = rows
    .map((x) => {
      const m = x.metrics
      const meta = m
        ? `首字 ${m.first_ms} ms　总计 ${m.total_ms} ms　输入 / 输出 ${m.prompt_tokens ?? '—'} / ${m.completion_tokens ?? '—'} tokens`
        : '无耗时记录'
      return answer(
        e(modes[x.mode]) + outcome(x),
        x.error || x.answer,
        `<div class="meta">${meta}</div>
  <details><summary>查看本轮提供的资料</summary><pre>${e(JSON.stringify(x.context, null, 2))}</pre></details>`,
      )
    })
    .join('')
  const counter = ref.startsWith('C')
  return (
    intro(
      '哪些输入对回答有用',
      '固定同一题的系统指令、模型与生成参数，逐轮改变记录和匹配资料。每次独立提问，历史为空。Q1 在派卷前，Q2 至 Q4 在填答后。其他题用于检验记录改变和不同入组的隔离。',
    ) +
    `<div class="row tabs spread">${menu(
      'ref',
      refs.map((r) => r + '　' + tagLabel[r]),
      '选择对照题',
    )}<div class="row">${choices(
      'trial',
      Array.from({ length: data.trials }, (_, i) => '第 ' + (i + 1) + ' 轮'),
    )}</div></div>
 <div class="question card"><small>${ref}　${counter ? '本地合成对照，使用联合输入' : '原版同题，四组输入'}</small>${e(question)}</div>
 <div class="callout block">核对条件　${e(goals[ref])}</div>
 <div class="${counter ? '' : 'grid'} block">${cards}</div>
 <section class="card block"><h2>实验条件与边界</h2>
 <p>${e(data.model)}，温度 ${data.temperature}，最大输出 ${data.limit} tokens。每次只记录可见回复和用时，不保存推理过程。输入只有系统指令、日期、用户问题及所选数据。完整请求保存在本地对照目录。</p>
 <div class="scroll"><table><thead><tr><th>分组</th><th>事实命中</th><th>请求失败</th><th>首字中位数</th><th>总时长中位数</th></tr></thead><tbody>
 ${Object.entries(summary)
   .map(
     ([key, v]) =>
       `<tr><td>${key === 'controls' ? '合成对照' : modes[key]}</td><td>${score(v)}</td><td>${v.failed_requests}</td><td>${v.first_ms} ms</td><td>${v.total_ms} ms</td></tr>`,
   )
   .join('')}</tbody></table></div>
 <p class="block">“仅匹配资料”在第 2 至 4 题没有选到适用资料，输入与“仅问题”一致。命中按字段、数字、题面及未登记语义核对。第 1 题还要逐行匹配引用。不同轮次是同一小组问题的重复测量，不能折算为临床准确率，亦不能代表其他病种。</p></section>`
  )
}
function materials() {
  const docs = data.documents
  const count = data.counts
  const totals = (k) => docs.reduce((n, x) => n + (x[k] || 0), 0)
  return (
    intro(
      '本机对照所用资料',
      '授权范围为试用租户可见的非个人业务资料和指定虚构档案。原始归档与应用工作库分开，解析页区和原件页码分别列出。',
    ) +
    `<section class="grid"><div class="card"><h2>方案与指标</h2><p>管理方案 ${count.program} 个，含历史版本 ${count.version} 个。当前阶段 ${count.current_stages} 个，全部版本共 ${count.stage} 个。非空指标 ${count.metric} 个。</p></div>
 <div class="card"><h2>知识空间</h2><p>3 份量表共 24 题，已发布患教 1 篇。${docs.length} 份文献，${docs.filter((x) => x.sha256).length} 份可核对原件。共 ${totals('count')} 个页区，含 ${totals('empty')} 个无独立正文的页区。</p></div></section>
 <section class="card block"><h2>文献清单</h2><div class="scroll"><table><thead><tr><th>文献</th><th>状态</th><th>原版页区</th><th>空页区</th><th>原件页数</th><th>核对说明</th></tr></thead><tbody>
 ${docs.map((x) => `<tr><td>${e(x.title)}</td><td>${tag(e(x.state), x.state === '已就绪')}</td><td>${x.count || '—'}</td><td>${x.count ? x.empty : '—'}</td><td>${x.pdf_pages || '—'}</td><td><small>${e(x.recover)}</small></td></tr>`).join('')}</tbody></table></div>
 <details><summary>原件 SHA-256 校验值</summary>${docs
   .filter((x) => x.sha256)
   .map((x) => `<pre>${e(x.title)}\n${x.sha256}</pre>`)
   .join('')}</details>
 </section>
 <div class="callout note block">原版页区可能合并多页、折叠表格或没有单独的文字内容。匹配页区只用于回到原文核对。原件缺失时保留原站的失败状态。</div>`
  )
}
const sections = [overview, () => visual(false), () => visual(true), dialogues, experiments, materials]
function render() {
  $('#pages').innerHTML = choices('page', pages)
  $('#body').innerHTML = sections[s.page]()
  $('#mark').textContent = '本机生成　' + data.time + '　·　' + data.run
}
function change(key, index) {
  const reset = key === 'page'
  s[key] = index
  render()
  if (reset) window.scrollTo(0, 0)
}
document.addEventListener('click', (event) => {
  const b = event.target.closest('button')
  if (!b) return
  if (b.dataset.key) change(b.dataset.key, Number(b.dataset.idx))
  if (b.dataset.img) {
    const img = $('dialog img')
    img.src = b.querySelector('img').src
    img.alt = b.querySelector('img').alt
    $('dialog').showModal()
  }
  if (b.id === 'dismiss') $('dialog').close()
})
document.addEventListener('change', (event) => {
  const select = event.target
  if (select.matches('select[data-key]')) change(select.dataset.key, Number(select.value))
})
document.addEventListener('input', (event) => {
  if (event.target.id === 'slide') {
    const value = event.target.value
    $('.layer').style.clipPath = `inset(0 ${100 - value}% 0 0)`
    $('#handle').style.left = value + '%'
  }
})
render()
