import { useState } from 'react'
import type { Draft, History, Inputs, Plan, Result, Run } from './types'

type Props = {
  draft: Draft; accepted?: Plan; candidate?: Run; historical?: Plan; history: History[]
  moreHistory: boolean; blocked: boolean; pending: boolean; retryMissing: boolean; generate: () => void
  accept: () => void; discard: () => void; showCurrent: () => void
  showHistory: (version: number) => void; loadMore: () => void
}

const displayName = (id: string, data: Inputs, previous?: Inputs) =>
  data.guests.find(guest => guest.guestId === id)?.name ||
  previous?.guests.find(guest => guest.guestId === id)?.name || 'Guest'
const tableName = (id: string, data: Inputs, previous?: Inputs) =>
  data.tables.find(table => table.tableId === id)?.label ||
  previous?.tables.find(table => table.tableId === id)?.label || 'Table'

function Proof({result}: {result: Result}) {
  return <div className="proof">
    {result.status === 'INFEASIBLE' ? <strong>Infeasible · mandatory constraints conflict</strong> :
      result.status === 'UNKNOWN' ? <strong>Undetermined · no validated arrangement returned</strong> :
        <strong>Validated seating arrangement</strong>}
    {result.status === 'UNKNOWN' && <p>The solver did not establish feasibility or infeasibility within this run.</p>}
    {result.comparison && <p>{result.proof?.relocationProven ? 'Minimum relocations proven' : 'Minimum relocations unproven'}
      {result.relocationLowerBound != null && ' · Lower bound ' + result.relocationLowerBound}</p>}
    {result.assignments && <p>{result.proof?.optimalityProven ? 'Preference optimum proven' :
      result.comparison && !result.proof?.relocationProven ? 'Preference optimization pending relocation proof' :
        'Preference optimum unproven'}
      {result.source === 'heuristic' && (result.proof?.optimalityProven ?
        ' · Constructive solution' : ' · Validated constructive solution')}</p>}
    <p className="muted">Solver {result.solverStatus || 'NOT_RUN'}
      {result.preference && ' · Preference penalty ' + result.preference.total}
      {result.bestBound != null && ' · Preference bound ' + Number(result.bestBound.toFixed(2))}</p>
    {result.diagnostic && <p>Reason: {result.diagnostic.replaceAll('_', ' ')}</p>}
  </div>
}

function Layout({data, result, title}: {data: Inputs; result: Result; title: string}) {
  const [query, setQuery] = useState('')
  const [zone, setZone] = useState('')
  const [selection, setSelection] = useState('')
  const assignments = result.assignments || []
  const selected = data.tables.find(table => table.tableId === selection)
  const assigned = (tableId: string) => assignments.filter(row => row.tableId === tableId)
  const match = (id: string) => displayName(id, data).toLowerCase().includes(query.trim().toLowerCase())
  const tables = data.tables.filter(table => (!zone || table.zoneId === zone) &&
    (!query.trim() || assigned(table.tableId).some(row => match(row.guestId))))
  const xs = Array.from(new Set(tables.map(table => table.gridX))).sort((a, b) => a - b)
  const ys = Array.from(new Set(tables.map(table => table.gridY))).sort((a, b) => a - b)
  const positions = new Map<string, number>()
  for (const table of tables) {
    const cell = table.gridX + ',' + table.gridY
    positions.set(cell, (positions.get(cell) || 0) + 1)
  }
  const useMap = xs.length <= 8 && Array.from(positions.values()).every(count => count === 1)
  const sorted = [...tables].sort((a, b) => a.gridY - b.gridY || a.gridX - b.gridX || a.label.localeCompare(b.label))
  return <section className="panel layout"><h2>{title}</h2>
    <div className="filters">
      <label>Find seated guest<input type="search" value={query} onChange={event => {setQuery(event.target.value); setSelection('')}} /></label>
      <label>Filter by zone<select value={zone} onChange={event => {setZone(event.target.value); setSelection('')}}>
        <option value="">All zones</option>{data.zones.map(value => <option key={value.zoneId} value={value.zoneId}>{value.label}</option>)}
      </select></label>
    </div>
    <p className="legend"><span>Occupancy shows seated guests / capacity.</span> <span>Table labels show heat, access and zone.</span></p>
    <div className="map-overflow"><ul className={useMap ? 'table-map positioned' : 'table-map'}
      style={useMap ? {gridTemplateColumns: 'repeat(' + Math.max(1, xs.length) + ', minmax(145px, 1fr))'} : {}} aria-label="Seating tables">
      {sorted.map(table => {
        const count = assigned(table.tableId).length
        return <li key={table.tableId} style={useMap ? {gridColumn: xs.indexOf(table.gridX) + 1, gridRow: ys.indexOf(table.gridY) + 1} : {}}>
          <button className="table-card" aria-pressed={selection === table.tableId}
            onClick={() => setSelection(table.tableId)}>
            <span className="table-name">{table.label}</span>
            <span className="zone">{data.zones.find(value => value.zoneId === table.zoneId)?.label || 'No zone'}</span>
            <span className="occupancy">{table.enabled ? count + ' / ' + table.capacity + ' seated' : 'Closed'}</span>
            {table.enabled && <span aria-hidden="true" className="meter"><span style={{width: (count * 100 / table.capacity) + '%'}} /></span>}
            <span className="tags"><span>{table.heated ? 'Heated' : 'Unheated'}</span>
              <span>{table.accessible ? 'Accessible' : 'Standard access'}</span></span>
          </button>
        </li>
      })}
    </ul></div>
    {!sorted.length && <p className="muted">No tables match these filters.</p>}
    <div className="table-details" aria-live="polite">
      {selected ? <><h3>Guests at {selected.label}</h3>
        {assigned(selected.tableId).length ? <ul>{assigned(selected.tableId).map(row =>
          <li key={row.guestId} className={query.trim() && match(row.guestId) ? 'match' : ''}>{displayName(row.guestId, data)}</li>)}</ul> :
          <p className="muted">No guests seated at this table.</p>}</> :
        <p className="muted">Select a table to see its guest list.</p>}
    </div>
  </section>
}

