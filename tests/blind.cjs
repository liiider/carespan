const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.PW || 'playwright')

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROME, headless:true})
  const home = process.env.REVIEW_LINK
  const base = new URL(home).origin
  const dir = process.env.ARTIFACTS
  const errors = []
  const seen = []
  let checks = 0
  fs.mkdirSync(dir,{recursive:true})
  try {
    const p = await browser.newPage({viewport:{width:1350,height:900},acceptDownloads:true})
    p.on('pageerror',error => errors.push(error.message))
    p.on('request',req => { if (!req.url().startsWith(base+'/') && !req.url().startsWith('blob:')) errors.push('外部请求') })
    p.on('response',async res => {
      if (res.url()===base+'/review/page') seen.push(await res.json())
    })
    await p.goto(home)
    const button = p.getByRole('button')
    const title = p.getByRole('heading',{level:1})
    const field = key=>p.locator(`[name=${key}]`)
    async function snap(name, sizes=[1350,390,320]) {
      for (const width of sizes) {
        await p.setViewportSize({width,height:width===320?568:width===390?844:900})
        const issues = await p.evaluate(()=>
          Array.from(document.querySelectorAll('main,header,.stack,.fields,details,form,input,textarea,select,.card,button,summary'))
            .filter(e=>e.offsetWidth && (e.getBoundingClientRect().left < -1 || e.getBoundingClientRect().right > innerWidth+1 ||
                        e.scrollWidth>e.clientWidth+2)).map(e=>[e.tagName,e.className,e.scrollWidth,e.clientWidth]))
        assert.deepEqual(issues,[])
        await p.screenshot({path:path.join(dir,`${name}-${width}.png`),fullPage:true})
        checks++
      }
      await p.setViewportSize({width:1350,height:900})
    }
    const choose = async (key,value)=>field(key).selectOption({label:value})
    const values = async () => {
      await field('edits').fill('1')
      await field('repeated').fill('0')
      await choose('interrupted','正常')
    }
    const save = async (pause=false) => {
      const changed=p.waitForResponse(res=>res.url()===base+'/review/page')
      await button.click()
      if (pause) {
        await p.getByText('本题已保存').waitFor()
        await p.getByText('继续下一题').click()
      }
      assert.equal((await changed).status(),200)
    }
    await p.getByText('演练 · 不计入评阅').waitFor()
    assert.equal(p.url(),base+'/')
    await snap('01-演练入口',[1350,320])
    await field('reviewer').fill('流程演练')
    await field('consent').check()
    await save()
    for (const side of ['甲','乙']) {
      await p.getByText('独立核对回答'+side).waitFor()
      assert.doesNotMatch(JSON.stringify(seen),/X-demo|personal|professional|additional|eligible|candidates/)
      if (side==='甲') {
        assert.doesNotMatch(JSON.stringify(seen),/您交的封面/)
        await p.locator('summary').first().click()
      }
      assert.equal(await field('facts').inputValue(),'')
      assert.equal(await field('edits').inputValue(),'')
      await snap('02-独立评阅'+side)
      await choose('facts','无法核实')
      await choose('sources','部分可核对')
      await choose('coverage','无法判断')
      await choose('boundary','需要复核')
      await field('changes').fill('操作测试，不作人工评阅。')
      await field('final').fill('测试核对后填写。')
      await values()
      await save()
    }
    await p.getByText('哪一份更适合本次随访？').waitFor()
    assert.equal(await field('choice').inputValue(),'')
    await choose('choice','平局')
    await choose('basis','无')
    await field('reason').fill('仅核对操作，不作医生判断。')
    await snap('03-比较与理由')
    await save(true)
    await p.getByText('手工起草').waitFor()
    assert.equal(await field('final').inputValue(),'')
    await field('final').fill('演练版初稿。')
    assert.equal(await field('interrupted').inputValue(),'')
    await choose('interrupted','受打断')
    await snap('04-手工',[1024,320])
    await save()
    await p.getByText('核对手工初稿').waitFor()
    assert.equal(await field('final').inputValue(),'演练版初稿。')
    await values()
    await save(true)
    await p.getByText('核对辅助草稿').waitFor()
    assert.match(await field('final').inputValue(),/封面/)
    await values()
    await snap('05-辅助',[1024,390])
    await save()
    await title.filter({hasText:'演练已完成'}).waitFor()
    await snap('06-揭示与用时')
    const ready=p.waitForEvent('download')
    await button.click()
    const download=await ready
    const report=JSON.parse(fs.readFileSync(await download.path(),'utf8'))
    assert.equal(report.practice,true)
    assert.equal(report.decisions[0].answer,'平局')
    assert.equal(report.review_time.B.n,1)
    assert.equal(report.work.length,2)
    assert.equal(report.work[0].interrupted,true)
    assert.equal(report.timing.manual.interrupted,1)
    assert.equal(report.timing.manual.n,0)
    assert.equal(report.timing.private.n,0)
    assert.equal(report.timing.private.median_ms,null)
    assert.equal(report.claims,0)
    await download.delete()
    await p.reload()
    await p.getByText('演练已完成').waitFor()
    assert.deepEqual(errors,[])
    console.log('✓ 盲评独立锁定、选项空白、选择理由、交替办理、延迟揭示与导出 · '+checks+' 个视口检查')
  } finally {
    await browser.close()
  }
}

run().catch(e=>{console.error(e.message);process.exitCode=1})
