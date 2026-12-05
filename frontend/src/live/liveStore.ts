/*
 * Live simulation: listens to the MQTT broker over WebSockets and keeps the
 * newest reading of every sensor, the gateways' status, the simulator clock,
 * and a feed of what is happening. Also sends the demo buttons' commands.
 *
 * This reads the IoT layer directly (the same messages the ingest service
 * receives), so it shows the sensors themselves, before any database or API.
 */
import { reactive } from 'vue'
import mqtt, { type MqttClient } from 'mqtt'
import registry from '../../../shared/registry.json'

export type LiveType = 'drain' | 'bin' | 'air' | 'rain'

export interface LiveSensor {
  id: string
  type: LiveType
  zoneId: string
  place: string
  lat: number
  lng: number
  value: number | null
  ts: string | null
  battery: number | null
  buffered: boolean
  history: number[] // last values, for the small trend lines
}

export interface GatewayState {
  id: string
  zoneId: string
  online: boolean | null
  stormMode: boolean
  backlog: number
  lastHeardTs: string | null // simulated time of the last message from this zone
  localAlarms: { sensorId: string; value: number; at: string }[]
  bufferedSeen: number // messages that arrived late, marked buffered
}

export interface FeedItem {
  id: number
  ts: string
  text: string
  kind: 'info' | 'weather' | 'network' | 'action' | 'danger' | 'watch' | 'ok'
}

export interface RawItem {
  id: number
  topic: string
  body: string
}

const BROKER_URL = (import.meta.env.VITE_MQTT_WS as string | undefined) ?? `ws://${location.hostname || 'localhost'}:9001`
const HISTORY = 40

export const live = reactive({
  url: BROKER_URL,
  connected: false,
  error: '' as string,
  clock: null as string | null,
  speed: 0,
  scenario: '' as string,
  sensors: Object.fromEntries(
    registry.sensors.map((s) => [
      s.id,
      {
        id: s.id, type: s.type as LiveType, zoneId: s.zoneId, place: s.place, lat: s.lat, lng: s.lng,
        value: null, ts: null, battery: s.battery, buffered: false, history: [],
      } satisfies LiveSensor,
    ]),
  ) as Record<string, LiveSensor>,
  gateways: Object.fromEntries(
    registry.gateways.map((g) => [
      g.id,
      { id: g.id, zoneId: g.zoneId, online: null, stormMode: false, backlog: 0, lastHeardTs: null, localAlarms: [], bufferedSeen: 0 } satisfies GatewayState,
    ]),
  ) as Record<string, GatewayState>,
  feed: [] as FeedItem[],
  raw: [] as RawItem[],
  perMinute: 0,
})

export const ZONES = registry.zones.map((z) => ({ id: z.id, name: z.name, kind: z.kind, outline: z.outline as [number, number][] }))

let client: MqttClient | undefined
let seq = 0
const arrivals: number[] = [] // wall-clock times of recent messages, for messages per minute
const alarmsSeen = new Set<string>()

function addFeed(text: string, kind: FeedItem['kind'], ts = live.clock ?? '') {
  live.feed.unshift({ id: ++seq, ts, text, kind })
  if (live.feed.length > 60) live.feed.length = 60
}

function hhmm(ts: string | null): string {
  return ts ? ts.slice(11, 16) : '--:--'
}
export { hhmm }

const LIMITS: Record<LiveType, { watch: number; danger: number }> = {
  drain: { watch: 60, danger: 80 },
  bin: { watch: 70, danger: 90 },
  air: { watch: 15, danger: 35 },
  rain: { watch: 10, danger: 30 },
}

export function liveStatus(type: LiveType, value: number | null): 'safe' | 'watch' | 'danger' | 'offline' {
  if (value === null) return 'offline'
  const l = LIMITS[type]
  return value >= l.danger ? 'danger' : value >= l.watch ? 'watch' : 'safe'
}

function onReading(m: Record<string, unknown>) {
  const s = live.sensors[m.sensorId as string]
  if (!s) return
  const value = typeof m.value === 'number' ? m.value : null
  const ts = m.ts as string
  if (s.ts && ts < s.ts) {
    // a late (buffered) message older than what we already show: count it, don't go back in time
    return
  }
  const before = liveStatus(s.type, s.value)
  s.value = value
  s.ts = ts
  s.battery = typeof m.battery === 'number' ? m.battery : s.battery
  s.buffered = Boolean(m.buffered)
  if (value !== null) {
    s.history.push(value)
    if (s.history.length > HISTORY) s.history.shift()
  }
  const after = liveStatus(s.type, value)
  if (s.type === 'drain' || s.type === 'bin') {
    const what = s.type === 'drain' ? 'water level' : 'bin'
    if (after === 'danger' && before !== 'danger') {
      addFeed(`${s.id} (${s.place}) ${what} at ${Math.round(value ?? 0)}%: act now`, 'danger', ts)
    } else if (after === 'watch' && before === 'safe') {
      addFeed(`${s.id} (${s.place}) ${what} rising: ${Math.round(value ?? 0)}%`, 'watch', ts)
    } else if (after === 'safe' && before !== 'safe' && before !== 'offline') {
      addFeed(`${s.id} back to normal (${Math.round(value ?? 0)}%)`, 'ok', ts)
    }
  }
  if (s.type === 'air' && after === 'danger' && before !== 'danger' && (value ?? 0) >= 75) {
    addFeed(`${s.id} PM2.5 ${Math.round(value ?? 0)} µg/m³: smoke or heavy pollution`, 'danger', ts)
  }
}

