const { assert, api, base, click, run, show, snap } = require('./doctor_qa.cjs')
const fs = require('node:fs')
const path = require('node:path')
const crypto = require('node:crypto')

run(async ({d}) => {
  const root = process.env.QA_FILES
  const names = ['normal.pdf','sample.docx','slides.pptx','blank.pdf','scan.pdf']
  const files = names.map(name => ({ name, body: fs.readFileSync(path.join(root, name.replace('slides','sample'))).toString('base64') }))
  await d.goto(base + '/doctor#knowledge')
  const dataTransfer = await d.evaluateHandle(files => {
    const transfer = new DataTransfer()
    for (const f of files) transfer.items.add(new File([Uint8Array.from(atob(f.body), x=>x.charCodeAt(0))], f.name))
    return transfer
  },files)
  await d.locator('#book-drop').dispatchEvent('drop',{ dataTransfer })
  await click(d.locator('#library-file'),'上传文档')
  await d.locator('.literature-card').nth(4).waitFor()
  await snap(d,'01-批量排队',[1350,390])
  await d.locator('.literature-card').filter({hasText:'部分可读'}).waitFor({timeout:180000})
  await d.locator('.literature-card').filter({hasText:'失败'}).waitFor({timeout:90000})
  assert.equal(await d.locator('.literature-card').filter({hasText:'可查阅'}).count(),3)
  const records = await api(d,'doctor/library')
  assert.equal(records.length,names.length)
  for (let i=0;i<files.length;i++) {
    const f = files[i]
    const record = records.find(x=>x.filename===f.name)
    assert.ok(record)
    await d.locator('a[href="#knowledge/literature/'+record.ref+'"]').click()
    await d.locator('.book-intro').waitFor()
    const source = d.waitForEvent('download')
    await d.getByText('下载原文件').click()
    const download = await source
    const checksum = bytes => crypto.createHash('sha256').update(bytes).digest('hex')
    assert.equal(checksum(fs.readFileSync(await download.path())),checksum(Buffer.from(f.body,'base64')))
    await download.delete()
    const body = d.locator('.document-text')
    if (i<3) {
      for (const label of ['6.2','mmol/L','无需重复上传','数值','单位','脚注']) assert.ok((await body.textContent()).replace(/\s/g,'').includes(label))
      if (i!==1) await click(d,'下一页')
      await body.filter({hasText:'不能推定完整'}).waitFor()
      if (i===2) await show(d,'第 2 张幻灯片')
    } else if (i===3) {
      await d.locator('.book-gap').filter({hasText:'2'}).waitFor()
      await d.locator('#book-ask textarea').fill('这份规则怎么核对？')
      await click(d,'问这份资料')
      await d.locator('#book-results').filter({hasText:'依据尚不完整'}).waitFor()
    } else {
      await d.locator('h3.danger').waitFor()
      await d.locator('.book-gap').filter({hasText:'扫描件'}).waitFor()
      assert.equal(await body.count(),0)
    }
    await snap(d,'0'+(i+2)+'-'+record.title,[1350,320],i<3 ? body : d.locator('.book-intro'))
    await d.locator('a[href="#knowledge/literature"]').first().click()
    await d.locator('.literature-card').nth(4).waitFor()
  }
  console.log('✓ 拖入五份原件，真实队列、下载逐字节校验、段落/幻灯片、空页与扫描件')
})
