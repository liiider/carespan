export const escape = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )

export const esc = escape

// 仅在页面可见时回查。并发唤醒合并为一次追查，慢请求不能覆盖更新的结果。
export function watchVisible(read, onError, interval = 2000) {
  let timer, running = false, again = false, stopped = false
  function wake(delay = 0) {
    clearTimeout(timer)
    if (stopped || document.hidden) return
    if (running) again = true
    else timer = setTimeout(check, delay)
  }
  async function check() {
    if (stopped || document.hidden) return
    running = true
    try {
      await read()
    } catch (error) {
      if (!stopped) onError(error)
    } finally {
      running = false
      wake(again ? 0 : interval)
      again = false
    }
  }
  const events = ['focus', 'pageshow', 'online']
  const resume = () => wake()
  document.addEventListener('visibilitychange', resume)
  for (const name of events) window.addEventListener(name, resume)
  wake(interval)
  return {
    wake,
    stop() {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', resume)
      for (const name of events) window.removeEventListener(name, resume)
    },
  }
}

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
