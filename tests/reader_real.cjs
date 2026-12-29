// 全新虚构工作库，在真实本地推理服务上观察最终交付和模型用量。
const { assert, api, base, click, run, snap } = require('./doctor_qa.cjs')

run(async ({ d }) => {
  d.setDefaultTimeout(95000)
  const note = '请查《演练收件手册》原文，复查要带哪些材料？'
  const long = '请按《流转长指南》核对澄卡凭证是否需要重传，别的医院有什么例外？'
  const manual = '按《复查收件核对手册》，复查收件时别的医院报告需要重复上传吗？'
  const issues = []
  async function ask(text, name, must, where = 'doctor') {
    const host = where === 'doctor' ? d : d.locator('.patient-drawer')
    const before = await host.locator('.ai-assistant:not(.streaming)').count()
    await host.locator('#' + where + '-input').fill(text)
    const pending = d.waitForResponse(r=>r.url().endsWith('/api/doctor/chat'))
    const start = performance.now()
    await host.locator('#' + where + '-send').click()
    const msg = host.locator('.ai-assistant:not(.streaming)').nth(before)
    await msg.waitFor()
    const value = await msg.locator('.message-text').innerText()
    const elapsed = Math.round(performance.now()-start)
    const id = (await pending).request().postDataJSON().id
    const meta = (await api(d,'doctor/thread?id='+id)).messages.at(-1).context
    console.log(name, elapsed, meta.model || meta.boundary, meta.prompt_tokens, meta.completion_tokens,
      meta.selection?.ms, meta.reading?.rounds, JSON.stringify(value))
    if (/不需要重复上传|需要带的材料包括报告日期|需要带的材料应包括/.test(value))
      issues.push([name, '原文没有这样的肯定结论'])
    for (const keyword of must) if (!keyword.test(value)) issues.push([name, String(keyword)])
    if (meta.channel !== 'model') issues.push([name, meta.channel])
    await msg.locator('.sources summary').click()
    await snap(d,name,[1350,390],msg)
    return msg
  }
  await d.goto(base+'/doctor#assistant')
  const first = await ask(note,'01-短笔记',[/青栎签/,/日期/,/页数/,/未找到明确的携带清单/])
  const link = await first.locator('a.citation').getAttribute('href')
  await ask(manual,'02-外院例外',[/外院报告需先由医生核对/,/已交清晰的本院报告无需重复上传/])
  const last = await ask(long,'03-长文',[/外院/,/原章/,/无需|不用|不必/,/2|两|二/,/电子/])
  assert.equal(await last.locator('a.citation').count(),5)
  await d.goto(base+'/doctor#case/1')
  await click(d,'AI 助手')
  const second = await ask(note,'04-个案',[/青栎签/,/日期/,/页数/,/未找到明确的携带清单/],'drawer')
  assert.equal(await second.locator('a.citation').filter({hasText:'演练收件手册'}).getAttribute('href'),link)
  await d.keyboard.press('Escape')
  await d.goto(base+'/doctor')
  await d.locator('.todo-row[data-id="2"]').click()
  const assist = d.locator('.todo-assist')
  await click(assist,'补充要求')
  await assist.getByLabel('补充要求（选填）').fill(note)
  const pending = d.waitForResponse(r=>r.url().endsWith('/api/doctor/case-draft'))
  const start = performance.now()
  await click(assist,'起草回复')
  const draft = assist.locator('.draft-review')
  await draft.waitFor()
  const result = await (await pending).json()
  console.log('待办',Math.round(performance.now()-start),result.mode,result.metrics, result.summary,result.reply,result.plan)
  if (result.mode !== 'private') issues.push(['待办',result.mode])
  await draft.locator('.assist-sources > summary').click()
  const detail = draft.locator('.assist-original')
  await detail.locator('summary').click()
  assert.equal(await detail.locator('a').getAttribute('href'),link)
  assert.match(result.reply, /请保留已提交的报告原件，复查时可以带上。/)
  assert.doesNotMatch(result.reply+result.plan,/青栎签|演练收件手册/)
  await snap(d,'05-待办',[1350,390],draft)
  assert.deepEqual(issues,[])
})
