import {
  $, actions, badge, button, confirmAction, empty, esc, forms, get, icon,
  modal, options, patientUrl, post, state, submit, toast,
} from './ui.js'

const kind = (item) => item.kind === 'register' ? '建档' : '换绑'
const labels = { pending: '待填写', submitted: '待确认', approved: '已确认', rejected: '已拒绝', revoked: '已撤销' }
const person = (m) => [m.name, m.code, m.phone, m.mrn].filter(Boolean).join(' · ')
const revoke = (id) => button('invite-revoke', '撤销邀请', 'btn danger', `data-id="${id}"`)

export function applications(items) {
  if (!items.length) return ''
  return `<section class="applications"><div class="row"><h2>待确认申请</h2>${badge(items.length, 'warn')}</div>
    <div class="request-grid">${items.map(item => `
      <button type="button" data-act="invite-review" data-id="${item.id}" class="card request-card">
        ${badge(kind(item))}<span class="flex"><b>${esc(item.payload.name)}</b>
        <small>${esc(item.payload.submitted.slice(0, 16))}</small></span><span class="row">核验 ${icon('next', 14)}</span>
      </button>`).join('')}</div></section>`
}

async function copy(text, el) {
  try {
    await navigator.clipboard.writeText(text)
    if (el) el.textContent = '已复制'
    else toast('咨询地址已复制')
  } catch {
    modal('复制链接', `<input aria-label="链接" readonly value="${esc(text)}">`, 'small')
    $('dialog input').select()
  }
}

actions['consult-copy'] = () => copy(patientUrl('/consult'))
actions['invite-copy'] = b => copy($('#invite-link').value, b)
actions['invite-create'] = async b => {
  const member = b.dataset.member
  const { qrSvg } = await import('./qr.js')
  const item = await post('invite-create', { kind: member ? 'rebind' : 'register', member })
  if (!b.isConnected) return
  const link = patientUrl(item.link)
  modal(member ? '换绑邀请' : '邀请建档', `<div class="invitation">
    ${qrSvg(link)}
    <p class="muted">核对码</p><strong class="pair-code">${item.pair_code}</strong>
    <p class="muted">有效期至 ${item.expires.slice(0, 16)}</p>
    <input id="invite-link" readonly aria-label="邀请链接" value="${esc(link)}">
    <footer class="dialog-footer">${revoke(item.id)}${button('invite-copy', '复制链接', 'btn primary')}</footer>
  </div>`, 'small')
}

actions['invite-list'] = async () => {
  const items = await get('invites')
  modal('邀请记录', items.map(item => {
    const active = !item.expired && ['pending', 'submitted'].includes(item.state)
    const name = item.payload?.name || item.target?.name
    return `<div class="between invite-record"><div class="flex"><b>${kind(item)}${name ? ' · ' + esc(name) : ''}</b>
      ${badge(item.expired ? '已过期' : labels[item.state], active ? 'warn' : '')}
      <small>${item.created.slice(0, 16)}${active ? '　核对码 ' + item.pair_code : ''}</small></div>
      ${active && item.state === 'submitted' ? button('invite-review', '核验', 'btn primary', `data-id="${item.id}"`) : active ? revoke(item.id) : ''}
    </div>`
  }).join('') || empty('暂无邀请'))
}

actions['invite-revoke'] = b => confirmAction('撤销邀请', '撤销后链接将立即失效。', async () => {
  await post('invite-revoke', { id: b.dataset.id })
  await state.render()
  toast('邀请已撤销')
}, '撤销')

actions['binding-revoke'] = b => confirmAction('解除绑定', '此设备将无法继续咨询。', async () => {
  await post('binding-revoke', { member: b.dataset.member })
  await state.render()
  toast('绑定已解除')
}, '解除绑定')

actions['invite-review'] = async b => {
  const [items, members] = await Promise.all([get('invites'), get('people')])
  const item = items.find(i => i.id === +b.dataset.id && i.state === 'submitted' && !i.expired)
  if (!item) {
    await state.render()
    return toast('申请已结束')
  }
  const { id, target, payload, matches } = item
  const similar = matches.filter(m => m.id !== target?.id)
  const plans = state.home.programs.filter(p => !p.archived)
  const choices = [['new', '新建档案'], ...members.map(m => [m.id, '关联 · ' + person(m)])]
  if (matches.length) choices.unshift(['', '请选择新建或关联已有档案'])
  modal('核验' + kind(item) + '申请', `<form id="invite-review" data-id="${id}">
    <div class="stack">
      <div class="review-person between"><div><h2>${esc(payload.name)}</h2><p>${esc(payload.phone)}</p>
        ${payload.mrn ? '<p>病历号 ' + esc(payload.mrn) + '</p>' : ''}</div>
        <div>核对码<strong class="pair-code">${item.pair_code}</strong></div></div>
      ${similar.length ? `<section class="matches"><b>可能重复的档案</b>
        ${similar.map(m => `<p>${esc(person(m))}</p>`).join('')}</section>` : ''}
      ${target ? `<div><b>换绑档案</b><p class="mt8">${esc(person(target))}</p></div>` :
        `<label class="field"><span>患者档案</span><select name="member" required>${options(choices, matches.length ? '' : 'new')}</select></label>`}
      <p class="muted" id="replace-note" ${target ? '' : 'hidden'}>确认后，原设备将无法继续咨询。</p>
      <label class="field"><span>入组方案</span><select name="program">${options([
        ['', '暂不入组'], ...plans.map(p => [p.ref, p.title + ' · v' + p.current]),
      ], '')}</select></label>
    </div>
    <footer class="dialog-footer">${revoke(id)}${button('invite-reject', '拒绝', 'btn danger', `data-id="${id}"`)}
      ${submit(target ? '确认换绑' : '确认建档')}</footer>
  </form>`)
  const form = $('#invite-review')
  const member = form.elements.member
  if (member) member.onchange = () => {
    const associate = member.value && member.value !== 'new'
    $('#replace-note').hidden = !associate
    $('button[type=submit]', form).textContent = associate ? '确认关联' : '确认建档'
  }
  form.elements.program.onchange = () => {
    const p = plans.find(x => x.ref === form.elements.program.value)
    form.dataset.version = p?.current || ''
  }
}

actions['invite-reject'] = b => confirmAction('拒绝申请', '拒绝后本次邀请将失效。', async () => {
  await post('invite-review', { id: b.dataset.id, action: 'reject' })
  await state.render()
  toast('已拒绝申请')
}, '拒绝')

forms['invite-review'] = async form => {
  const member = form.elements.member?.value
  const program = form.elements.program.value
  const data = { id: form.dataset.id, action: 'approve' }
  if (member && member !== 'new') data.member = member
  if (program) Object.assign(data, { program, ver: form.dataset.version })
  const result = await post('invite-review', data)
  await state.render()
  toast(result.eid ? '已确认并入组' : '已确认申请')
}
