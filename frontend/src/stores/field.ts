/*
 * State for the phone apps: bins a collector has emptied, and citizen reports.
 * Live mode: "emptied" and new reports go to the backend (which also tells the simulated
 * bin it was emptied). Offline mode: browser only, resets on reload.
 * Citizen reports hold no name or phone number (Act 843); the server keeps only a hash of the device ID.
 */
import { reactive } from 'vue'
import type { ZoneId } from '../types'
import { api, backend, deviceId, onRefresh } from '../data/backend'

const clock = () => new Date().toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })

/* ---------- Collector ---------- */

/** Sensor id → time it was marked as emptied. */
export const emptied = reactive<Record<string, string>>({})

export function markEmptied(sensorId: string) {
  emptied[sensorId] = backend.now ? backend.now.toISOString().slice(11, 16) : clock()
  if (backend.ready) {
    // DEMO: the collector demo account covers Makola.
    void api(`/bins/${sensorId}/emptied`, { role: 'collector', method: 'POST' }).catch(() => {})
  }
}

/** Live mode: the server's route order and today's emptied times for the collector's zone. */
export const route = reactive({ order: [] as string[], fullAt: {} as Record<string, string | null> })
onRefresh(async () => {
  try {
    const r = await api<{ stops: { sensorId: string; lastEmptiedAt: string | null; predictedFullAt: string | null }[] }>(
      '/collector/route', { role: 'collector' })
    route.order = r.stops.map((s) => s.sensorId)
    const today = backend.now?.toISOString().slice(0, 10)
    for (const s of r.stops) {
      route.fullAt[s.sensorId] = s.predictedFullAt
      if (s.lastEmptiedAt && s.lastEmptiedAt.slice(0, 10) === today && !emptied[s.sensorId]) emptied[s.sensorId] = s.lastEmptiedAt.slice(11, 16)
    }
  } catch {
    /* keep the last route */
  }
})

/* ---------- Citizen reports ---------- */

export type ReportKind = 'drain' | 'bin' | 'burning'
export type ReportStatus = 'received' | 'assigned' | 'fixed'

export interface CitizenReport {
  ref: string
  kind: ReportKind
  zoneId: ZoneId
  place: string
  note: string
  hasPhoto: boolean
  status: ReportStatus
  created: string
  /** Who the report was passed to, e.g. "Drain crew". */
  assignedTo?: string
}

export const REPORT_KINDS: { id: ReportKind; label: string; team: string }[] = [
  { id: 'drain', label: 'Blocked drain', team: 'Drain crew' },
  { id: 'bin', label: 'Overflowing bin', team: 'Waste collectors' },
  { id: 'burning', label: 'Burning waste', team: 'Environmental health officer' },
]

// Two earlier reports so the list is not empty in the demo (fake data).
export const reports = reactive<CitizenReport[]>([
  {
    ref: 'R-1038',
    kind: 'bin',
    zoneId: 'makola',
    place: 'Kinbu Rd stalls',
    note: 'Bin full since morning',
    hasPhoto: false,
    status: 'fixed',
    created: 'Yesterday',
    assignedTo: 'Waste collectors',
  },
  {
    ref: 'R-1041',
    kind: 'drain',
    zoneId: 'makola',
    place: 'Okaishie main drain',
    note: 'Plastic bottles blocking the grate',
    hasPhoto: true,
    status: 'assigned',
    created: '09:15',
    assignedTo: 'Drain crew',
  },
])

let nextRef = 1042

/** Adds a report. Live mode: sent to the server, which classifies it (NLP) and keeps its status. */
export function submitReport(r: Omit<CitizenReport, 'ref' | 'status' | 'created'>): string {
  if (backend.ready) {
    const tmp = `R-…${nextRef++}`
    reports.unshift({ ...r, ref: tmp, status: 'received', created: clock() })
    void api<{ ref: string; createdAt: string }>('/reports', {
      method: 'POST', device: deviceId(), body: { kind: r.kind, zoneId: r.zoneId, place: r.place, note: r.note },
    }).then((res) => {
      const item = reports.find((x) => x.ref === tmp)
      if (item) {
        item.ref = res.ref
        item.created = res.createdAt.slice(11, 16)
      }
    })
    return tmp
  }
  const ref = `R-${nextRef++}`
  reports.unshift({ ...r, ref, status: 'received', created: clock() })
  window.setTimeout(() => {
    const item = reports.find((x) => x.ref === ref)
    if (item && item.status === 'received') {
      item.status = 'assigned'
      item.assignedTo = REPORT_KINDS.find((k) => k.id === item.kind)?.team
    }
  }, 6000)
  return ref
}

// Live mode: keep "my reports" in step with the server (status changes made by officers).
onRefresh(async () => {
  try {
    const mine = await api<{ ref: string; kind: ReportKind; zoneId: ZoneId; place: string; note: string; status: ReportStatus; createdAt: string }[]>(
      '/reports/mine', { device: deviceId() })
    for (const m of mine) {
      const item = reports.find((x) => x.ref === m.ref)
      if (item) {
        item.status = m.status
        if (m.status !== 'received') item.assignedTo = REPORT_KINDS.find((k) => k.id === m.kind)?.team
      }
    }
  } catch {
    /* ignore */
  }
})
