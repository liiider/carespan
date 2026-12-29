// V26。浏览器实际关闭模型，全程仅一次监测任务，无后续派发。
const { assert, api, base, click, day, register, run, show, snap } = require('./doctor_qa.cjs')

run(async ({ d, p }) => {
  assert.equal((await api(d, 'doctor/home')).ai.provider, 'disabled')
  const plan = await api(d, 'doctor/program-save', { title: '居家监测', disease: '虚构内分泌', stages: [{ title: '首次' }] })
  const eid = await register(d, p, plan)
  await api(d, 'doctor/metrics-save', { ref: plan.ref, metrics: [
    { key: 'morning', type: 'number', label: '晨间自测', enabled: 1, unit: 'mmol/L', position: 1 },
  ] })
  const fields = await api(d, 'doctor/monitor-fields?eid=' + eid)
  const task = await api(d, 'doctor/followup-create', { kind: 'monitor', eid, fields, title: '居家监测', confirmed: true })
  await p.goto(new URL(task.link, base).href)
  await p.getByLabel('测量时间').fill(day(-3) + 'T08:00')
  await p.getByText('没有测量').click()
  await p.getByLabel('未测原因').fill('当天未带仪器')
  for (const [ago, time, value] of [[-2, '07:52', '6.1'], [-1, '07:38', '5.9']]) {
    await click(p, '＋ 再填一次测量')
    const next = p.locator('.measure-time').last()
    await next.getByLabel('测量时间').fill(day(ago) + 'T' + time)
    await next.getByLabel('晨间自测').fill(value)
  }
  await click(p, '提交给张医生')
  await show(p, '资料已提交，您可以关闭页面了')
  const overview = () => api(d, 'doctor/overview?eid=' + eid)
  const latest = (await overview()).course.readings[0]
  await api(d, 'doctor/reading-review', { eid, id: latest.id, basis: '医生电话核对', value: '5.8', confirmed: true, request_id: 'fix' })
  await api(d, 'doctor/course-note', { eid, content: '上次已核对仪器记录', request_id: 'note', confirmed: true })
  const act = (kind, more) => api(d, 'doctor/todo-act', { id: 1, kind, ...more })
  await act('public_reply', { content: '上次提交的记录已经收到。', visible_to_patient: true })
  await act('schedule_next', { content: '回顾缺测说明', due: day(5) })
  await act('contact_log', { method: '微信已回复' })
  await act('complete')
  const approved = '请保留各次记录，未测时可以注明原因。'
  await api(d, 'doctor/knowledge-save', { kind: 'experience', title: '监测日记的缺项',
    body: '先按时刻对照同一单位的两个读数，再核对缺项。', keywords: '晨间自测、居家监测、监测记录、怎么补',
    source: '虚构复核', applies: '有未测项目', exceptions: '无', limits: '只核对记录', when: 'missing',
    approved: true, patient_body: approved, patient_title: '监测记录', patient_source: '门诊记录说明',
    confirmed: true, review: true, request_id: 'kb' })
  // 停止新增任务，保留合法绑定。先清空本轮，再从固定入口进入。
  await p.goto(base + '/consult')
  await show(p, '上次提交的记录已经收到。')
  await p.locator('#ask textarea').fill('居家监测怎么补？只限本轮')
  await click(p, '发送')
  await show(p, approved)
  await click(p, '更多')
  await click(p, '清空本轮咨询')
  await p.locator('.bubble').first().waitFor({ state: 'detached' })
  await p.reload()
  assert.doesNotMatch(await p.locator('body').innerText(), /只限本轮|绑定|核对仪器记录/)
  await p.locator('.progress').getByText(/回顾缺测说明/).waitFor()
  await snap(p, '01-无新增可回查', [390,320])
  await click(p, '下次安排')
  await p.locator('.reply').filter({ hasText: '回顾缺测说明' }).waitFor()
  await p.locator('#ask textarea').fill('监测记录怎么补？')
  await click(p, '发送')
  await show(p, approved)
  await show(p, '出处　监测记录 · 门诊记录说明 · 第 1 版')
  assert.doesNotMatch(await p.locator('body').innerText(), /先按时刻|虚构复核|电话核对|5\.8|医生确认|只限本轮/)
  await snap(p, '02-无模型仍可咨询', [390,320])
  await d.goto(base + '/doctor#case/' + eid)
  await d.getByLabel('起草对象').selectOption('')
  await click(d, '补充要求')
  await d.getByLabel('补充要求（选填）').fill('核对上次以来的自测变化和资料缺口')
  await click(d, '起草回复')
  const pane = d.locator('.draft-review')
  await pane.getByText('按记录整理', { exact: true }).first().waitFor()
  const summary = await pane.locator('.draft-summary').innerText()
  for (const phrase of ['6.1', '5.8', '医生确认', '上次已核对仪器记录', '上次提交的记录已经收到', '当天未带仪器', '回顾缺测说明']) {
    assert.ok(summary.includes(phrase), summary)
  }
  assert.doesNotMatch(summary, /只限本轮|5\.9/)
  await pane.locator('.assist-sources > summary').click()
  await pane.locator('.assist-ref summary').click()
  await pane.getByText(/先按时刻对照/).waitFor()
  await snap(d, '03-按已有病程核对', undefined, pane)
  assert.equal((await overview()).tasks.length, 1)
  assert.equal((await overview()).course.open.length, 0)
  assert.equal((await overview()).course.pending.length, 0)
  assert.equal((await overview()).course.plans.length, 1)
  console.log('✓ E · 无模型、无未办事项、清空重开后患者仍能查安排和批准说明，医生可核对变化与适用版本')
})
