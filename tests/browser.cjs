const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.PW || 'playwright')
const project = path.resolve(__dirname, '..')
const base = 'http://127.0.0.1:' + Number(process.env.TEST_PORT || 8901)
const output = path.resolve(process.env.ARTIFACTS || path.join(project, '.carespan/checks'))
const cases = path.resolve(process.env.CARESPAN_CATALOG || path.join(project, '.carespan/catalog'), 'case')
const stamp = String(Date.now()).slice(-8)
const userName = '虚构成员' + stamp
const trial = 'QA-' + stamp
const phone = '131' + stamp
const check = [],
  errors = []
const textFile = (f) => JSON.parse(fs.readFileSync(path.join(cases, f + '.json'), 'utf8'))
const ai = []
const hit = (label) => {
  check.push(label)
  console.log('✓', label)
}
process.umask(0o077)
fs.mkdirSync(output, { recursive: true, mode: 0o700 })
async function snap(p, name) {
  await p.mouse.move(1, 1)
  await p.locator('#toast').waitFor({ state: 'hidden', timeout: 4500 })
  await p.waitForTimeout(120)
  await p.screenshot({ path: path.join(output, name + '.png'), animations: 'disabled' })
}
function watch(p) {
  p.setDefaultTimeout(5500)
  p.on('pageerror', (e) => errors.push(e.message))
  p.on('response', (r) => {
    if (r.status() >= 400 && !(r.status() === 401 && r.url().endsWith('/home')))
      errors.push([new URL(r.url()).pathname, r.status()])
  })
}
const action = (p, k) => p.locator(`[data-act="${k}"]`)
const click = (p, k) => action(p, k).first().click()
async function openDoctor(d) {
  await d.goto(base + '/doctor')
  await d.locator('#doctor-login button[type=submit]').click()
  await d.locator('.dm-program-card').first().waitFor()
  assert.equal(await d.locator('.dm-program-card').count(), 9)
  assert.equal(await d.locator('.channel-btn').count(), 4)
  await d.locator('#program-search').fill('肺癌')
  assert.equal(await d.locator('.dm-program-card').count(), 1)
  await d.locator('.dm-program-card').click()
  await click(d, 'open-full')
  await d.locator('.version').first().waitFor()
  assert.equal(await d.locator('.stage').count(), 12)
  await d.locator('.stage summary').first().click()
  assert.match(await d.locator('.stage[open]').innerText(), /进入条件/)
  await d.locator('.detail-head a').first().click()
  await click(d, 'metrics')
  await d.locator('dialog .metric-table').waitFor()
  assert.equal(await d.locator('.metric-table tbody tr').count(), 28)
  await snap(d, '指标配置')
  await d.getByRole('button', { name: '取消' }).click()
  await click(d, 'stats')
  await d.getByRole('button', { name: '近 7 天' }).click()
  await d.waitForTimeout(230)
  await d.keyboard.press('Escape')
  await click(d, 'invite')
  await d.locator('dialog .invitation svg[role=img]').waitFor()
  assert.match(await d.locator('dialog .invitation a').getAttribute('href'), /patient\?join=P05/)
  await d.keyboard.press('Escape')
  hit('医生登录、四频道、九方案、肺癌 12 个阶段和 28 个指标、统计与二维码')
}
async function newFamily(p) {
  await p.goto(base + '/patient')
  await p.locator('#mobile').fill(phone)
  await p.locator('#get-code').click()
  await p.waitForFunction(() => document.querySelector('#code')?.value.length === 6)
  await p.locator('#patient-login .wide').click()
  await p.locator('.family-overview').waitFor()
  assert.equal(await p.locator('.member-tile').count(), 0)
  await click(p, 'member-add')
  await p.locator('#member-form [name=name]').fill(userName)
  await p.locator('#member-form [name=mrn]').fill(trial)
  await p.locator('#member-form [name=sex]').selectOption('其他')
  await p.locator('#member-form [type=submit]').click()
  await p.locator('.member-tile a').click()
  await p.locator('#tab-consult').click()
  await p.locator('#ai-input').waitFor()
  assert.equal(await p.locator('#ai-input').isDisabled(), true)
  await p.locator('.patient-head .brand').click()
  await p.locator('#joinable>summary').click()
  await p.locator('#joinable [data-ref="P05"]').click()
  await p.locator('#enroll-form input').first().check()
  await p.locator('#enroll-form [type=submit]').click()
  await p.locator('.joined-person').waitFor()
  assert.equal(await p.locator('#joinable article').count(), 8)
  await p.locator('.member-tile a').click()
  await p.locator('#task-summary').waitFor()
  assert.equal(await p.locator('.task-tile').count(), 0)
  hit('空家庭建档、未入组禁用咨询、入组后 1 个已加入和 8 个可加入、无自动任务')
}
async function talk(p, q, id, tag) {
  const who = id === 'ai' ? '#consult-page' : id === 'drawer' ? '.patient-drawer' : '.doctor-conversation'
  const root = p.locator(who)
  const input = root.locator('textarea')
  await input.waitFor()
  await p.waitForFunction((selector) => !document.querySelector(selector + ' textarea')?.disabled, who)
  const n = await root.locator('.ai-assistant').count()
  await input.fill(q)
  const stream = p.waitForResponse((r) => new URL(r.url()).pathname.endsWith('/chat'), { timeout: 70000 })
  await root.locator('.chat-send').click()
  const res = await stream
  assert.equal(res.status(), 200)
  assert.match(res.headers()['content-type'], /text\/event-stream/)
  await p.waitForFunction(
    ({ selector, n }) => {
      const el = document.querySelector(selector)
      return (
        el &&
        el.querySelectorAll('.ai-assistant').length > n &&
        !el.querySelector('.streaming') &&
        !el.querySelector('textarea').disabled
      )
    },
    { selector: who, n },
    { timeout: 65000 },
  )
  const item = root.locator('.ai-assistant .message-text').last()
  const result = await item.innerText()
  assert(result.length > 0 && !result.includes('<think>'))
  ai.push({ tag, answer: result })
  return result
}
async function episode(d, p) {
  const patients = [1, 2, 3, 4].map((i) => textFile('patient-' + i).question)
  await p.locator('#tab-consult').click()
  await p.locator('#ai-input').waitFor()
  const a = await talk(p, patients[0], 'ai', 'Q1')
  assert.match(a, /任务|清单/)
  assert.match(a, /临床试验/)
  assert.match(a, /医生/)
  assert.match(a, /肺癌全病程管理/)
  await snap(p, '入组空任务提问')
  await d.locator('a[href="#people"]').click()
  await d.locator('#pm-search').fill(trial)
  const target = d.locator('.pm-patient-card').filter({ hasText: trial })
  await target.click()
  await d.locator('.enrollment-card').click()
  await d.locator('.case-progress').waitFor()
  assert.match(await d.locator('.case-progress').innerText(), /未记录/)
  assert.match(await d.locator('.case-progress').innerText(), /0\/28/)
  await click(d, 'case-ai')
  const questions = [
    '能否派发一份体验问卷？只回答功能，不执行。',
    '已确认，今天派发问卷。标题：随桥·体验问卷。题目：你能看清今天的任务说明吗？选项：能看清、需要更大字体。',
  ]
  await talk(d, questions[0], 'drawer', 'D-咨询')
  assert.equal(await d.locator('#recent-tasks .case-item').count(), 0)
  const answer = await talk(d, questions[1], 'drawer', 'D-确认')
  assert.match(answer, /已派发 1 项/)
  await snap(d, '医生个案助手派卷')
  await click(d, 'drawer-close')
  await d.locator('#recent-tasks .case-item').waitFor()
  hit('患者首次提问、医生助手功能咨询无写入、确认后派发单题问卷')
  await p.locator('#tab-tasks').click()
  await p.locator('.task-tile').waitFor()
  assert.equal(await p.locator('.task-tile').count(), 1)
  await snap(p, '患者待办')
  await p.locator('.task-tile').click()
  await p.locator('#answer-form .question').waitFor()
  assert.equal(await p.locator('.answer').count(), 2)
  assert.match(await p.locator('.question').innerText(), /你能看清今天的任务说明吗/)
  await p.locator('#answer-form [type=submit]').click()
  assert(await p.locator('#answer-form').isVisible())
  await p.locator('.answer').first().click()
  await snap(p, '患者填卷')
  await p.locator('#answer-form [type=submit]').click()
  await p.locator('.task-tile.done').waitFor()
  await p.locator('#tab-record').click()
  await p.locator('.record-card').first().waitFor()
  assert.equal(await p.locator('.record-list button').count(), 2)
  await click(d, 'case-refresh')
  await d.getByText('量表「随桥·体验问卷」填答记录', { exact: false }).first().waitFor()
  const actions = d.locator('.case-actions')
  assert.equal(await actions.locator('[data-kind=documents] .badge').innerText(), '2')
  assert.equal(await actions.locator('[data-kind=tasks] .badge').innerText(), '1')
  assert.equal(await actions.locator('[data-kind=jobs] .badge').innerText(), '3')
  assert.equal(await actions.locator('[data-kind=assessments] .badge').count(), 0)
  await actions.locator('[data-kind=assessments]').click()
  await d.getByText(/暂无测评记录/).waitFor()
  await d.keyboard.press('Escape')
  hit('必答拦截、填答完成、医患两端 2 条档案、3 作业、0 测评')
  await p.locator('#tab-consult').click()
  await p.locator('.ai-assistant').first().waitFor()
  const totals = await talk(p, patients[1], 'ai', 'Q2')
  assert.match(totals, /0|零|无待办/)
  assert.match(totals, /1|一项/)
  const choices = await talk(p, patients[2], 'ai', 'Q3')
  assert.match(choices, /你能看清今天的任务说明吗/)
  assert.match(choices, /能看清(?!今天)/)
  const appt = await talk(p, patients[3], 'ai', 'Q4')
  assert.match(appt, /未|没有|无/)
  assert.match(appt, /复诊|预约/)
  assert.doesNotMatch(appt, /\d{4}[-/年]/)
  await snap(p, '患者连续咨询')
  await p.reload()
  await p.locator('#ai-input').waitFor()
  await p.waitForFunction(() => document.querySelectorAll('.ai-assistant').length === 4)
  await click(p, 'new-chat')
  await p.locator('.chat-empty').waitFor()
  assert.equal(await p.locator('.ai-msg').count(), 0)
  hit('四次提问在同一会话按时序完成，刷新可恢复、新咨询清空当前界面')
}

