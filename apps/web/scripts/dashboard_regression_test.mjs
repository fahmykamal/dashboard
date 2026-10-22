/**
 * Dashboard editor regression test.
 *
 * Reproduces the two bugs reported against the editor:
 *
 *   1. a chart cannot be resized
 *   2. removing a widget does not remove it
 *
 * The fixture is seeded through the API from inside the signed-in browser
 * session, so the test spends its time on the editor rather than on the
 * import wizard.
 */

import puppeteer from 'puppeteer-core'
import { readFileSync } from 'node:fs'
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
  return condition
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

/** The size of the grid item, in pixels, as the browser lays it out. */
async function gridItemSize() {
  return page.evaluate(() => {
    const item = document.querySelector('.react-grid-item')
    if (!item) return null
    const rect = item.getBoundingClientRect()
    return { width: Math.round(rect.width), height: Math.round(rect.height) }
  })
}

/** The widget layout the server holds for the first widget. */
async function storedLayout(dashboardId) {
  return page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/dashboards/${id}`, { credentials: 'include' })
    if (!response.ok) return null
    const document_ = await response.json()
    const widget = document_.config.widgets[0]
    return widget ? widget.layout : null
  }, dashboardId)
}

/** The number of widgets the server holds. */
async function storedWidgetCount(dashboardId) {
  return page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/dashboards/${id}`, { credentials: 'include' })
    if (!response.ok) return null
    const document_ = await response.json()
    return document_.config.widgets.length
  }, dashboardId)
}

async function primaryButtonText() {
  return page.$eval('.editor-toolbar-right button.primary', (node) => node.textContent.trim())
}

