import { area, field, options, state } from './ui.js'

const choose = (label, name, choices, value) => `<label class="field"><span>${label}</span>
  <select name="${name}">${options(choices,value)}</select></label>`


// 经验短卡、文件差异与外部修订共用仅本人审核表单，不接受患者授权字段。
export function privateFields(v, meta, kinds = Object.entries(meta.kinds)) {
  const conditions = Object.entries(meta.conditions)
  const programs = state.home.programs.filter(p=>!p.archived).map(p=>[p.ref,p.title])
  return `<div class="stack wiki-fields">
    <div class="form-grid">${field('标题','title',v.title,'required maxlength="200"')}
    ${choose('类别','kind',kinds,v.kind)}</div>
    ${area('通用做法','body',v.body,'rows="3" required maxlength="6000"')}
    <div class="form-grid">${area('适用情况','applies',v.applies,'rows="2" required maxlength="400"')}
      ${area('例外情况','exceptions',v.exceptions,'rows="2" required maxlength="400"')}</div>
    ${area('使用限制','limits',v.limits,'rows="2" required maxlength="400"')}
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

export const cardKinds = meta => Object.entries(meta.kinds).filter(([k])=>['experience','reply','preference'].includes(k))
export const reviewNote = '<p class="muted">确认即表示已去除个案信息，并核对了适用情况和例外。患者不会看到这条内容。</p>'
