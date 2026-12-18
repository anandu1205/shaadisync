import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const origin = process.env.SHAADISYNC_LIVE_ORIGIN
const api = process.env.SHAADISYNC_LIVE_API
const loginDomain = process.env.SHAADISYNC_LIVE_COGNITO
const issuer = process.env.SHAADISYNC_LIVE_ISSUER
const clientId = process.env.SHAADISYNC_LIVE_CLIENT
const credentials = [
  {user: process.env.SHAADISYNC_OWNER_A, password: process.env.SHAADISYNC_PASSWORD_A},
  {user: process.env.SHAADISYNC_OWNER_B, password: process.env.SHAADISYNC_PASSWORD_B},
]
assert.ok(origin && api && loginDomain && issuer && clientId && credentials.every(c => c.user && c.password))
const browser = await chromium.launch({channel: 'chrome'})
const titleA = 'Synthetic Garden Integration'
const titleB = 'Synthetic Terrace Integration'
let stage = 'initialization'
const result = {}
const button = (page, name) => page.getByRole('button', {name, exact: true})
const heading = (page, name) => page.getByRole('heading', {name, exact: true})
const fill = (page, label, value) => page.getByLabel(label, {exact: true}).fill(value)
const check = (page, label) => page.getByLabel(label, {exact: true}).check()
const endpoint = path => api + '/v1' + path
const authHeaders = access => ({Authorization: 'Bearer ' + access})
const claims = token => JSON.parse(Buffer.from(token.split('.')[1], 'base64url').toString('utf8'))

function responseTo(page, method, pattern) {
  return page.waitForResponse(response => response.request().method() === method &&
    response.url().startsWith(api) && pattern.test(new URL(response.url()).pathname))
}

async function signIn(page, credential) {
  await page.goto(origin + '/')
  await button(page, 'Sign in').waitFor()
  const authorize = page.waitForRequest(req => req.url().startsWith(loginDomain + '/oauth2/authorize?'))
  await button(page, 'Sign in').click()
  const query = new URL((await authorize).url()).searchParams
  assert.equal(query.get('response_type'), 'code')
  assert.equal(query.get('code_challenge_method'), 'S256')
  assert.equal(query.get('redirect_uri'), origin + '/')
  assert.equal(query.get('client_id'), clientId)
  assert.ok(query.get('state') && query.get('code_challenge'))
  const username = page.locator('input[name="username"]:visible, input[name="Username"]:visible, input#signInFormUsername:visible').first()
  const password = page.locator('input[type="password"]:visible').first()
  await username.fill(credential.user)
  await password.fill(credential.password)
  const tokenResponse = page.waitForResponse(r => r.url() === loginDomain + '/oauth2/token' && r.request().method() === 'POST')
  const submit = page.locator('input[type="submit"]:visible, button[type="submit"]:visible').first()
  await submit.click()
  const response = await tokenResponse
  assert.equal(response.status(), 200)
  const tokens = await response.json()
  assert.equal(claims(tokens.access_token).iss, issuer)
  assert.equal(claims(tokens.access_token).client_id, clientId)
  assert.equal(claims(tokens.access_token).token_use, 'access')
  await heading(page, 'Weddings').waitFor()
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0)
  return tokens
}

async function signOut(page) {
  const logout = page.waitForRequest(req => req.url().startsWith(loginDomain + '/logout?'))
  await button(page, 'Sign out').click()
  const query = new URL((await logout).url()).searchParams
  assert.equal(query.get('logout_uri'), origin + '/')
  await button(page, 'Sign in').waitFor()
}

async function createWedding(page, title) {
  const created = responseTo(page, 'POST', /\/v1\/weddings$/)
  await fill(page, 'Wedding name', title)
  await button(page, 'Create wedding').click()
  const response = await created
  assert.equal(response.status(), 201)
  await heading(page, 'Guests & constraints').waitFor()
  return (await response.json()).weddingId
}

async function save(page) {
  const saved = responseTo(page, 'PUT', /\/draft$/)
  await button(page, 'Save draft').click()
  const response = await saved
  assert.equal(response.status(), 200)
  await page.getByText('Draft saved.', {exact: true}).waitFor()
  return {draft: await response.json(), etag: response.headers().etag}
}

async function generate(page, label) {
  const computed = responseTo(page, 'PUT', /\/runs\/[^/]+$/)
  await button(page, label).click()
  const response = await computed
  assert.equal(response.status(), 201)
  const run = await response.json()
  await heading(page, 'Candidate seating').waitFor()
  assert.ok(['FEASIBLE', 'OPTIMAL'].includes(run.result.status))
  return run
}

