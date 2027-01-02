import {
  $, actions, area, badge, button, close, confirmAction, esc, field, foot, forms, get, icon, modal,
  options, patientUrl, post, state, toast, url, values,
} from './ui.js'

export function launch(eid = '', plan = '') {
  return button('start-followup', icon('plus', 16) + '发起随访', 'btn primary',
    `data-eid="${eid}" data-plan="${plan}"`)
}

const expiry = date => {
  const start = new Date((date > state.today ? date : state.today) + 'T00:00:00Z')
  start.setUTCDate(start.getUTCDate() + 2)
  return start.toISOString().slice(0, 10) + 'T23:59'
}

// 只在需要原件时读取本次入组的转交材料。切换收件人会立刻清空旧结果。
export const reportHint = '<aside class="received-reports" aria-live="polite" hidden></aside>'
export async function checkReports(f, eid) {
  const pane = $('.received-reports', f)
  const submit = $('[type=submit]', f)
  const ticket = {}
  f.reportTicket = ticket
  f.reportTarget = eid
  f.latestReport = undefined
  pane.hidden = !eid
  pane.replaceChildren()
  submit.disabled = !!eid
  if (!eid) return
  pane.textContent = '正在核对本次入组已收的报告…'
  try {
    const result = await get('received-reports', { eid })
    if (!f.isConnected || f.reportTicket !== ticket) return
    f.latestReport = result.latest
    pane.hidden = !result.count
    pane.innerHTML = result.count ? `<b>患者已主动交过 ${result.count} 份报告</b>
      <p>先核对${result.count > result.files.length ? '最近三份' : ''}原件，避免重复催交。</p>
      ${result.files.map(x => `<a href="${url('attachment', { id: x.file, preview: 1 })}" target="_blank" rel="noopener">
        ${esc(x.name)} ↗<small>回执 ${x.receipt} · ${x.created.slice(0, 10)} 收到 · ${x.occurred ? '报告日期 ' + esc(x.occurred) : '报告日期待补充'}</small></a>`).join('')}` : ''
    submit.disabled = false
  } catch {
    if (!f.isConnected || f.reportTicket !== ticket) return
    pane.innerHTML = '暂时无法核对已收材料。<button type="button" class="plain">重新核对</button>'
    $('button', pane).onclick = () => checkReports(f, eid)
  }
}

async function sendTask(f, endpoint, params) {
  try {
    await issued(await post(endpoint, { ...params, reviewed_report: f.latestReport }))
  } catch (err) {
    if (f.reportTarget && err.status === 409 && f.isConnected) {
      await checkReports(f, f.reportTarget)
      $('.received-reports', f).scrollIntoView({ block: 'nearest' })
    }
    throw err
  }
}

