// 题面与附件不依赖家庭、当前成员、路由或提交接口。调用方负责鉴权和提交。
import { esc, fileData, foot, format } from './common.js'

export function answers(questions, saved = [], readonly = false) {
  return questions
    .map(
      (
        q,
        i,
      ) => `<fieldset class="question"><legend>${i + 1}. ${esc(q.label)} ${readonly ? '' : '<span aria-label="必填">*</span>'}</legend>
 <div class="answer-list">${q.options.map((o, k) => `<label class="answer"><input type="radio" name="${esc(q.key)}" value="${k}" ${saved[i]?.index === k ? 'checked' : ''} ${readonly ? 'disabled' : 'required'}><span>${esc(o.label)}</span></label>`).join('')}</div></fieldset>`,
    )
    .join('')
}

export function taskBody(task, locked = false) {
  const { questions, body } = task.payload
  return questions ? answers(questions, task.response || [], locked) : `<div class="prose space">${format(body)}</div>`
}

export function reportForm(description) {
  return `<p class="muted">${esc(description)}</p>
 <label class="field space"><span>报告文件</span><input name="file" required type="file" accept=".pdf,.png,.jpeg,.jpg,application/pdf,image/png,image/jpeg"></label>${foot('上传')}`
}

export function readReport(form) {
  return fileData(form.elements.file.files[0])
}

export const picker = `<input type="file" id="pick" accept="image/jpeg,image/png,application/pdf,.pdf,.png,.jpg,.jpeg" multiple hidden>
  <button type="button" id="choose-file" class="text-action">附件（拍照/PDF）</button>`

// 预览只用本页的 File，不提供按临时编号读取的接口。
export function attachments(upload, busy, fail) {
  const input = document.querySelector('#pick')
  const trigger = document.querySelector('#choose-file')
  const list = document.querySelector('#files')
  const items = new Map()
  let active = true
  function render() {
    list.innerHTML = [...items.values()].map(x => `<div class="picked">
      <a target="_blank" rel="noopener" href="${x.url}">${x.mime.startsWith('image/') ? `<img src="${x.url}" alt="">` : 'PDF · '}${esc(x.name)}</a>
      <button class="text-action" type="button" data-remove="${x.id}">移除</button></div>`).join('')
  }
  function remove(id) {
    URL.revokeObjectURL(items.get(id).url)
    items.delete(id)
    render()
  }
  async function update(fn) {
    trigger.disabled = true
    busy(true)
    list.inert = true
    try {
      await fn()
    } catch (error) {
      if (active) fail(error)
    } finally {
      if (active) {
        busy(false)
        list.inert = false
        trigger.disabled = false
      }
    }
  }
  trigger.onclick = () => input.click()
  input.onchange = () => update(async () => {
    const files = [...input.files]
    input.value = ''
    for (const file of files) {
      if (items.size >= 20) throw new Error('每次最多提交 20 份附件')
      const data = await fileData(file)
      if (!active) return
      const x = await upload(data)
      if (!active) return
      x.url = URL.createObjectURL(new Blob([file], { type: x.mime }))
      items.set(x.id, x)
      render()
    }
  })
  list.onclick = e => {
    const id = Number(e.target.dataset.remove)
    if (items.has(id)) update(async () => {
      await upload({ delete: id })
      if (active) remove(id)
    })
  }
  return {
    items, remove,
    clear() {
      active = false
      for (const x of items.values()) URL.revokeObjectURL(x.url)
      items.clear()
      list.replaceChildren()
      input.value = ''
    },
  }
}
