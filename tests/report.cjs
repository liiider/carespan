const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { chromium } = require(process.env.PW || 'playwright')
const dir = path.resolve(
  process.env.ARTIFACTS || path.join(__dirname, '../../thoracic-private/验收-20261222'),
)
process.umask(0o077)
async function main() {
  const b = await chromium.launch({
    headless: true,
    chromiumSandbox: true,
    executablePath: process.env.CHROME,
  })
  const p = await b.newPage({ viewport: { width: 1350, height: 880 }, locale: 'zh-CN' })
  const errors = []
  const change = async (k, n) => p.locator(`button[data-key="${k}"][data-idx="${n}"]`).first().click()
  const page = (i) => change('page', i)
  const choose = (k, n) => p.locator(`select[data-key="${k}"]`).selectOption(String(n))
  p.setDefaultTimeout(4000)
  p.on('pageerror', (e) => errors.push(e.message))
  p.on('request', (r) => {
    if (r.url().startsWith('http')) errors.push('出现外部请求')
  })
  const validate = async (name) => {
    const css = await p.evaluate(async () => {
      await Promise.all([...document.querySelectorAll('main img')].map((e) => e.decode()))
      return document.documentElement.scrollWidth - window.innerWidth
    })
    if (css > 1) errors.push(name + '超宽' + css)
  }
  try {
    await p.goto(pathToFileURL(path.join(dir, '原版对照.html')).href)
    await p.locator('h1').waitFor()
    for (const width of [1350, 390]) {
      await p.setViewportSize({ width, height: width === 1350 ? 880 : 844 })
      await page(0)
      await p.screenshot({ path: path.join(dir, width === 1350 ? '核对结果.png' : '手机预览.png') })
      await validate('首页')
      await page(1)
      for (let n = 0; n < 12; n++) {
        await choose('screen', n)
        await validate('原图' + n)
      }
      await p.locator('.visual').first().click()
      await p.locator('dialog[open]').waitFor()
      await p.keyboard.press('Escape')
      await change('mode', 1)
      await p.locator('#slide').fill('74')
      assert.equal(await p.locator('#handle').evaluate((el) => el.style.left), '74%')
      await validate('叠加')
      await change('mode', 0)
      await page(2)
      for (let n = 0; n < 10; n++) {
        await choose('step', n)
        await validate('操作' + n)
      }
      await page(3)
      for (let n = 0; n < 6; n++) {
        await change('pair', n)
        assert.equal(await p.locator('article.answer').count(), 2)
        await validate('回复' + n)
      }
      await page(4)
      for (let n = 0; n < 11; n++) {
        await choose('ref', n)
        for (let t = 0; t < 3; t++) {
          await change('trial', t)
          assert.equal(await p.locator('article.answer').count(), n < 4 ? 4 : 1)
        }
        await p.locator('details').first().locator('summary').click()
        await validate('输入' + n)
      }
      await page(5)
      assert.equal(await p.locator('tbody tr').count(), 9)
      await validate('材料')
    }
    assert.deepEqual(errors, [])
    fs.writeFileSync(
      path.join(dir, '离线页面验证.json'),
      JSON.stringify(
        { pages: 6, viewports: [1350, 390], gallery: 12, steps: 10, pairs: 6, experiments: 69, errors },
        null,
        2,
      ),
    )
    console.log('离线报告两种尺寸、全部图像、叠加滑杆、6 轮交互、69 次实验、9 份文献，无外部请求')
  } finally {
    await b.close()
  }
}
main().catch((e) => {
  console.error(e.stack.slice(0, 590))
  process.exitCode = 1
})
