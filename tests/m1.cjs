const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const { chromium } = require(process.env.PW || 'playwright')
const base = 'http://127.0.0.1:' + Number(process.env.TEST_PORT)
const out = process.env.ARTIFACTS
const errors = [], checks = []
const sizes = { 320: 568, 390: 844, 1024: 768, 1350: 900 }
const resize = (p, width) => p.setViewportSize({ width, height: sizes[width] })
const button = (p, name) => p.getByRole('button', { name, exact: true })
const visible = (p, text) => p.getByText(text, { exact: true }).first().waitFor()
const click = (p, name) => button(p, name).click()

async function page(browser, width) {
  const p = await browser.newPage({ locale: 'zh-CN', timezoneId: 'Asia/Shanghai' })
  p.setDefaultTimeout(5000)
  p.on('pageerror', e => errors.push(e.message))
  p.on('console', m => {
    if (m.type() === 'error' && !/Failed to load resource.*(401|410)/.test(m.text())) errors.push(m.text())
  })
  p.on('request', r => {
    if (!r.url().startsWith(base + '/') || r.url().includes('/api/patient/')) errors.push('意外请求')
  })
  await resize(p, width)
  return p
}

async function snap(p, name, widths) {
  await p.locator('#toast').waitFor({ state: 'hidden' })
  const original = p.viewportSize()
  await p.mouse.move(1, 1)
  for (const width of widths) {
    await resize(p, width)
    await p.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))
    const cut = await p.evaluate(() => {
      const clipped = []
      for (const el of document.querySelectorAll('html,body,#entry,#entry section,.consult-bar,.ask-bar,#ask,.card,.work,#pane,.pm-picker,.pm-heading,.profile,.follow-header,.workbench,dialog[open],dialog form,.field-group label,.model-config,.review-person,.dialog-footer')) {
        if (!el.offsetWidth) continue
        const { left, right } = el.getBoundingClientRect()
        if (el.scrollWidth > el.clientWidth + 1 || left < -1 || right > innerWidth + 1)
          clipped.push(el.id || el.className || el.tagName)
      }
      for (const el of document.querySelectorAll('dialog .dialog-footer')) {
        if (!el.offsetWidth) continue
        const dialog = el.closest('dialog')
        if (el.getBoundingClientRect().bottom > dialog.getBoundingClientRect().bottom) clipped.push('操作区未完整展示')
      }
      for (const el of document.querySelectorAll('dialog[open],.ask-bar,.consult-bar')) {
        const { top, bottom } = el.getBoundingClientRect()
        if (top < -1 || bottom > innerHeight + 1) clipped.push('纵向遮挡')
      }
      return clipped
    })
    checks.push({ name, width, cut })
    await p.screenshot({ path: path.join(out, name + '-' + width + '.png'), animations: 'disabled' })
    assert.deepEqual(cut, [], name + ' ' + width)
  }
  await p.setViewportSize(original)
}

async function invitation(d, kind) {
  await click(d, kind)
  await d.locator('.invitation svg[role=img]').waitFor()
  const url = await d.locator('#invite-link').inputValue()
  assert.match(url, /\/invite\/[\w-]{43}$/)
  const pair = await d.locator('.pair-code').innerText()
  assert.match(pair, /^\d{4}$/)
  await snap(d, kind, [320, 1024])
  await d.keyboard.press('Escape')
  return { url, pair }
}

async function submit(p, item, rebind = false) {
  await p.goto(item.url)
  await p.locator('#register').waitFor()
  assert.doesNotMatch(await p.locator('body').innerText(), /随桥|家庭|历史|方案|小桥/)
  assert.match(await p.locator('body').innerText(), /林医生/)
  await snap(p, rebind ? '换绑' : '建档', [320, 390])
  await p.getByLabel('姓名').fill('小桥')
  await p.getByLabel('联系电话').fill('13000000001')
  await p.locator('[name=consent]').check()
  if (rebind) await p.locator('[name=remember]').uncheck()
  await click(p, rebind ? '提交换绑申请' : '提交建档申请')
  await visible(p, '等待医生确认')
  await p.reload()
  await visible(p, item.pair)
  assert.equal(await p.locator('#register').count(), 0)
  await snap(p, rebind ? '等待换绑' : '等待核验', [390])
  assert.equal((await p.request.get(base + '/api/consult/session')).status(), 401)
}

