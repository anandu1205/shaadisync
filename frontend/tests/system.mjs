import assert from 'node:assert/strict'
import { readFile, writeFile } from 'node:fs/promises'
import { chromium } from 'playwright-core'

const fixture = 'f3-400-1712-known_feasible.json'
const {input, seed, guest_count: guestCount} = JSON.parse(await readFile(
  new URL('../../benchmarks/fixtures/initial/' + fixture, import.meta.url), 'utf8'))
const uuid = (type, index) => '00000000-0000-4000-8000-' + type + String(index).padStart(11, '0')
const zones = Array.from({length: 4}, (_, id) => ({zoneId: uuid(1, id), label: 'Zone ' + id}))
const groupOf = new Map(input.families.flatMap((group, id) => group.map(guest => [guest, uuid(2, id)])))
const guests = Array.from({length: guestCount}, (_, id) => ({
  guestId: uuid(3, id), name: 'Synthetic guest ' + id, status: 'active',
  groupId: groupOf.get(id) || null, prefersHeat: input.elderly.includes(id),
  requiresAccess: input.access_required.includes(id),
  preferredZoneId: id % 3 === 0 ? zones[(Math.floor(id / 3) + seed) % zones.length].zoneId : null,
}))
const tables = input.capacities.map((capacity, id) => ({
  tableId: uuid(4, id), label: 'Synthetic table ' + id, capacity, enabled: true,
  zoneId: zones[id % zones.length].zoneId, heated: input.heated_tables.includes(id),
  accessible: input.accessible_tables.includes(id), gridX: id % 8, gridY: Math.floor(id / 8),
}))
const inputs = {
  guests, tables, zones,
  separations: input.separate.map(([left, right]) => [uuid(3, left), uuid(3, right)]),
  locks: Object.entries(input.locked).map(([guest, table]) => ({guestId: uuid(3, guest), tableId: uuid(4, table)})),
}

function verify(problem, result) {
  assert.ok(['FEASIBLE', 'OPTIMAL'].includes(result.status))
  const byGuest = new Map(result.assignments.map(seat => [seat.guestId, seat.tableId]))
  const active = problem.guests.filter(guest => guest.status === 'active')
  assert.equal(byGuest.size, active.length)
  assert.equal(result.assignments.length, active.length)
  const byTable = new Map(problem.tables.map(table => [table.tableId, table]))
  const counts = new Map()
  const families = new Map()
  let missedHeat = 0
  let missedZones = 0
  for (const guest of active) {
    const table = byTable.get(byGuest.get(guest.guestId))
    assert.ok(table?.enabled && (!guest.requiresAccess || table.accessible))
    counts.set(table.tableId, (counts.get(table.tableId) || 0) + 1)
    if (guest.prefersHeat && !table.heated) missedHeat++
    if (guest.preferredZoneId && guest.preferredZoneId !== table.zoneId) missedZones++
    if (guest.groupId) {
      if (!families.has(guest.groupId)) families.set(guest.groupId, new Set())
      families.get(guest.groupId).add(table.tableId)
    }
  }
  for (const [id, count] of counts) assert.ok(count <= byTable.get(id).capacity)
  for (const [left, right] of problem.separations) {
    if (byGuest.has(left) && byGuest.has(right)) assert.notEqual(byGuest.get(left), byGuest.get(right))
  }
  for (const lock of problem.locks) {
    if (byGuest.has(lock.guestId)) assert.equal(byGuest.get(lock.guestId), lock.tableId)
  }
  const familyFragments = [...families.values()].reduce((sum, occupied) => sum + occupied.size - 1, 0)
  const total = missedHeat + 2 * familyFragments + missedZones
  assert.deepEqual(result.preference, {missedHeat, familyFragments, missedZones, total})
  assert.equal(result.proof.optimalityProven, result.status === 'OPTIMAL')
  if (result.proof.optimalityProven) assert.ok(Math.abs(result.bestBound - total) < 1e-6)
  return {byGuest, counts}
}

// A pair currently together forces one change. Find a legal spare seat to witness the matching upper bound.
function singleMovePair({byGuest, counts}) {
  const locked = new Set(inputs.locks.map(lock => lock.guestId))
  for (const guest of guests) {
    const from = byGuest.get(guest.guestId)
    if (locked.has(guest.guestId)) continue
    const peer = guests.find(other => other !== guest && byGuest.get(other.guestId) === from)
    if (!peer) continue
    const conflicts = new Set(inputs.separations.flatMap(([left, right]) =>
      left === guest.guestId ? [byGuest.get(right)] : right === guest.guestId ? [byGuest.get(left)] : []))
    const spare = tables.some(table => table.tableId !== from && (counts.get(table.tableId) || 0) < table.capacity &&
      (!guest.requiresAccess || table.accessible) && !conflicts.has(table.tableId))
    if (spare) return [guest, peer]
  }
  throw new Error('Could not construct a one-move edit from the accepted plan')
}

