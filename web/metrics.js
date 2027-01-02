import { state, $, actions, button, close, esc, field, foot, forms, get, go, modal, post, toast, url, values } from './ui.js'
import { reference, chevron } from './artifact.js'

function row(m,i) {
  const rules = Object.entries(m.unit_rules).map(([unit,k])=>unit+' × '+k).join('、')
  const code = m.loinc && 'LOINC '+m.loinc+(m.mapping_note?'（待核对）':'')
  return `<button class="metric-row" data-act="metric-edit" data-index="${i}">
    <span><strong>${esc(m.label)}</strong> ${m.overridden?'<small>已自定义</small>':''}
      <small>${esc([code,m.specimen].filter(Boolean).join(' · '))}</small></span>
    <span>${esc(m.canonical_unit || '—')}${m.ucum && m.ucum!==m.canonical_unit?'<small>UCUM '+esc(m.ucum)+'</small>':''}</span>
    <span>${esc(reference(m) || '—')}</span><span>${esc(rules || '—')}</span>${chevron}</button>`
}

function done(message) {
  close()
  toast(message)
  return go('knowledge/metrics',true)
}

function edit(m={}) {
  const bound = (label,k) => field(label,k,m[k],'step="any"','number')
  modal(m.label || '新增指标',`<form id="metric-form" class="stack">
    ${m.mapping_note?'<div class="ws-note">'+esc(m.mapping_note)+'</div>':''}
    ${!m.metric_key || m.is_custom?field('指标名','label',m.label,'required maxlength="200"')+field('标本或部位','specimen',m.specimen):''}
    ${field('别名（用逗号分隔）','aliases',m.aliases?.join('，'))}
    ${field('标准单位','canonical_unit',m.canonical_unit,'required maxlength="200"')}
    <small class="muted" hidden id="unit-note">更改单位后，原换算规则将清除，请重新填写参考范围。</small>
    <div class="form-grid">${bound('参考下限','ref_low')}${bound('参考上限','ref_high')}</div>
    ${field('参考说明','ref_text',m.ref_text,'maxlength="200"')}
    ${m.overridden?button('metric-reset','恢复默认','ws-link-btn'):''}${foot()}</form>`)
  const inputs = $('#metric-form').elements
  if (m.metric_key) inputs.canonical_unit.oninput = () => {
    const changed = inputs.canonical_unit.value.trim()!==m.canonical_unit
    if (changed===$('#unit-note').hidden) {
      $('#unit-note').hidden = !changed
      for (const k of ['ref_low','ref_high','ref_text']) inputs[k].value = changed?'':inputs[k].defaultValue
    }
  }
  forms['metric-form'] = async f => {
    const data = values(f)
    data.metric_key = m.metric_key || 'custom_'+crypto.randomUUID()
    data.aliases = data.aliases.split(/[,，、]/).map(v=>v.trim()).filter(Boolean)
    for (const k of ['ref_low','ref_high']) data[k] = data[k]===''?null:Number(data[k])
    await post('metrics',data)
    return done('指标已保存')
  }
  actions['metric-reset'] = async () => {
    const res = await fetch(url('metrics/'+m.id),{method:'DELETE'})
    if (!res.ok) throw new Error((await res.json()).error)
    return done('已恢复默认')
  }
}

export async function metricsView(current,frame) {
  const items = await get('metrics')
  if (!current()) return
  actions['metric-edit'] = b => edit(items[b.dataset.index])
  const primary = state.home.metric_group
  const names = ['内分泌与肾病','胸外科术后','自定义']
  const section = name=>{
    const list = items.map((m,i)=>(m.is_custom?'自定义':m.specialty)===name?row(m,i):'').join('')
    return `<section class="metric-section"><h2>${name}</h2>${list?
      `<div class="metric-scroll"><div class="metric-head"><span>指标与标本</span><span>标准单位</span><span>参考范围</span><span>换算规则</span></div>${list}</div>`
      :'<small class="muted">暂无自定义指标</small>'}</section>`
  }
  const sections = primary ? section(primary)+section('自定义')+
    '<details class="metric-other"><summary>其他科室参考</summary>'+names.filter(n=>n!==primary && n!=='自定义').map(section).join('')+'</details>'
    : names.map(section).join('')
  frame('knowledge',`<section class="catalog"><div class="catalog-head"><h1>指标模板</h1>
    ${button('metric-edit','＋ 新增指标','btn primary')}</div>${sections}</section>`,'scroll-pane')
}
