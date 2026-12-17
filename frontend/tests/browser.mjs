import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium } from 'playwright-core'

const browser = await chromium.launch(process.env.BROWSER_EXECUTABLE ?
  {executablePath: process.env.BROWSER_EXECUTABLE} : {channel: 'chrome'})
const url = process.env.SHAADISYNC_BROWSER_URL || 'http://127.0.0.1:5173'
const page = await browser.newPage({viewport: {width: 1440, height: 1000}, baseURL: url})
page.setDefaultTimeout(15000)
const failures = []
page.on('pageerror', error => failures.push(error.message))
const api = response => response.url().includes('/v1/') && response.request().method() !== 'GET'
const durable = new Map()
page.on('response', async response => {
  if (api(response)) durable.set(response.request().method() + new URL(response.url()).pathname, response.status())
})
const button = name => page.getByRole('button', {name, exact: true})
const heading = name => page.getByRole('heading', {name, exact: true})
const fill = (label, value) => page.getByLabel(label, {exact: true}).fill(value)
const check = label => page.getByLabel(label, {exact: true}).check()
const evidence = process.env.SHAADISYNC_VISUAL_DIR
const snapshot = async name => {
  if (!evidence) return
  await mkdir(evidence, {recursive: true})
  await page.screenshot({path: join(evidence, name + '.png'), fullPage: true})
}
const save = async () => {
  await button('Save draft').click()
  await page.getByText('Draft saved.', {exact: true}).waitFor()
}

