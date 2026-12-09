/*
 * Who is signed in. Staff sign in with email and password; the API returns a token (12 hours)
 * that every request then carries. "Keep me signed in" stores it in this browser (localStorage);
 * otherwise it lasts until the tab is closed (sessionStorage).
 *
 * On AWS, Amazon Cognito would issue the token (with MFA); the screens stay the same.
 * Citizens never sign in: the citizen app, open data and live simulation are public.
 */
import { reactive } from 'vue'

export type StaffRole = 'ama' | 'nadmo' | 'collector' | 'admin'

export interface Me {
  id: string
  name: string
  email: string
  role: StaffRole
  zoneId: string | null
  phone: string | null
  jobTitle: string | null
  language: 'en' | 'tw' | 'ga'
  mfa: boolean
  status: string
  lastActiveAt: string | null
  passwordChangedAt: string | null
  demoAccount: boolean
  /** Shared demo accounts keep the password demo1234 on the public demo server. */
  passwordLocked: boolean
}

const KEY = 'sca-session'

export const session = reactive({
  token: null as string | null,
  user: null as Me | null,
  remember: false,
  /** Set when the server signs this browser out (password changed elsewhere, suspended…). */
  notice: null as string | null,
})

/* ---------- storage (wrapped: storage can be blocked) ---------- */
function load() {
  for (const [store, remember] of [[localStorage, true], [sessionStorage, false]] as const) {
    try {
      const raw = store.getItem(KEY)
      if (!raw) continue
      const v = JSON.parse(raw) as { token: string; user: Me }
      session.token = v.token
      session.user = v.user
      session.remember = remember
      return
    } catch {
      /* ignore */
    }
  }
}
function save() {
  try {
    localStorage.removeItem(KEY)
    sessionStorage.removeItem(KEY)
    if (session.token && session.user) {
      ;(session.remember ? localStorage : sessionStorage).setItem(KEY, JSON.stringify({ token: session.token, user: session.user }))
    }
  } catch {
    /* the session lasts for this page only */
  }
}
load()