function verify(draft, candidate) {
  const active = draft.guests.filter(guest => guest.status === 'active')
  const map = new Map(candidate.assignments.map(seat => [seat.guestId, seat.tableId]))
  assert.equal(candidate.assignments.length, active.length)
  assert.equal(map.size, active.length)
  const counts = new Map()
  const families = new Map()
  let heat = 0, zones = 0
  for (const guest of active) {
    const table = draft.tables.find(t => t.tableId === map.get(guest.guestId))
    assert.ok(table?.enabled && (!guest.requiresAccess || table.accessible))
    counts.set(table.tableId, (counts.get(table.tableId) || 0) + 1)
    if (guest.prefersHeat && !table.heated) heat++
    if (guest.preferredZoneId && guest.preferredZoneId !== table.zoneId) zones++
    if (guest.groupId) {
      if (!families.has(guest.groupId)) families.set(guest.groupId, new Set())
      families.get(guest.groupId).add(table.tableId)
    }
  }
  for (const table of draft.tables) assert.ok((counts.get(table.tableId) || 0) <= table.capacity)
  for (const [a,b] of draft.separations) if (map.has(a) && map.has(b)) assert.notEqual(map.get(a),map.get(b))
  for (const {guestId,tableId} of draft.locks) if (map.has(guestId)) assert.equal(map.get(guestId), tableId)
  const fragments = [...families.values()].reduce((sum, tables) => sum + tables.size - 1, 0)
  assert.equal(candidate.preference.total, heat + 2 * fragments + zones)
  assert.equal(candidate.proof.optimalityProven, candidate.status === 'OPTIMAL')
  if (candidate.proof.optimalityProven) assert.equal(candidate.bestBound, candidate.preference.total)
  return map
}

