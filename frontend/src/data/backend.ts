/*
 * Connection to the platform's API (FastAPI, /api/v1). Every screen reads from here.
 *
 * RECONSTRUCTED (December 2026): the original file was never committed, because the old
 * .gitignore rule `data/` also matched frontend/src/data/. This version was rebuilt from
 * how the rest of the app uses it, the API routes in backend/sca_backend/api and the
 * recorded API answers in ../snapshot/api.json. Review it against the original if it turns up.
 *
 * Three modes:
 *   - Live: the API answers. The dashboard data and the AI suggestions are fetched every few
 *     seconds, and every store registered with onRefresh() runs after each sync.
 *   - Offline: the API does not answer. backend.ready stays false and the screens use the
 *     built-in storm-day data in mock.ts.
 *   - Snapshot (VITE_SNAPSHOT=1 build): the API answers recorded from a real run are played back
 *     from ../snapshot/api.json. Clicks work in the browser only and are not sent anywhere.
 */
import { reactive } from 'vue'
import type { Severity, SuggestionKind } from '../types'
import type { Audience } from './messages'
import { expire, session } from '../stores/session'
import { playAlarm } from '../lib/alarm'

/** True in the recorded-demo build (README: VITE_SNAPSHOT=1 npx vite build ...). */
export const SNAPSHOT = import.meta.env.VITE_SNAPSHOT === '1'

const BASE = '/api/v1'
/** How often live data is fetched. */
const REFRESH_MS = 4_000
/** How long to wait before trying again while the API is not reachable. */
const RETRY_MS = 10_000

/* ---------- Shapes returned by the API (docs/data-contract.md) ---------- */

export interface ApiSensor {
  sensorId: string
  type: 'drain' | 'bin' | 'air' | 'rain'
  zoneId: string
  place: string
  lat: number
  lng: number
  battery: number | null
  lastSeenAt: string | null
  health: string
  inMaintenance: boolean
  latest: { ts: string; value: number | null; unit: string; status: string } | null
  /** Last reading in each hour of the day (index = UTC hour). */
  hourly: (number | null)[]
}

export interface ApiFloodRisk {
  zoneId: string
  at?: string
  score: number
  horizonHours?: number
  confidence?: number
  topFactors?: string[]
  status?: string
  modelVersion?: string
}

export interface ApiAuditEntry {
  at: string
  subject?: string
  who: string
  role?: string
  action: string
  detail: Record<string, unknown> | null
}

export interface ApiSuggestion {
  id: string
  kind: SuggestionKind
  zoneId: string
  title: string
  severity: Severity
  trigger: { sensorId: string; value: number; limit: number; unit: string }
  evidence: string
  confidence: number | null
  topFactors: string[] | null
  source: string
  createdAt: string
  expiresAt: string | null
  draft: { en: string; tw: string; ga: string }
  audience: Audience
  plan: {
    route: string[]
    km: number
    minutes: number
    etaMinutes?: number[]
    skipped?: string[]
    dueAt?: string
    rainExpected?: boolean
  } | null
  review: {
    state: string
    lockedBy: string | null
    firstApprover: string | null
    decision: Record<string, unknown> | null
    decidedAt: string | null
  }
  /** Only on GET /suggestions/{id}. */
  audit?: ApiAuditEntry[]
}

interface DashboardDay {
  now: string
  simulated: boolean
  date: string
  sensors: ApiSensor[]
  rain: Record<string, (number | null)[]>
  flood: Record<string, (number | null)[]>
  floodNow: Record<string, ApiFloodRisk>
}

/* ---------- Shared state ---------- */

export const backend = reactive({
  /** True once the API (or the snapshot) has answered at least once. */
  ready: false,
  /** The platform's clock at the last sync (the simulator's clock in the demo). */
  now: null as Date | null,
  simulated: false,
  /** Browser time (ms) of the last successful sync. */
  lastSync: Date.now(),
  sensors: [] as ApiSensor[],
  rain: {} as Record<string, (number | null)[]>,
  flood: {} as Record<string, (number | null)[]>,
  floodNow: {} as Record<string, ApiFloodRisk>,
  suggestions: [] as ApiSuggestion[],
  /** The last error, for debugging (not shown on screen). */
  error: null as string | null,
})

