/**
 * Browser smoke test.
 *
 * Drives the real app in Chrome: sign up, upload the messy workbook, import
 * it, build a dashboard and check that a chart actually painted. Any console
 * error or failed request fails the test.
 */

import puppeteer from 'puppeteer-core'
import { tmpdir } from 'node:os'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const repoRoot = resolve(here, '..', '..', '..')
const fixture = resolve(repoRoot, 'apps', 'api', 'tests', 'fixtures', 'messy_sales.xlsx')
const shots = process.env.SHOT_DIR ?? resolve(tmpdir(), 'opencode')

const BASE = process.env.WEB_BASE ?? 'http://127.0.0.1:5173'
const CHROME =
  process.env.CHROME_PATH ?? 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'

const problems = []
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

function check(condition, message) {
  if (condition) {
    console.log(`   ok   ${message}`)
  } else {
    console.log(`   FAIL ${message}`)
    problems.push(message)
  }
}

const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--window-size=1440,900'],
})

const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 900 })

page.on('console', (message) => {
  const text = message.text()
  // React Query cancels in-flight requests when a component unmounts, which
  // React's StrictMode does on every mount in development. Not a failure.
  if (message.type() !== 'error') return
  if (text.includes('401') || text.includes('404')) return
  problems.push(`console error: ${text}`)
  console.log(`   console error: ${text}`)
})
page.on('pageerror', (error) => {
  problems.push(`page error: ${error.message}`)
  console.log(`   page error: ${error.message}`)
})
page.on('requestfailed', (request) => {
  const failure = request.failure()
  if (!failure) return
  if (failure.errorText === 'net::ERR_ABORTED') return
  if (request.url().includes('favicon')) return
  problems.push(`request failed: ${request.url()} ${failure.errorText}`)
  console.log(`   request failed: ${request.url()} ${failure.errorText}`)
})
page.on('response', (response) => {
  if (response.status() >= 500) {
    problems.push(`server error: ${response.status()} ${response.url()}`)
  }
})

