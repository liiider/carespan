const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.PW || 'playwright')
const base = 'http://127.0.0.1:' + Number(process.env.TEST_PORT || 8903)
const out = path.resolve(
  process.env.ARTIFACTS || path.join(__dirname, '../.carespan/checks/maintenance'),
)
const id = String(Date.now()).slice(-7)
const errors = [],
  checks = []
const verify = (name) => {
  checks.push(name)
  console.log('✓', name)
}
const act = (p, key) => p.locator(`[data-act="${key}"]`)
const click = async (p, key) => act(p, key).first().click()
const field = (p, key, value) => p.locator(`[name="${key}"]`).fill(value)
const submit = async (p) => p.locator('dialog form button[type=submit]').first().click()
const close = async (p) => p.locator('dialog .close').click()
const capture = async (p, name) =>
  p.screenshot({ path: path.join(out, name + '.png'), animations: 'disabled' })
process.umask(0o077)
fs.mkdirSync(out, { recursive: true, mode: 0o700 })
async function editPlan(p) {
  await click(p, 'new-program')
  const form = p.locator('#plan-form')
  await field(form, 'title', '本地流程核对' + id)
  await field(form, 'disease', '合成测试')
  await field(form, 'description', '验证顺序、版本和归档')
  await field(form, 'stage-name', '原阶段')
  await field(form, 'stage-body', '# 标题\n第一部分')
  await click(form, 'stage-add')
  const stages = p.locator('.stage-edit')
  await field(stages.nth(1), 'stage-name', '新阶段')
  await field(stages.nth(1), 'stage-body', '后续随访')
  await stages.nth(1).locator('[data-dir=up]').click()
  assert.equal(await stages.first().locator('input').inputValue(), '新阶段')
  assert.equal(await stages.first().locator('[data-dir=up]').isDisabled(), true)
  await click(form, 'stage-add')
  await stages.nth(2).locator('[data-dir=close]').click()
  assert.equal(await stages.count(), 2)
  await submit(p)
  await p.locator('.version').first().waitFor()
  await click(p, 'edit-program')
  await field(p.locator('#plan-form'), 'description', '第二版本')
  await submit(p)
  await p.getByText(/历史版本 \(2 版\)/).waitFor()
  await p.locator('.version>summary').nth(1).click()
  await p.locator('.version .version>summary').first().click()
  assert.equal(await p.locator('.version .version .stage').count(), 2)
  await p.locator('.detail-head .back').first().click()
  await click(p, 'metrics')
  const m = p.locator('.metric-table tbody tr')
  for (const [k, v] of [
    ['key', 'clarity'],
    ['label', '样本指标'],
    ['unit', '分'],
    ['min', '0'],
    ['max', '4'],
  ]) {
    await m.first().locator(`[data-key="${k}"]`).fill(v)
  }
  await click(p, 'metric-add')
  await m.nth(1).locator('[data-key=key]').fill('clarity')
  await m.nth(1).locator('[data-key=label]').fill('重复')
  await submit(p)
  await p.locator('dialog .error').filter({ hasText: '不能重复' }).waitFor()
  await m.nth(1).locator('[data-key=key]').fill('mode')
  await m.nth(1).locator('select').selectOption('enum')
  await m.nth(1).locator('[data-key=options]').fill('是 / 否')
  await submit(p)
  await p.getByText(/2 项观测指标/).waitFor()
  await click(p, 'open-full')
  await click(p, 'program-archive')
  await click(p, 'confirmed')
  await act(p, 'program-archive').filter({ hasText: '恢复' }).waitFor()
  await click(p, 'program-archive')
  await click(p, 'confirmed')
  await act(p, 'program-archive').filter({ hasText: '归档' }).waitFor()
  await click(p, 'program-delete')
  await click(p, 'confirmed')
  await p.locator('.dm-grid').first().waitFor()
  assert.equal(await p.locator('.dm-program-card').filter({ hasText: id }).count(), 0)
  verify('方案新建、排序、移除、两版回查、指标校验、归档恢复和删除本次新建的测试方案')
}