/** Live mode: actions are sent to the server. False when offline and in the recorded snapshot. */
export const online = () => backend.ready && !SNAPSHOT

/** The platform's current hour (0-23, UTC = Accra time), or null before the first sync. */
export const platformHour = (): number | null => (backend.now ? backend.now.getUTCHours() : null)

export const sensorById = (id: string): ApiSensor | undefined => backend.sensors.find((s) => s.sensorId === id)

/* ---------- Refresh listeners ---------- */

type Listener = () => void | Promise<void>
const listeners: Listener[] = []

/** Run `fn` after every sync with the API. */
export function onRefresh(fn: Listener) {
  listeners.push(fn)
}

function notify() {
  for (const fn of listeners) {
    try {
      const r = fn()
      if (r && typeof (r as Promise<void>).catch === 'function') (r as Promise<void>).catch(() => {})
    } catch {
      /* one broken listener must not stop the others */
    }
  }
}

/* ---------- Citizen device id (no name or phone number, Act 843) ---------- */

let device: string | null = null

/** A random id for this phone/browser. The server stores only a hash of it. */
export function deviceId(): string {
  if (device) return device
  try {
    device = localStorage.getItem('sca-device-id')
  } catch {
    /* storage blocked */
  }
  if (!device) {
    device = typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `dev-${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`
    try {
      localStorage.setItem('sca-device-id', device)
    } catch {
      /* keep it for this visit only */
    }
  }
  return device
}

/* ---------- Which token a request carries ----------
 * Signed in: the person's own token (stores/session.ts), so the API applies their role and zone.
 * DEMO ONLY, two exceptions use the shared demo accounts (backend/sca_backend/db.py, demo1234):
 *   - 'ama2': the second officer's approval on the review screen (two-person rule demo)
 *   - public screens (citizen phone app, live simulation) when nobody is signed in read the same
 *     data feed through the demo AMA account; a real citizen app would use the public
 *     /zones/{id}/status endpoint instead.
 * A request for a role the signed-in person does not have is refused here (the API would refuse it too).
 */
export type ApiRole = 'ama' | 'ama2' | 'nadmo' | 'collector' | 'admin'

const DEMO_EMAIL: Record<ApiRole, string> = {
  ama: 'ama1@demo.sca',
  ama2: 'ama2@demo.sca',
  nadmo: 'nadmo1@demo.sca',
  collector: 'makola1@demo.sca', // the collector demo account covers Makola
  admin: 'admin@demo.sca',
}
const DEMO_PASSWORD = 'demo1234'

const tokens: Partial<Record<ApiRole, Promise<string>>> = {}

function token(role: ApiRole): Promise<string> {
  if (!tokens[role]) {
    tokens[role] = request<{ token: string }>('POST', '/auth/login', { email: DEMO_EMAIL[role], password: DEMO_PASSWORD })
      .then((r) => r.token)
      .catch((e) => {
        delete tokens[role] // try again next time
        throw e
      })
  }
  return tokens[role]!
}

/* ---------- Requests ---------- */

export interface ApiOptions {
  /** Staff role to call as (signs in with that role's demo account). Leave out for public routes. */
  role?: ApiRole
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'
  body?: unknown
  /** Citizen routes: sent as X-Device-Id. */
  device?: string
}

class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function request<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
  const h: Record<string, string> = { Accept: 'application/json', ...headers }
  if (body !== undefined) h['Content-Type'] = 'application/json'
  const res = await fetch(BASE + path, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    /* not JSON (e.g. the dev server's error page) */
  }
  if (!res.ok) {
    const err = data?.error
    throw new ApiError(res.status, err?.code ?? 'server_error', err?.message ?? `The server answered ${res.status}.`)
  }
  return data as T
}

/* Snapshot: recorded GET answers, keyed by path (e.g. "/dashboard/day"). Loaded only in that build. */
const recordings = import.meta.glob('../snapshot/api.json', { import: 'default' })
let recorded: Record<string, unknown> | null = null

async function loadRecording(): Promise<Record<string, unknown>> {
  if (!recorded) recorded = ((await recordings['../snapshot/api.json']?.()) ?? {}) as Record<string, unknown>
  return recorded
}

