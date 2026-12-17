import { useState } from 'react'
import type { CsvPreview, Draft, Guest, Inputs, Table } from './types'

type Editor = {draft: Draft; edit: (change: Partial<Inputs>) => void}
const replace = <T,>(items: T[], index: number, value: T) => items.map((item, i) => i === index ? value : item)

export function GuestEditor({draft, edit, csv, preview, applyCsv}: Editor & {
  csv?: CsvPreview; preview: (file: File) => void; applyCsv: (guests: Guest[]) => void
}) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState('')
  const [name, setName] = useState('')
  const [first, setFirst] = useState('')
  const [second, setSecond] = useState('')
  const [locked, setLocked] = useState('')
  const [table, setTable] = useState('')
  const index = draft.guests.findIndex(guest => guest.guestId === selected)
  const guest = draft.guests[index]
  const guestName = (id: string) => draft.guests.find(person => person.guestId === id)?.name || 'Guest'
  const groupIds = Array.from(new Set(draft.guests.flatMap(person => person.groupId ? [person.groupId] : [])))
  const groupName = (id: string | null | undefined) => id && ('Group ' + id.slice(0, 6))
  const active = draft.guests.filter(person => person.status === 'active')
  const setGuest = (change: Partial<Guest>) => edit({guests: replace(draft.guests, index, {...guest, ...change})})
  const filtered = draft.guests.filter(person => person.name.toLowerCase().includes(query.trim().toLowerCase()))
  const duplicatePair = draft.separations.some(pair => pair.includes(first) && pair.includes(second))
  return <>
    <section className="panel">
      <h2>Import guests</h2>
      <p className="muted">Upload a UTF-8 CSV with a <code>name</code> column. Include <code>guest_id</code> to update an existing guest.</p>
      <div className="actions"><label>Guest CSV<input type="file" accept=".csv,text/csv" onChange={event => {
        const file = event.target.files?.[0]
        if (file) preview(file)
        event.target.value = ''
      }} /></label><a download="guest-template.csv" href={'data:text/csv;charset=utf-8,' + encodeURIComponent(
        'guest_id,name,group_id,prefers_heat,requires_access,preferred_zone_id,status\r\n,Synthetic Guest,,false,false,,active\r\n',
      )}>Download template</a></div>
      {csv && <div className="preview">
        <h3>CSV preview</h3><p>{csv.guests.length} valid {csv.guests.length === 1 ? 'row' : 'rows'} · {csv.issues.length} {csv.issues.length === 1 ? 'issue' : 'issues'}</p>
        {csv.issues.length > 0 && <ul className="issue-list">{csv.issues.map((issue, i) =>
          <li key={i}>Row {issue.row}, {issue.column}: {issue.message}</li>)}</ul>}
        <ul className="issue-list">{csv.guests.map(person => <li key={person.guestId}>{person.name}
          {person.status === 'canceled' ? ' · Cancelled' : ''}{person.requiresAccess ? ' · Requires accessible seating' : ''}
          {person.prefersHeat ? ' · Prefers heat' : ''}</li>)}</ul>
        <button className="primary" disabled={csv.issues.length > 0 || !csv.guests.length}
          onClick={() => applyCsv(csv.guests)}>Apply import to draft</button>
      </div>}
    </section>
    <div className="split">
      <section className="panel"><h2>Guest list</h2>
        <form className="inline-form" onSubmit={event => {
          event.preventDefault()
          if (!name.trim()) return
          const guestId = crypto.randomUUID()
          edit({guests: [...draft.guests, {guestId, name: name.trim(), status: 'active', prefersHeat: false, requiresAccess: false}]})
          setSelected(guestId)
          setName('')
        }}>
          <label>New guest name<input required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></label>
          <button disabled={draft.guests.length >= 500 || active.length >= 400}>Add guest</button>
        </form>
        <label>Search guests<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <ul className="select-list">{filtered.map(person => <li key={person.guestId}>
          <button aria-pressed={selected === person.guestId} onClick={() => setSelected(person.guestId)}>
            {person.name} <small>{person.status === 'canceled' ? 'Cancelled' : groupName(person.groupId) || ''}</small>
          </button></li>)}</ul>
        {!filtered.length && <p className="muted">No matching guests.</p>}
      </section>
      <section className="panel"><h2>Guest details</h2>
        {guest ? <div className="fields">
          <small>Guest ID <code>{guest.guestId}</code></small>
          <label>Guest name<input required maxLength={80} value={guest.name} onChange={event => setGuest({name: event.target.value})} /></label>
          <label>Guest status<select value={guest.status} onChange={event => setGuest({status: event.target.value as Guest['status']})}>
            <option value="active">Active</option><option value="canceled">Cancelled</option></select></label>
          <label className="check"><input type="checkbox" checked={guest.requiresAccess} onChange={event => setGuest({requiresAccess: event.target.checked})} />Requires accessible seating</label>
          <label className="check"><input type="checkbox" checked={guest.prefersHeat} onChange={event => setGuest({prefersHeat: event.target.checked})} />Prefers heat</label>
          <label>Preferred zone<select value={guest.preferredZoneId || ''} onChange={event => setGuest({preferredZoneId: event.target.value || null})}>
            <option value="">No preference</option>{draft.zones.map(zone => <option key={zone.zoneId} value={zone.zoneId}>{zone.label}</option>)}</select></label>
          <label>Affinity group<select value={guest.groupId || ''} onChange={event => {
            if (event.target.value !== 'new') {setGuest({groupId: event.target.value || null}); return}
            setGuest({groupId: crypto.randomUUID()})
          }}>
            <option value="">No group</option>{groupIds.map(group => <option key={group} value={group}>{groupName(group)}</option>)}
            <option value="new">Create group…</option>
          </select></label>
        </div> : <p className="muted">Select a guest to edit preferences or accessibility.</p>}
      </section>
    </div>
    <div className="split">
      <section className="panel"><h2>Mandatory separation</h2>
        <div className="fields"><label>First guest<select value={first} onChange={event => setFirst(event.target.value)}>
          <option value="">Select guest</option>{active.map(person => <option key={person.guestId} value={person.guestId}>{person.name}</option>)}</select></label>
          <label>Second guest<select value={second} onChange={event => setSecond(event.target.value)}>
            <option value="">Select guest</option>{active.filter(person => person.guestId !== first).map(person =>
              <option key={person.guestId} value={person.guestId}>{person.name}</option>)}</select></label>
          <button disabled={!first || !second || first === second || duplicatePair || draft.separations.length >= 400}
            onClick={() => {edit({separations: [...draft.separations, [first, second]]}); setSecond('')}}>Separate guests</button>
        </div>
        <ul className="rule-list">{draft.separations.map(([left, right], i) => <li key={left + right}>
          <span>{guestName(left)} and {guestName(right)}</span>
          <button aria-label={'Remove separation for ' + guestName(left) + ' and ' + guestName(right)}
            onClick={() => edit({separations: draft.separations.filter((_, index) => index !== i)})}>Remove</button>
        </li>)}</ul>
      </section>
      <section className="panel"><h2>Locked assignments</h2>
        <div className="fields"><label>Guest to lock<select value={locked} onChange={event => setLocked(event.target.value)}>
          <option value="">Select guest</option>{active.map(person => <option key={person.guestId} value={person.guestId}>{person.name}</option>)}</select></label>
          <label>Locked table<select value={table} onChange={event => setTable(event.target.value)}>
            <option value="">Select table</option>{draft.tables.filter(value => value.enabled).map(value =>
              <option key={value.tableId} value={value.tableId}>{value.label}</option>)}</select></label>
          <button disabled={!locked || !table} onClick={() =>
            edit({locks: [...draft.locks.filter(lock => lock.guestId !== locked), {guestId: locked, tableId: table}]})}>Set lock</button>
        </div>
        <ul className="rule-list">{draft.locks.map(lock => <li key={lock.guestId}>
          <span>{guestName(lock.guestId)} · {draft.tables.find(value => value.tableId === lock.tableId)?.label}</span>
          <button aria-label={'Remove lock for ' + guestName(lock.guestId)}
            onClick={() => edit({locks: draft.locks.filter(existing => existing.guestId !== lock.guestId)})}>Remove</button>
        </li>)}</ul>
      </section>
    </div>
  </>
}