async function library(p) {
  await p.locator('a[href="#knowledge"]').click()
  await p.locator('a[href="#knowledge/literature/L05"]').click()
  await p.locator('h3.danger').waitFor()
  assert.equal(await p.getByText('下载原文件').count(), 0)
  await p.locator('a[href="#knowledge/literature"]').first().click()
  await click(p, 'new-asset')
  await p
    .locator('#library-file input[type=file]')
    .setInputFiles({ name: 'sample.txt', mimeType: 'text/plain', buffer: Buffer.from('非个人样本正文' + id) })
  await submit(p)
  await p.locator('.document-text').filter({ hasText: id }).waitFor()
  await p.locator('[data-state=retry]').click()
  await click(p, 'confirmed')
  await p.locator('.document-text').filter({ hasText: id }).waitFor()
  await p.locator('[data-state=delete]').click()
  await click(p, 'confirmed')
  await p.locator('.library-card').first().waitFor()
  await p.locator('a[href="#knowledge/article"]').click()
  await click(p, 'new-asset')
  const form = p.locator('#article-form')
  await field(form, 'title', '材料核对' + id)
  await field(form, 'category', '测试')
  await field(form, 'body', '草稿内容')
  await form.locator('[value=draft]').click()
  await p.getByText(/已保存未发布/).waitFor()
  await click(p, 'edit-asset')
  await field(form, 'body', '发布正文' + id)
  await form.locator('[value=publish]').click()
  await p.locator('article.prose').filter({ hasText: id }).waitFor()
  await p.locator('[data-state=archive]').click()
  await click(p, 'confirmed')
  await p.locator('[data-state=restore]').click()
  await click(p, 'confirmed')
  await p.locator('[data-state=archive]').waitFor()
  verify('文献异常状态、本机文本上传、重解析、草稿与发布、归档恢复')
  await p.locator('a[href="#knowledge/scale"]').click()
  await click(p, 'new-asset')
  const scale = p.locator('#scale-form')
  await field(scale, 'title', '本地单选' + id)
  await field(scale, 'category', 'DEMO' + id)
  await scale.locator('.q-editor > .space input').fill('测试题目')
  await scale.locator('.option-line [data-key=label]').first().fill('甲')
  await scale.locator('.option-line [data-key=label]').last().fill('乙')
  await click(scale, 'add-band')
  for (const [key, value] of [
    ['label', '已选择'],
    ['lo', '0'],
    ['hi', '1'],
  ])
    await scale.locator(`.bands [data-key="${key}"]`).fill(value)
  await scale.locator('[data-key=include]').check()
  await submit(p)
  await click(p, 'trial')
  await p.locator('.answer').last().click()
  await p.locator('.trial-result').filter({ hasText: '1 · 已选择' }).waitFor()
  await close(p)
  await click(p, 'edit-asset')
  await field(p.locator('#scale-form'), 'title', '本地单选第二版' + id)
  await submit(p)
  await p.locator('[data-ver="2"]').waitFor()
  await p.locator('[data-ver="1"]').click()
  await p.locator('dialog fieldset').waitFor()
  await close(p)
  await p.locator('[data-state=disable]').click()
  await click(p, 'confirmed')
  await p.locator('[data-state=enable]').click()
  await click(p, 'confirmed')
  await p.locator('[data-state=disable]').waitFor()
  verify('自建量表可试填、计分、发布第二版、查看旧版、停用和恢复')
}

