export const escape = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )

export const esc = escape

export function cancel(label = '取消') {
  return `<button type="button" data-act="close" class="btn">${label}</button>`
}
export function submit(label = '保存') {
  return `<button type="submit" class="btn primary">${label}</button>`
}
export function foot(label = '保存') {
  return `<footer class="dialog-footer">${cancel()}${submit(label)}</footer>`
}

export async function fileData(file) {
  if (!file?.size) throw new Error('请选择非空文件')
  if (file.size > 20 * 1024 * 1024) throw new Error('请选择 20 MB 以内的文件')
  const data = await new Promise((ok, bad) => {
    const r = new FileReader()
    r.onload = () => ok(r.result.split(',')[1])
    r.onerror = () => bad(new Error('读取失败'))
    r.readAsDataURL(file)
  })
  return { name: file.name, data }
}
export function format(body) {
  return esc(body)
    .replace(/\*\*([^\n*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/^#{1,5} (.+)$/gm, '<strong class="md-title">$1</strong>')
    .replace(/^[*-] /gm, '• ')
}
