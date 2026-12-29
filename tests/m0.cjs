// 使用独立的 qa-m0-* 工作库和本机模拟模型。
const assert = require('node:assert/strict')
const path = require('node:path')
const { chromium } = require(process.env.PW || 'playwright')
const base = 'http://127.0.0.1:' + Number(process.env.TEST_PORT)
const action = (page, act) => page.locator('[data-act="' + act + '"]')
const errors = []
async function checkWidths(page, name) {
  const original = page.viewportSize()
  for (const width of [320, 360, 390, 430, 768, 1024, 1350, 1440]) {
    await page.setViewportSize({ width, height: width < 360 ? 568 : 840 })
    const cut = await page.evaluate(async () => {
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
      const elements = document.querySelectorAll(
        'html, .care-ended, .patient-head, .task-tile, .patient-main, .tab-bar, .record-group, dialog[open], .stats-table, .stats-row',
      )
      return [...elements]
        .filter((el) => el.scrollWidth > el.clientWidth + 1)
        .map((el) => el.className || el.tagName)
    })
    assert.deepEqual(cut, [], name + ' ' + width)
    if (width === 320 && process.env.ARTIFACTS)
      await page.screenshot({ path: path.join(process.env.ARTIFACTS, name + '.png'), animations: 'disabled' })
  }
  await page.setViewportSize(original)
}
async function open(browser, mobile) {
  const p = await browser.newPage({
    viewport: mobile ? { width: 320, height: 568 } : { width: 1440, height: 960 },
    timezoneId: 'Asia/Shanghai',
    locale: 'zh-CN',
  })
  p.setDefaultTimeout(4000)
  p.on('pageerror', (e) => errors.push(e.message))
  p.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text())
  })
  const url = base + '/api/' + (mobile ? 'patient' : 'doctor') + '/'
  const post = async (method, data) => {
    const res = await p.request.post(url + method, { data })
    assert.equal(res.status(), 200, method)
    return res.json()
  }
  if (mobile) {
    const { code } = await post('code', { mobile })
    await post('login', { mobile, code })
  } else await post('login', { user: 'doctor', password: 'demo' })
  return { p, post }
}
async function check(browser) {
  const { p: d, post: doctor } = await open(browser)
  const { p, post: patient } = await open(browser, '13000000021')
  const { p: other, post: ning } = await open(browser, '13000000022')
  const { id: member } = await patient('member-add', { name: '小桥', mrn: 'M0-01' })
  await ning('member-add', { name: '小宁', mrn: 'M0-02' })
  const plan = (title) => doctor('program-save', { title, disease: '虚构', stages: [{ title: '入组' }] })
  const a = await plan('甲项目'),
    b = await plan('乙项目')
  const join = async (plan) => (await patient('join', { member, ...plan })).eid
  const first = await join(a),
    second = await join(b)
  const assign = async (eid, title, options) =>
    (
      await doctor('dispatch', {
        eid,
        title,
        kind: 'survey',
        question: '昨晚睡得怎样？',
        options,
        confirmed: true,
      })
    ).id
  const old = await assign(first, '睡眠反馈', ['旧选项甲', '旧选项乙'])
  const saved = await assign(first, '甲历史记录', ['仅原甲可见', '另一项'])
  await patient('submit', { id: saved, answers: { q1: 0 } })
  const foreign = await assign(second, '乙组待办', ['仅乙', '乙二'])
  const family = base + '/patient#family'
  const link = '#care/' + member + '/' + first + '/tasks/' + old
  async function visit(state) {
    await p.goto(family)
    await action(p, 'notices').click()
    await p.locator('dialog a.notice').filter({ hasText: '睡眠反馈' }).last().click()
    await p.locator('#task-page').waitFor()
    assert.equal(new URL(p.url()).hash, link)
    assert.match(await p.locator('#patient-name').innerText(), /小桥.*甲项目/)
    const form = p.locator('#answer-form')
    await form.waitFor()
    assert.equal(await form.getAttribute('data-id'), String(old))
    assert.match(await form.innerText(), /旧选项甲/)
    assert.doesNotMatch(await p.locator('body').innerText(), /仅乙|乙组待办|新选项/)
    assert.equal(await form.locator('input').first().isDisabled(), !!state)
    assert.equal(await form.locator('[type=submit]').count(), state ? 0 : 1)
    if (state) {
      assert.match(await form.innerText(), /已终止/)
      if (state === '甲结案') await checkWidths(p, '只读任务')
      await p.keyboard.press('Escape')
      assert.match(await p.locator('#main').innerText(), /已完成.*只读/)
      if (state === '甲结案') await checkWidths(p, '只读列表')
      assert.equal(await p.locator('#tab-consult').getAttribute('aria-disabled'), 'true')
      await p.locator('#tab-record').click()
      await p.locator('#record-page').waitFor()
      assert.match(await p.locator('.record-group summary').innerText(), /仅原甲可见/)
      assert.equal(await action(p, 'upload-report').count(), 0)
    } else await p.keyboard.press('Escape')
    console.log('✓ 原甲通知', state || '甲乙并行')
  }
  await visit()
  await doctor('end', { eid: first, state: '已完成' })
  await visit('甲结案')
  await doctor('program-state', { ref: b.ref, action: 'archive' })
  await p.goto(family)
  const joined = p.locator('.family-plan').filter({ hasText: '乙项目' })
  await joined.locator('.joined-person a').waitFor()
  assert.equal(await action(joined, 'enroll-start').count(), 0)
  await action(joined, 'leave').click()
  await action(p, 'confirmed').click()
  await joined.waitFor({ state: 'detached' })
  await visit('全部结案')
  const again = await join(a)
  const fresh = await assign(again, '睡眠反馈', ['新选项甲', '新选项乙'])
  await visit('重入甲')
  // v1 通知只保留入组目标时，可读原列表，不按标题猜测任务。
  const legacy = `#care/${member}/${first}/tasks/`
  await p.goto(base + '/patient' + legacy)
  await p.locator('#task-page').waitFor()
  assert.equal(new URL(p.url()).hash, legacy)
  assert.equal(await p.locator('dialog[open]').count(), 0)
  await p.locator('.task-tile.done').click()
  await p.locator('#answer-form').waitFor()
  assert.equal(await p.locator('#answer-form input:checked').isDisabled(), true)
  await p.keyboard.press('Escape')
  await p.goto(base + `/patient#care/${member}/${second}/tasks/${foreign}`)
  await p.locator('#answer-form').filter({ hasText: '已退出' }).waitFor()
  assert.equal(await p.locator('#answer-form [type=submit]').count(), 0)
  await p.keyboard.press('Escape')
  console.log('✓ 旧入组链接、已交任务回看、已退出项目只读')
  const wrongMember = (await patient('member-add', { name: '虚构家人', mrn: 'M0-03' })).id
  for (const [page, hash] of [
    [other, link],
    [p, link.replace('care/' + member + '/', 'care/' + wrongMember + '/')],
    [p, '#care/' + member + '/unavailable/tasks/'],
    [p, '#care/' + member + '/999999/tasks'],
    [p, '#care/' + member + '/' + first + '/tasks/' + foreign],
  ]) {
    await page.goto(base + '/patient' + hash)
    await page.getByText('该记录不可用或无权访问', { exact: true }).waitFor()
    assert.equal(new URL(page.url()).hash, hash)
    assert.doesNotMatch(await page.locator('body').innerText(), /小桥|睡眠反馈|旧选项|乙组待办/)
  }
  console.log('✓ 跨家庭、跨成员、无效入组与错配任务均不可用')
  await p.goto(base + '/patient#care/' + member + '/' + again + '/tasks/' + fresh)
  await p.locator('#answer-form .answer').last().click()
  await p.locator('#answer-form [type=submit]').click()
  await p.locator('.task-tile.done').waitFor()
  await p.locator('#tab-record').click()
  await d.goto(base + '/doctor#case/' + again)
  for (const [page, root] of [
    [p, '.record-list'],
    [d, '.case-grid'],
  ]) {
    const record = page.locator(root + ' details.record-group')
    await record.first().waitFor()
    assert.equal(await record.count(), 1)
    assert.match(await record.locator('summary').innerText(), /睡眠反馈/)
    assert.match(await record.locator('summary').innerText(), /新选项乙/)
    await record.locator('summary').click()
    assert.equal(await record.locator('button').count(), 2)
    for (const kind of ['问卷', '打卡']) {
      await record
        .locator('button')
        .filter({ has: page.locator('.badge').getByText(kind, { exact: true }) })
        .click()
      await page.locator('dialog[open]').waitFor()
      assert.match(await page.locator('dialog').innerText(), /睡眠反馈.*新选项乙/)
      await page.keyboard.press('Escape')
    }
  }
  console.log('✓ 医患两端各显示一次睡眠反馈，可逐份核对问卷和打卡')
  await action(d, 'case-ai').click()
  for (const q of [
    '今天派发的体验问卷完成了吗？',
    '那份派发的体验问卷选了什么？',
    '今天派发的睡眠反馈问卷选了什么？',
  ]) {
    await d.locator('#drawer-input').fill(q)
    const response = d.waitForResponse((r) => r.url().endsWith('/chat'))
    await d.locator('#drawer-send').click()
    const stream = await response
    assert.equal(stream.status(), 200)
    assert.match(stream.headers()['content-type'], /text\/event-stream/)
    await d.waitForFunction(
      () => !document.querySelector('#drawer-input').disabled && !document.querySelector('.streaming'),
    )
    const cid = stream.request().postDataJSON().id
    const thread = await (await d.request.get(base + '/api/doctor/thread?id=' + cid)).json()
    assert.equal(thread.messages.at(-2).content, q)
    assert.equal(thread.messages.at(-1).context.channel, 'model')
    assert.equal(thread.messages.at(-1).context.tools[0].args.enrollment_id, again)
    if (q.includes('睡眠反馈')) {
      const answer = thread.messages.at(-1).content
      assert.match(answer, /睡眠反馈/)
      assert.match(answer, /新选项乙/)
      assert.doesNotMatch(answer, /旧选项|仅原甲可见|乙组待办/)
    }
    assert.equal(await action(d, 'confirm-survey').count(), 0)
  }
  console.log('✓ 查进度、查选择没有确认按钮')
  await d.getByRole('button', { name: '关闭个案助手' }).click()
  await d.goto(base + '/doctor#case/' + first)
  await action(d, 'filter-task').filter({ hasText: '已终止' }).click()
  assert.equal(await d.locator('#recent-tasks .case-item').count(), 1)
  assert.match(await d.locator('#recent-tasks .case-item').innerText(), /已终止/)
  await d.goto(base + '/doctor#program/' + a.ref)
  await action(d, 'stats').click()
  await d.locator('.stats-table').waitFor()
  const row = d.locator('.stats-table tbody tr').filter({ hasText: '#' + first })
  for (const [key, value] of [
    ['已完成', '1'],
    ['当前待办', '0'],
    ['当前逾期', '0'],
    ['历史逾期', '0'],
    ['已终止', '1'],
  ])
    assert.equal(await row.locator(`td[data-label="${key}"]`).innerText(), value)
  await checkWidths(d, '统计列表')
  console.log('✓ 终止筛选和按入组统计，三处新增界面各检查 8 种视口')
  assert.deepEqual(errors, [])
}
async function main() {
  const info = await fetch(base + '/local-status').then((r) => r.json())
  assert.equal(info.app, 'carespan')
  assert.match(info.workspace, /^qa-m0-/)
  assert.equal(info.ai.model, 'qa-m0-mock')
  const browser = await chromium.launch({
    headless: true,
    chromiumSandbox: true,
    executablePath: process.env.CHROME,
  })
  try {
    await check(browser)
  } finally {
    await browser.close()
  }
}
main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
