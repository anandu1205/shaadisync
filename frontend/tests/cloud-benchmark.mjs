import assert from 'node:assert/strict'
import {readFile, writeFile} from 'node:fs/promises'
import {chromium} from 'playwright-core'

const origin=process.env.SHAADISYNC_LIVE_ORIGIN, api=process.env.SHAADISYNC_LIVE_API
const domain=process.env.SHAADISYNC_LIVE_COGNITO
const user=process.env.SHAADISYNC_OWNER_A, password=process.env.SHAADISYNC_PASSWORD_A
const evidencePath=process.env.SHAADISYNC_BENCH_EVIDENCE
const privatePath=process.env.SHAADISYNC_BENCH_PRIVATE
const rows=[], requests=[]
const evidence={runtime:'AWS Lambda Python 3.13 x86-64',memoryMB:1769,workers:1,source:'7c3e338e0903ba04d14374ae0ccc4b8627a255a2',trials:rows}
const fixture=async (dir,name)=>JSON.parse(await readFile(new URL('../../benchmarks/fixtures/'+dir+'/'+name,import.meta.url),'utf8'))
const uuid=(kind,id)=>'00000000-0000-4000-8000-'+kind+String(id).padStart(11,'0')
const zones=Array.from({length:4},(_,n)=>({zoneId:uuid(1,n),label:'Zone '+n}))

function inputProblem(seed,ids,capacities,access,heat,required,elderly,families,separations,locked){
 const included=new Set(ids), group=new Map(families.flatMap((members,i)=>members.map(g=>[g,uuid(2,i)])))
 return {
  zones,guests:ids.map(g=>({guestId:uuid(3,g),name:'Synthetic guest '+g,status:'active',groupId:group.get(g)||null,prefersHeat:elderly.includes(g),requiresAccess:required.includes(g),preferredZoneId:g%3===0?zones[(Math.floor(g/3)+seed)%4].zoneId:null})),
  tables:capacities.map((capacity,i)=>({tableId:uuid(4,i),label:'Synthetic table '+i,capacity:Math.max(1,capacity),enabled:capacity>0,accessible:access.includes(i),heated:heat.includes(i),zoneId:zones[i%4].zoneId,gridX:i%8,gridY:Math.floor(i/8)})),
  separations:separations.filter(([a,b])=>included.has(a)&&included.has(b)).map(([a,b])=>[uuid(3,a),uuid(3,b)]),
  locks:Object.entries(locked).filter(([g])=>included.has(Number(g))).map(([g,t])=>({guestId:uuid(3,g),tableId:uuid(4,t)})),
 }
}

async function initialFixture(seed){
 const name='f3-400-'+seed+'-known_feasible.json'
 const {input:i,guest_count:n}=await fixture('initial',name)
 return {name,problem:inputProblem(seed,Array.from({length:n},(_,k)=>k),i.capacities,i.accessible_tables,i.heated_tables,i.access_required,i.elderly,i.families,i.separate,i.locked)}
}

async function additionFixture(seed){
 const name='f4-400-'+seed+'-additions.json'
 const {case:c}=await fixture('replan',name)
 const original=c.guests.filter(g=>g<400), added=c.guests.filter(g=>g>=400)
 assert.equal(original.length,400);assert.equal(added.length,8)
 const separate=new Set(c.separation.flat())
 const removed=original.filter(g=>!(String(g) in c.locked)&&!separate.has(g)&&!c.required.includes(g)).slice(0,8)
 assert.equal(removed.length,8)
 const base=original.filter(g=>!removed.includes(g))
 const make=ids=>inputProblem(seed,ids,c.capacities,c.accessible,c.heated,c.required,c.elderly,c.families,c.separation,c.locked)
 return {name,base:make(base),edited:make([...base,...added]),excludedOriginalGuestIndices:removed}
}