actions['start-followup'] = async b => {
  const { eid, plan } = b.dataset
  const [people, library, bench] = await Promise.all([get('recipients'), get('library'), plan && get('workbench')])
  if (!b.isConnected) return
  const scheduled = plan && bench.due_plans.find(x => x.id === Number(plan) && x.eid === Number(eid))
  if (plan && !scheduled) throw new Error('安排已更新，请刷新工作台')
  if (!people.length) return modal('发起随访', '<p>暂无在管患者</p><a href="#people" class="btn space">患者管理</a>', 'small')
  const date = scheduled?.due || state.today
  const recipient = p => `${p.name} · ${p.code} · ${p.program} v${p.ver} · ${p.started.slice(0, 10)} 入组`
  modal('发起随访', `<form id="create-followup" class="stack" data-plan="${plan}">
    <label class="field"><span>收件人和项目</span><select name="eid" required ${eid ? 'disabled' : ''}>
      ${options([['', '选择在管患者'], ...people.map(p => [p.eid, recipient(p)])], eid)}</select></label>
    <div class="form-grid">${field('任务日期', 'due', date, 'required', 'date')}
    ${field('截止时间', 'expires', expiry(date), 'required', 'datetime-local')}</div>
    <label class="field"><span>任务类型</span><select name="kind">${options([
      ['survey', '单题问卷'], ['monitor', '居家监测'], ['scale', '标准量表'], ['article', '患教阅读'], ['instruction', '医生嘱托'], ['report', '仅上传报告'],
    ], scheduled ? 'instruction' : 'survey')}</select></label>
    <div id="content-fields" class="stack"></div>
    <label id="upload-toggle" class="check-line"><input name="allow_upload" type="checkbox">同时要求上传报告</label>
    ${field('材料提示', 'upload_hint', '', 'maxlength="240" placeholder="需要提交的材料"')}
    ${reportHint}
    ${foot('生成随访链接')}</form>`)
  const f = $('#create-followup')
  const inputs = f.elements
  async function monitor() {
    const target = $('#monitor-fields')
    if (!target) return
    const id = inputs.eid.value
    f.metrics = []
    target.textContent = id ? '正在读取项目指标…' : '请先选择患者和项目'
    if (!id) return
    try {
      const fields = await get('monitor-fields', { eid: id })
      if (!target.isConnected || inputs.eid.value !== id) return
      f.metrics = fields
      target.innerHTML = fields.length ? '<b>收集哪些指标？</b><p class="muted">患者可一次填写多次测量。</p>' +
        fields.map((m, i) => `<label class="check-line"><input type="checkbox" name="measurement" value="${i}" ${fields.length === 1 ? 'checked' : ''}>
          ${esc(m.label)} ${esc(m.unit)}${m.type === 'enum' ? ' · ' + esc(m.options.join(' / ')) : ''}</label>`).join('')
        : '请先在随访方案的「观测指标」中添加并启用所需项目。'
    } catch (e) {
      if (target.isConnected) target.textContent = e.message
    }
  }
  const hint = () => {
    const report = inputs.kind.value === 'report'
    $('#upload-toggle').hidden = report
    inputs.upload_hint.closest('label').hidden = !report && !inputs.allow_upload.checked
    checkReports(f, report || inputs.allow_upload.checked ? inputs.eid.value : '')
  }
  inputs.eid.onchange = () => { monitor(); hint() }
  function change() {
    const k = inputs.kind.value
    const matches = library.filter(x => x.kind === k && ['已发布', '启用'].includes(x.state))
    const title = k === 'report' ? '上传报告' : k === 'monitor' ? '居家监测记录' : scheduled ? '随访提醒' : ''
    $('#content-fields').innerHTML = ['scale', 'article'].includes(k)
      ? `<label class="field"><span>选择内容</span><select required name="version">${options([
        ['', matches.length ? '请选择' : '暂无可用内容'], ...matches.map(x => [x.ref + ':' + x.current, x.title + ' · v' + x.current]),
      ], '')}</select></label><div id="edition-preview"></div>`
      : field('标题', 'title', title, 'required maxlength="160"') +
        (k === 'monitor' ? '<div id="monitor-fields"></div>' :
          k === 'instruction' ? area('嘱托内容', 'body', scheduled?.content || '', 'required rows="4" maxlength="3000"') :
          k === 'survey' ? field('题目', 'question', '', 'required maxlength="500"') +
            area('选项（每行一个）', 'choices', '', 'required rows="3"') : '')
    hint()
    if (k === 'monitor') monitor()
  }
  inputs.due.onchange = () => { if (inputs.due.value) inputs.expires.value = expiry(inputs.due.value) }
  inputs.allow_upload.onchange = hint
  inputs.kind.onchange = change
  $('#content-fields').onchange = async e => {
    if (e.target.name !== 'version') return
    const target = $('#edition-preview')
    target.replaceChildren()
    const [ref, ver] = e.target.value.split(':')
    if (!ref) return
    try {
      const item = await get('asset', { ref })
      const v = item.versions.find(x => x.ver === +ver)
      if (!v || e.target.value !== ref + ':' + ver) return
      target.innerHTML = `<details><summary>预览 · v${ver}</summary><div class="prose mt8">${esc(v.info.questions?.map(
        q => q.label + '\n' + q.options.map(x => x.label).join(' / ')).join('\n\n') || v.content)}</div></details>`
    } catch {
      target.textContent = '预览失败，请重新选择'
    }
  }
  change()
}

forms['create-followup'] = async f => {
  const d = values(f)
  if (d.kind === 'monitor') {
    d.fields = new FormData(f).getAll('measurement').map(i => f.metrics[i])
    if (!d.fields.length) throw new Error('请勾选需要收集的指标')
  }
  if (d.version) [d.ref, d.ver] = d.version.split(':')
  if (d.choices) d.options = d.choices.split('\n').map(x => x.trim()).filter(Boolean)
  await sendTask(f, 'followup-create', { ...d, confirmed: true, eid: f.elements.eid.value,
    allow_upload: f.elements.allow_upload.checked, plan: f.dataset.plan || undefined })
}

