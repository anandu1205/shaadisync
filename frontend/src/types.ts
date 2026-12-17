export type Guest = {
  guestId: string
  name: string
  status: 'active' | 'canceled'
  groupId?: string | null
  prefersHeat: boolean
  requiresAccess: boolean
  preferredZoneId?: string | null
}

export type Zone = {zoneId: string; label: string}
export type Table = {
  tableId: string; label: string; capacity: number; zoneId: string
  enabled: boolean; heated: boolean; accessible: boolean; gridX: number; gridY: number
}
export type Inputs = {
  guests: Guest[]; tables: Table[]; zones: Zone[]
  separations: [string, string][]; locks: {guestId: string; tableId: string}[]
}
export type Draft = Inputs & {inputRevision: number; acceptedPlanVersion: number | null}
export type Wedding = {weddingId: string; name: string}
export type Assignment = {guestId: string; tableId: string}
export type Comparison = {
  relocationCount: number
  moved: {guestId: string; fromTableId: string; toTableId: string}[]
  added: Assignment[]
  cancelled: Assignment[]
}
export type Result = {
  status: string; solverStatus: string | null; source: string | null
  assignments: Assignment[] | null
  proof: {optimalityProven: boolean; relocationProven?: boolean} | null
  preference: {missedHeat: number; familyFragments: number; missedZones: number; total: number} | null
  comparison?: Comparison | null
  diagnostic?: string | null
  bestBound?: number | null; relocationLowerBound?: number | null
}
export type Run = {
  runId: string; mode: 'initial' | 'replan'; state: string
  inputRevision: number; basePlanVersion: number | null; result?: Result | null
}
export type History = {planVersion: number; inputRevision: number; runId: string}
export type Plan = Result & History & {inputSnapshot: Inputs}
export type CsvPreview = {guests: Guest[]; issues: {row: number; message: string; column: string}[]}