function independent(problem,r,previous){
 if(!r.assignments)return {hardConstraintViolations:null,duplicates:null,missing:null}
 const active=problem.guests.filter(x=>x.status==='active'), seats=r.assignments
 const map=new Map(seats.map(x=>[x.guestId,x.tableId])), counts=new Map(), groups=new Map()
 const guestMap=new Map(active.map(g=>[g.guestId,g])), tableMap=new Map(problem.tables.map(t=>[t.tableId,t]))
 const duplicate=seats.length-map.size, missing=active.filter(g=>!map.has(g.guestId)).length
 let violations=duplicate+missing, E=0,Z=0
 for(const seat of seats){
  const g=guestMap.get(seat.guestId),t=tableMap.get(seat.tableId)
  if(!g||!t){violations++;continue}
  if(!t.enabled||(g.requiresAccess&&!t.accessible))violations++
  counts.set(t.tableId,(counts.get(t.tableId)||0)+1)
  if(g.prefersHeat&&!t.heated)E++
  if(g.preferredZoneId&&g.preferredZoneId!==t.zoneId)Z++
  if(g.groupId){if(!groups.has(g.groupId))groups.set(g.groupId,new Set());groups.get(g.groupId).add(t.tableId)}
 }
 for(const [id,count] of counts)if(count>tableMap.get(id).capacity)violations++
 for(const [a,b] of problem.separations)if(map.has(a)&&map.has(b)&&map.get(a)===map.get(b))violations++
 for(const l of problem.locks)if(map.has(l.guestId)&&map.get(l.guestId)!==l.tableId)violations++
 const F=[...groups.values()].reduce((sum,t)=>sum+t.size-1,0), P=E+2*F+Z
 assert.deepEqual(r.preference,{missedHeat:E,familyFragments:F,missedZones:Z,total:P})
 assert.equal(r.proof.optimalityProven,r.status==='OPTIMAL')
 if(r.proof.optimalityProven)assert.equal(r.bestBound,P)
 if(previous){
  const moved=[...map].filter(([g,t])=>previous.has(g)&&previous.get(g)!==t)
  const added=[...map].filter(([g])=>!previous.has(g)),cancelled=[...previous].filter(([g])=>!map.has(g))
  assert.equal(r.comparison.relocationCount,moved.length)
  const normalize=arr=>arr.sort((a,b)=>a.guestId.localeCompare(b.guestId))
  assert.deepEqual(normalize(r.comparison.moved),normalize(moved.map(([guestId,toTableId])=>({guestId,toTableId,fromTableId:previous.get(guestId)}))))
  assert.deepEqual(normalize(r.comparison.added),normalize(added.map(([guestId,tableId])=>({guestId,tableId}))))
  assert.deepEqual(normalize(r.comparison.cancelled),normalize(cancelled.map(([guestId,tableId])=>({guestId,tableId}))))
  if(r.proof.relocationProven)assert.equal(r.relocationLowerBound,moved.length)
 }
 return {hardConstraintViolations:violations,duplicates:duplicate,missing,independentScore:P,map}
}

const browser=await chromium.launch({channel:'chrome'})
const page=await browser.newPage()
page.setDefaultTimeout(30000)
let token,stage='login'
async function flush(){
 await writeFile(evidencePath,JSON.stringify(evidence,null,2)+'\n')
 await writeFile(privatePath,JSON.stringify(requests,null,2)+'\n')
}
async function send(label,method,path,{body,match,key}={}){
 const start=Date.now(), t0=performance.now()
 const headers={Authorization:'Bearer '+token}
 if(match)headers['If-Match']=match
 if(key)headers['Idempotency-Key']=key
 let response
 try{response=await page.request.fetch(api+'/v1'+path,{method,headers,data:body,timeout:27000})}
 catch(error){requests.push({label,method,start,end:Date.now(),clientSeconds:(performance.now()-t0)/1000,status:null});await flush();throw error}
 const observation={label,method,start,end:Date.now(),clientSeconds:(performance.now()-t0)/1000,httpStatus:response.status(),gatewayRequestId:response.headers()['apigw-requestid']||response.headers()['x-amzn-requestid']||null}
 requests.push(observation)
 await new Promise(resolve=>setTimeout(resolve,200))
 return {response,data:await response.json(),observation}
}
async function newWedding(label){
 const r=await send(label+' setup','POST','/weddings',{body:{name:'Synthetic M6D '+label},key:crypto.randomUUID()})
 assert.equal(r.response.status(),201);return '/weddings/'+r.data.weddingId
}
async function save(label,root,input,revision){
 const r=await send(label+' draft','PUT',root+'/draft',{body:input,match:'"'+revision+'"',key:crypto.randomUUID()})
 assert.equal(r.response.status(),200);return r.data
}
async function accept(label,root,run){
 const r=await send(label+' accept','POST',root+'/plans',{body:{runId:run.runId,expectedInputRevision:run.inputRevision,expectedAcceptedPlanVersion:run.basePlanVersion},key:crypto.randomUUID()})
 assert.equal(r.response.status(),201);return r.data.planVersion
}

