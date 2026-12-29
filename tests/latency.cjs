// V42。按正常页面操作。计时从发起按钮单击事件，到新内容就绪并经过绘制机会。
const { chromium } = require(process.env.PW || 'playwright')
const { assert, api, base, bindDemo, click, page, patientBase } = require('./doctor_qa.cjs')
const config = JSON.parse(process.env.QA_TIMING)
const fs = require('node:fs')
const path = require('node:path')
const urls = {consult: '/api/consult/chat', read:'/api/doctor/file-query',draft:'/api/doctor/case-draft'}
const log = x=>console.log(JSON.stringify(x))
const sleep = ms => new Promise(resolve=>setTimeout(resolve,ms))

async function setup(browser, lane) {
  const d=await page(browser,1350)
  d.setDefaultTimeout(18000)
  await d.goto(base+'/doctor')
  await click(d,'登录')
  await d.locator('.workbench').waitFor()
  const p=await page(browser,390,patientBase)
  await bindDemo(d,p,config.names[lane],lane)
  for (const target of [d,p]) {
    target.on('request',r=>{
      if (![base,patientBase].includes(new URL(r.url()).origin)) throw new Error('非本机业务入口')
    })
    target.on('pageerror',()=>{throw new Error('页面执行错误')})
  }
  return {d,p,lane}
}

async function view(task,seat) {
  const {d,p,lane}=seat
  if (task==='consult') return
  if (task==='read') {
    await d.goto(base+'/doctor#knowledge')
    await d.locator('#book-ask').waitFor()
    return
  }
  await d.goto(base+'/doctor')
  await d.locator(`.todo-row[data-id="${lane+1}"]`).click()
  await d.locator('.todo-assist').waitFor()
}

