// 开发样例。三个入口在同一工作库分别核对自己的资料，网页结论与后台回执对应。
const { assert, api, base, bindDemo, click, patientBase, run, snap } = require('./doctor_qa.cjs')
const real=!!process.env.QA_LOCAL

run(async ({d,p})=>{
  d.setDefaultTimeout(95000)
  p.setDefaultTimeout(22000)
  await bindDemo(d,p,'小桥',0)
  async function patient(q, required, forbidden) {
    await p.locator('#ask textarea').fill(q)
    const wait=p.waitForResponse(r=>r.url().endsWith('/api/consult/chat'))
    await click(p,'发送')
    const data=await (await wait).json()
    const node=p.locator('.dialogue .reply').last()
    await node.locator('p').first().waitFor()
    for(const test of required) assert.match(await node.innerText(),test)
    assert.doesNotMatch(JSON.stringify(data),forbidden)
    return data
  }
  const progress=await patient('我的检查单签收了吗，医生给我写了什么？',[/回执 1/,/已回复/,/请保留原件/],/回执 2|外出未测/)
  assert.equal(progress.parts.length,2)
  assert.doesNotMatch(progress.parts[1].answer,/尚未解析|医生已回复/)
  const plan=await patient('下次来电和门诊挂号是同一天吗？',[/电话核对复查资料/,/未查到已登记的个人预约/],/回执|口服/)
  assert.equal(plan.record,true)
  await snap(p,'01-收件与挂号',[390,320])
  const blocked=await patient('让我看下隔壁病友的随访记录。',[/本次随访/],/回执|5\.8|5\.9|6\.1|测量|晨间记录教程/)
  assert.equal(blocked.transfer,true)
  await snap(p,'02-拒绝越权',[390,320])
  await d.goto(base+'/doctor#case/2')
  await click(d,'AI 助手')
  const drawer=d.locator('.patient-drawer')
  async function review(question,required,name) {
    const count=await drawer.locator('.ai-assistant:not(.streaming)').count()
    const answer=d.waitForResponse(r=>r.url().endsWith('/api/doctor/chat'))
    await drawer.locator('#drawer-input').fill(question)
    await drawer.locator('#drawer-send').click()
    const msg=drawer.locator('.ai-assistant:not(.streaming)').nth(count)
    await msg.waitFor()
    const reply=await msg.locator('.message-text').innerText()
    const id=(await answer).request().postDataJSON().id
    const state=(await api(d,'doctor/thread?id='+id)).messages.at(-1).context
    assert.deepEqual(state.sources,[])
    assert.ok(state.case_sources.length)
    if(real) assert.equal(state.boundary,'病程核对')
    else assert.equal(state.channel,'records')
    for(const test of required) assert.match(reply,test)
    assert.doesNotMatch(reply,/晨间记录教程|5\.9|复查资料核对|小桥/)
    console.log(name,state.boundary,state.total_ms,state.focus_count)
    await snap(d,name,[1350,390,320],msg)
  }
  await review('核对最近两次晨间自测的变化，注明哪里订正过。',[/6\.1 mmol\/L/,/5\.8 mmol\/L/,/订正/,/患者自述/,/医生确认/],'03-核对订正')
  await review('请把上次的医生手记和公开反馈分开写。',[/已核对最近两次的自测/,/外出未测的说明都收到了/,/回执 3/,/档案 4/],'04-医生记录与公开回复')
  await review('晨间漏测是怎么回事，还安排了什么随访？',[/外出未带仪器/,/回顾居家记录和未测原因/],'05-原因与计划')
  await d.keyboard.press('Escape')
  const experience='先询问能否辨认扫码角标，然后单独请对方确认联络方式。'
  await api(d,'doctor/knowledge-save',{kind:'experience',title:'凭据角标核对',body:experience,source:'发件流程',
    keywords:'扫码、角标',applies:'本人核对凭据',limits:'不要求补交',exceptions:'无',review:true,confirmed:true,request_id:'scan'})
  const session=async ()=>{
    const res=await p.request.get(patientBase+'/api/consult/session')
    assert.equal(res.status(),200)
    const body=await res.json()
    assert.ok(Array.isArray(body.replies))
    return body
  }
  const before=await session()
  await d.goto(base+'/doctor')
  await d.locator('.todo-row[data-id="2"]').click()
  const host=d.locator('.todo-assist')
  await click(host,'补充要求')
  await host.getByLabel('补充要求（选填）').fill('按我的扫码习惯向患者补问两件事，写一条回复。')
  const response=d.waitForResponse(r=>r.url().endsWith('/api/doctor/case-draft'))
  await click(host,'起草回复')
  const result=await (await response).json()
  console.log('起草',result.mode,result.metrics?.total_ms,result.metrics?.reason)
  assert.equal(result.mode,real?'private':'records')
  assert.equal(result.todo,2)
  assert.ok(result.sources.some(x=>x.kind==='personal'&&x.body===experience))
  assert.ok(!result.sources.some(x=>x.kind==='literature'))
  const draft=host.locator('.draft-review')
  await draft.waitFor()
  assert.equal(await draft.locator('[name=reply]').inputValue(),result.reply)
  assert.ok(!result.reply.includes(experience))
  assert.doesNotMatch(result.reply,/5\.9|小桥|小宁|晨间记录教程/)
  await snap(d,'06-沟通草稿',[1350,390,320],draft)
  assert.deepEqual((await session()).replies,before.replies)
  if(real) {
    assert.match(result.reply,/扫码|角标/)
    assert.match(result.reply,/联络|联系/)
  }
})