const origin = process.env.SHAADISYNC_BROWSER_URL || 'http://127.0.0.1:15173'
const browser = await chromium.launch(process.env.BROWSER_EXECUTABLE ?
  {executablePath: process.env.BROWSER_EXECUTABLE} : {channel: 'chrome'})
const page = await browser.newPage({baseURL: origin})
page.setDefaultTimeout(26000)
const button = name => page.getByRole('button', {name, exact: true})
const label = name => page.getByLabel(name, {exact: true})
const responseTo = (method, pattern) => page.waitForResponse(response =>
  response.request().method() === method && pattern.test(new URL(response.url()).pathname))

async function solve(name) {
  const response = responseTo('PUT', /\/runs\/[^/]+$/)
  const started = performance.now()
  await button(name).click()
  const reply = await response
  assert.equal(reply.status(), 201)
  const {result} = await reply.json()
  await page.getByRole('heading', {name: 'Candidate seating', exact: true}).waitFor()
  const clientSeconds = (performance.now() - started) / 1000
  const proofLabel = result.proof.optimalityProven ? 'Preference optimum proven' : 'Preference optimum unproven'
  await page.getByText(proofLabel, {exact: false}).waitFor()
  return {result, clientSeconds}
}

try {
  const navigation = await page.goto('/')
  const html = await navigation.text()
  assert.match(html, /\/assets\/index-[\w-]+\.js/, 'Serve the production Vite preview for this check')
  const created = responseTo('POST', /\/v1\/weddings$/)
  await label('Wedding name').fill('Synthetic 400-guest rehearsal')
  await button('Create wedding').click()
  const {weddingId} = await (await created).json()
  const draftPath = '/v1/weddings/' + weddingId + '/draft'
  const draft = await page.request.get(draftPath)
  const persisted = await page.request.put(draftPath, {
    headers: {'If-Match': draft.headers().etag, 'Idempotency-Key': crypto.randomUUID()}, data: inputs,
  })
  assert.equal(persisted.status(), 200)
  await page.reload()
  await button('Synthetic 400-guest rehearsal').click()
  await button('Seating').click()
  const initial = await solve('Generate initial plan')
  const previous = verify(inputs, initial.result)
  await button('Accept candidate').click()
  await page.getByText('Accepted version 1.', {exact: true}).waitFor()

  const [left, right] = singleMovePair(previous)
  await button('Guests').click()
  await page.getByRole('combobox', {name: /^First guest/}).selectOption(left.guestId)
  await page.getByRole('combobox', {name: /^Second guest/}).selectOption(right.guestId)
  await button('Separate guests').click()
  await button('Save draft').click()
  await page.getByText('Draft saved.', {exact: true}).waitFor()
  await button('Seating').click()
  const replan = await solve('Generate replan')
  const revised = {...inputs, separations: [...inputs.separations, [left.guestId, right.guestId]]}
  const next = verify(revised, replan.result)
  const moves = [...next.byGuest].filter(([id, table]) => previous.byGuest.get(id) !== table)
  assert.equal(moves.length, 1)
  const [[guestId, newTable]] = moves
  assert.deepEqual(replan.result.comparison, {
    relocationCount: 1, added: [], cancelled: [],
    moved: [{guestId, fromTableId: previous.byGuest.get(guestId), toTableId: newTable}],
  })
  assert.equal(replan.result.proof.relocationProven, true)
  assert.equal(replan.result.relocationLowerBound, 1)
  await page.getByText('Minimum relocations proven', {exact: false}).waitFor()
  const guestName = guests.find(guest => guest.guestId === guestId).name
  assert.equal(await page.getByRole('table').getByRole('row', {name: new RegExp('^' + guestName + ' ')}).count(), 1)
  await button('Accept candidate').click()
  await page.getByText('Accepted version 2.', {exact: true}).waitFor()
  await page.getByRole('button', {name: /^View version 1/}).click()
  await page.getByRole('heading', {name: 'Accepted version 1', exact: true}).waitFor()
  await page.getByRole('button', {name: /^View version 2/}).click()
  await page.getByRole('heading', {name: 'Accepted version 2', exact: true}).waitFor()

  const observation = ({result, clientSeconds}) => ({
    seatingStatus: result.status, solverStatus: result.solverStatus,
    relocationSolverStatus: result.relocationSolverStatus, source: result.source,
    proof: result.proof, preference: result.preference, preferenceBound: result.bestBound,
    relocations: result.comparison?.relocationCount, relocationBound: result.relocationLowerBound,
    timings: result.timings, clientSeconds, independentHardConstraintViolations: 0,
  })
  const evidence = {fixture, guestCount, tables: tables.length, workerCount: 1,
    initial: observation(initial), replan: observation(replan), acceptedVersions: [1, 2]}
  const json = JSON.stringify(evidence, null, 2)
  if (process.env.SHAADISYNC_SYSTEM_EVIDENCE) await writeFile(process.env.SHAADISYNC_SYSTEM_EVIDENCE, json + '\n')
  console.log(json)
} finally {
  await browser.close()
}
