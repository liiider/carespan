const {chromium} = require(process.env.PW)
const {pathToFileURL, fileURLToPath} = require('node:url')
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const dir = path.resolve(process.env.ARTIFACTS || '../thoracic-private/context-20261222')
const file = path.join(dir, '原版AI上下文对照.html')

async function run() {
  process.umask(0o077)
  const browser = await chromium.launch({executablePath: process.env.CHROME, headless: true, chromiumSandbox: true})
  const result = {views:[], errors:[], visited:0}
  try {
    const ctx = await browser.newContext({offline:true, locale:'zh-CN'})
    const page = await ctx.newPage()
    page.setDefaultTimeout(4000)
    page.on('pageerror', e => result.errors.push(e.message))
    page.on('request', r => {if (!r.url().startsWith('file:')) result.errors.push('检测到外部请求')})
    const links = new Set()
    for (const [width,height] of [[1340,950],[390,844],[320,740]]) {
      await page.setViewportSize({width,height})
      await page.goto(pathToFileURL(file).href)
      await page.waitForSelector('.question')
      assert.equal(await page.locator('#nav a').count(),15)
      if (width !== 320) await page.screenshot({path:path.join(dir, (width > 700 ? '桌面' : '手机') + '对照.png')})
      const refs = await page.locator('#nav a').evaluateAll(nodes => nodes.map(a => a.hash.slice(1)))
      const stats = {width, overflow:[], stages:0, counterfactuals:0}
      for (const ref of refs) {
        await page.locator('#nav a[href="#'+ref+'"]').click()
        await page.locator('#nav a[aria-current="true"][href="#'+ref+'"]').waitFor()
        const data = await page.evaluate(ref => {
          const c = JSON.parse(document.querySelector('#data').textContent).cases.find(v => v.ref === ref)
          const q = s => document.querySelector(s)
          const view = {visits:0,overflow:[],links:[]}
          for (const version of ['old','new']) {
            q('[data-key='+version+']').click()
            c[version].forEach((r,i) => {
              q('[data-round="'+i+'"]').click()
              if (q('.question h3').textContent !== c.question ||
                  q('.duo article:first-child .reply').textContent !== c.answer ||
                  q('.duo article:last-child .reply').textContent !== r.answer ||
                  document.querySelectorAll('#current .miss.tag').length !== Object.values(r.checks).filter(v => !v).length)
                throw Error(ref+' '+version+' '+i)
              document.querySelectorAll('#current details').forEach(d => {d.open = true})
              if (document.documentElement.scrollWidth > innerWidth+1) view.overflow.push(ref+' '+version+' '+i)
              view.visits++
            })
          }
          view.links = [...document.links].map(a => a.href)
          return view
        },ref)
        result.visited += data.visits
        stats.overflow.push(...data.overflow)
        for (const url of data.links) links.add(fileURLToPath(new URL(url)))
      }
      await page.locator('#coverage>summary').click()
      for (const b of await page.locator('#matrix button').all()) {
        await b.click()
        assert.ok((await page.locator('#stageRead').innerText()).startsWith('第 '+await b.getAttribute('data-stage')+' 阶段'))
        stats.stages++
      }
      await page.locator('#controls>summary').click()
      for (const t of await page.locator('#tests summary').all()) {
        await t.click()
        stats.counterfactuals++
      }
      await page.locator('#materials>summary').click()
      const conditions = await page.locator('.experiment summary').all()
      assert.equal(conditions.length,10)
      for (const condition of conditions) await condition.click()
      assert.equal(await page.locator('.experiment details[open] .reply').count(),30)
      await page.locator('#limits>summary').click()
      assert.equal(stats.stages,12)
      assert.equal(stats.counterfactuals,12)
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true)
      assert.deepEqual(stats.overflow,[])
      result.views.push(stats)
    }
    for (const link of links) assert.ok(fs.existsSync(link),link)
    result.files = links.size
    assert.deepEqual(result.errors,[])
    fs.writeFileSync(path.join(dir,'页面核对.json'), JSON.stringify(result,null,2),{mode:0o600})
    console.log(JSON.stringify(result))
  } finally { await browser.close() }
}
run().catch(e=>{console.error(e.stack.slice(0,610)); process.exitCode=1})
