/*
 * Approval workflow state (design brief §8), shared by the dashboard and the review screen.
 *
 * Live mode: every action (open, approve, reject, second approval, acknowledge) is sent to
 * the backend, which enforces the rules and writes the audit log; the screen shows the
 * server's state. Offline mode: the same steps run in the browser only (reset on reload).
 */
import { reactive } from 'vue'
import type { Review, Severity, Suggestion } from '../types'
import { audienceFor, draftMessage } from '../data/messages'
import { api, backend, onRefresh, refreshNow, type ApiSuggestion } from '../data/backend'

const OFFICER = 'AMA Officer'
const SECOND_OFFICER = 'AMA Officer 2 (simulated)'
export const ESCALATE_AFTER_MIN = 10

const reviews = reactive<Record<string, Review>>({})

const clock = (minutesAgo = 0) =>
  new Date(Date.now() - minutesAgo * 60_000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })

function log(r: Review, who: string, action: string, detail?: string) {
  r.log.push({ time: clock(), who, action, detail })
}

/** Returns the review for a suggestion, creating it the first time. */
export function reviewFor(s: Suggestion): Review {
  if (!reviews[s.id] && s.api) {
    reviews[s.id] = fromApi(s.api)
  }
  if (!reviews[s.id]) {
    const text = draftMessage(s)
    reviews[s.id] = {
      id: s.id,
      title: s.title,
      kind: s.kind,
      zoneId: s.zoneId,
      state: 'suggested',
      severity: s.severity,
      messages: { en: text, tw: '', ga: '' },
      originalMessage: text,
      scope: 'zone',
      channels: { sms: true, app: true },
      // NADMO is copied on flood alerts by default.
      copyNadmo: s.kind === 'flood',
      // Brief §8.1: an "act now" suggestion not decided within 10 minutes escalates.
      expiresAt: s.severity === 'danger' ? Date.now() + (ESCALATE_AFTER_MIN - s.createdMinAgo) * 60_000 : undefined,
      log: [{ time: clock(s.createdMinAgo), who: 'System', action: 'Suggested', detail: `${s.source}: ${s.evidence}` }],
    }
  }
  return reviews[s.id]
}

/* ---------- Live mode: the server is the source of truth ---------- */

const hhmm = (iso?: string | null) => (iso ? iso.slice(11, 16) : '')

function fromApi(a: ApiSuggestion): Review {
  const dec = (a.review.decision ?? {}) as Record<string, any>
  return {
    id: a.id,
    title: a.title,
    kind: a.kind,
    zoneId: a.zoneId as Review['zoneId'],
    state: a.review.state as Review['state'],
    severity: a.severity,
    messages: { en: a.draft.en, tw: a.draft.tw, ga: a.draft.ga, ...(dec.messages ?? {}) },
    originalMessage: a.draft.en,
    scope: dec.scope ?? 'zone',
    channels: dec.channels ?? { sms: a.audience.isPublic, app: true },
    copyNadmo: dec.copyNadmo ?? a.kind === 'flood',
    expiresAt: a.expiresAt ? Date.parse(a.expiresAt) : undefined,
    sentAt: a.review.state === 'sent' ? hhmm(a.review.decidedAt) : undefined,
    rejectReason: dec.reason,
    log: [{ time: hhmm(a.createdAt), who: 'System', action: 'Suggested', detail: `${a.source}: ${a.evidence}` }],
  }
}

// After every refresh: create reviews for new suggestions, and take the server's state for the rest.
onRefresh(() => {
  for (const a of backend.suggestions) {
    const r = reviews[a.id]
    if (!r) {
      reviews[a.id] = fromApi(a)
      continue
    }
    if (r.state !== a.review.state && !busy.has(a.id)) {
      r.state = a.review.state as Review['state']
      if (a.review.state === 'sent') r.sentAt = hhmm(a.review.decidedAt)
    }
    r.severity = r.state === 'suggested' ? a.severity : r.severity
    r.expiresAt = a.expiresAt ? Date.parse(a.expiresAt) : undefined
  }
})
const busy = new Set<string>()

const WHO: Record<string, string> = { 'U-01': 'AMA Officer 1', 'U-02': 'AMA Officer 2', 'U-03': 'NADMO Officer 1', system: 'System' }

/** Load the server's audit log for a review (who did what, when). */
export async function loadAudit(r: Review) {
  if (!backend.ready) return
  try {
    const a = await api<ApiSuggestion>(`/suggestions/${r.id}`, { role: 'ama' })
    r.log = (a.audit ?? []).map((e) => ({
      time: hhmm(e.at),
      who: WHO[e.who] ?? e.who,
      action: e.action.charAt(0).toUpperCase() + e.action.slice(1),
      detail: Object.entries(e.detail ?? {}).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ') || undefined,
    }))
  } catch {
    /* keep the local log */
  }
}

async function act(r: Review, body: Record<string, unknown>, role: 'ama' | 'ama2' = 'ama') {
  busy.add(r.id)
  try {
    const res = await api<{ state: string; delivery?: { total: number; delivered: number; failed: number } }>(
      `/suggestions/${r.id}/actions`, { role, method: 'POST', body })
    r.state = res.state as Review['state']
    if (res.delivery) r.delivery = res.delivery
    if (res.state === 'sent') r.sentAt = backend.now ? backend.now.toISOString().slice(11, 16) : clock()
    r.error = undefined
  } catch (e) {
    r.error = e instanceof Error ? e.message : String(e)
  } finally {
    busy.delete(r.id)
    await loadAudit(r)
    refreshNow()
  }
}