async function review(d, item, rebind = false) {
  await d.locator('a[href="#workbench"]').click()
  await visible(d, '待确认申请')
  assert.equal(await d.locator('.request-card').count(), 1)
  await snap(d, rebind ? '换绑待确认' : '工作台', [320, 390, 1024, 1350])
  await d.locator('.request-card').click()
  await visible(d, item.pair)
  if (rebind) {
    await visible(d, '换绑档案')
    assert.equal(await d.locator('#invite-review [name=member]').count(), 0)
  } else {
    await d.locator('#invite-review [name=program]').selectOption({ index: 1 })
  }
  await snap(d, rebind ? '核验换绑' : '核验建档', [320, 1024, 1350])
  await click(d, rebind ? '确认换绑' : '确认建档')
  await d.locator('.request-card').waitFor({ state: 'detached' })
}

async function claim(p) {
  // 原页面保持前台时无需手动刷新，自动领取后重开免登录。
  await p.getByText('绑定成功', { exact: true }).waitFor({ timeout: 10000 })
  await snap(p, '绑定成功', [320, 390])
  await p.getByText('进入咨询').click()
  await p.locator('#ask').waitFor()
  assert.equal(p.url(), base + '/consult')
  await p.reload()
  await p.locator('#ask').waitFor()
  assert.doesNotMatch(await p.locator('body').innerText(), /随桥|小桥|家庭|档案|历史|13000000001/)
  assert.equal((await p.context().cookies()).filter(c => c.httpOnly && c.sameSite === 'Lax' && c.path === '/').length, 1)
}

async function blocked(p) {
  await p.goto(base + '/consult')
  await visible(p, '请先联系医生完成身份绑定')
  assert.equal(await p.locator('#ask').count(), 0)
  assert.doesNotMatch(await p.locator('body').innerText(), /随桥|家庭|小桥|档案|方案/)
}