async function ready(seat,task,index) {
  const {d,p,lane}=seat
  const tab=task==='consult'?p:d
  const id=task+'-'+index+'-'+lane
  await tab.setExtraHTTPHeaders({'X-QA-Request':id})
  let button
  if (task==='consult') {
    await p.locator('#ask textarea').fill(config.short[(index*config.lanes+lane)%config.short.length])
    button=p.getByRole('button',{name:'发送',exact:true})
  } else if (task==='read') {
    await d.locator('#book-ask textarea').fill(config.long)
    button=d.locator('#book-ask button')
  } else {
    const assist=d.locator('.todo-assist')
    if (await assist.locator('.draft-review').count()) {
      await click(assist,'收起')
      await assist.locator('.draft-review').waitFor({state:'detached'})
    }
    button=assist.getByRole('button',{name:'起草回复',exact:true})
  }
  await button.scrollIntoViewIfNeeded()
  const limit=config.seconds[task]*1000
  const release=async () => {
    // 只观测 DOM。每个并发请求使用不同的页面与身份，不复用上轮结果节点。
    await button.evaluate((el,kind)=>{
      const query = kind==='consult'?'.dialogue .reply':kind==='read'?'.book-answer':'.todo-assist .draft-review'
      const latest=()=>Array.from(document.querySelectorAll(query)).at(-1)
      const prior=latest()
      window.qaPaint=null
      window.qaStart=null
      el.addEventListener('click',()=>{
        const start=performance.now()
        window.qaStart=performance.timeOrigin+start
        const observer=new MutationObserver(()=>{
          const current=latest()
          if (!current || current===prior || !current.getClientRects().length) return
          if (kind==='consult' && (current.matches('[aria-busy=true]') || !current.querySelector('p'))) return
          if (kind==='draft' && (!current.querySelector('[name=reply]')?.value || !current.querySelector('[name=plan]')?.value)) return
          if (kind==='read' && !current.querySelector('h2')) return
          observer.disconnect()
          requestAnimationFrame(()=>requestAnimationFrame(()=>{
            window.qaPaint={elapsed:Math.round(performance.now()-start),started:Math.round(window.qaStart)}
          }))
        })
        observer.observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true})
      },{capture:true,once:true})
    },task)
    const fallback=Date.now()
    let status=0
    let mode=''
    let quality=false
    let issue=''
    let handoff=false
    let tools=0,rounds=[]
    let draftId
    try {
      const pending=tab.waitForResponse(r=>r.url().endsWith(urls[task]),{timeout:limit+9000})
      const [response]=await Promise.all([pending,button.click()])
      status=response.status()
      const result=await response.json()
      if (status!==200) throw new Error('HTTP '+status)
      mode=result.mode||''
      await tab.waitForFunction(()=>Boolean(window.qaPaint),undefined,{timeout:6500,polling:32})
      if (task==='consult') {
        const active=p.locator('.dialogue .reply').last()
        const visible=await active.innerText()
        handoff=await p.getByRole('button',{name:'提交给医生',exact:true}).first().isVisible()
        quality=mode==='matched' && result.sources?.length>0 && visible.includes(result.answer) &&
          result.answer.includes('清晰材料无需重复上传')
      } else if (task==='read') {
        const visible=await d.locator('.book-answer').innerText()
        tools=result.trace.calls.length
        rounds=result.trace.rounds
        quality=mode==='助手整理' && result.focus.length>0 && !result.gaps.length &&
          result.sources.length===await d.locator('.book-source').count() &&
          config.evidence.every(t=>visible.includes(t))
      } else {
        const current=d.locator('.todo-assist .draft-review')
        draftId=result.id
        tools=result.reading?.calls?.length||0
        rounds=result.reading?.rounds||[]
        quality=mode==='private' && result.todo===lane+1 && result.eid===lane+1 && !result.stale &&
          await current.locator('[name=reply]').inputValue()===result.reply &&
          await current.locator('[name=plan]').inputValue()===result.plan &&
          await current.locator('.draft-summary').innerText().then(x=>x.includes(result.summary)) &&
          result.sources.some(x=>x.kind==='todo' && x.id===lane+1)
        if (result.metrics?.reason) issue=result.metrics.reason
      }
    } catch(e) {
      issue=status && status!==200?'HTTP '+status:e.name==='TimeoutError'?'等待页面超时':'页面未完成'
    }
    const painted=await tab.evaluate(()=>window.qaPaint)
    const start=painted?.started||Math.round(await tab.evaluate(()=>window.qaStart||0))||fallback
    const elapsed=painted?.elapsed??(Date.now()-start)
    const success=!!painted && elapsed<=limit && !!quality && status===200
    if (!success && !issue) issue=elapsed>limit?'整页超时':!painted?'结果未显示':!['private','matched','助手整理'].includes(mode)?'降级':'未通过内容核对'
    const row={id,task,lane,index,status,mode,issue,success,started:start,elapsed,painted:!!painted,tools,rounds,handoff,draftId}
    log(row)
    return row
  }
  return release
}

async function exercise(browser) {
  const seats=[]
  for (let lane=0;lane<config.lanes;lane++) seats.push(await setup(browser,lane))
  for (const task of config.tasks) {
    await Promise.all(seats.map(seat=>view(task,seat)))
    const batches=Math.ceil(config.count/config.lanes)
    for (let n=-1;n<batches;n++) {
      if (n===-1 && !config.warmup) continue
      const jobs=await Promise.all(seats.map(s=>ready(s,task,n)))
      const batch=await Promise.all(jobs.map(submit=>submit()))
      if (n===0) {
        const p=task==='consult'?seats[0].p:seats[0].d
        await p.screenshot({path:path.join(process.env.ARTIFACTS,task+'.png')})
      }
      if (batch.some(x=>!x.painted)) {
        for (const seat of seats) {
          const p=task==='consult'?seat.p:seat.d
          await p.reload()
          await view(task,seat)
        }
      }
    }
  }
}

async function main() {
  const browser=await chromium.launch({executablePath:process.env.CHROME,headless:true})
  try { await exercise(browser) } finally { await browser.close() }
}
main().catch(error=>{console.error(error.message.slice(0,500));process.exitCode=1})