/** Call the API. Throws an Error with the server's message when the call fails. */
export async function api<T = unknown>(path: string, opts: ApiOptions = {}): Promise<T> {
  const method = opts.method ?? 'GET'
  if (SNAPSHOT) {
    const rec = await loadRecording()
    if (method !== 'GET' || !(path in rec)) throw new ApiError(0, 'snapshot', 'Not available in the recorded demo.')
    return structuredClone(rec[path]) as T
  }
  const headers: Record<string, string> = {}
  if (opts.device) headers['X-Device-Id'] = opts.device
  const own = !!opts.role && opts.role !== 'ama2' && !!session.token
  if (own && session.user?.role !== opts.role) {
    throw new ApiError(403, 'forbidden', `Signed in as ${session.user?.role}, not ${opts.role}.`)
  }
  if (own) headers.Authorization = `Bearer ${session.token}`
  else if (opts.role) headers.Authorization = `Bearer ${await token(opts.role)}`
  try {
    return await request<T>(method, path, opts.body, headers)
  } catch (e) {
    if (opts.role && e instanceof ApiError && e.status === 401) {
      // The person's own token stopped working (password changed elsewhere, suspended): sign out.
      if (own) {
        expire(e.message)
        throw e
      }
      // A demo token from before an API restart (new secret) is rejected: sign in again once.
      delete tokens[opts.role]
      headers.Authorization = `Bearer ${await token(opts.role)}`
      return request<T>(method, path, opts.body, headers)
    }
    throw e
  }
}

/* ---------- Sync loop ---------- */

let timer: number | undefined
let syncing: Promise<boolean> | null = null

/* Sound the alarm for a signed-in AMA officer when a new act-now suggestion arrives for review. */
const seenUrgent = new Set<string>()
let firstSync = true
function alarmOnNewUrgent(list: ApiSuggestion[], role: ApiRole) {
  const urgent = list.filter((s) => s.severity === 'danger' && s.review?.state === 'suggested')
  const fresh = urgent.filter((s) => !seenUrgent.has(s.id))
  urgent.forEach((s) => seenUrgent.add(s.id))
  if (fresh.length && session.user?.role === role && role === 'ama' && !firstSync) playAlarm()
  firstSync = false
}

async function sync(): Promise<boolean> {
  // Signed in: the person's own view (a NADMO officer gets flood data only, a collector their zone's bins).
  // Nobody signed in (public screens): the demo AMA feed, see above.
  const role = (session.user?.role ?? 'ama') as ApiRole
  try {
    const [day, suggestions] = await Promise.all([
      api<DashboardDay>('/dashboard/day', { role }),
      role === 'ama' ? api<ApiSuggestion[]>('/suggestions?status=all', { role }) : Promise.resolve([] as ApiSuggestion[]),
    ])
    backend.now = new Date(day.now)
    backend.simulated = day.simulated
    backend.sensors = day.sensors
    backend.rain = day.rain ?? {}
    backend.flood = day.flood ?? {}
    backend.floodNow = day.floodNow ?? {}
    backend.suggestions = suggestions
    alarmOnNewUrgent(suggestions, role)
    backend.lastSync = Date.now()
    backend.error = null
    backend.ready = true
    notify()
    return true
  } catch (e) {
    backend.error = e instanceof Error ? e.message : String(e)
    return false // keep the last data; the screens fall back to mock data only if we never synced
  }
}

function schedule(ms: number) {
  window.clearTimeout(timer)
  timer = window.setTimeout(tick, ms)
}

async function tick() {
  const ok = await refreshNow()
  if (!SNAPSHOT) schedule(ok ? REFRESH_MS : RETRY_MS)
}

/** Sync now (e.g. right after an officer's action) instead of waiting for the next tick. */
export function refreshNow(): Promise<boolean> {
  if (!syncing) syncing = sync().finally(() => { syncing = null })
  return syncing
}

let started = false

/** Start syncing with the API (called once by App.vue). */
export function startBackend() {
  if (started) return
  started = true
  // The snapshot loads once and stays at the recorded moment.
  void tick()
}
