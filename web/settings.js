import {
  $, $$, forms, get, post, modal, close, dialog, esc, field, options, foot, badge, toast, services, updateModel,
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
    ${official ? '' : '<p class="muted mt8">支持 OpenAI 兼容接口，可填 Base URL 或完整的 /chat/completions 地址。</p>'}</div>
    ${field('模型名称', 'model', cfg.model, 'required placeholder="填写服务端提供的模型 ID" spellcheck="false"')}
    <div>
      <label class="field"><span>API Key${official ? '' : '（可选）'} <span class="key-status">${status}</span></span>
      <input type="password" name="key" autocomplete="off" placeholder="${hint}" ${official && !saved ? 'required' : ''}></label>
      ${!official && saved ? '<label class="check-line mt8"><input type="checkbox" name="clear_key">移除已保存的密钥</label>' : ''}
      <p class="muted mt8" id="key-note" hidden>地址已改变，请按需填写新密钥。原密钥不会发送到新地址。</p>
    </div>
    ${parameters(provider, cfg)}
  </div>`
}

export async function openSettings(button) {
  const data = await get('model-settings')
  if (!button.isConnected) return
  if (data.fixed) {
    modal('AI 设置', `<strong>${esc(data.model)}</strong><p class="muted mt8">此入口已锁定模型。请从常规演示入口打开设置。</p>`, 'small')
    return
  }
  const tabs = Object.entries(services).map(([id, name]) =>
    `<label><input type="radio" name="provider" value="${id}" ${data.provider === id ? 'checked' : ''}><span>${name}</span></label>`,
  )
  modal('AI 设置', `<form id="model-settings" autocomplete="off">
    <div class="model-tabs" role="radiogroup" aria-label="模型服务">${tabs.join('')}</div>
    <div id="model-fields"></div>
    <p class="muted space">保存后，两个演示库的医患问答都会发送到所选服务。请只使用可信地址和虚构资料。</p>
    ${foot('保存并使用')}
  </form>`)
  const form = $('#model-settings')
  const panels = new Map()
  const container = $('#model-fields')
  function show(provider) {
    $('.error', dialog).hidden = true
    if (!panels.has(provider)) {
      const panel = document.createElement('div')
      const cfg = data.profiles[provider]
      panel.innerHTML = fields(provider, cfg)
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
  show(data.provider)
}

forms['model-settings'] = async (form) => {
  const f = form.elements
  const provider = f.provider.value
  const body = { provider, endpoint: f.endpoint.value, model: f.model.value, key: f.key.value.trim() }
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
