// 题面与附件不依赖家庭、当前成员、路由或提交接口。调用方负责鉴权和提交。
import { esc, fileData, foot, format } from './common.js'
import { icon } from './icons.js'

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
  if (task.payload.guidance) return body.split(/\r?\n/).map(line=>
    line.startsWith('□') ? `<label class="check-line space"><input type="checkbox" ${locked?'disabled':''}>${esc(line.slice(1).trim())}</label>`
      : `<p class="space">${esc(line)}</p>`).join('')
  return questions ? answers(questions, task.response || [], locked) : `<div class="prose space">${format(body)}</div>`
}

export function reportForm(description) {
  return `<p class="muted">${esc(description)}</p>
 <label class="field space"><span>报告文件</span><input name="file" required type="file" accept=".pdf,.png,.jpeg,.jpg,application/pdf,image/png,image/jpeg"></label>${foot('上传')}`
}

export function readReport(form) {
  return fileData(form.elements.file.files[0])
}

export const picker = `<div class="choose-tools">
  <input type="file" id="camera" capture="environment" accept="image/jpeg,image/png" hidden>
  <button type="button" id="take-photo" class="text-action">${icon('camera', 19)}拍照</button>
  <input type="file" id="pick" accept="image/jpeg,image/png,application/pdf,.pdf,.png,.jpg,.jpeg" multiple hidden>
  <button type="button" id="choose-file" class="text-action">${icon('paperclip', 19)}选文件</button></div>`

// 预览只用本页的 File，不提供按临时编号读取的接口。
export function attachments(upload, busy, fail) {
  const input = document.querySelector('#pick')
  const trigger = document.querySelector('#choose-file')
  const camera = document.querySelector('#camera')
  const shoot = document.querySelector('#take-photo')
  const list = document.querySelector('#files')
  const items = new Map()
  let active = true, sending = false
  function render() {
    list.innerHTML = [...items.values()].map(x => `<div class="picked">
      <a target="_blank" rel="noopener" href="${x.url}">${x.mime.startsWith('image/') ? `<img src="${x.url}" alt="">` : 'PDF · '}${esc(x.name)}</a>
      <button class="text-action" type="button" data-remove="${x.id}">移除</button></div>
      ${input.closest('#single-task') ? `<label class="report-date">报告日期（选填）<input type="date"
        value="${esc(x.date || '')}" data-date="${x.id}"></label>` : ''}`).join('')
  }
  list.oninput = e => {
    const item = items.get(Number(e.target.dataset.date))
    if (item) item.date = e.target.value
  }
  function remove(id) {
    URL.revokeObjectURL(items.get(id).url)
    items.delete(id)
    render()
  }
  async function update(fn) {
    if (!active || sending) return
    sending = trigger.disabled = shoot.disabled = true
    busy(true)
    list.inert = true
    try {
      await fn()
    } catch (error) {
      if (active) fail(error)
    } finally {
      if (active) {
        sending = trigger.disabled = shoot.disabled = false
        list.inert = false
        busy(false)
      }
    }
  }
  trigger.onclick = () => input.click()
  shoot.onclick = () => camera.click()
  camera.onchange = input.onchange = event => update(async () => {
    const source = event.target
    const files = [...source.files]
    source.value = ''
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
      camera.value = input.value = ''
    },
  }
}

// 同一任务可一次上报多个测量时刻。字段与单位始终使用派发快照。
export function monitorForm(form, fields) {
  const group = form.querySelector('#measurements')
  const max = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 16)
  function add() {
    const block = document.createElement('section')
    block.className = 'card measure-time'
    block.innerHTML = `<div class="between"><h2>测量时间</h2>${group.children.length ?
      '<button type="button" class="text-action" data-remove-time>移除</button>' : ''}</div>
      <input aria-label="测量时间" type="datetime-local" max="${max}" required>
      ${fields.map((field, i) => `<div class="measure" data-index="${i}">
        <label>${esc(field.label)}${field.unit ? '（' + esc(field.unit) + '）' : ''}
        ${field.type === 'enum' ? `<select required class="result"><option value="">请选择</option>
        ${field.options.map(x => `<option>${esc(x)}</option>`).join('')}</select>` :
          `<input class="result" ${field.type === 'number' ? 'inputmode="decimal"' : ''} placeholder="填写结果" required maxlength="500">`}</label>
        <label class="check-line"><input type="checkbox">没有测量</label>
        <input aria-label="未测原因" placeholder="请简要说明原因" maxlength="200" hidden disabled></div>`).join('')}`
    block.querySelector('[data-remove-time]')?.addEventListener('click', () => block.remove())
    block.onchange = e => {
      if (e.target.type !== 'checkbox') return
      const row = e.target.closest('.measure')
      const missing = row.lastElementChild
      missing.disabled = missing.hidden = !e.target.checked
      missing.required = e.target.checked
      row.querySelector('.result').disabled = e.target.checked
    }
    group.append(block)
    if (group.children.length > 1) block.scrollIntoView({ block: 'start' })
  }
  form.querySelector('#add-time').onclick = add
  add()
  return () => [...group.children].flatMap(block => {
    const observed = block.querySelector('input[type=datetime-local]').value
    return [...block.querySelectorAll('.measure')].map(row => {
      const result = row.querySelector('.result')
      return { key: fields[row.dataset.index].key, observed, value: result.disabled ? '' : result.value,
        missing: result.disabled ? row.lastElementChild.value : '' }
    })
  })
}