async function knowledge(d) {
  await d.locator('a[href="#knowledge"]').click()
  await d.locator('.literature-card').first().waitFor()
  assert.equal(await d.locator('.literature-card').count(), 9)
  await d.locator('#kb-search').fill('隐睾诊疗专家共识')
  const doc = d.locator('a[href="#knowledge/literature/L04"]')
  await d.waitForTimeout(250)
  await doc.click()
  await d.locator('#page-jumper').waitFor()
  await d.locator('#page-jumper input').fill('2')
  await d.getByRole('button', { name: '跳转', exact: true }).click()
  await d.getByRole('heading', { name: '第 2 页' }).waitFor()
  const downloadPromise = d.waitForEvent('download')
  await d.getByText('下载原文件').click()
  const download = await downloadPromise
  assert.equal(await download.failure(), null)
  const crypto = require('node:crypto')
  const digest = crypto
    .createHash('sha256')
    .update(fs.readFileSync(await download.path()))
    .digest('hex')
  assert.equal(digest, textFileFromProject('audit.json').documents.find((x) => x.ref === 'L04').sha256)
  await download.delete()
  await d.locator('a[href="#knowledge/scale"]').click()
  await d.locator('.scale-card').first().waitFor()
  assert.equal(await d.locator('.scale-card').count(), 3)
  await d.locator('a[href="#knowledge/scale/S01"]').click()
  await click(d, 'trial')
  const qs = d.locator('#scale-trial .question')
  assert.equal(await qs.count(), 7)
  for (let i = 0; i < 7; i++) await qs.nth(i).locator('.answer').first().click()
  await d.locator('.trial-result').filter({ hasText: /0 ·/ }).waitFor()
  await d.keyboard.press('Escape')
  await d.locator('a[href="#knowledge/article"]').click()
  await d.locator('.article-card').first().click()
  await d.locator('article.prose').waitFor()
  assert((await d.locator('article.prose').innerText()).length > 300)
  hit('文献搜索、跳页、下载原件散列一致、量表实时试填与患教正文')
}
function textFileFromProject(name) {
  return JSON.parse(fs.readFileSync(path.join(cases, '..', name), 'utf8'))
}
async function assistant(d, p) {
  await d.locator('a[href="#assistant"]').click()
  const stage = await talk(d, '肺癌全病程管理有哪些阶段？', 'doctor', 'D-阶段')
  assert.match(stage, /高危人群筛查与筛查结果管理/)
  assert.match(stage, /随访与长期管理/)
  await d.locator('#doctor-input').fill('请查找隐睾诊疗专家共识的来源')
  const history = d.locator('.history-link[data-eid]:not([data-eid=""])').first()
  await history.click()
  await d.locator('#drawer-input').waitFor()
  await d.locator('.patient-drawer .ai-assistant').first().waitFor()
  await d.keyboard.press('Escape')
  assert.equal(await d.locator('#doctor-input').inputValue(), '请查找隐睾诊疗专家共识的来源')
  await talk(d, '请查找隐睾诊疗专家共识的来源', 'doctor', 'D-引用')
  await d.locator('.sources summary').last().click()
  const citation = d.locator('a.citation').first()
  assert.match(await citation.getAttribute('href'), /^#knowledge\/literature\/L04\/\d+$/)
  await snap(d, '通用助手文献引用')
  await citation.click()
  await d.locator('.document-text').waitFor()
  await d.locator('[data-act=thread-filter][data-value=case]').click()
  assert.equal(await d.locator('.history-link[data-eid=""]').count(), 0)
  await history.click()
  await d.locator('.patient-drawer .ai-assistant').first().waitFor()
  await talk(d, '请派发一份单题体验问卷', 'drawer', 'D-文字确认')
  await click(d, 'confirm-survey')
  await d.locator('.patient-drawer .message-text').filter({ hasText: '未重复派发' }).first().waitFor()
  assert.equal(await d.locator('[data-act=confirm-survey]').count(), 0)
  await talk(d, '记录：本地虚构记录核对\nCEA：3 ng/mL', 'drawer', 'D-待记录')
  await talk(d, '确认记录', 'drawer', 'D-已记录')
  await click(d, 'drawer-close')
  await p.locator('#tab-record').click()
  await p.getByText('CEA', { exact: true }).waitFor()
  await p.getByText('3 ng/mL', { exact: true }).waitFor()
  await p.locator('.record-list button').first().click()
  await p
    .locator('dialog')
    .getByText(/本地虚构记录核对/)
    .waitFor()
  await p.keyboard.press('Escape')
  await snap(p, '档案核对')
  await p.locator('#tab-tasks').click()
  await p.locator('.task-tile').first().waitFor()
  assert.equal(await p.locator('.task-tile').count(), 1)
  await d.locator('a[href="#people"]').click()
  await d.locator('#pm-search').fill(trial)
  await d.locator('.pm-patient-card').filter({ hasText: trial }).click()
  await d.locator('.enrollment-card').click()
  await d.locator('.case-progress').filter({ hasText: '1/28' }).waitFor()
  await click(d, 'reextract')
  await click(d, 'confirmed')
  await d
    .locator('#toast')
    .filter({ hasText: /新增 0 项/ })
    .waitFor()
  hit('医生助手列阶段、切回通用会话保留输入、文献引用可回到原页、重复派发和重新抽取不重复入库')
}
async function main() {
  const identity = await fetch(base + '/local-status').then((r) => r.json())
  assert.equal(identity.app, 'carespan')
  assert.match(identity.workspace, /^qa-/)
  const b = await chromium.launch({
    headless: true,
    chromiumSandbox: true,
    executablePath: process.env.CHROME,
  })
  const c = await b.newContext({
    viewport: { width: 1350, height: 840 },
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  })
  const d = await c.newPage(),
    p = await c.newPage()
  await p.setViewportSize({ width: 390, height: 844 })
  watch(d)
  watch(p)
  let ok = false
  try {
    await openDoctor(d)
    await newFamily(p)
    await episode(d, p)
    await knowledge(d)
    await assistant(d, p)
    assert.deepEqual(errors, [])
    ok = true
  } finally {
    if (!ok) await Promise.all([snap(d, '停止位置-医'), snap(p, '停止位置-患')]).catch(() => {})
    fs.writeFileSync(path.join(output, '验证记录.json'), JSON.stringify({ ok, check, ai, errors }, null, 2))
    await b.close()
  }
}
main().catch((e) => {
  console.error(
    e.message.slice(0, 700),
    e.stack
      .split('\n')
      .filter((x) => x.includes('browser.cjs'))
      .slice(0, 2),
  )
  process.exitCode = 1
})