/* ---------- requests (no role logic here: these are the account routes) ---------- */
export class AuthError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function call<T>(method: string, path: string, body?: unknown, auth = false): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth && session.token) headers.Authorization = `Bearer ${session.token}`
  let res: Response
  try {
    res = await fetch(`/api/v1${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new AuthError(0, 'offline', "Can't reach the server. Check your connection and try again.")
  }
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const e = data?.error
    if (auth && res.status === 401) expire(e?.message)
    throw new AuthError(res.status, e?.code ?? 'server_error', e?.message ?? `The server answered ${res.status}.`)
  }
  return data as T
}

/** The token stopped working (password changed elsewhere, account suspended, expired). */
export function expire(message?: string) {
  if (!session.token) return
  session.notice = message ?? 'Your session has ended. Sign in again.'
  session.token = null
  session.user = null
  save()
}

/* ---------- actions ---------- */
export async function signIn(email: string, password: string, remember: boolean): Promise<Me> {
  const r = await call<{ token: string; user: Me }>('POST', '/auth/login', { email: email.trim(), password })
  session.token = r.token
  session.user = r.user
  session.remember = remember
  session.notice = null
  save()
  return r.user
}

export function signOut(message?: string) {
  session.token = null
  session.user = null
  session.notice = message ?? null
  save()
}

export async function refreshMe() {
  if (!session.token) return
  try {
    session.user = await call<Me>('GET', '/me', undefined, true)
    save()
  } catch {
    /* expire() already handled a 401; keep the cached profile if offline */
  }
}

export async function updateProfile(changes: Partial<Pick<Me, 'name' | 'phone' | 'jobTitle' | 'language'>>) {
  session.user = await call<Me>('PATCH', '/me', changes, true)
  save()
}

/** Changing the password signs out every other session; this one gets a fresh token. */
export async function changePassword(currentPassword: string, newPassword: string) {
  const r = await call<{ token: string; user: Me }>('POST', '/me/password', { currentPassword, newPassword }, true)
  session.token = r.token
  session.user = r.user
  save()
}

export const requestReset = (email: string) => call<{ message: string }>('POST', '/auth/forgot', { email: email.trim() })
export const checkResetToken = (token: string) =>
  call<{ purpose: 'reset' | 'invite'; email: string; name: string; expiresAt: string }>('GET', `/auth/reset/${encodeURIComponent(token)}`)
export const resetPassword = (token: string, newPassword: string) =>
  call<{ ok: true; email: string }>('POST', '/auth/reset', { token, newPassword })

/* ---------- where each role starts ---------- */
export const HOME: Record<StaffRole, string> = { ama: '#/', nadmo: '#/nadmo', collector: '#/collector', admin: '#/admin' }

export const ROLE_NAME: Record<StaffRole, string> = {
  ama: 'AMA officer',
  nadmo: 'NADMO officer',
  collector: 'Waste collector',
  admin: 'System admin',
}

export const ZONE_NAME: Record<string, string> = { 'east-legon': 'East Legon', makola: 'Makola Market' }

export const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || '?'

/** Shared demo accounts (seeded in backend/sca_backend/db.py). Password: demo1234. */
export const DEMO_ACCOUNTS: { email: string; role: StaffRole; label: string; detail: string }[] = [
  { email: 'ama1@demo.sca', role: 'ama', label: 'AMA officer', detail: 'Dashboard, alerts and approvals' },
  { email: 'nadmo1@demo.sca', role: 'nadmo', label: 'NADMO officer', detail: 'Flood alerts only' },
  { email: 'makola1@demo.sca', role: 'collector', label: 'Waste collector', detail: 'Makola route (phone app)' },
  { email: 'admin@demo.sca', role: 'admin', label: 'System admin', detail: 'Users, sensors, access' },
]
export const DEMO_PASSWORD = 'demo1234'

/* ---------- password guidance (same rules as the server: NIST SP 800-63B) ---------- */
const COMMON = new Set([
  'password', 'password1', 'password123', '12345678', '123456789', '1234567890', 'qwerty123', 'qwertyuiop',
  '11111111', '00000000', 'abc12345', 'iloveyou', 'letmein1', 'welcome1', 'admin123', 'football', 'sunshine',
  'princess', 'monkey123', 'passw0rd', 'accra123', 'ghana123', 'demo1234', 'changeme',
])

/** 0 = not allowed, 1 = weak, 2 = fair, 3 = good, 4 = strong. Length matters most. */
export function passwordStrength(pw: string, email = ''): { score: 0 | 1 | 2 | 3 | 4; hint: string } {
  if (!pw) return { score: 0, hint: 'At least 8 characters. A short phrase of 3–4 words is strong and easy to remember.' }
  const low = pw.toLowerCase()
  if (pw.length < 8) return { score: 0, hint: `${8 - pw.length} more character${pw.length === 7 ? '' : 's'} needed.` }
  if (COMMON.has(low) || new Set(low).size <= 2) return { score: 0, hint: 'Too common or easy to guess.' }
  const local = email.split('@')[0]?.toLowerCase() ?? ''
  if (local.length >= 4 && low.includes(local)) return { score: 0, hint: "Don't use your email in your password." }
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^a-zA-Z0-9]/].filter((r) => r.test(pw)).length
  if (pw.length >= 15 || (pw.length >= 12 && kinds >= 3)) return { score: 4, hint: 'Hard to guess.' }
  if (pw.length >= 12 || (pw.length >= 10 && kinds >= 3)) return { score: 3, hint: 'Longer is even better.' }
  if (pw.length >= 10 || kinds >= 3) return { score: 2, hint: 'Add a few more words or characters.' }
  return { score: 1, hint: 'A longer phrase is much harder to guess.' }
}