try {
  const ctxA = await browser.newContext({viewport: {width: 1440,height: 1000}})
  const a = await ctxA.newPage()
  a.setDefaultTimeout(30000)
  stage = 'owner A hosted login'
  let tokenA = await signIn(a, credentials[0])
  console.log('Owner A hosted code/PKCE sign-in PASS; token in memory')
  stage = 'unauthorized and ID-token denial'
  assert.equal((await a.request.get(endpoint('/weddings'))).status(), 401)
  assert.equal((await a.request.get(endpoint('/weddings'), {headers: authHeaders(tokenA.id_token)})).status(), 401)
  const disallowed = await a.request.fetch(endpoint('/weddings'), {method:'OPTIONS',headers:{
    Origin:'https://unrelated.example.test','Access-Control-Request-Method':'GET','Access-Control-Request-Headers':'authorization',
  }})
  assert.ok(!disallowed.headers()['access-control-allow-origin'])
  console.log('Missing/ID token rejection and disallowed CORS origin PASS')

  stage = 'owner A initial wedding and draft'
  const weddingA = await createWedding(a,titleA)
  const csv = a.getByLabel('Guest CSV',{exact:true})
  await csv.setInputFiles({name:'synthetic.csv',mimeType:'text/csv',buffer:Buffer.from(
    'name,prefers_heat,requires_access\nAsha Example,true,true\nBiren Example,false,false\nChitra Example,false,false\n')})
  await a.getByText('3 valid rows · 0 issues',{exact:true}).waitFor()
  await button(a,'Apply import to draft').click()
  await button(a,'Venue').click()
  await fill(a,'New zone name','Pavilion')
  await button(a,'Add zone').click()
  await fill(a,'New table name','Marigold')
  await button(a,'Add table').click()
  await fill(a,'Capacity','1')
  await check(a,'Heated table')
  await check(a,'Accessible table')
  await fill(a,'New table name','Jasmine')
  await button(a,'Add table').click()
  await fill(a,'Capacity','4')
  const initialDraft = await save(a)
  await button(a,'Seating').click()
  stage = 'initial solve and explicit approval'
  const initial = await generate(a,'Generate initial plan')
  const before = verify(initialDraft.draft,initial.result)
  await button(a,'Accept candidate').click()
  await a.getByText('Accepted version 1.',{exact:true}).waitFor()
  console.log('Initial draft, native optimization and explicit version 1 acceptance PASS')

  stage = 'edit and minimum-disruption replan'
  await button(a,'Venue').click()
  await a.getByRole('button',{name:/^Marigold 1 seats/}).click()
  await a.getByLabel('Table open',{exact:true}).uncheck()
  await a.getByRole('button',{name:/^Jasmine 4 seats/}).click()
  await check(a,'Accessible table')
  await button(a,'Guests').click()
  await a.getByRole('button',{name:'Biren Example',exact:true}).click()
  await a.getByLabel('Guest status').selectOption('canceled')
  await fill(a,'New guest name','Dev Example')
  await button(a,'Add guest').click()
  const edited = await save(a)
  await button(a,'Seating').click()
  const replan = await generate(a,'Generate replan')
  const after = verify(edited.draft,replan.result)
  const moved = [...after].filter(([id,table]) => before.has(id) && before.get(id)!==table)
  assert.equal(moved.length,1)
  assert.equal(replan.result.comparison.relocationCount,1)
  assert.equal(replan.result.comparison.added.length,1)
  assert.equal(replan.result.comparison.cancelled.length,1)
  assert.ok(replan.result.proof.relocationProven)
  assert.equal(replan.result.relocationLowerBound,1)
  await a.getByRole('heading',{name:'Before and after',exact:true}).waitFor()
  await a.getByRole('row',{name:'Asha Example Marigold Jasmine'}).waitFor()
  console.log('Adaptive replan PASS: one proven move, one addition, one cancellation, independently validated')

  stage = 'atomic acceptance and stale revisions'
  const planPath = '/weddings/'+weddingA+'/plans'
  const acceptance = {runId:replan.runId,expectedInputRevision:replan.inputRevision,expectedAcceptedPlanVersion:replan.basePlanVersion}
  const competitorKey=crypto.randomUUID()
  const uiReply=responseTo(a,'POST',/\/plans$/)
  const uiClick=button(a,'Accept candidate').click()
  const competing=a.request.post(endpoint(planPath),{headers:{...authHeaders(tokenA.access_token),'Idempotency-Key':competitorKey},data:acceptance})
  const [ui, other] = await Promise.all([uiReply,competing,uiClick])
  const statuses=[ui.status(),other.status()].sort((x,y)=>x-y)
  assert.deepEqual(statuses,[201,409])
  if(other.status()===201){
    const repeat=await a.request.post(endpoint(planPath),{headers:{...authHeaders(tokenA.access_token),'Idempotency-Key':competitorKey},data:acceptance})
    assert.equal(repeat.status(),200)
    await a.getByRole('alert').waitFor()
    await button(a,'Reload draft').click()
  }else{await a.getByText('Accepted version 2.',{exact:true}).waitFor()}
  const {inputRevision,acceptedPlanVersion,...body}=initialDraft.draft
  const stale=await a.request.put(endpoint('/weddings/'+weddingA+'/draft'),{headers:{...authHeaders(tokenA.access_token),'Idempotency-Key':crypto.randomUUID(),'If-Match':initialDraft.etag},data:body})
  assert.equal(stale.status(),409)
  console.log('Atomic acceptance PASS: one HTTP 201, one 409; stale draft rejected')

  stage = 'owner B sign-in and isolation'
  await signOut(a)
  const ctxB=await browser.newContext()
  const b=await ctxB.newPage()
  b.setDefaultTimeout(30000)
  const tokenB=await signIn(b,credentials[1])
  assert.equal(await button(b,titleA).count(),0)
  assert.equal((await b.request.get(endpoint('/weddings/'+weddingA+'/draft'),{headers:authHeaders(tokenB.access_token)})).status(),404)
  const foreignWrite=await b.request.put(endpoint('/weddings/'+weddingA+'/draft'),{headers:{...authHeaders(tokenB.access_token),'Idempotency-Key':crypto.randomUUID(),'If-Match':edited.etag},data:body})
  assert.equal(foreignWrite.status(),404)
  const weddingB=await createWedding(b,titleB)
  await signOut(b)
  await ctxB.close()
  console.log('Owner B hosted sign-in/out and cross-owner read/write isolation PASS')

  stage = 'owner A fresh session and immutable persistence'
  tokenA=await signIn(a,credentials[0])
  await button(a,titleA).click()
  await button(a,'Seating').click()
  await a.getByRole('button',{name:/^View version 1/}).click()
  await heading(a,'Accepted version 1').waitFor()
  await a.getByRole('button',{name:/^View version 2/}).click()
  await heading(a,'Accepted version 2').waitFor()
  const earlier=(await a.request.get(endpoint(planPath+'/1'),{headers:authHeaders(tokenA.access_token)}))
  const later=(await a.request.get(endpoint(planPath+'/2'),{headers:authHeaders(tokenA.access_token)}))
  assert.equal(earlier.status(),200)
  assert.equal(later.status(),200)
  const v1=await earlier.json(), v2=await later.json()
  verify(v1.inputSnapshot,v1)
  verify(v2.inputSnapshot,v2)
  assert.deepEqual(new Map(v1.assignments.map(s=>[s.guestId,s.tableId])),before)
  assert.deepEqual(new Map(v2.assignments.map(s=>[s.guestId,s.tableId])),after)
  assert.equal((await a.request.get(endpoint('/weddings/'+weddingB+'/draft'),{headers:authHeaders(tokenA.access_token)})).status(),404)
  const ownList=await a.request.get(endpoint('/weddings'),{headers:authHeaders(tokenA.access_token)})
  assert.ok(!(await ownList.json()).weddings.some(w=>w.weddingId===weddingB))
  await signOut(a)
  await ctxA.close()
  result.initial={status:initial.result.status,score:initial.result.preference.total,proof:initial.result.proof}
  result.replan={status:replan.result.status,score:replan.result.preference.total,relocations:1,proof:replan.result.proof}
  console.log('Fresh-session persistence and immutable two-version history PASS')
  console.log(JSON.stringify(result))
} catch (error) {
  console.error('Live integration failed at '+stage+' ('+error.name+'). Credentials and raw browser errors suppressed.')
  process.exitCode=1
} finally {
  await browser.close()
}
