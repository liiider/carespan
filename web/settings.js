import {
  $, $$, forms, get, post, modal, close, dialog, field, options, foot, badge, toast, services, updateModel, state, values,
} from './ui.js'

function select(title, name, items, value) {
  return `<label class="field"><span>${title}</span><select name="${name}">${options(items, value)}</select></label>`
}

function parameters(provider, cfg) {
  if (provider === 'openai') {
    return select('推理强度', 'effort', [
      ['', '跟随模型默认值'], ['none', '关闭'], ['low', '低'], ['medium', '中'], ['high', '高'],
    ], cfg.reasoning_effort ?? '')
  }
  const thinking = cfg.chat_template_kwargs?.enable_thinking
  return `<div class="model-params">
    ${field('温度', 'temperature', cfg.temperature, 'step="any" min="0" placeholder="默认"', 'number')}
    ${field('最大输出 Token', 'max_tokens', cfg.max_tokens, 'step="1" min="1" placeholder="默认"', 'number')}
    ${select('思考模式', 'thinking', [['', '默认'], ['false', '关闭'], ['true', '开启']], thinking ?? '')}
  </div>`
}

function fields(provider, cfg) {
  const official = provider === 'openai'
  const saved = cfg.key_status === 'saved'
  const hint = saved ? '留空保留现有密钥' : official ? '粘贴 OpenAI API Key' : '无需认证时留空'
  const status = saved ? badge('已保存', 'good') : cfg.key_status === 'invalid' ? badge('需更新', 'warn') : ''
  return `<div class="stack">
    <div>${field('服务地址', 'endpoint', cfg.endpoint, official ? 'readonly' : 'required placeholder="http://服务器地址:端口/v1" spellcheck="false"', 'url')}
    </div>
    ${field('模型名称', 'model', cfg.model, 'required placeholder="模型 ID" spellcheck="false"')}
    <div>
      <label class="field"><span>API Key${official ? '' : '（可选）'} <span class="key-status">${status}</span></span>
      <input type="password" name="key" autocomplete="off" placeholder="${hint}" ${official && !saved ? 'required' : ''}></label>
      ${!official && saved ? '<label class="check-line mt8"><input type="checkbox" name="clear_key">移除已保存的密钥</label>' : ''}
      <p class="muted mt8" id="key-note" hidden>新地址需另填密钥。</p>
    </div>
    <details class="model-advanced"><summary>高级参数</summary>${parameters(provider, cfg)}</details>
  </div>`
}

function demoForm(cfg) {
  const saved = cfg.key_status === 'saved'
  const hint = saved ? '已保存，留空保留现有密钥' : cfg.env_key ? '已通过环境变量接入，可填新密钥覆盖' : '粘贴 OpenAI API Key'
  return `<form id="demo-model" autocomplete="off" class="stack">
    ${field('服务地址','endpoint',cfg.endpoint,'required spellcheck="false"','url')}
    ${field('模型名称','model',cfg.model,'required spellcheck="false"')}
    <label class="field"><span>API Key</span><input name="key" type="password" autocomplete="new-password"
      placeholder="${hint}" ${saved || cfg.env_key ? '' : 'required'}></label>
    <div class="row"><button type="button" class="btn" id="model-test">测试连接</button>
      <output class="muted" aria-live="polite"></output></div>
    ${foot()}
  </form>`
}

forms['demo-model'] = async form => {
  const ai = await post('model-settings', { ...values(form), provider:'openai' })
  updateModel(ai)
  if (form.isConnected) close()
  toast('已启用 ' + ai.model)
}

