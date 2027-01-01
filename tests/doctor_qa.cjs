// 普通模式，用独立设备和工作库模拟门诊。所有账号、附件、专科说明均为虚构。
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.PW || 'playwright')
const base = 'http://127.0.0.1:' + Number(process.env.TEST_PORT)
const patientBase = process.env.TEST_PATIENT_PORT ? 'http://127.0.0.1:' + Number(process.env.TEST_PATIENT_PORT) : base
const out = process.env.ARTIFACTS
const checks = [], errors = []
const interrupted = new WeakMap()
const unbound = new WeakSet()
const expiredTask = new WeakSet()
async function expectExpiredTask(p, address) {
  expiredTask.add(p)
  try {
    const response = p.waitForResponse(r => r.url().startsWith(patientBase + '/api/public/task?'))
    await p.goto(address)
    assert.equal((await response).status(), 410)
    await show(p, '本次随访已结束。如需补充，请联系医生')
    assert.equal(await p.locator('#single-task').count(), 0)
  } finally {
    expiredTask.delete(p)
  }
}
async function expectUnbound(p, origin) {
  unbound.add(p)
  try {
    const result = p.waitForResponse(r => r.url() === origin + '/api/consult/session')
    await p.goto(origin + '/consult')
    assert.equal((await result).status(), 401)
    await show(p, '请先联系医生完成身份绑定')
    assert.equal(await p.locator('#ask').count(), 0)
  } finally {
    unbound.delete(p)
  }
}
const click = (p, name) => p.getByRole('button', { name, exact: true }).click()
const show = (p, text) => p.getByText(text, { exact: true }).first().waitFor()
const heights = { 320: 568, 390: 844, 1024: 768, 1350: 900 }
const day = n => new Date(Date.now() + 28800000 + n * 86400000).toISOString().slice(0, 10)

async function api(p, endpoint, data) {
  const url = base + '/api/' + endpoint
  const r = data === undefined ? await p.request.get(url) : await p.request.post(url, { data })
  assert.ok(r.ok(), endpoint + ' ' + r.status())
  return r.json()
}

async function page(browser, width = 390, origin = base) {
  const device = await browser.newContext({ locale: 'zh-CN', timezoneId: 'Asia/Shanghai', viewport: { width, height: heights[width] } })
  const p = await device.newPage()
  p.setDefaultTimeout(7000)
  p.on('pageerror', err => errors.push(err.message))
  p.on('request', r => {
    const u = new URL(r.url())
    if (u.origin !== origin || u.pathname.startsWith('/api/patient/')) errors.push('意外请求 ' + u.protocol)
  })
  p.on('console', m => {
    const pathname = new URL(m.location().url || base).pathname
    if (unbound.has(p) && pathname === '/api/consult/session' && m.type() === 'error' && /401/.test(m.text())) return
    if (expiredTask.has(p) && pathname === '/api/public/task' && m.type() === 'error' && /410/.test(m.text())) return
    if (interrupted.get(p)?.has(pathname) && m.text().includes('ERR_INTERNET_DISCONNECTED')) {
      interrupted.get(p).delete(pathname)
      return
    }
    if (['warning', 'error'].includes(m.type()) && !(pathname === '/api/doctor/home' && /401/.test(m.text()))) {
      errors.push(pathname + ' ' + m.text())
    }
  })
  await p.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: async text => { window.qaClipboard = text } },
  }))
  return p
}

async function register(d, p, plan, name = '小桥', phone = '13000000001') {
  const invitation = await api(d, 'doctor/invite-create', { kind: 'register' })
  const token = invitation.link.split('/').at(-1)
  await api(p, 'public/invite-submit', { token, name, phone, consent: true, remember: true })
  const result = await api(d, 'doctor/invite-review', { id: invitation.id, action: 'approve', program: plan.ref, ver: plan.ver })
  await api(p, 'public/invite-claim', { token })
  return result.eid
}

