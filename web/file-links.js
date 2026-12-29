import { esc } from './ui.js'

export const filePath = (ref, page, version, section) =>
  'knowledge/literature/' + ref + '/' + (page || 1) + (version ? '-v' + version : '') + (section ? '-s' + section : '')

export function fileLabel(x) {
  const suffix = x.filename?.toLowerCase() || ''
  const place = suffix.endsWith('.docx') ? '正文' : (suffix.endsWith('.pptx') ? '幻灯片 ' : '页区 ') + x.place
  const where = x.path || (x.paragraph > 1 ? '第 ' + x.paragraph + ' 段' : '')
  return [x.title + (x.version ? ' v' + x.version : ''), place, where].filter(Boolean).join(' · ')
}

export function readingInfo(data) {
  const r = data.reading
  if (!r?.located?.length && !r?.gaps?.length && !data.file_gaps?.length) return ''
  const labels = ['定位', '正文', '关联补查']
  const figures = (r?.rounds || []).flatMap((v, i) => v ? [labels[i] + ' ' + v + ' 字'] : [])
  const info = [r?.stop, ...figures, r?.elapsed_ms != null && '取材 ' + (r.elapsed_ms || '不足 1') + ' ms'].filter(Boolean)
  return `<small class="reading-info">${esc(info.join(' · '))}</small>`
}