export async function openSettings(button) {
  const data = await get('model-settings').catch(() => ({ fixed: true, model: '模型配置不可用' }))
  if (!button.isConnected) return
  const doctor = state.home.doctor
  const demo = data.deployment_mode === 'demo_cloud'
  const cloud = data.deployment_mode === 'cloud'
  const available = Object.entries(services).filter(([id]) => demo ? id === 'openai' : cloud || id !== 'openai')
  const selected = available.some(([id]) => id === data.provider) ? data.provider : 'local'
  const tabs = available.map(([id, name]) =>
    `<label><input type="radio" name="provider" value="${id}" ${selected === id ? 'checked' : ''}><span>${name}</span></label>`,
  )
  const status = data.fixed ? data.model : data.enabled ? data.profiles[selected].model : '未启用'
  modal('系统设置', `<div class="model-tabs" role="group" aria-label="设置分组">
    <label><input type="radio" name="settings-tab" value="profile" checked><span>公开信息</span></label>
    <label><input type="radio" name="settings-tab" value="reminders"><span>待办提醒</span></label>
    <label><input type="radio" name="settings-tab" value="model"><span>模型服务</span></label>
  </div>
  <form id="doctor-profile" autocomplete="off">
    <div class="stack">
      <div class="form-grid">
        ${field('公开称谓', 'doctor_name', doctor.doctor_name, 'required maxlength="30"')}
        ${field('科室', 'doctor_dept', doctor.doctor_dept, 'required maxlength="60"')}
      </div>
      ${field('备用联系方式', 'doctor_contact', doctor.doctor_contact, 'required maxlength="150"')}
      ${field('服务时间', 'doctor_hours', doctor.doctor_hours, 'required maxlength="80"')}
    </div>${foot()}
  </form>
  <form id="reminder-settings" hidden>
    <div class="stack">
      ${field('处理或反馈超过几小时后提醒', 'hours', state.home.reminder_hours ?? '',
        'min="1" max="8760" step="1" placeholder="留空关闭时限提醒"', 'number')}
      <p class="muted">从患者提交起按自然小时计时。保存回复后改从这条回复起算，登记联系后停止反馈提醒。</p>
      <p class="muted">待补充事项按约定日期跟进。提醒只在医生工作台显示，不会发送消息。</p>
    </div>${foot('保存提醒')}
  </form>
  <section id="model-panel" hidden>
    <div class="between model-summary"><b>${demo ? '线上体验模型（OpenAI 兼容）' : data.deployment_mode ? (cloud ? '云托管' : '私有部署') : '模型服务'}</b>
      ${badge(status, data.enabled ? 'good' : '')}</div>
    <p class="muted mt8">${demo && data.fixed ? '模型服务由演示管理员配置，仅供查看。请仅使用虚构资料。' : demo ? '仅用于虚构演示数据，配置后即时启用 Pi 多轮查证与报告视觉识别。' : cloud ? '模型只接收预设问题类别与段落名称。自由提问、历史、资料原文和附件均留在本工作库。' :
      '仅允许本机或内网地址。启用后可向所选模型发送问题及当前授权的资料摘录，不发送原件。'}</p>
    ${data.fixed ? '' : demo ? demoForm(data.profiles.openai) : `<form id="model-settings" autocomplete="off">
      <label class="check-line"><input type="checkbox" name="enabled" ${data.enabled ? 'checked' : ''}>启用模型</label>
      <fieldset class="model-config">
        <div class="model-tabs" role="radiogroup" aria-label="模型服务">${tabs.join('')}</div>
        <div id="model-fields"></div>
      </fieldset>${foot()}
    </form>`}
  </section>`)
  for (const tab of $$('[name=settings-tab]', dialog)) tab.onchange = () => {
    $('#doctor-profile').hidden = tab.value !== 'profile'
    $('#reminder-settings').hidden = tab.value !== 'reminders'
    $('#model-panel').hidden = tab.value !== 'model'
    $('.error', dialog).hidden = true
  }
  if (data.fixed) return
  if (demo) {
    const form = $('#demo-model')
    const test = $('#model-test')
    const result = $('output', form)
    form.oninput = () => { result.textContent = '' }
    test.onclick = async () => {
      if (!form.reportValidity()) return
      test.disabled = true
      result.textContent = '连接中…'
      try {
        const {elapsed_ms} = await post('model-test', values(form))
        if (result.textContent) result.textContent = `连接成功 · ${elapsed_ms} ms`
      } catch (error) {
        if (result.textContent) result.textContent = error.message
      } finally {
        test.disabled = false
      }
    }
    return
  }
  const form = $('#model-settings')
  const config = $('.model-config', form)
  const toggle = form.elements.enabled
  toggle.onchange = () => { config.hidden = config.disabled = !toggle.checked }
  toggle.onchange()
  const panels = new Map()
  const container = $('#model-fields')
  function show(provider) {
    $('.error', dialog).hidden = true
    if (!panels.has(provider)) {
      const panel = document.createElement('div')
      const cfg = data.profiles[provider]
      panel.innerHTML = fields(provider, cfg)
      if (cloud) {
        panel.insertAdjacentHTML('beforeend', `<label class="check-line"><input type="checkbox" name="cloud_counts" ${cfg.cloud_counts ? 'checked' : ''}>
          <span class="flex">另行允许该模型接收医生待处理数与患者待提交数</span></label>`)
        for (const input of $$('[name=endpoint], [name=model]', panel)) {
          input.addEventListener('input', () => { $('[name=cloud_counts]', panel).checked = false })
        }
      }
      const clear = $('[name=clear_key]', panel)
      if (clear) {
        const key = $('[name=key]', panel)
        const address = $('[name=endpoint]', panel)
        clear.onchange = () => { key.disabled = clear.checked }
        address.oninput = () => {
          const changed = address.value.trim() !== cfg.endpoint
          clear.parentElement.hidden = changed
          clear.checked = key.disabled = false
          $('.key-status', panel).hidden = changed
          $('#key-note', panel).hidden = !changed
          key.placeholder = changed ? '无需认证时留空' : '留空保留现有密钥'
        }
      }
      panels.set(provider, panel)
    }
    container.replaceChildren(panels.get(provider))
  }
  for (const radio of $$('[name=provider]', form)) radio.onchange = () => show(radio.value)
  show(selected)
}