function onGatewayStatus(m: Record<string, unknown>) {
  const g = live.gateways[m.gatewayId as string]
  if (!g) return
  const online = m.online !== false
  if (g.online !== null && g.online !== online) {
    addFeed(online ? `Gateway ${g.id} is back` : `Gateway ${g.id} went offline`, 'network', m.ts as string)
  }
  if (!g.stormMode && m.stormMode === true) addFeed(`Storm mode ON at ${g.id}: drains now report every minute`, 'weather', m.ts as string)
  if (g.stormMode && m.stormMode === false && online) addFeed(`Storm mode OFF at ${g.id}`, 'weather', m.ts as string)
  g.online = online
  g.stormMode = Boolean(m.stormMode)
  g.backlog = Number(m.backlog ?? 0)
  const alarms = (m.localAlarms as GatewayState['localAlarms'] | undefined) ?? []
  for (const a of alarms) {
    const key = `${a.sensorId}@${a.at}`
    if (!alarmsSeen.has(key)) {
      alarmsSeen.add(key)
      addFeed(`Local alarm raised by ${g.id} while offline: ${a.sensorId} at ${Math.round(a.value)}% (${hhmm(a.at)})`, 'danger', a.at)
    }
  }
  g.localAlarms = alarms
}

function handle(topic: string, payload: Uint8Array) {
  const text = new TextDecoder().decode(payload)
  let m: Record<string, unknown>
  try {
    m = JSON.parse(text)
  } catch {
    return
  }
  arrivals.push(Date.now())
  if (topic === 'sca/v1/sim/clock') {
    live.clock = m.ts as string
    live.speed = Number(m.speed ?? 0)
    live.scenario = String(m.scenario ?? '')
    return
  }
  live.raw.unshift({ id: ++seq, topic, body: text })
  if (live.raw.length > 14) live.raw.length = 14
  if (topic === 'sca/v1/sim/events') {
    addFeed(String(m.text), (m.kind as FeedItem['kind']) ?? 'info', m.ts as string)
    return
  }
  if (topic.startsWith('sca/v1/gateway/')) {
    onGatewayStatus(m)
    return
  }
  const zoneId = topic.split('/')[2]
  const gw = Object.values(live.gateways).find((g) => g.zoneId === zoneId)
  if (gw && typeof m.ts === 'string') {
    if (m.buffered === true) {
      if (gw.bufferedSeen === 0) addFeed(`Buffered messages arriving from ${gw.id}: data saved during the outage`, 'network', live.clock ?? m.ts)
      gw.bufferedSeen += 1
    } else {
      gw.lastHeardTs = m.ts
    }
  }
  if (topic.endsWith('/reading')) onReading(m)
}

export function connect() {
  if (client) return
  client = mqtt.connect(BROKER_URL, { clientId: `live-view-${Math.random().toString(16).slice(2, 8)}`, reconnectPeriod: 2000 })
  client.on('connect', () => {
    live.connected = true
    live.error = ''
    client?.subscribe(['sca/v1/+/+/+/reading', 'sca/v1/gateway/+/status', 'sca/v1/sim/#'])
  })
  client.on('close', () => (live.connected = false))
  client.on('error', (e) => (live.error = e.message))
  client.on('message', handle)
  window.setInterval(() => {
    const cutoff = Date.now() - 60_000
    while (arrivals.length && arrivals[0] < cutoff) arrivals.shift()
    live.perMinute = arrivals.length
  }, 1000)
}

/** Minutes of simulated time since we last heard from a zone's gateway (null = never). */
export function silentMinutes(g: GatewayState): number | null {
  if (!g.lastHeardTs || !live.clock) return null
  return Math.round((Date.parse(live.clock) - Date.parse(g.lastHeardTs)) / 60_000)
}

// ------------------------------------------------------------------ demo buttons
function send(topic: string, body: object) {
  client?.publish(topic, JSON.stringify(body), { qos: 1 })
}
export const controls = {
  rain: (zoneId: string | null, peak = 30, hours = 3) => send('sca/v1/sim/control', { action: 'rain', zoneId, peak, hours }),
  outage: (gatewayId: string, minutes = 40) => send('sca/v1/sim/control', { action: 'outage', gatewayId, minutes }),
  restore: (gatewayId: string) => send('sca/v1/sim/control', { action: 'restore', gatewayId }),
  speed: (speed: number) => send('sca/v1/sim/control', { action: 'speed', speed }),
  emptyBin: (sensorId: string) => send(`sca/v1/cmd/bin/${sensorId}/emptied`, {}),
  cleanDrain: (sensorId: string) => send(`sca/v1/cmd/drain/${sensorId}/cleaned`, {}),
}
