import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, request, setAccessToken } from './api'
import { cloudAuth, finishSignIn, signIn, signOut } from './auth'
import { GuestEditor, VenueEditor } from './Editors'
import { Review } from './Review'
import type { CsvPreview, Draft, Guest, History, Inputs, Plan, Run, Wedding } from './types'

const id = () => crypto.randomUUID()
const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))
const sections = ['Weddings', 'Guests', 'Venue', 'Seating'] as const
type Section = typeof sections[number]
type PendingRun = Pick<Run, 'runId' | 'mode' | 'inputRevision' | 'basePlanVersion'> & {missing?: boolean}
const diagnosticText = (error: unknown) => error instanceof Error ? error.message : 'The request failed.'

export default function App() {
  const [signedIn, setSignedIn] = useState(!cloudAuth)
  const [section, setSection] = useState<Section>('Weddings')
  const [weddings, setWeddings] = useState<Wedding[]>([])
  const [weddingCursor, setWeddingCursor] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [wedding, setWedding] = useState<Wedding>()
  const [draft, setDraft] = useState<Draft>()
  const [etag, setEtag] = useState('')
  const [dirty, setDirty] = useState(false)
  const [stale, setStale] = useState(false)
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [csv, setCsv] = useState<CsvPreview>()
  const [candidate, setCandidate] = useState<Run>()
  const [pending, setPending] = useState<PendingRun>()
  const [accepted, setAccepted] = useState<Plan>()
  const [historyPlan, setHistoryPlan] = useState<Plan>()
  const [history, setHistory] = useState<History[]>([])
  const [historyCursor, setHistoryCursor] = useState<string | null>(null)
  const [writeRetry, setWriteRetry] = useState<{signature: string; key: string}>()
  const path = '/weddings/' + wedding?.weddingId

  async function perform(label: string, job: () => Promise<void>) {
    setBusy(label)
    setError('')
    setNotice('')
    try {
      await job()
    } catch (caught) {
      if (caught instanceof ApiError && [409, 412].includes(caught.status)) {
        if (['run_in_progress', 'run_expired', 'idempotency_conflict'].includes(caught.code || '')) {
          setError(caught.message)
        } else {
          setStale(true)
          setError(caught.message + ' Reload the draft before retrying. Unsaved edits are still on screen.')
        }
      } else {
        setError(diagnosticText(caught))
      }
    } finally {
      setBusy('')
    }
  }

  function writeKey(signature: string) {
    if (writeRetry?.signature === signature) return writeRetry.key
    const key = id()
    setWriteRetry({signature, key})
    return key
  }

  async function loadWeddings(cursor?: string) {
    const {data} = await request<{weddings: Wedding[]; nextCursor: string | null}>(
      '/weddings' + (cursor ? '?cursor=' + encodeURIComponent(cursor) : ''),
    )
    setWeddings(previous => cursor ? [...previous, ...data.weddings] : data.weddings)
    setWeddingCursor(data.nextCursor)
  }

  useEffect(() => {
    void perform('Loading planner', async () => {
      if (cloudAuth) {
        const access = await finishSignIn()
        if (!access) return
        setAccessToken(access)
        setSignedIn(true)
      }
      await loadWeddings()
    })
  }, [])

  async function loadHistory(root: string, cursor?: string) {
    const {data} = await request<{plans: History[]; nextCursor: string | null}>(
      root + '/plans' + (cursor ? '?cursor=' + encodeURIComponent(cursor) : ''),
    )
    setHistory(previous => cursor ? [...previous, ...data.plans] : data.plans)
    setHistoryCursor(data.nextCursor)
  }

  async function readWedding(target: Wedding) {
    const root = '/weddings/' + target.weddingId
    const response = await request<Draft>(root + '/draft')
    const version = response.data.acceptedPlanVersion
    const plan = version ? (await request<Plan>(root + '/plans/' + version)).data : undefined
    await loadHistory(root)
    setWedding(target)
    setDraft(response.data)
    setEtag(response.etag || '"' + response.data.inputRevision + '"')
    setAccepted(plan)
    setHistoryPlan(undefined)
    setCandidate(undefined)
    setPending(undefined)
    setCsv(undefined)
    setDirty(false)
    setStale(false)
  }

  async function createWedding(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const label = name.trim()
    if (!label || (dirty && !confirm('Discard unsaved edits and create another wedding?'))) return
    await perform('Creating wedding', async () => {
      const {data} = await request<Wedding>('/weddings', {
        method: 'POST', body: {name: label}, key: writeKey('create:' + label),
      })
      const created = {...data, name: label}
      await readWedding(created)
      await loadWeddings()
      setWriteRetry(undefined)
      setSection('Guests')
      setName('')
    })
  }

  function edit(change: Partial<Inputs>) {
    setDraft(previous => previous && {...previous, ...change})
    setDirty(true)
    setCandidate(undefined)
    setCsv(undefined)
  }

  async function save() {
    if (!draft) return
    await perform('Saving draft', async () => {
      const {guests, tables, zones, separations, locks} = draft
      const body = {guests, tables, zones, separations, locks}
      const response = await request<Draft>(path + '/draft', {
        method: 'PUT', body, key: writeKey(path + etag + JSON.stringify(body)), match: etag,
      })
      setDraft(response.data)
      setEtag(response.etag || '"' + response.data.inputRevision + '"')
      setDirty(false)
      setWriteRetry(undefined)
      setNotice('Draft saved.')
    })
  }

  function preview(file: File) {
    setCsv(undefined)
    void perform('Checking CSV', async () => {
      const {data} = await request<CsvPreview>(path + '/imports/csv/preview', {method: 'POST', csv: file})
      setCsv(data)
    })
  }

  function applyCsv(rows: Guest[]) {
    if (!draft) return
    const combined = new Map(draft.guests.map(guest => [guest.guestId, guest]))
    rows.forEach(guest => combined.set(guest.guestId, guest))
    edit({guests: Array.from(combined.values())})
  }

  function showRun(run: Run) {
    if (run.state === 'running') {
      setNotice('Computation is still running. Check this run again shortly.')
      return
    }
    setPending(undefined)
    if (run.state !== 'complete') {
      setError('The run ended as ' + run.state + '. The accepted plan is still available.')
      if (run.state === 'stale') setStale(true)
      return
    }
    setHistoryPlan(undefined)
    setCandidate(run)
  }

  async function poll(run: PendingRun) {
    let missing = false
    for (let attempt = 0; attempt < 4; attempt += 1) {
      await pause(650)
      try {
        const {data} = await request<Run>(path + '/runs/' + run.runId, {timeoutMs: 2500})
        setPending({...run, missing: false})
        if (data.state !== 'running' || attempt === 3) {
          showRun(data)
          return
        }
      } catch (caught) {
        if (!(caught instanceof ApiError) || ![0, 404, 502, 503, 504].includes(caught.status)) throw caught
        missing = caught.status === 404
      }
    }
    setPending({...run, missing})
    setNotice(missing ? 'The server has no record of this run. You can retry the same run.' :
      'The run could not be confirmed. Check this run again before starting another.')
  }

  function generate() {
    if (!draft) return
    const run: PendingRun = pending || {
      runId: id(), mode: draft.acceptedPlanVersion ? 'replan' : 'initial',
      inputRevision: draft.inputRevision, basePlanVersion: draft.acceptedPlanVersion,
    }
    void perform(pending && !pending.missing ? 'Checking run' : 'Computing seating', async () => {
      if (pending && !pending.missing) return poll(run)
      setPending({...run, missing: false})
      setCandidate(undefined)
      let response
      try {
        const {data} = await request<Run>(path + '/runs/' + run.runId, {
          method: 'PUT',
          body: {mode: run.mode, inputRevision: run.inputRevision, basePlanVersion: run.basePlanVersion},
        })
        response = data
      } catch (caught) {
        if (caught instanceof ApiError && [0, 502, 503, 504].includes(caught.status)) return poll(run)
        setPending(undefined)
        throw caught
      }
      if (response.state === 'running') return poll(run)
      showRun(response)
    })
  }

  function accept() {
    if (!candidate) return
    void perform('Accepting plan', async () => {
      const {data} = await request<History>(path + '/plans', {
        method: 'POST', key: writeKey('accept:' + candidate.runId),
        body: {runId: candidate.runId, expectedInputRevision: candidate.inputRevision,
          expectedAcceptedPlanVersion: candidate.basePlanVersion},
      })
      if (wedding) await readWedding(wedding)
      setWriteRetry(undefined)
      setNotice('Accepted version ' + data.planVersion + '.')
    })
  }

  const activeGuests = draft?.guests.filter(guest => guest.status === 'active').length ?? 0
  const openTables = draft?.tables.filter(table => table.enabled).length ?? 0
  const seats = draft?.tables.reduce((sum, table) => sum + (table.enabled ? table.capacity : 0), 0) ?? 0

  if (!signedIn) return <main className="signin">
    <span className="brand-mark" aria-hidden="true">S</span><h1>ShaadiSync</h1>
    <p>Sign in to manage your wedding seating.</p>
    {error && <p role="alert" className="alert error">{error}</p>}
    <button className="primary" disabled={!!busy} onClick={() => void perform('Opening sign-in', signIn)}>Sign in</button>
  </main>

  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark" aria-hidden="true">S</span><div>ShaadiSync<small>Wedding seating planner</small></div></div>
      <nav aria-label="Planner sections">
        {sections.map(item => <button key={item} aria-current={section === item ? 'page' : undefined}
          disabled={(item !== 'Weddings' && !wedding) || !!busy} onClick={() => setSection(item)}>{item}</button>)}
      </nav>
      {cloudAuth && <button className="signout" onClick={() => {setAccessToken(); signOut()}}>Sign out</button>}
    </aside>
    <main id="planner">
      <header className="page-header">
        <div><p className="eyebrow">{section === 'Weddings' ? 'Planner workspace' : wedding?.name}</p>
          <h1>{section === 'Seating' ? 'Seating review' : section === 'Guests' ? 'Guests & constraints' : section}</h1></div>
        {section !== 'Weddings' && draft && <div className="actions">
          <span className="edited">{stale ? 'Reload required' : dirty ? 'Unsaved edits' : 'Draft ' + draft.inputRevision}</span>
          <button disabled={!dirty || !!busy || stale || !!pending} onClick={() => void save()}>Save draft</button>
          {(stale || dirty || pending) && wedding && <button disabled={!!busy}
            onClick={() => {if (!dirty || confirm('Discard unsaved edits and reload this wedding?')) void perform('Reloading draft', () => readWedding(wedding))}}>Reload draft</button>}
        </div>}
      </header>
      <div className="feedback">
        {busy && <p role="status" className="alert">{busy}…</p>}
        {!busy && notice && <p role="status" className="alert">{notice}</p>}
        {error && <p role="alert" className="alert error">{error}</p>}
      </div>
      {section === 'Weddings' ? <div className="overview">
        <section className="panel"><h2>Your weddings</h2>
          {weddings.length === 0 && <p className="muted">Create a wedding to start planning.</p>}
          <ul className="weddings">{weddings.map(item => <li key={item.weddingId}><button disabled={!!busy}
            onClick={() => {if (item.weddingId === wedding?.weddingId) {setSection('Guests'); return}
              if (!dirty || confirm('Discard unsaved edits and open another wedding?')) {
                void perform('Opening wedding', async () => {await readWedding(item); setSection('Guests')})
              }}}>{item.name} <span aria-hidden="true">→</span></button></li>)}</ul>
          {weddingCursor && <button disabled={!!busy} onClick={() => void perform('Loading weddings', () => loadWeddings(weddingCursor))}>More weddings</button>}
        </section>
        <form className="panel" onSubmit={createWedding}><h2>Create a wedding</h2>
          <label>Wedding name<input required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></label>
          <button className="primary" disabled={!!busy || !name.trim()}>Create wedding</button>
        </form>
      </div> : draft && <>
        <div className="metrics">
          <div><span>Active guests</span><strong>{activeGuests}</strong></div>
          <div><span>Open tables</span><strong>{openTables}</strong></div>
          <div><span>Seats available</span><strong>{seats}</strong></div>
          <div><span>Accepted plan</span><strong>{accepted ? 'Version ' + accepted.planVersion : 'None yet'}</strong></div>
        </div>
        <fieldset className="workspace" disabled={!!busy}>
          {section === 'Guests' && <GuestEditor draft={draft} edit={edit} csv={csv} preview={preview} applyCsv={applyCsv} />}
          {section === 'Venue' && <VenueEditor draft={draft} edit={edit} />}
          {section === 'Seating' && <Review draft={draft} accepted={accepted} candidate={candidate}
            historical={historyPlan} history={history} moreHistory={Boolean(historyCursor)} blocked={dirty || stale}
            pending={Boolean(pending)} retryMissing={Boolean(pending?.missing)} generate={generate} accept={accept}
            discard={() => setCandidate(undefined)} showCurrent={() => setHistoryPlan(undefined)}
            showHistory={version => void perform('Loading accepted version', async () =>
              setHistoryPlan((await request<Plan>(path + '/plans/' + version)).data))}
            loadMore={() => void perform('Loading plan history', () => loadHistory(path, historyCursor || undefined))} />}
        </fieldset>
      </>}
    </main>
  </div>
}