async function snap(p, name, sizes = [1350, 1024, 390, 320], anchor) {
  const original = p.viewportSize()
  await p.locator('#toast').waitFor({ state: 'hidden' })
  await p.mouse.move(1, 1)
  for (const width of sizes) {
    await p.setViewportSize({ width, height: heights[width] })
    if (anchor) await anchor.evaluate(el => el.scrollIntoView({ block: 'start' }))
    await p.evaluate(async () => {
      await Promise.all(document.getAnimations().filter(x => x.effect?.getTiming().iterations === 1)
        .map(x => x.finished.catch(() => {})))
    })
    const problems = await p.evaluate(() => {
      const results = []
      const targets = 'html,body,#entry,#entry section,#pane,.card,dialog[open],dialog[open] form,.row,.between,.stack,.field,.reading-row,.course-change,.course-board,.todo-actions,.todo-evidence,.progress,.consult-bar,.ask-bar,.dialogue,.knowledge-board,.draft-review,.sources,.source-note,.measure'
      for (const el of document.querySelectorAll(targets)) {
        if (!el.offsetWidth || el.closest('.sidebar,.sidebar-shade')) continue
        const r = el.getBoundingClientRect()
        if (r.left < -1 || r.right > innerWidth + 1 || el.scrollWidth > el.clientWidth + 2)
          results.push([el.className || el.id || el.tagName, r.left, r.right, el.scrollWidth, el.clientWidth])
        if (el.matches('dialog[open],.consult-bar,.ask-bar') && (r.top < -1 || r.bottom > innerHeight + 1))
          results.push('浮层超出视口')
      }
      for (const footer of document.querySelectorAll('dialog[open] #reading-review .dialog-footer')) {
        const dialog = footer.closest('dialog')
        if (!dialog.querySelector('details[open]') && innerHeight >= 568 &&
          footer.getBoundingClientRect().bottom > dialog.getBoundingClientRect().bottom + 1) results.push('核对按钮需要滚动')
      }
      return results
    })
    checks.push({ name, width, problems })
    await p.screenshot({ path: path.join(out, name + '-' + width + '.png'), animations: 'disabled',
      fullPage: !p.url().includes('/consult') })
    assert.deepEqual(problems, [], name + ' ' + width)
  }
  await p.setViewportSize(original)
}

async function run(test) {
  const status = await fetch(base + '/local-status').then(r => r.json())
  assert.match(status.workspace, /^qa-/)
  assert.equal(status.legacy_qa, false)
  const browser = await chromium.launch({ headless: true, chromiumSandbox: true, executablePath: process.env.CHROME })
  fs.mkdirSync(out, { recursive: true })
  try {
    const d = await page(browser, 1350), p = await page(browser, 390, patientBase)
    await d.goto(base + '/doctor')
    await click(d, '登录')
    await d.locator('.workbench').waitFor()
    await test({ d, p, browser })
    assert.deepEqual(errors, [])
    console.log('✓ ' + checks.length + ' 项视口检查通过，未发现页面错误或跨域请求')
  } catch (e) {
    for (const [i, ctx] of browser.contexts().entries()) {
      await ctx.pages()[0]?.screenshot({ path: path.join(out, 'failure-' + i + '.png') }).catch(() => {})
    }
    console.error(e, errors)
    process.exitCode = 1
  } finally {
    fs.writeFileSync(path.join(out, 'checks.json'), JSON.stringify({ checks, errors }, null, 2))
    await browser.close()
  }
}
async function bindDemo(d, device, name, index) {
  const links = JSON.parse(process.env.TEST_INVITES)
  await expectUnbound(device, patientBase)
  await device.goto(patientBase + links[index])
  await device.getByLabel('姓名').fill(name)
  await device.getByLabel('联系电话').fill('1300000000' + (index + 1))
  await device.locator('[name=consent]').check()
  await click(device, '提交换绑申请')
  const code = await device.locator('.pair-code').innerText()
  assert.equal((await device.request.get(patientBase + '/api/consult/session')).status(), 401)
  await d.reload()
  await d.locator('.request-card').click()
  await show(d, code)
  assert.match(await d.locator('#invite-review').innerText(), new RegExp(name))
  await click(d, '确认换绑')
  await device.getByText('绑定成功', { exact: true }).waitFor({ timeout: 12000 })
  await device.getByText('进入咨询').click()
  await device.locator('#ask').waitFor()
  await device.reload()
  await device.locator('#ask').waitFor()
}

async function loseSubmitResponse(p, pathname = '/api/public/task-submit') {
  interrupted.set(p, new Set([pathname]))
  await p.route(new URL(p.url()).origin + pathname, async route => {
    const saved = await route.fetch()
    assert.equal(saved.status(), 200)
    await route.abort('internetdisconnected')
  }, { times: 1 })
}
async function disconnect(p, ...paths) {
  interrupted.set(p, new Set(paths))
  for (const endpoint of paths) {
    await p.route(new URL(p.url()).origin + endpoint, route => route.abort('internetdisconnected'), { times: 1 })
  }
}
module.exports = { assert, api, base, bindDemo, patientBase, click, day, disconnect, expectExpiredTask, expectUnbound, loseSubmitResponse, page, register, run, show, snap }