async function exchange(d, p) {
  const mrn = 'LOCAL-CASE-' + id
  await d.goto(base + '/doctor#program/P05')
  await click(d, 'invite')
  const url = await d.locator('.invitation a').getAttribute('href')
  assert.equal(url, base + '/patient?join=P05')
  await close(d)
  await p.goto(url)
  await field(p.locator('#patient-login'), 'mobile', '1320' + id)
  await click(p, 'code')
  await p.waitForFunction(() => document.querySelector('#code').value.length === 6)
  assert(await p.locator('#get-code').isDisabled())
  await p.locator('#patient-login .wide').click()
  await click(p, 'join-new-member')
  await field(p.locator('#member-form'), 'name', '虚构核验甲')
  await field(p.locator('#member-form'), 'mrn', mrn)
  await submit(p)
  await p.locator('#enroll-form').waitFor()
  assert.equal(await p.locator('#enroll-form input').first().isChecked(), true)
  await submit(p)
  await p.locator('.joined-person').waitFor()
  await d.locator('a[href="#people"]').click()
  await d.locator('#pm-search').fill(mrn)
  await d.locator('.pm-patient-card').filter({ hasText: mrn }).click()
  await d.locator('.enrollment-card').click()
  await d.locator('.case-progress').waitFor()
  const taskList = d.locator('.case-section-head [data-kind=tasks]')
  for (const [index, kind, title] of [
    [1, 'scale', '本地单选第二版'],
    [2, 'article', '材料核对'],
  ]) {
    await taskList.click()
    await click(d, 'assign')
    const form = d.locator('#assign-form')
    await form.locator('select[name=kind]').selectOption(kind)
    const opt = form.locator('select[name=version] option').filter({ hasText: title + id })
    const value = await opt.getAttribute('value')
    await form.locator('select[name=version]').selectOption(value)
    await form.locator('input[type=checkbox]').check()
    await submit(d)
    await d.locator('.case-section-head:has([data-kind=tasks]) > .row:first-child .badge')
      .filter({ hasText: String(index) })
      .waitFor()
  }
  await p.reload()
  await act(p, 'notices').locator('i').filter({ hasText: '2' }).waitFor()
  await click(p, 'notices')
  await p.locator('dialog a.notice').first().click()
  await p.locator('.task-tile').first().waitFor()
  assert.equal(await p.locator('.task-tile').count(), 2)
  assert.equal(await p.locator('.task-tile').filter({ hasText: '材料核对' }).count(), 1)
  await p.locator('#popup-title').filter({ hasText: '材料核对' }).waitFor()
  await p
    .locator('#answer-form')
    .filter({ hasText: '发布正文' + id })
    .waitFor()
  await submit(p)
  await p.locator('.task-tile.done').first().waitFor()
  await p.locator('.task-tile').filter({ hasText: '本地单选第二版' }).click()
  await p.locator('.answer').last().click()
  await submit(p)
  await p.waitForFunction(() => document.querySelectorAll('.task-tile.done').length === 2)
  await p.locator('#tab-record').click()
  await p.locator('.record-list').waitFor()
  assert.equal(await p.locator('.record-list > *').count(), 2)
  await p.locator('.record-group summary').filter({hasText: '本地单选第二版'}).click()
  assert.match(await p.locator('.record-group summary').innerText(), /量表/)
  assert.equal(await p.locator('.record-group button:visible').count(), 2)
  assert.equal(await p.locator('.record-list button').count(), 3)
  await click(p, 'upload-report')
  await p.locator('#report-form input[type=file]').setInputFiles({
    name: 'test.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=',
      'base64',
    ),
  })
  await submit(p)
  await p.locator('.record-list button').filter({ hasText: 'test.png' }).waitFor()
  await d.reload()
  await d.locator('.case-section-head [data-kind=assessments] .badge').filter({ hasText: '1' }).waitFor()
  await d.locator('.case-section-head [data-kind=assessments]').click()
  await d.locator('dialog h3').filter({ hasText: '1 · 已选择' }).waitFor()
  await capture(d, '计分量表回查')
  await close(d)
  await d.locator('.case-section-head [data-kind=documents]').click()
  await d.locator('dialog .case-item').filter({ hasText: 'test.png' }).click()
  const down = d.waitForEvent('download')
  await d.locator('dialog').getByRole('link', {name:'下载原件'}).click()
  const report = await down
  assert.equal(await report.failure(), null)
  assert.equal(report.suggestedFilename(), 'test.png')
  await report.delete()
  await close(d)
  await click(d, 'end-care')
  await d.locator('#end-form select').selectOption('已完成')
  await submit(d)
  await d.locator('.dm-patient-hero .badge').filter({ hasText: '已完成' }).waitFor()
  await p.locator('#tab-consult').click()
  await p.locator('#ai-input').waitFor()
  assert.equal(await p.locator('#ai-input').isDisabled(), true)
  assert.equal(await p.locator('#tab-consult').getAttribute('aria-disabled'), 'true')
  assert.match(await p.locator('.care-ended').innerText(), /已完成.*只读/)
  verify('入组链接、绑定虚构成员、两条通知、量表和患教派发、提交与回查、报告下载、结束后咨询禁用')
}
async function main() {
  const info = await fetch(base + '/local-status').then((r) => r.json())
  assert.equal(info.app, 'carespan')
  assert.match(info.workspace, /^qa-/)
  const b = await chromium.launch({
    headless: true,
    chromiumSandbox: true,
    executablePath: process.env.CHROME,
  })
  const context = await b.newContext({
    viewport: { width: 1350, height: 840 },
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  })
  const p = await context.newPage(),
    patient = await context.newPage()
  await patient.setViewportSize({ width: 390, height: 844 })
  patient.setDefaultTimeout(4300)
  patient.on('pageerror', (e) => errors.push(e.message))
  let ok = false
  p.setDefaultTimeout(4300)
  p.on('pageerror', (e) => errors.push(e.message))
  p.on('response', (r) => {
    if (
      r.status() >= 400 &&
      !(r.status() === 401 && r.url().endsWith('/home')) &&
      !(r.status() === 400 && r.url().endsWith('/metrics-save'))
    )
      errors.push([new URL(r.url()).pathname, r.status()])
  })
  try {
    await p.goto(base + '/doctor')
    await p.locator('#doctor-login button[type=submit]').click()
    await p.locator('a[href="#programs"]').click()
    await p.locator('.dm-grid').first().waitFor()
    await editPlan(p)
    await library(p)
    await exchange(p, patient)
    assert.deepEqual(errors, [])
    ok = true
  } finally {
    if (!ok) await Promise.all([capture(p, '停止位置'), capture(patient, '停止位置-患者')])
    fs.writeFileSync(path.join(out, '管理核验.json'), JSON.stringify({ ok, checks, errors }, null, 2))
    await b.close()
  }
}
main().catch((e) => {
  console.error(e.stack.slice(0, 680))
  process.exitCode = 1
})