async function compute(label,scenario,root,draft,mode,previous,extra){
 const {guests,tables,zones,separations,locks}=draft
 const labelRequest=label+' solve'
 const started=Date.now()
 let rr
 try{
  rr=await send(labelRequest,'PUT',root+'/runs/'+crypto.randomUUID(),{body:{mode,inputRevision:draft.inputRevision,basePlanVersion:draft.acceptedPlanVersion}})
 }catch(error){
  rows.push({label,scenario,guestCount:guests.filter(g=>g.status==='active').length,tableCount:tables.length,
   ...extra,httpStatus:null,status:'CLIENT_TIMEOUT_OR_TRANSPORT_ERROR',clientSeconds:(Date.now()-started)/1000})
  await flush();return null
 }
 const {data,observation}=rr, r=data.result
 const row={label,scenario,guestCount:guests.filter(g=>g.status==='active').length,tableCount:tables.length,
  openTables:tables.filter(t=>t.enabled).length,...extra,httpStatus:observation.httpStatus,clientSeconds:observation.clientSeconds,
  status:r?.status||data.state||'HTTP_ERROR',solverStatus:r?.solverStatus,relocationSolverStatus:r?.relocationSolverStatus,
  source:r?.source,fallbackUsed:r?.source==='heuristic'&&!r?.proof?.optimalityProven,
  preference:r?.preference,preferenceBound:r?.bestBound,preferenceProven:r?.proof?.optimalityProven,
  relocationCount:r?.comparison?.relocationCount,relocationBound:r?.relocationLowerBound,relocationProven:r?.proof?.relocationProven,
  added:r?.comparison?.added?.length,cancelled:r?.comparison?.cancelled?.length,
  firstValidatedCandidateSeconds:r?.timings?.firstCandidateSeconds,computationSeconds:r?.timings?.totalSeconds,
  solverSeconds:r?.timings?.solverSeconds,nonSolverSeconds:r?.timings?Math.max(0,r.timings.totalSeconds-r.timings.solverSeconds):null,
 }
 rows.push(row)
 if(r?.assignments){
  try{
   const {map,...checks}=independent({guests,tables,zones,separations,locks},r,previous)
   Object.assign(row,checks);await flush()
   assert.equal(checks.hardConstraintViolations,0)
   console.log(label+': '+row.status+', compute '+row.computationSeconds.toFixed(3)+'s, client '+row.clientSeconds.toFixed(3)+'s, violations 0')
   return {run:data,map,row}
  }catch(error){row.independentValidationFailed=true;await flush();throw error}
 }
 row.hardConstraintViolations=null;row.duplicates=null;row.missing=null
 await flush();console.log(label+': '+row.status);return {run:data,map:null,row}
}