try {
  console.log('1. sign up')
  await page.goto(`${BASE}/signup`, { waitUntil: 'networkidle0' })
  const email = `regression-${Date.now()}@example.com`
  await page.type('input[autocomplete="name"]', 'Regression Test')
  await page.type('input[type="email"]', email)
  await page.type('input[autocomplete="new-password"]', 'CorrectHorseBattery1')
  await page.type('input[placeholder="Acme Inc."]', 'Regression Co')
  await page.click('button[type="submit"]')
  await page.waitForFunction(() => location.pathname.startsWith('/datasets'), { timeout: 15000 })
  check(true, 'signed up')

  console.log('2. seed a dashboard with one chart')
  const seed = await page.evaluate(async (base64) => {
    const bytes = Uint8Array.from(atob(base64), (character) => character.charCodeAt(0))
    const form = new FormData()
    form.append(
      'file',
      new File([bytes], 'messy_sales.xlsx', { type: 'application/vnd.ms-excel' }),
    )

    const uploadResponse = await fetch('/api/v1/datasets/upload', {
      method: 'POST',
      body: form,
      credentials: 'include',
    })
    if (!uploadResponse.ok) {
      throw new Error(`upload failed: ${uploadResponse.status} ${await uploadResponse.text()}`)
    }
    const upload = await uploadResponse.json()

    const sheets = upload.detected_sheets
      .filter((sheet) => !sheet.skipped)
      .map((sheet) => ({ sheet_name: sheet.name, header_row: sheet.header_row }))
    const ingestResponse = await fetch(`/api/v1/datasets/${upload.dataset.id}/ingest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ sheets }),
    })
    if (!ingestResponse.ok) {
      throw new Error(`ingest failed: ${ingestResponse.status} ${await ingestResponse.text()}`)
    }
    const dataset = await ingestResponse.json()

    const sheet = dataset.sheets.find((entry) => entry.name === 'Regional Detail')
    const config = {
      version: 1,
      title: 'Regression dashboard',
      widgets: [
        {
          id: 'w_regression',
          type: 'bar',
          title: 'Revenue by region',
          datasetId: dataset.id,
          sheetId: sheet.id,
          query: {
            dataset_id: dataset.id,
            sheet_id: sheet.id,
            axes: { x: { key: 'region' }, y: [{ key: 'revenue', agg: 'sum' }] },
          },
          layout: { x: 0, y: 0, w: 12, h: 6 },
        },
      ],
      layouts: { lg: [{ i: 'w_regression', x: 0, y: 0, w: 12, h: 6 }] },
    }
    const createResponse = await fetch('/api/v1/dashboards', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(config),
    })
    if (!createResponse.ok) {
      throw new Error(`dashboard failed: ${createResponse.status} ${await createResponse.text()}`)
    }
    const dashboard = await createResponse.json()
    return { dashboardId: dashboard.id, datasetId: dataset.id, sheetId: sheet.id }
  }, readFileSync(fixture).toString('base64'))
  check(Boolean(seed?.dashboardId), `seeded dashboard ${seed?.dashboardId}`)

  console.log('3. open the editor')
  await page.goto(`${BASE}/dashboards/${seed.dashboardId}`, { waitUntil: 'networkidle0' })
  await page.waitForSelector('.widget', { timeout: 15000 })
  await page.waitForFunction(
    () => {
      const canvas = document.querySelector('.chart-canvas canvas')
      return Boolean(canvas && canvas.width > 0)
    },
    { timeout: 20000 },
  )
  check(true, 'the editor shows the widget')

  console.log('4. the chart can be resized')
  const handle = await page.$('.react-grid-item .react-resizable-handle')
  check(Boolean(handle), 'the grid renders a resize handle')

  let grabbable = { width: 0, height: 0, position: null }
  if (handle) {
    grabbable = await handle.evaluate((node) => {
      const rect = node.getBoundingClientRect()
      return {
        width: Math.round(rect.width),
        height: Math.round(rect.height),
        position: getComputedStyle(node).position,
      }
    })
  }
  check(
    grabbable.width >= 10 && grabbable.height >= 10,
    `the resize handle is big enough to grab (${grabbable.width}x${grabbable.height}, ${grabbable.position})`,
  )
  check(
    grabbable.position === 'absolute',
    `the resize handle is positioned over the corner (${grabbable.position})`,
  )

  const before = await gridItemSize()
  check(Boolean(before), `the grid item measures ${before?.width}x${before?.height}`)

  if (handle && grabbable.width >= 10 && grabbable.height >= 10) {
    const box = await handle.boundingBox()
    const startX = box.x + box.width / 2
    const startY = box.y + box.height / 2
    await page.mouse.move(startX, startY)
    await page.mouse.down()
    await page.mouse.move(startX + 160, startY + 100, { steps: 12 })
    await page.mouse.up()
    await sleep(600)
  }

  const after = await gridItemSize()
  check(
    Boolean(after) && Boolean(before) && after.width > before.width + 10,
    `dragging the handle widened the chart (${before?.width} -> ${after?.width})`,
  )
  check(
    Boolean(after) && Boolean(before) && after.height > before.height + 10,
    `dragging the handle heightened the chart (${before?.height} -> ${after?.height})`,
  )

  const dirtyText = await primaryButtonText()
  check(dirtyText === 'Save', `the resize marked the document dirty ("${dirtyText}")`)

  console.log('5. the new size is kept')
  await page.click('.editor-toolbar-right button.primary')
  await page.waitForFunction(
    () => {
      const button = document.querySelector('.editor-toolbar-right button.primary')
      return button && button.textContent.trim() === 'Saved'
    },
    { timeout: 15000 },
  )
  const savedLayout = await storedLayout(seed.dashboardId)
  check(
    Boolean(savedLayout) && savedLayout.w > 12,
    `the server stored the wider widget (w=${savedLayout?.w}, h=${savedLayout?.h})`,
  )

  console.log('6. removing a widget removes it')
  await page.hover('.widget')
  await page.click('button[aria-label="Remove widget"]')
  const vanished = await page
    .waitForFunction(() => document.querySelectorAll('.widget').length === 0, { timeout: 1500 })
    .then(() => true)
    .catch(() => false)
  check(vanished, 'the widget left the canvas straight away')

  await sleep(1500)
  const count = await page.$$eval('.widget', (nodes) => nodes.length)
  check(count === 0, `the widget stayed gone (${count} left)`)

  console.log('7. the removal is kept')
  const removalText = await primaryButtonText()
  check(removalText === 'Save', `the removal marked the document dirty ("${removalText}")`)

  await page.click('.editor-toolbar-right button.primary')
  await page.waitForFunction(
    () => {
      const button = document.querySelector('.editor-toolbar-right button.primary')
      return button && button.textContent.trim() === 'Saved'
    },
    { timeout: 15000 },
  )
  const stored = await storedWidgetCount(seed.dashboardId)
  check(stored === 0, `the server dropped the widget (${stored} left)`)

  await page.reload({ waitUntil: 'networkidle0' })
  await page.waitForSelector('.empty-state', { timeout: 15000 })
  const afterReload = await page.$$eval('.widget', (nodes) => nodes.length)
  check(afterReload === 0, `the widget is still gone after a reload (${afterReload} left)`)

  await page.screenshot({ path: resolve(shots, 'screenshot-regression.png') })
} catch (error) {
  console.log(`\n   ERROR ${error.message}`)
  problems.push(error.message)
  await page.screenshot({ path: resolve(shots, 'screenshot-regression-error.png') })
} finally {
  await browser.close()
}

console.log('')
if (problems.length === 0) {
  console.log('All dashboard regression checks passed.')
  process.exit(0)
}
console.log(`${problems.length} problem(s):`)
for (const problem of problems) console.log(` - ${problem}`)
process.exit(1)