/** Every review so far (used by the NADMO view and the phone apps). */
export const allReviews = () => Object.values(reviews)

/** Does a sent alert reach this zone? (Its own zone, or "all pilot zones".) */
export const reaches = (r: Review, zoneId: string) => r.scope === 'all' || r.zoneId === zoneId

/** Flood alerts NADMO may see: ones copied to NADMO when sent, and escalated ones. */
export const nadmoAlerts = () =>
  allReviews().filter((r) => r.kind === 'flood' && ((r.state === 'sent' && r.copyNadmo) || r.state === 'expired'))

export function acknowledge(r: Review) {
  if (r.acknowledgedAt) return
  if (backend.ready) {
    void (async () => {
      const alerts = await api<{ id: string; suggestionId: string; acknowledgedAt: string | null }[]>('/alerts', { role: 'nadmo' })
      const a = alerts.find((x) => x.suggestionId === r.id)
      if (!a) return
      const res = await api<{ acknowledgedAt: string }>(`/alerts/${a.id}/acknowledge`, { role: 'nadmo', method: 'POST' })
      r.acknowledgedAt = res.acknowledgedAt.slice(11, 16)
    })()
    return
  }
  r.acknowledgedAt = clock()
  log(r, 'NADMO Officer', 'Acknowledged', 'NADMO has seen this alert')
}

export function isDecided(id: string): boolean {
  const st = reviews[id]?.state
  return st === 'sent' || st === 'rejected'
}

export function stateOf(id: string) {
  return reviews[id]?.state ?? 'suggested'
}

export function openReview(s: Suggestion) {
  const r = reviewFor(s)
  if (backend.ready) {
    if (r.state === 'suggested') void act(r, { action: 'open' })
    else void loadAudit(r)
    return
  }
  if (r.state === 'suggested') {
    r.state = 'in-review'
    log(r, OFFICER, 'Opened for review')
  }
}

export function startEdit(r: Review) {
  if (r.state === 'in-review') {
    r.state = 'edited'
    log(r, OFFICER, 'Started editing')
  }
}

export function setSeverity(r: Review, sev: Severity) {
  if (r.severity !== sev) {
    log(r, OFFICER, 'Changed severity', `${r.severity} → ${sev}`)
    r.severity = sev
  }
}

export function setScope(r: Review, scope: 'zone' | 'all') {
  if (r.scope !== scope) {
    log(r, OFFICER, 'Changed area', scope === 'all' ? 'All pilot zones (needs a second officer)' : 'This zone only')
    r.scope = scope
  }
}

export function reject(r: Review, reason: string) {
  if (backend.ready) {
    r.rejectReason = reason
    void act(r, { action: 'reject', reason })
    return
  }
  r.state = 'rejected'
  r.rejectReason = reason
  log(r, OFFICER, 'Rejected', `${reason}. Sent to the ML team as feedback.`)
}

/** Officer approves. Alerts for more than one zone need a second officer. */
export function approve(r: Review, s: Suggestion) {
  if (backend.ready) {
    void act(r, {
      action: 'approve', messages: r.messages, severity: r.severity, scope: r.scope,
      channels: r.channels, copyNadmo: r.copyNadmo,
    })
    return
  }
  if (r.messages.en !== r.originalMessage) {
    log(r, OFFICER, 'Edited message', `Before: "${r.originalMessage}" · After: "${r.messages.en}"`)
  }
  if (r.scope === 'all') {
    r.state = 'waiting-second'
    log(r, OFFICER, 'Approved (1 of 2)', 'Alert covers more than one zone')
    return
  }
  log(r, OFFICER, 'Approved')
  send(r, s)
}

export function secondApprove(r: Review, s: Suggestion) {
  if (backend.ready) {
    // DEMO: the second approval is made with the second officer's demo login.
    void act(r, { action: 'approve', messages: r.messages, severity: r.severity, scope: r.scope, channels: r.channels, copyNadmo: r.copyNadmo }, 'ama2')
    return
  }
  log(r, SECOND_OFFICER, 'Approved (2 of 2)')
  send(r, s)
}

export function markExpired(r: Review) {
  if (backend.ready) return // the server escalates (and tells NADMO); the next refresh shows it
  if (r.state === 'suggested' || r.state === 'in-review' || r.state === 'edited') {
    r.state = 'expired'
    log(r, 'System', 'Escalated', 'Not reviewed within 10 minutes. Sent to a second officer and to NADMO.')
  }
}

/** SIMULATED delivery: counts rise over a few seconds. Real SMS is wired up in week 3. */
function send(r: Review, s: Suggestion) {
  const total = audienceFor(s, r.scope).count
  const channels = [r.channels.sms && 'SMS', r.channels.app && 'app'].filter(Boolean).join(' + ')
  r.state = 'sent'
  r.sentAt = clock()
  r.delivery = { total, delivered: 0, failed: 0 }
  log(r, 'System', 'Sent', `${total.toLocaleString()} recipients by ${channels}${r.copyNadmo ? ' · NADMO copied' : ''}`)

  const failTarget = Math.round(total * 0.015)
  const timer = window.setInterval(() => {
    const d = r.delivery!
    const step = Math.ceil(total / 12)
    d.delivered = Math.min(total - failTarget, d.delivered + step)
    d.failed = Math.min(failTarget, d.failed + Math.ceil(failTarget / 8))
    if (d.delivered + d.failed >= total) {
      window.clearInterval(timer)
      log(r, 'System', 'Delivery report', `${d.delivered.toLocaleString()} delivered · ${d.failed} failed (simulated)`)
    }
  }, 350)
}