async function issued(item) {
  await state.render()
  if (item.duplicate) {
    modal('已有相同任务', `<a class="btn" href="#case/${item.eid}" data-act="close-case-link">查看个案</a>`, 'small')
    return
  }
  const url = patientUrl(item.link)
  modal('随访链接', `<div class="issued stack">
    <p>截止 ${item.expires.slice(0, 16)}</p>
    <p class="prose">${esc(item.message)}</p>
    <input readonly id="task-link" aria-label="随访链接" value="${esc(url)}">
    <div class="row">${button('copy-followup', '复制微信文案', 'btn primary')}
      ${button('mark-forwarded', '标记已转发')}</div>
    <div class="between"><span id="link-state" role="status">待转发</span>
      ${button('revoke-followup', '撤销链接', 'plain danger', `data-id="${item.link_id}"`)}</div></div>`)
  actions['copy-followup'] = async b => {
    await navigator.clipboard.writeText(item.message + '\n' + url)
    const link = await post('link-mark', { id: item.link_id, action: 'copied' })
    if (b.isConnected) $('#link-state').textContent = link.forwarded_at ? '已复制 · 已转发' : '已复制'
  }
  actions['mark-forwarded'] = b => mark(b, item.link_id)
}

async function mark(b, id) {
  const link = await post('link-mark', { id, action: 'forwarded' })
  if (!b.isConnected) return
  b.disabled = true
  $('#link-state').textContent = link.copied_at ? '已复制 · 已转发' : '已转发'
}

export function forwarding(links) {
  return links.map(x => `<div class="link-trace">
    <span>截止 ${x.expires.slice(0, 16)}</span>
    ${x.revoked_at ? badge('已撤销') : x.consumed_at ? badge('已提交', 'good') : x.expired ? badge('已过期') : ''}
    <small>${[x.copied_at && '复制 ' + x.copied_at, x.forwarded_at && '转发 ' + x.forwarded_at].filter(Boolean).join(' · ') || '暂无转发记录'}</small>
  </div>`).join('')
}

export function manage(t, active) {
  const link = t.links[0]
  const valid = link && !link.expired && !link.revoked_at && !t.submitted
  return `${t.upload_hint ? `<p class="space">所需材料　${esc(t.upload_hint)}</p>` : ''}
    ${t.parent_task ? `<p class="muted">补交 · 原任务 #${t.parent_task}</p>` : ''}
    ${forwarding(t.links)}
    <div class="row space">
    ${t.todo ? button('open-todo', '查看处理记录', 'btn', `data-id="${t.todo}"`) : ''}
    ${valid && !link.forwarded_at && active ? button('manual-forward', '标记已转发', 'btn', `data-id="${link.id}"`) + '<span id="link-state"></span>' : ''}
    ${valid && active ? button('revoke-followup', '撤销链接', 'btn danger', `data-id="${link.id}"`) : ''}
    ${active ? button('renew-followup', t.submitted ? '发起补交' : link ? '重发链接' : '生成链接', 'btn primary',
      `data-task="${t.id}" data-last="${link?.id || 0}" data-due="${t.due}" data-sent="${t.submitted ? 1 : 0}" data-eid="${t.eid}" data-upload="${t.allow_upload ? 1 : 0}"`) : ''}</div>`
}

actions['close-case-link'] = b => {
  close()
  location.hash = b.hash
}
actions['manual-forward'] = b => mark(b, b.dataset.id)
actions['revoke-followup'] = b => confirmAction('撤销链接？', '撤销后无法再用此链接提交。', async () => {
  await post('link-revoke', { id: b.dataset.id })
  await state.render()
  toast('链接已撤销')
}, '确认撤销')

actions['renew-followup'] = b => {
  const { task, due, sent, eid, upload, last } = b.dataset
  const supplement = sent === '1'
  modal(supplement ? '发起补交' : '签发新链接', `<form class="stack" id="renew-followup" data-task="${task}">
    ${supplement ? `<label class="field"><span>补交内容</span><select name="kind">
      <option value="">沿用原任务</option><option value="report">仅补交报告</option></select></label>
      ${field('材料提示', 'upload_hint', '', 'maxlength="240"')}` :
      `<input type="hidden" name="expected_link" value="${last}"><p>${+last ? '新链接签发后，旧链接立即失效。' : '生成链接后，请手动转发给患者。'}</p>`}
    ${field('截止时间', 'expires', expiry(due), 'required', 'datetime-local')}
    ${reportHint}
    ${foot(supplement ? '确认补交' : '确认签发')}</form>`)
  const form = $('#renew-followup')
  const hint = () => checkReports(form, form.elements.kind?.value === 'report' || upload === '1' ? eid : '')
  if (supplement) form.elements.kind.onchange = hint
  hint()
}
forms['renew-followup'] = async f => {
  const d = values(f)
  if (!d.upload_hint) delete d.upload_hint
  await sendTask(f, f.elements.kind ? 'followup-supplement' : 'link-reissue',
    { ...d, task: f.dataset.task, confirmed: true })
}