export function VenueEditor({draft, edit}: Editor) {
  const [zoneName, setZoneName] = useState('')
  const [name, setName] = useState('')
  const [selected, setSelected] = useState('')
  const index = draft.tables.findIndex(table => table.tableId === selected)
  const table = draft.tables[index]
  const setTable = (change: Partial<Table>) => edit({tables: replace(draft.tables, index, {...table, ...change})})
  return <>
    <section className="panel">
      <h2>Venue zones</h2>
      <form className="inline-form" onSubmit={event => {
        event.preventDefault()
        if (zoneName.trim()) edit({zones: [...draft.zones, {zoneId: crypto.randomUUID(), label: zoneName.trim()}]})
        setZoneName('')
      }}>
        <label>New zone name<input maxLength={80} required value={zoneName} onChange={event => setZoneName(event.target.value)} /></label>
        <button disabled={draft.zones.length >= 12}>Add zone</button>
      </form>
      <div className="zone-list">{draft.zones.map((zone, i) => <label key={zone.zoneId}>Zone {i + 1} name
        <input required maxLength={80} value={zone.label} onChange={event =>
          edit({zones: replace(draft.zones, i, {...zone, label: event.target.value})})} /></label>)}</div>
    </section>
    <div className="split"><section className="panel"><h2>Venue tables</h2>
      {!draft.zones.length && <p className="muted">Add a zone before adding tables.</p>}
      <form className="inline-form" onSubmit={event => {
        event.preventDefault()
        if (!name.trim() || !draft.zones[0]) return
        const tableId = crypto.randomUUID()
        const position = draft.tables.length
        edit({tables: [...draft.tables, {tableId, label: name.trim(), capacity: 8, zoneId: draft.zones[0].zoneId,
          enabled: true, heated: false, accessible: false, gridX: position % 5, gridY: Math.floor(position / 5)}]})
        setSelected(tableId)
        setName('')
      }}>
        <label>New table name<input maxLength={80} required value={name} onChange={event => setName(event.target.value)} /></label>
        <button disabled={!draft.zones.length || draft.tables.length >= 40}>Add table</button>
      </form>
      <ul className="select-list">{draft.tables.map(value => <li key={value.tableId}>
        <button aria-pressed={selected === value.tableId} onClick={() => setSelected(value.tableId)}>
          {value.label}<small>{value.enabled ? value.capacity + ' seats' : 'Closed'}</small></button>
      </li>)}</ul>
    </section><section className="panel"><h2>Table details</h2>
      {table ? <div className="fields">
        <label>Table name<input maxLength={80} value={table.label} onChange={event => setTable({label: event.target.value})} /></label>
        <label>Capacity<input type="number" min={1} max={20} value={table.capacity}
          onChange={event => setTable({capacity: Number(event.target.value)})} /></label>
        <label>Table zone<select value={table.zoneId} onChange={event => setTable({zoneId: event.target.value})}>
          {draft.zones.map(zone => <option key={zone.zoneId} value={zone.zoneId}>{zone.label}</option>)}</select></label>
        <div className="coordinates">
          <label>Grid column<input type="number" value={table.gridX} onChange={event => setTable({gridX: Number(event.target.value)})} /></label>
          <label>Grid row<input type="number" value={table.gridY} onChange={event => setTable({gridY: Number(event.target.value)})} /></label>
        </div>
        <label className="check"><input type="checkbox" checked={table.heated} onChange={event => setTable({heated: event.target.checked})} />Heated table</label>
        <label className="check"><input type="checkbox" checked={table.accessible} onChange={event => setTable({accessible: event.target.checked})} />Accessible table</label>
        <label className="check"><input type="checkbox" checked={table.enabled} onChange={event => setTable({enabled: event.target.checked})} />Table open</label>
      </div> : <p className="muted">Select a table to edit capacity, heat, accessibility or position.</p>}
    </section></div>
  </>
}