try{
 await page.goto(origin+'/')
 const authRequest=page.waitForRequest(req=>req.url().startsWith(domain+'/oauth2/authorize?'))
 await page.getByRole('button',{name:'Sign in',exact:true}).click()
 const oauth=new URL((await authRequest).url()).searchParams
 assert.equal(oauth.get('code_challenge_method'),'S256')
 await page.locator('input[name="username"]:visible, input#signInFormUsername:visible').first().fill(user)
 await page.locator('input[type="password"]:visible').first().fill(password)
 const tr=page.waitForResponse(res=>res.url()===domain+'/oauth2/token'&&res.request().method()==='POST')
 await page.locator('input[type="submit"]:visible, button[type="submit"]:visible').first().click()
 const reply=await tr;assert.equal(reply.status(),200)
 token=(await reply.json()).access_token
 await page.getByRole('heading',{name:'Weddings',exact:true}).waitFor()
 console.log('Hosted Cognito code/PKCE session verified')
 evidence.startedUtc=new Date().toISOString();await flush()

 // Pair each independent initial workload with its closure scenario.
 for(const [index,seed] of [1712,1812,1712].entries()){
  const n=index+1, label='initial-'+n, {name,problem}=await initialFixture(seed)
  stage=label;const root=await newWedding(label)
  const draft=await save(label,root,problem,1)
  const initial=await compute(label,'initial',root,draft,'initial',null,{fixture:name,seed,trial:n})
  if(!initial?.map)continue
  const version=await accept(label,root,initial.run)
  assert.equal(version,1)
  const closureName='f4-400-'+seed+'-closure.json'
  const {case:c}=await fixture('replan',closureName)
  const closed=uuid(4,c.changes.closed_table)
  const revised={...problem,tables:problem.tables.map(t=>t.tableId===closed?{...t,enabled:false}:t)}
  const closureLabel='closure-'+n;stage=closureLabel
  const edited=await save(closureLabel,root,revised,draft.inputRevision)
  const forced=[...initial.map.values()].filter(t=>t===closed).length
  const closure=await compute(closureLabel,'closure',root,edited,'replan',initial.map,{fixture:closureName,seed,trial:n,guestsOnClosedTable:forced})
  if(closure?.map){assert.ok(closure.row.relocationCount>=forced);await accept(closureLabel,root,closure.run)}
  if(n===1&&closure?.map){
   stage='infeasible-accessibility'
   const impossibleName='f4-400-'+seed+'-impossible.json'
   const {case:bad}=await fixture('replan',impossibleName)
   const required=new Set(bad.required.map(id=>uuid(3,id)))
   const impossible={...revised,guests:revised.guests.map(g=>({...g,requiresAccess:required.has(g.guestId)}))}
   const requiredCount=impossible.guests.filter(g=>g.requiresAccess).length
   const accessibleCapacity=impossible.tables.filter(t=>t.enabled&&t.accessible).reduce((sum,t)=>sum+t.capacity,0)
   assert.ok(requiredCount>accessibleCapacity)
   const badDraft=await save(stage,root,impossible,edited.inputRevision)
   const badRun=await compute(stage,'infeasible accessibility',root,badDraft,'replan',closure.map,{fixture:impossibleName,seed,requiredCount,accessibleCapacity})
   assert.equal(badRun?.run?.result?.status,'INFEASIBLE')
   assert.equal(badRun.run.result.assignments,null)
   const current=await send(stage+' current','GET',root+'/draft')
   const accepted=await send(stage+' accepted','GET',root+'/plans/2')
   assert.equal(current.data.acceptedPlanVersion,2);assert.equal(accepted.response.status(),200)
   const validated=independent(accepted.data.inputSnapshot,accepted.data,null)
   assert.deepEqual(validated.map,closure.map)
   badRun.row.acceptedPlanPreserved=true;await flush()
  }
 }
 for(const [index,seed] of [1712,1812,1712].entries()){
  const n=index+1, label='addition-'+n
  stage=label;const f=await additionFixture(seed)
  const root=await newWedding(label)
  const draft=await save(label,root,f.base,1)
  const warm=await compute(label+'-baseline','addition baseline',root,draft,'initial',null,{fixture:f.name,seed,trial:n,excludedOriginalGuestIndices:f.excludedOriginalGuestIndices})
  if(!warm?.map)continue
  await accept(label,root,warm.run)
  const edited=await save(label+'-edit',root,f.edited,draft.inputRevision)
  const replanned=await compute(label,'addition',root,edited,'replan',warm.map,{fixture:f.name,seed,trial:n,excludedOriginalGuestIndices:f.excludedOriginalGuestIndices})
  if(replanned?.map){assert.equal(replanned.row.added,8);await accept(label,root,replanned.run)}
 }
 evidence.finishedUtc=new Date().toISOString()
 const logout=page.waitForRequest(r=>r.url().startsWith(domain+'/logout?'))
 await page.getByRole('button',{name:'Sign out',exact:true}).click()
 await logout
 await page.getByRole('button',{name:'Sign in',exact:true}).waitFor()
 evidence.hostedLogout=true
 await flush()
 console.log('Cloud benchmark complete; '+rows.length+' measured solver requests')
}catch(error){
 evidence.failure={stage,type:error.name}
 await flush()
 console.error('Cloud benchmark stopped at '+stage+' ('+error.name+'). Raw response details suppressed.')
 process.exitCode=1
}finally{await browser.close()}