async function check(browser) {
  const d = await page(browser, 1350), p = await page(browser, 390), other = await page(browser, 320)
  await d.goto(base + '/doctor')
  await visible(d, '登录医生工作台')
  await click(d, '登录')
  await d.locator('.workbench').waitFor()
  assert.equal(await d.locator('.follow-counter > .icon').count(), 0)
  await visible(d, '张医生')
  await blocked(p)
  await visible(p, '张医生的 AI 助手')
  await snap(p, '默认咨询入口', [390])
  await d.locator('.doctor-settings').click()
  await d.locator('[name=doctor_name]').fill('林医生')
  await snap(d, '公开信息', [320, 1350])
  await click(d, '保存')
  await visible(d, '林医生')
  await d.locator('.doctor-settings').click()
  await d.getByText('模型服务', { exact: true }).click()
  await visible(d, '私有部署')
  await visible(d, '未启用')
  await d.locator('[name=enabled]').check()
  await d.locator('[name=endpoint]').fill('http://127.0.0.1:9901')
  await d.locator('[name=model]').fill('qa-m1-mock')
  await snap(d, '模型设置', [320, 1350])
  await click(d, '保存')
  await d.locator('dialog').waitFor({ state: 'hidden' })
  await blocked(p)
  await d.locator('a[href="#people"]').click()
  const first = await invitation(d, '邀请建档')
  await submit(p, first)
  await review(d, first)
  await claim(p)
  await snap(p, '固定咨询', [320, 390, 1024, 1350])
  await p.locator('#ask textarea').fill('只报今天任务几项？')
  await click(p, '发送')
  await p.locator('.reply').filter({ hasText: '今日待办 0 项' }).waitFor()
  await snap(p, '问答', [320, 390])
  assert.equal(await p.locator('#leave').count(), 0)
  await p.reload()
  await p.locator('#ask').waitFor()
  assert.equal(await p.locator('.reply').count(), 0)
  await blocked(other)
  await snap(other, '未绑定', [320, 390])
  for (const context of [other, p]) {
    await context.goto(first.url)
    await visible(context, '邀请已失效，请联系医生')
    assert.doesNotMatch(await context.locator('body').innerText(), /小桥|13000000001|随桥/)
  }
  await snap(other, '失效邀请', [320, 390])
  console.log('✓ 医生资料、私有模式、无病历号建档、核验入组、领取、咨询、转发与重开')
  await d.locator('a[href="#people"]').click()
  await d.locator('.pm-patient-card').click()
  await visible(d, '已绑定')
  await snap(d, '患者详情', [320, 1024, 1350])
  const second = await invitation(d, '发起换绑')
  await submit(other, second, true)
  assert.equal((await p.request.get(base + '/api/consult/session')).status(), 200)
  await review(d, second, true)
  await blocked(p)
  await claim(other)
  const [cookie] = await other.context().cookies()
  assert.equal(cookie.expires, -1)
  const [record] = await (await d.request.get(base + '/api/doctor/people')).json()
  const program = await (await d.request.post(base + '/api/doctor/program-save', {
    data: { title: '复访项目', disease: '虚构', stages: [{ title: '首次' }] },
  })).json()
  const joined = await d.request.post(base + '/api/doctor/join', { data: { member: record.id, ...program } })
  assert.equal(joined.status(), 200)
  await other.reload()
  await other.locator('#project').waitFor()
  assert.equal(await other.locator('#ask textarea').isDisabled(), true)
  await other.locator('#project').selectOption({ index: 1 })
  await other.locator('#ask textarea').fill('只报今天任务几项？')
  await click(other, '发送')
  await other.locator('.reply').filter({ hasText: '今日待办 0 项' }).waitFor()
  await other.locator('#project').selectOption({ index: 2 })
  assert.equal(await other.locator('.bubble').count(), 0)
  await snap(other, '切换项目', [320, 390])
  await click(other, '更多')
  await click(other, '解除本机绑定')
  await click(other, '取消')
  assert.equal((await other.request.get(base + '/api/consult/session')).status(), 200)
  await click(other, '更多')
  await click(other, '解除本机绑定')
  await click(other, '解除绑定')
  await visible(other, '已解除本机绑定')
  await blocked(other)
  await d.locator('a[href="#people"]').click()
  await d.locator('.pm-patient-card').click()
  await visible(d, '未绑定')
  // 再登记时必须人工选择关联，不能靠姓名或电话自动取得原档案。
  const extra = await (await d.request.post(base + '/api/doctor/invite-create', {
    data: { kind: 'register' },
  })).json()
  await p.goto(base + extra.link)
  await p.getByLabel('姓名').fill('小桥')
  await p.getByLabel('联系电话').fill('13000000001')
  await p.locator('[name=consent]').check()
  await click(p, '提交建档申请')
  await visible(p, '等待医生确认')
  await click(d, '邀请记录')
  await click(d, '核验')
  await visible(d, '可能重复的档案')
  const association = d.locator('#invite-review [name=member]')
  assert.equal(await association.inputValue(), '')
  await association.selectOption(String(record.id))
  await snap(d, '关联已有档案', [1024])
  await click(d, '确认关联')
  await d.locator('#invite-review').waitFor({ state: 'detached' })
  await click(p, '刷新确认状态')
  await visible(p, '绑定成功')
  await p.getByText('进入咨询').click()
  await p.locator('#project').waitFor()
  await p.context().clearCookies()
  await blocked(p)
  await d.reload()
  await click(d, '解除绑定')
  await click(d.locator('dialog'), '解除绑定')
  await visible(d, '未绑定')
  assert.equal(await d.locator('.pm-patient-card').count(), 1)
  assert.deepEqual(errors, [])
  console.log('✓ 换绑、旧设备立即失效、会话 Cookie、主动解绑，' + checks.length + ' 项视口检查通过')
}
;(async () => {
  const status = await fetch(base + '/local-status').then(r => r.json())
  assert.match(status.workspace, /^qa-m1-/)
  assert.equal(status.legacy_qa, false)
  fs.mkdirSync(out, { recursive: true })
  const browser = await chromium.launch({ chromiumSandbox: true, headless: true, executablePath: process.env.CHROME })
  try { await check(browser) }
  finally {
    fs.writeFileSync(path.join(out, 'checks.json'), JSON.stringify({ checks, errors }, null, 2))
    await browser.close()
  }
})().catch(e => { console.error(e); process.exitCode = 1 })
