const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.PW || 'playwright')
const study = path.resolve(__dirname, '../../thoracic-private/context-20261222')
const output = path.resolve(process.env.ARTIFACTS || path.join(study, 'browser'))
const base = 'http://127.0.0.1:' + Number(process.env.TEST_PORT || 8924)
const problems = []
const records = []
const questions = JSON.parse(fs.readFileSync(path.join(study, 'questions.json'), 'utf8'))
process.umask(0o077)
fs.mkdirSync(output, { mode: 0o700, recursive: true })
const watch = (page) => {
  page.setDefaultTimeout(7500)
  page.on('pageerror', (e) => problems.push(e.message))
  page.on('response', (r) => {
    if (r.status() >= 400 && r.status() !== 401) problems.push([new URL(r.url()).pathname, r.status()])
  })
}
const checkWidth = async (p) => {
  const overflow = await p.evaluate(() =>
    [document.documentElement, ...document.querySelectorAll('.messages,.tool-card,.message-text')].some(
      (n) => n.scrollWidth > n.clientWidth + 2,
    ),
  )
  assert.equal(overflow, false)
}
const shot = async (page, name) => {
  await checkWidth(page)
  await page.screenshot({ path: path.join(output, name + '.png'), animations: 'disabled' })
}
async function ask(page, id, expected) {
  const doctor = id.startsWith('D')
  const sel = doctor ? '.patient-drawer' : '#consult-page'
  const shell = page.locator(sel)
  await shell.locator('textarea').fill(questions[id])
  const result = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith('/chat'), { timeout: 85000 })
  await shell.locator('.chat-send').click()
  const response = await result
  assert.equal(response.status(), 200)
  const data = (await page.evaluate(() => window.lastContextStream)).trim().split(/\r?\n\r?\n/).map((p) => {
    const [k,v] = p.split(/\r?\n/)
    return [k.slice(7), JSON.parse(v.slice(6))]
  })
  assert.equal(data.at(-1)[0], 'done')
  const cardNames = data.filter(([k]) => k === 'tool_end').map(([,v]) => v.name)
  assert.deepEqual(data.filter(([k]) => k === 'tool_start').map(([,v]) => v.name), cardNames)
  for (const name of expected) assert(cardNames.includes(name), id + ' ' + name)
  if (!doctor) assert.equal(cardNames.length, 0)
  const meta = data.at(-1)[1].context
  assert.deepEqual((meta.tools || []).map((x) => x.name), cardNames)
  await page.waitForFunction((s) => {
    const r = document.querySelector(s)
    return !r.querySelector('textarea').disabled && !r.querySelector('.streaming') && r.querySelector('.ai-assistant')
  },sel,{ timeout: 85000 })
  const answer = await shell.locator('.ai-assistant .message-text').last().innerText()
  const streamed = data.filter(([k]) => k === 'delta').map(([,v]) => v.text).join('').trim()
  const expectedText = await page.evaluate(async text => {
    const { format } = await import('/ui.js')
    const template = document.createElement('template')
    template.innerHTML = format(text)
    return template.content.textContent.trim()
  },streamed)
  assert.equal(await shell.locator('.ai-assistant .message-text').last().textContent().then(t=>t.trim()), expectedText)
  assert(!answer.includes('<think>'))
  assert(!answer.includes('LOCAL-DEMO-01'))
  await checkWidth(page)
  records.push({ id, answer, cardNames, input: meta.selection?.names, sources: meta.sources })
  console.log(id, answer.length, cardNames.join(','))
}
async function run() {
  const identity = await fetch(base + '/local-status').then((r) => r.json())
  assert.match(identity.workspace, /^qa-context-/)
  const b = await chromium.launch({ headless:true,chromiumSandbox:true,executablePath:process.env.CHROME })
  try {
    const c = await b.newContext({viewport:{width:1350,height:840},locale:'zh-CN'})
    await c.addInitScript(() => {
      const send = window.fetch.bind(window)
      window.fetch = async (...args) => {
        const reply = await send(...args)
        if (new URL(reply.url).pathname.endsWith('/chat')) window.lastContextStream = reply.clone().text()
        return reply
      }
    })
    const p = await c.newPage(), d = await c.newPage()
    watch(p)
    watch(d)
    await p.setViewportSize({width:390,height:844})
    await p.goto(base+'/patient')
    await p.locator('[data-act=test-number]').click()
    await p.waitForFunction(()=>document.querySelector('#code')?.value.length === 6)
    await p.locator('#patient-login .wide').click()
    await p.locator('.member-tile a').first().click()
    await p.locator('#tab-consult').click()
    await p.locator('#ai-input').waitFor()
    if (await p.locator('.ai-user').count()) await p.locator('[data-act=new-chat]').click()
    for(const key of ['P1','P2','P3','P4','P5','P6']){
      await ask(p,key,[])
      if(key==='P5') await shot(p,'患者随访')
    }
    await p.reload()
    await p.locator('.ai-assistant').nth(5).waitFor()
    assert.equal(await p.locator('.tool-card,.sources').count(),0)
    assert.equal(await p.locator('.ai-user').count(),6)
    await shot(p,'患者重载')
    await d.goto(base+'/doctor')
    await d.locator('#doctor-login button[type=submit]').click()
    await d.locator('a[href="#people"]').click()
    await d.locator('#pm-search').fill('LOCAL-DEMO-01')
    await d.locator('.pm-patient-card').filter({hasText:'LOCAL-DEMO-01'}).click()
    await d.locator('.enrollment-card').click()
    await d.locator('[data-act=case-ai]').click()
    await d.locator('#drawer-input').waitFor()
    if (await d.locator('.patient-drawer .ai-user').count()) await d.locator('[data-act=new-chat]').click()
    await ask(d,'D1',['get_patient_journey','get_program_guideline'])
    await ask(d,'D2',['get_patient_profile','get_record_entry'])
    assert.equal(await d.locator('.tool-name:text-is("get_record_entry")').count(),2)
    const card=d.locator('.tool-card').last()
    await card.locator('summary').last().click()
    assert.match(await card.locator('pre:visible').innerText(),/task_record/)
    await shot(d,'双来源')
    await ask(d,'D3',['get_health_article','get_knowledge_doc','grep','read'])
    await d.locator('.sources summary').last().click()
    assert.equal(await d.locator('a.citation[href$="/L01/17"]').count(),1)
    await shot(d,'文献出处')
    await ask(d,'D4',['get_program_guideline'])
    await ask(d,'D5',['get_program_guideline'])
    const count=records.reduce((n,r)=>n+r.cardNames.length,0)
    assert.equal(await d.locator('.tool-card').count(),count)
    await d.reload()
    await d.locator('[data-act=case-ai]').click()
    await d.locator('.patient-drawer .ai-assistant').nth(4).waitFor()
    assert.equal(await d.locator('.tool-card').count(),count)
    await d.locator('.sources summary').last().click()
    await shot(d,'医生跨阶段')
    const link=d.locator('a.citation[href$="full/1-6"]').last()
    await link.click()
    await d.locator('.stage[open][data-stage="1-6"]').waitFor()
    await shot(d,'阶段定位')
    assert.deepEqual(problems,[])
  }finally{
    fs.writeFileSync(path.join(output,'results.json'),JSON.stringify({records,problems},null,2))
    await b.close()
  }
}
run().catch(e=>{console.error(e);process.exitCode=1})
