const { chromium } = require(process.env.PW || 'playwright')
const fs = require('node:fs')
const checks = [],
  errors = []
process.umask(0o077)
const path = require('node:path')
const out = path.resolve(
  process.env.ARTIFACTS || path.join(__dirname, '../.carespan/checks/screens'),
)
fs.mkdirSync(out, { recursive: true, mode: 0o700 })
const origin = 'http://127.0.0.1:' + Number(process.env.TEST_PORT || 8903)
;(async () => {
  const info = await fetch(origin + '/local-status').then((r) => r.json())
  if (info.app !== 'carespan' || !info.workspace.startsWith('qa-'))
    throw Error('请用独立的 qa- 测试库')
  const b = await chromium.launch({
    headless: true,
    chromiumSandbox: true,
    executablePath: process.env.CHROME || undefined,
  })
  try {
    const c = await b.newContext({
      viewport: { width: 1350, height: 840 },
      locale: 'zh-CN',
      timezoneId: 'Asia/Shanghai',
    })
    async function run(role) {
      const p = await c.newPage()
      const doctor = role === 'doctor'
      p.setDefaultTimeout(3400)
      p.on('pageerror', (e) => errors.push(e.message))
      p.on('console', (m) => {
        if (m.type() === 'error' && !m.text().includes('401')) errors.push(m.text().slice(0, 100))
      })
      const snap = async (name) => {
        await p.mouse.move(1, 1)
        await p.waitForTimeout(170)
        const size = p.viewportSize()
        const file = path.join(out, name + '.png')
        if (name === 'd-metrics') await p.locator('dialog').screenshot({ path: file, animations: 'disabled' })
        else await p.screenshot({ path: file, animations: 'disabled' })
        for (const [width, height] of [
          [320, 568],
          [360, 740],
          [390, 844],
          [430, 932],
          [768, 1024],
          [1024, 768],
          [1350, 840],
          [1440, 960],
        ]) {
          await p.setViewportSize({ width, height })
          const res = await p.evaluate(async () => {
            await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
            const cut = [],
              bounds = {}
            const root = document.documentElement
            if (root.scrollWidth > innerWidth + 1) cut.push('root+' + (root.scrollWidth - innerWidth))
            for (const el of document.querySelectorAll(
              '.login-card,.work,.follow-list,.follow-row,.todo-row,.follow-counter,.follow-tools,.dm-patient-hero,.case-section-head,#pane,.detail-body,.dm-grid,.library-tabs,.gateway,.member-tile,.patient-main,.tab-bar,.patient-drawer,.doctor-conversation,.chat-shell,.consult-hero,#consult-page,.task-tile,dialog[open],.profile-content,.patient-composer,.doctor-composer,.patient-head,.stats-row,.stats-table,.record-group,.care-ended',
            )) {
              if (el.offsetWidth > 0 && el.scrollWidth > el.clientWidth + 2)
                cut.push((el.id || el.className || el.tagName) + '+' + (el.scrollWidth - el.clientWidth))
            }
            for (const s of [
              '.dm-program-card',
              '.dm-grid',
              '.library-card',
              '.sidebar',
              '.task-tile',
              '.tab-bar',
              '.patient-composer',
              '.doctor-composer',
              '.patient-drawer .doctor-composer',
              '#ai-messages',
              '.gate-box',
              '.login-card',
              '.task-hero',
              '.consult-hero',
              '.library-tabs',
              'dialog[open]',
            ]) {
              const node = document.querySelector(s)
              if (!node || !node.offsetWidth) continue
              const { left, top, right, bottom, width, height } = node.getBoundingClientRect()
              bounds[s] = [left, top, width, height].map(Math.round)
              if (s !== '.sidebar' && (left < -2 || right > innerWidth + 2)) cut.push(s + ' 横向超出')
              if ((s.includes('composer') || s === '.tab-bar') && (bottom > innerHeight + 2 || top < 0))
                cut.push(s + ' 纵向遮挡')
              if (s === '#ai-messages' && height < 66) cut.push('消息区过低')
            }
            return { cut, bounds }
          })
          if (width === 320 && doctor && name === 'd-main' && await p.locator('.compact-top .muted').innerText() !== '本机回归')
            errors.push('回归角标不一致')
          checks.push({ name, width, height, ...res })
          if (res.cut.length && [320, 768].includes(width))
            await p.screenshot({ path: path.join(out, name + '-' + width + '.png'), animations: 'disabled' })
        }
        await p.setViewportSize(size)
      }
      if (!doctor) await p.setViewportSize({ width: 390, height: 844 })
      await p.goto(origin + '/' + role)
      if (doctor) {
        await p.locator('#doctor-login').waitFor()
        await snap('d-login')
        await p.getByRole('button', { name: '登录' }).click()
        await p.locator('[data-filter=pending]').waitFor()
        await snap('d-workbench')
        await p.locator('[data-filter=submitted]').click()
        await snap('d-submitted')
        await p.locator('a[href="#programs"]').click()
        await p.locator('.dm-program-card').first().waitFor()
        await snap('d-main')
        await p.locator('.dm-program-card').nth(4).click()
        await p.locator('[data-act=stats]').click()
        await p.locator('dialog .stats-row').waitFor()
        await snap('d-stats')
        await p.locator('dialog .close').click()
        await p.locator('[data-act=metrics]').click()
        await p.locator('dialog .metric-table').waitFor()
        await snap('d-metrics')
        await p.locator('dialog .close').click()
        await p.locator('[data-act=open-full]').click()
        await p.locator('.version').first().waitFor()
        await snap('d-full')
        await p.locator('a[href="#knowledge"]').click()
        await p.locator('.library-card').first().waitFor()
        await snap('d-docs')
        await p.locator('a[href="#knowledge/scale"]').click()
        await snap('d-scales')
        await p.locator('a[href="#knowledge/article"]').click()
        await snap('d-articles')
        await p.locator('a[href="#people"]').click()
        await p.locator('.pm-patient-card').first().click()
        await p.locator('.enrollment-card').first().click()
        await p.locator('[data-act=case-ai]').waitFor()
        await snap('d-case')
        if (await p.locator('.record-group summary').count()) {
          await p.locator('.record-group summary').first().click()
          await snap('d-sources')
        }
        await p.locator('[data-act=case-ai]').click()
        await snap('d-helper')
        await p.locator('[data-act=drawer-close]').first().click()
        await p.locator('a[href="#assistant"]').click()
        await p.locator('#doctor-input').waitFor()
        await snap('d-assistant')
      } else {
        await p.locator('#patient-login').waitFor()
        await snap('p-login')
        await p.locator('[data-act=test-number]').click()
        await p.waitForFunction(() => document.querySelector('#code')?.value.length === 6)
        await p.locator('#patient-login [type=submit],#patient-login button.wide').first().click()
        await p.locator('.member-tile').first().waitFor()
        await snap('p-family')
        await p.locator('.member-tile a').first().click()
        await p.locator('.task-tile').waitFor()
        await snap('p-task')
        await p.locator('#tab-record').click()
        await snap('p-record')
        if (await p.locator('.record-group summary').count()) {
          await p.locator('.record-group summary').first().click()
          await snap('p-sources')
        }
        await p.locator('#tab-consult').click()
        await snap('p-ai')
        await p.locator('#tab-tasks').click()
        await p.setViewportSize({ width: 1350, height: 840 })
        await snap('p-task-wide')
      }
    }
    const r = await Promise.allSettled([run('doctor'), run('patient')])
    for (const i of r)
      if (i.status === 'rejected') {
        console.error(i.reason.message.slice(0, 300))
        process.exitCode = 1
      }
    const failed = checks.filter((x) => x.cut.length)
    fs.writeFileSync(path.join(out, '版面检查.json'), JSON.stringify({ checks, errors }, null, 2))
    console.log('视口检查', checks.length, '需核对', failed.length, '错误', errors)
    for (const x of failed) console.log(x.name, x.width, x.cut)
    if (errors.length || failed.length) process.exitCode = 1
  } finally {
    await b.close()
  }
})().catch((e) => {
  console.log(e.message.slice(0, 430))
  process.exitCode = 1
})