try {
  await page.goto(url)
  await fill('Wedding name', 'Saffron Garden Wedding')
  await button('Create wedding').click()
  await heading('Guests & constraints').waitFor()
  const csv = page.getByLabel('Guest CSV', {exact: true})
  await csv.setInputFiles({name: 'invalid.csv', mimeType: 'text/csv', buffer: Buffer.from('name,requires_access\nSynthetic Guest,maybe\n')})
  await page.getByText('0 valid rows · 1 issue', {exact: true}).waitFor()
  assert.equal(await button('Apply import to draft').isDisabled(), true)
  await csv.setInputFiles({
    name: 'guests.csv', mimeType: 'text/csv',
    buffer: Buffer.from('name,prefers_heat,requires_access\nAsha Example,true,true\nBiren Example,false,false\nChitra Example,false,false\n'),
  })
  await page.getByText('3 valid rows · 0 issues', {exact: true}).waitFor()
  await button('Apply import to draft').click()
  await button('Venue').click()
  await fill('New zone name', 'Garden Pavilion')
  await button('Add zone').click()
  await fill('New table name', 'Marigold')
  await button('Add table').click()
  await fill('Capacity', '1')
  await check('Heated table')
  await check('Accessible table')
  await fill('New table name', 'Jasmine')
  await button('Add table').click()
  await fill('Capacity', '4')
  await save()

  await button('Seating').click()
  let lostRun
  const interceptMissingRun = async route => {
    if (route.request().method() !== 'PUT') return route.continue()
    if (!lostRun) {
      lostRun = {url: route.request().url(), data: route.request().postDataJSON()}
      return route.abort()
    }
    assert.equal(route.request().url(), lostRun.url)
    assert.deepEqual(route.request().postDataJSON(), lostRun.data)
    return route.continue()
  }
  await page.route('**/v1/weddings/*/runs/*', interceptMissingRun)
  await button('Generate initial plan').click()
  await button('Retry same run').click()
  await heading('Candidate seating').waitFor()
  await page.unroute('**/v1/weddings/*/runs/*', interceptMissingRun)
  await fill('Find seated guest', 'Asha')
  await page.getByRole('button', {name: /^Marigold Garden Pavilion 1/}).click()
  await page.getByRole('listitem').getByText('Asha Example', {exact: true}).waitFor()
  await button('Accept candidate').click()
  await page.getByText('Accepted version 1.', {exact: true}).waitFor()

  await button('Venue').click()
  await page.getByRole('button', {name: /^Marigold 1 seats/}).click()
  await page.getByLabel('Table open', {exact: true}).uncheck()
  await page.getByRole('button', {name: /^Jasmine 4 seats/}).click()
  await check('Accessible table')
  await button('Guests').click()
  await page.getByRole('button', {name: 'Biren Example', exact: true}).click()
  await page.getByLabel('Guest status').selectOption('canceled')
  await fill('New guest name', 'Dev Example')
  await button('Add guest').click()
  await save()

  await button('Seating').click()
  let submittedReplan = 0
  const loseReplanResponse = async route => {
    if (route.request().method() !== 'PUT') return route.continue()
    submittedReplan += 1
    const actual = await route.fetch()
    assert.equal(actual.status(), 201)
    await route.abort()
  }
  await page.route('**/v1/weddings/*/runs/*', loseReplanResponse)
  await button('Generate replan').click()
  await heading('Before and after').waitFor()
  await page.unroute('**/v1/weddings/*/runs/*', loseReplanResponse)
  assert.equal(submittedReplan, 1)
  assert.equal(await page.getByRole('row', {name: 'Asha Example Marigold Jasmine'}).count(), 1)
  assert.equal(await page.getByRole('table').getByRole('row').count(), 2)
  await page.getByText('Minimum relocations proven', {exact: false}).waitFor()
  await page.getByText('Dev Example · Jasmine', {exact: true}).waitFor()
  await page.getByText('Biren Example · Jasmine', {exact: true}).waitFor()
  await snapshot('replan-desktop')
  await page.setViewportSize({width: 390, height: 844})
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.keyboard.press('Tab')
  await snapshot('replan-mobile')
  await page.setViewportSize({width: 1440, height: 1000})
  await button('Accept candidate').click()
  await page.getByText('Accepted version 2.', {exact: true}).waitFor()
  await page.getByRole('button', {name: /^View version 1/}).click()
  await heading('Accepted version 1').waitFor()
  await page.getByRole('button', {name: /^Marigold Garden Pavilion 1/}).click()
  await page.getByRole('listitem').getByText('Asha Example', {exact: true}).waitFor()
  await page.getByRole('button', {name: /^View version 2/}).click()
  await heading('Accepted version 2').waitFor()

  await button('Venue').click()
  await page.getByRole('button', {name: /^Jasmine 4 seats/}).click()
  await page.getByLabel('Table open', {exact: true}).uncheck()
  await save()
  await button('Seating').click()
  await button('Generate replan').click()
  await page.getByText('Infeasible · mandatory constraints conflict', {exact: true}).waitFor()
  await page.getByText('The current accepted plan remains version 2.', {exact: true}).waitFor()
  assert.equal(await button('Accept candidate').count(), 0)
  await snapshot('infeasible-keeps-version')
  await page.reload()
  await button('Saffron Garden Wedding').click()
  await button('Seating').click()
  await page.getByRole('button', {name: /^View version 2/}).click()
  await heading('Accepted version 2').waitFor()
  const owned = await (await page.request.get('/v1/weddings')).json()
  const savedWedding = owned.weddings.find(wedding => wedding.name === 'Saffron Garden Wedding')
  const draftPath = '/v1/weddings/' + savedWedding.weddingId + '/draft'
  const remoteDraft = await page.request.get(draftPath)
  const {inputRevision, acceptedPlanVersion, ...inputs} = await remoteDraft.json()
  const update = await page.request.put(draftPath, {
    data: {...inputs, zones: inputs.zones.map(zone => ({...zone, label: 'Updated Garden Pavilion'}))},
    headers: {'If-Match': remoteDraft.headers().etag, 'Idempotency-Key': crypto.randomUUID()},
  })
  assert.equal(update.status(), 200)
  await button('Venue').click()
  await fill('Zone 1 name', 'Unsaved garden label')
  await button('Save draft').click()
  await page.getByRole('alert').getByText(/Reload the draft before retrying/).waitFor()
  assert.equal(await page.getByLabel('Zone 1 name', {exact: true}).inputValue(), 'Unsaved garden label')
  assert.deepEqual(failures, [])
  assert.ok([...durable.entries()].some(([route, code]) => route.endsWith('/plans') && code === 201))
  console.log('Browser acceptance passed, including missing-run retry, lost-response recovery, immutable versions and stale draft.')
} finally {
  await browser.close()
}
