// V39。只在独立空库导出，像普通编辑器一样改保存下来的文本后再次导入。
const fs = require('node:fs')
const { execFileSync } = require('node:child_process')
const { assert, api, base, click, run, show, snap } = require('./doctor_qa.cjs')

run(async ({ d }) => {
  const original = '收件时核对签发日期。'
  const changed = '收件时核对签发日期和科室。'
  const release = '请核对收件单日期。'
  const item = await api(d,'doctor/knowledge-save',{title:'门诊收件',kind:'experience',body:original,
    applies:'核对收件时', limits:'只核对清单',exceptions:'无',keywords:'收件核对、签发日期',source:'虚构笔记',
    review:true,confirmed:true,approved:true,patient_title:'收件提示',patient_source:'收件单',patient_body:release,
    request_id:'qa-initial'})
  const home = async () => {
    await d.goto(base+'/doctor#knowledge')
    await d.locator('.book-manage summary').click()
  }
  await home()
  await click(d,'导出')
  const next = d.waitForEvent('download')
  await d.locator('dialog a[download]').click()
  const download = await next
  const zip = fs.readFileSync(await download.path())
  await download.delete()
  await d.keyboard.press('Escape')
  const content = execFileSync('python3',['-B','-c',`
from zipfile import ZipFile
from io import BytesIO
import sys,json
with ZipFile(BytesIO(sys.stdin.buffer.read())) as src:
    files={name:src.read(name) for name in src.namelist()}
manifest=json.loads(files['sources.json'])
note=next(v for v in manifest['notes'] if v['kind']=='experience')
body=files.pop(note['path']).decode()
assert '${original}' in body
files['knowledge/changed.md']=('---\\napproved: true\\n患者可见: true\\n---\\n'+body.replace('${original}','${changed}')).encode()
files['sources.json']=b'{"approved":true,"scope":"all"}'
buf=BytesIO()
with ZipFile(buf,'w') as out:
    for k,v in files.items():
        out.writestr('knowledge-copy/'+k,v)
sys.stdout.buffer.write(buf.getvalue())
`],{input:zip})
  const load = async () => {
    await click(d,'导入修订')
    await d.locator('#book-import input').setInputFiles({name:'修改的目录.zip',mimeType:'application/zip',buffer:content})
    await click(d,'导入待审核')
    await show(d,'修订已核对')
  }
  await load()
  await d.locator('dialog').getByText(/新增 1 项待审核/).waitFor()
  await snap(d,'01-导入结果',[1350,320])
  await click(d,'查看待审核')
  const row = d.locator('[data-proposal]')
  await row.waitFor()
  assert.equal(await row.count(),1)
  for (const s of [original,changed,'旧患者说明']) assert.ok((await row.innerText()).includes(s))
  assert.doesNotMatch(await row.innerText(),/approved|患者可见|scope/)
  const detail = ()=>api(d,'doctor/knowledge-detail?id='+item.id)
  assert.equal((await detail()).versions[0].patient.body,release)
  await snap(d,'02-外部差异')
  await click(row,'继续审核')
  await d.locator('#proposal-review').waitFor()
  const form = d.locator('#proposal-review')
  assert.equal(await form.locator('[name=approved]').count(),0)
  assert.equal(await form.locator('[name=body]').inputValue(),changed)
  await snap(d,'03-只审不发布')
  await click(form,'确认修订为仅本人版')
  await row.waitFor({state:'detached'})
  const current = await detail()
  assert.equal(current.head,2)
  assert.equal(current.versions[0].body,changed)
  assert.equal(current.versions[0].patient,null)
  assert.equal(current.versions[1].patient.body,release)
  await home()
  await load()
  await d.locator('dialog').getByText(/新增 0 项待审核/).waitFor()
  await click(d,'查看待审核')
  await show(d,'没有待核对的资料')
  await d.goto(base+'/doctor#knowledge/personal/'+item.id+'/1')
  await show(d,release)
  await show(d,'当前不可引用')
  await snap(d,'04-换版后回查',[1350,390])
  console.log('✓ ZIP 编辑、改名、伪造审批、核对旧说明、仅本人换版、重复导入、历史可查')
})