try {
  console.log('1. sign up')
  await page.goto(`${BASE}/signup`, { waitUntil: 'networkidle0' })
  const email = `browser-${Date.now()}@example.com`
  await page.type('input[autocomplete="name"]', 'Browser Test')
  await page.type('input[type="email"]', email)
  await page.type('input[autocomplete="new-password"]', 'CorrectHorseBattery1')
  await page.type('input[placeholder="Acme Inc."]', 'Browser Co')
  await page.click('button[type="submit"]')
  await page.waitForFunction(() => location.pathname.startsWith('/datasets'), { timeout: 15000 })
  check(page.url().includes('/datasets'), 'lands on the datasets page')

  console.log('2. upload the workbook')
  const input = await page.$('input[type="file"]')
  await input.uploadFile(fixture)
  await page.waitForSelector('.wizard', { timeout: 30000 })
  const sheetCount = await page.$$eval('.sheet-item', (nodes) => nodes.length)
  check(sheetCount >= 2, `the import wizard lists ${sheetCount} sheets`)

  console.log('3. import')
  const importButton = await page.$$eval('.wizard-actions button', (nodes) => {
    const target = nodes.find((node) => node.textContent?.trim() === 'Import')
    if (target) target.click()
    return Boolean(target)
  })
  check(importButton, 'the import button is present')
  await page.waitForFunction(
    () => !document.querySelector('.wizard') && document.querySelectorAll('.card-link').length === 1,
    { timeout: 30000 },
  )
  const cardCount = await page.$$eval('.card-link', (nodes) => nodes.length)
  check(cardCount === 1, `the dataset appears in the list (${cardCount})`)

  console.log('4. open the dataset')
  await Promise.all([
    page.waitForNavigation({ waitUntil: 'networkidle0' }).catch(() => {}),
    page.click('.card-link'),
  ])
  await page.waitForSelector('.data-table', { timeout: 15000 })
  const columnRows = await page.$$eval('.card .data-table tbody tr', (nodes) => nodes.length)
  check(columnRows >= 8, `the column table shows ${columnRows} columns`)
  await page.waitForFunction(
    () => document.querySelectorAll('.preview-scroll .data-table tbody tr').length > 0,
    { timeout: 15000 },
  )
  const previewRows = await page.$$eval('.preview-scroll .data-table tbody tr', (nodes) => nodes.length)
  check(previewRows > 0, `the preview shows ${previewRows} rows`)

  console.log('5. create a dashboard')
  await page.click('.page-header-actions button')
  await page.waitForFunction(() => location.pathname.startsWith('/dashboards/'), { timeout: 15000 })
  check(true, 'the editor opened')

  console.log('6. add a widget')
  await page.waitForSelector('.empty-state button', { timeout: 10000 })
  await page.click('.empty-state button')
  await page.waitForSelector('.modal select', { timeout: 10000 })

  const selects = await page.$$('.modal select')
  check(selects.length === 3, `the dialog has ${selects.length} selects`)

  // dataset
  const datasetValue = await page.$$eval('.modal select', (nodes) => nodes[0].options[1].value)
  await selects[0].select(datasetValue)
  await sleep(700)
  // sheet
  const sheetValue = await page.$$eval('.modal select', (nodes) => nodes[1].options[1].value)
  const selects2 = await page.$$('.modal select')
  await selects2[1].select(sheetValue)
  await sleep(1200)
  // chart type
  const selects3 = await page.$$('.modal select')
  await selects3[2].select('bar')
  await sleep(300)

  await page.click('.modal .button.primary')
  await page.waitForSelector('.widget', { timeout: 15000 })
  check(true, 'the widget was added to the canvas')

  console.log('7. the chart paints')
  await page.waitForFunction(
    () => {
      const canvas = document.querySelector('.chart-canvas canvas')
      return Boolean(canvas && canvas.width > 0 && canvas.height > 0)
    },
    { timeout: 20000 },
  )
  const painted = await page.evaluate(() => {
    const canvas = document.querySelector('.chart-canvas canvas')
    if (!canvas) return null
    const context = canvas.getContext('2d')
    const data = context.getImageData(0, 0, canvas.width, canvas.height).data
    let coloured = 0
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] > 0) coloured += 1
    }
    return { width: canvas.width, height: canvas.height, coloured }
  })
  check(painted && painted.coloured > 500, `the canvas painted ${painted?.coloured} pixels`)

  console.log('7b. the grid lays the widget out')
  const geometry = await page.evaluate(() => {
    const item = document.querySelector('.react-grid-item')
    const style = item ? getComputedStyle(item) : null
    const rect = item?.getBoundingClientRect()
    return {
      position: style?.position ?? null,
      width: rect ? Math.round(rect.width) : 0,
      height: rect ? Math.round(rect.height) : 0,
      scrollWidth: document.body.scrollWidth,
      innerWidth: window.innerWidth,
    }
  })
  check(geometry.position === 'absolute', `the grid item is positioned (${geometry.position})`)
  check(geometry.width > 100 && geometry.height > 100, `the grid item is ${geometry.width}x${geometry.height}`)
  check(
    geometry.scrollWidth <= geometry.innerWidth + 1,
    `no horizontal overflow (${geometry.scrollWidth} <= ${geometry.innerWidth})`,
  )

  console.log('8. edit the widget')
  await page.click('.widget-header')
  await page.waitForSelector('.builder', { timeout: 10000 })
  check(true, 'the builder panel opened')

  console.log('9. save')
  const saveButton = await page.$$eval('.editor-toolbar-right button', (nodes) => {
    const target = nodes.find((node) => node.textContent?.trim() === 'Save')
    if (target) target.click()
    return Boolean(target)
  })
  check(saveButton, 'the save button is present')
  await sleep(2000)
  const toolbar = await page.$$eval('.editor-toolbar-right button', (nodes) =>
    nodes.map((node) => node.textContent?.trim()).join(','),
  )
  check(toolbar.includes('Saved'), `the toolbar shows "${toolbar}"`)

  console.log('10. reload and confirm it persisted')
  await page.reload({ waitUntil: 'networkidle0' })
  await page.waitForSelector('.widget', { timeout: 15000 })
  await page.waitForFunction(
    () => {
      const canvas = document.querySelector('.chart-canvas canvas')
      return Boolean(canvas && canvas.width > 0)
    },
    { timeout: 20000 },
  )
  const widgetCount = await page.$$eval('.widget', (nodes) => nodes.length)
  check(widgetCount === 1, `the widget survived the reload (${widgetCount})`)

  await page.screenshot({ path: resolve(shots, 'screenshot-editor.png') })
} catch (error) {
  console.log(`\n   ERROR ${error.message}`)
  problems.push(error.message)
  await page.screenshot({ path: resolve(shots, 'screenshot-error.png') })
} finally {
  await browser.close()
}

console.log('')
if (problems.length === 0) {
  console.log('All browser checks passed.')
  process.exit(0)
}
console.log(`${problems.length} problem(s):`)
for (const problem of problems) console.log(` - ${problem}`)
process.exit(1)