forms['doctor-profile'] = async form => {
  state.home.doctor = await post('doctor-profile', values(form))
  close()
  for (const el of $$('[data-doctor-name]')) el.textContent = state.home.doctor.doctor_name
  toast('公开信息已保存')
}

forms['reminder-settings'] = async form => {
  const value = form.elements.hours.value
  if (form.dataset.last !== value) {
    form.dataset.last = value
    form.dataset.request = crypto.randomUUID()
  }
  const response = await post('reminder-settings', { hours: value || null, confirmed: true, request_id: form.dataset.request })
  state.home.reminder_hours = response.hours
  if (!form.isConnected) return
  close()
  if ($('.workbench')) await state.render()
  toast(response.hours ? '待办提醒已保存' : '时限提醒已关闭')
}

forms['model-settings'] = async (form) => {
  if (!form.elements.enabled.checked) {
    updateModel(await post('model-settings', { enabled: false }))
    close()
    return toast('模型已关闭')
  }
  const f = form.elements
  const provider = f.provider.value
  const body = { provider, endpoint: f.endpoint.value, model: f.model.value, key: f.key.value.trim() }
  if (f.cloud_counts) body.cloud_counts = f.cloud_counts.checked
  if (provider === 'openai') {
    body.reasoning_effort = f.effort.value || null
  } else {
    body.temperature = f.temperature.value === '' ? null : f.temperature.valueAsNumber
    body.max_tokens = f.max_tokens.value === '' ? null : f.max_tokens.valueAsNumber
    body.chat_template_kwargs = f.thinking.value === '' ? null : { enable_thinking: f.thinking.value === 'true' }
    body.clear_key = !!f.clear_key?.checked
    if (body.clear_key) body.key = ''
  }
  const ai = await post('model-settings', body)
  updateModel(ai)
  if (form.isConnected) close()
  toast(`已保存并启用${services[ai.provider]} · ${ai.model}`)
}