function Changes({result, draft, previous}: {result: Result; draft: Inputs; previous?: Inputs}) {
  const comparison = result.comparison
  if (!comparison) return null
  return <section className="panel changes">
    <h2>Before and after</h2>
    <div className="change-counts">
      <div><strong>{comparison.relocationCount}</strong> Relocations</div>
      <div><strong>{comparison.added.length}</strong> Additions</div>
      <div><strong>{comparison.cancelled.length}</strong> Cancellations</div>
    </div>
    <h3>Relocations</h3>
    {comparison.moved.length ? <div className="scroll"><table><thead><tr><th>Guest</th><th>Previous table</th><th>New table</th></tr></thead>
      <tbody>{comparison.moved.map(move => <tr key={move.guestId}>
        <th scope="row">{displayName(move.guestId, draft, previous)}</th>
        <td>{tableName(move.fromTableId, previous || draft, draft)}</td><td>{tableName(move.toTableId, draft, previous)}</td>
      </tr>)}</tbody></table></div> : <p className="muted">No surviving guest moves.</p>}
    <div className="change-lists"><div><h3>Additions</h3>
      {comparison.added.length ? <ul>{comparison.added.map(row =>
        <li key={row.guestId}>{displayName(row.guestId, draft)} · {tableName(row.tableId, draft)}</li>)}</ul> : <p className="muted">None</p>}
      </div><div><h3>Cancellations</h3>
      {comparison.cancelled.length ? <ul>{comparison.cancelled.map(row => <li key={row.guestId}>
        {displayName(row.guestId, previous || draft, draft)} · {tableName(row.tableId, previous || draft, draft)}</li>)}</ul> :
        <p className="muted">None</p>}
    </div></div>
  </section>
}

export function Review(props: Props) {
  const {draft, candidate, accepted, historical, history, blocked, pending} = props
  const activeResult = historical || candidate?.result || accepted
  const snapshot = historical?.inputSnapshot || (candidate?.result ? draft : accepted?.inputSnapshot)
  const candidateShown = !historical && !!candidate?.result
  const visibleArrangement = activeResult?.assignments ? activeResult : accepted
  const visibleSnapshot = activeResult?.assignments ? snapshot : accepted?.inputSnapshot
  const title = historical ? 'Accepted version ' + historical.planVersion
    : candidateShown && activeResult?.assignments ? 'Candidate seating' : 'Accepted seating'
  return <>
    <section className="panel review-header">
      <div><h2>{historical ? 'History · version ' + historical.planVersion : candidateShown ? 'Candidate review' :
        accepted ? 'Accepted version ' + accepted.planVersion : 'Initial seating'}</h2>
        {blocked && <p className="muted">Save the draft and resolve any version conflict before generating or accepting seating.</p>}
        {accepted && candidateShown && !activeResult?.assignments &&
          <p>The current accepted plan remains version {accepted.planVersion}.</p>}
      </div>
      <div className="actions">
        <button className="primary" disabled={blocked && !pending} onClick={props.generate}>
          {props.retryMissing ? 'Retry same run' : pending ? 'Check run status' :
            draft.acceptedPlanVersion ? 'Generate replan' : 'Generate initial plan'}</button>
        {historical && <button onClick={props.showCurrent}>Back to current review</button>}
        {candidateShown && <><button onClick={props.discard}>Discard candidate</button>
          {activeResult?.assignments && <button className="accent" disabled={blocked} onClick={props.accept}>Accept candidate</button>}</>}
      </div>
      {activeResult && <Proof result={activeResult} />}
    </section>
    {candidateShown && activeResult?.comparison && <Changes result={activeResult} draft={draft} previous={accepted?.inputSnapshot} />}
    {visibleArrangement && visibleSnapshot &&
      <Layout key={historical?.runId || candidate?.runId || accepted?.runId} data={visibleSnapshot} result={visibleArrangement} title={title} />}
    <section className="panel"><h2>Accepted plan history</h2>
      {!history.length && <p className="muted">No plans have been accepted.</p>}
      <ol className="history">{history.map(plan => <li key={plan.planVersion}><button
        aria-pressed={historical?.planVersion === plan.planVersion} onClick={() => props.showHistory(plan.planVersion)}>
        View version {plan.planVersion}<small>Draft {plan.inputRevision}{plan.planVersion === accepted?.planVersion ? ' · Current' : ''}</small>
      </button></li>)}</ol>
      {props.moreHistory && <button onClick={props.loadMore}>More versions</button>}
    </section>
  </>
}
