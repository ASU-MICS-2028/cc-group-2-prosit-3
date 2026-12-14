/*
 * Live simulation data. Subscribes to the MQTT broker over WebSockets and keeps:
 *  - the newest reading of every sensor (what the cloud receives),
 *  - the simulator's own view of each gateway (radio traffic, backlog during an outage),
 *  - a 10-minute timeline per zone for the day strip,
 *  - a feed of notable events,
 *  - packets to animate on the network diagram.
 * The demo buttons publish commands back to the simulator.
 */
import { playAlarm } from '../lib/alarm'
import { SNAPSHOT } from '../data/backend'
import { reactive } from 'vue'
import mqtt, { type MqttClient } from 'mqtt'
import registry from '../../../shared/registry.json'

export type LiveType = 'drain' | 'bin' | 'air' | 'rain'
export type WeatherMode = 'natural' | 'dry' | 'rain' | 'downpour'
export type WasteMode = 'normal' | 'heavy'
export interface ZoneControlState {
  weather: WeatherMode
  waste: WasteMode
}
export type Level = 'safe' | 'watch' | 'danger' | 'offline'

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
  history: number[]
  pulse: number // bumps on every new reading (drives the map ripple)
}

export interface GatewayView {
  id: string
  zoneId: string
  cloudLink: boolean | null // from the simulator: can this gateway reach the internet?
  backlog: number
  stormMode: boolean
  radioReceived: number
  localAlarms: number
  lastHeardTs: string | null // simulated time of the last message the cloud got from this zone
  bufferedSeen: number
}

export interface FeedItem {
  id: number
  ts: string
  text: string
  kind: 'info' | 'weather' | 'network' | 'action' | 'danger' | 'watch' | 'ok'
}

export interface Packet {
  id: number
  zoneId: string
  leg: 'radio' | 'uplink'
  slot: number // which sensor dot it starts from (radio leg)
}

export interface Bucket {
  t: number // minutes since midnight, multiple of 10
  rain: number
  drainMax: number | null
}

export interface Outage {
  zoneId: string
  gatewayId: string
  start: number // minutes since midnight
  end: number
}

// The broker's WebSocket. Production (served by Caddy, infra/aws/Caddyfile): /mqtt on the same address
// as the page, so it works on whichever host name people use and through firewalls that only allow
// ports 80/443. Development: Mosquitto's own port 9001, unless VITE_MQTT_WS says otherwise.
const BROKER_URL =
  (import.meta.env.VITE_MQTT_WS as string | undefined) ||
  (import.meta.env.DEV
    ? `ws://${location.hostname || 'localhost'}:9001`
    : `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/mqtt`)
const HISTORY = 48

export const ZONES = registry.zones.map((z) => ({
  id: z.id,
  name: z.name,
  kind: z.kind,
  outline: z.outline as [number, number][],
}))

export const live = reactive({
  url: BROKER_URL,
  connected: false,
  clock: null as string | null,
  speed: 0,
  scenario: '',
  sensors: Object.fromEntries(
    registry.sensors.map((s) => [
      s.id,
      {
        id: s.id, type: s.type as LiveType, zoneId: s.zoneId, place: s.place, lat: s.lat, lng: s.lng,
        value: null, ts: null, battery: s.battery, history: [], pulse: 0,
      } satisfies LiveSensor,
    ]),
  ) as Record<string, LiveSensor>,
  gateways: Object.fromEntries(
    registry.gateways.map((g) => [
      g.id,
      {
        id: g.id, zoneId: g.zoneId, cloudLink: null, backlog: 0, stormMode: false, radioReceived: 0,
        localAlarms: 0, lastHeardTs: null, bufferedSeen: 0,
      } satisfies GatewayView,
    ]),
  ) as Record<string, GatewayView>,
  rain: {} as Record<string, number>,
  /** What the demo controls are set to in each zone, as the simulator reports it (so every viewer sees the same). */
  zoneControls: Object.fromEntries(registry.zones.map((z) => [z.id, { weather: 'natural', waste: 'normal' }])) as Record<string, ZoneControlState>,
  /** The simulation is frozen (Pause button). */
  paused: false,
  /** Bins and drains the person just asked to empty or de-silt, with the time they asked (ms). */
  pending: {} as Record<string, number>,
  feed: [] as FeedItem[],
  packets: [] as Packet[],
  timeline: Object.fromEntries(registry.zones.map((z) => [z.id, [] as Bucket[]])) as Record<string, Bucket[]>,
  outages: [] as Outage[],
  lastMessage: null as { topic: string; body: string } | null,
  perMinute: 0,
})

/* ------------------------------------------------------------------ helpers */
const LIMITS: Record<LiveType, { watch: number; danger: number }> = {
  drain: { watch: 60, danger: 80 },
  bin: { watch: 70, danger: 90 },
  air: { watch: 15, danger: 35 },
  rain: { watch: 10, danger: 30 },
}
export const limitsFor = (t: LiveType) => LIMITS[t]

export function level(type: LiveType, value: number | null): Level {
  if (value === null) return 'offline'
  const l = LIMITS[type]
  return value >= l.danger ? 'danger' : value >= l.watch ? 'watch' : 'safe'
}

export const LEVEL_WORD: Record<Level, string> = { safe: 'Normal', watch: 'Watch', danger: 'Act now', offline: 'No data' }

export function hhmm(ts: string | null): string {
  return ts ? ts.slice(11, 16) : '--:--'
}
function minuteOfDay(ts: string): number {
  return Number(ts.slice(11, 13)) * 60 + Number(ts.slice(14, 16))
}

/** Minutes of simulated time since the cloud last heard from this gateway's zone. */
export function silentMinutes(g: GatewayView): number | null {
  if (!g.lastHeardTs || !live.clock) return null
  return Math.round((Date.parse(live.clock) - Date.parse(g.lastHeardTs)) / 60_000)
}

/* ------------------------------------------------------------------ feed and packets */
let seq = 0
const arrivals: number[] = []
const slotOf = new Map<string, number>()
for (const z of registry.zones) {
  registry.sensors.filter((s) => s.zoneId === z.id).forEach((s, i) => slotOf.set(s.id, i))
}

function addFeed(text: string, kind: FeedItem['kind'], ts = live.clock ?? '') {
  live.feed.unshift({ id: ++seq, ts, text, kind })
  if (kind === 'danger') playAlarm() // something needs action now
  if (live.feed.length > 80) live.feed.length = 80
}

let lastUplinkPacket: Record<string, number> = {}
function spawn(zoneId: string, leg: Packet['leg'], slot = 0) {
  if (document.hidden) return
  // keep the animation readable: at most ~4 uplink packets a second per zone
  if (leg === 'uplink') {
    const now = performance.now()
    if (now - (lastUplinkPacket[zoneId] ?? 0) < 250) return
    lastUplinkPacket[zoneId] = now
  }
  const p = { id: ++seq, zoneId, leg, slot }
  live.packets.push(p)
  if (live.packets.length > 60) live.packets.splice(0, live.packets.length - 60)
  window.setTimeout(() => {
    const i = live.packets.findIndex((x) => x.id === p.id)
    if (i >= 0) live.packets.splice(i, 1)
  }, 1400)
}

/* ------------------------------------------------------------------ timeline */
function bucket(zoneId: string, ts: string): Bucket {
  const t = Math.floor(minuteOfDay(ts) / 10) * 10
  const rows = live.timeline[zoneId]
  let b = rows[rows.length - 1]
  if (!b || b.t !== t) {
    if (b && t < b.t) {
      // the clock went back (a new run): start the day again
      rows.length = 0
      live.outages = live.outages.filter((o) => o.zoneId !== zoneId)
    }
    b = { t, rain: 0, drainMax: null }
    rows.push(b)
  }
  return b
}

/* ------------------------------------------------------------------ message handlers */
function onReading(m: Record<string, unknown>, zoneId: string) {
  const s = live.sensors[m.sensorId as string]
  if (!s) return
  const ts = m.ts as string
  const value = typeof m.value === 'number' ? m.value : null
  if (s.ts && ts < s.ts) return // late buffered copy of an older reading
  const before = level(s.type, s.value)
  s.value = value
  s.ts = ts
  delete live.pending[s.id] // the sensor has reported again, so an "Emptying…" button can go back to normal
  s.battery = typeof m.battery === 'number' ? m.battery : s.battery
  s.pulse++
  if (value !== null) {
    s.history.push(value)
    if (s.history.length > HISTORY) s.history.shift()
  }
  const b = bucket(zoneId, ts)
  if (s.type === 'rain' && value !== null) b.rain = Math.max(b.rain, value)
  if (s.type === 'drain' && value !== null) b.drainMax = Math.max(b.drainMax ?? 0, value)

  const after = level(s.type, value)
  const v = Math.round(value ?? 0)
  if (s.type === 'drain') {
    if (after === 'danger' && before !== 'danger') addFeed(`${s.place} drain at ${v}%. Act now.`, 'danger', ts)
    else if (after === 'watch' && before === 'safe') addFeed(`${s.place} drain rising, ${v}%.`, 'watch', ts)
    else if (after === 'safe' && (before === 'watch' || before === 'danger')) addFeed(`${s.place} drain back to normal.`, 'ok', ts)
  } else if (s.type === 'bin') {
    if (v >= 100 && before !== 'offline' && (s.history.at(-2) ?? 0) < 100) addFeed(`${s.place} bin is full and overflowing.`, 'danger', ts)
    else if (after === 'safe' && before === 'danger') addFeed(`${s.place} bin emptied.`, 'ok', ts)
  } else if (s.type === 'air' && v >= 75 && (s.history.at(-2) ?? 0) < 75) {
    addFeed(`PM2.5 at ${s.place} jumped to ${v} µg/m³. Smoke from burning waste?`, 'danger', ts)
  }
}

function onSimState(m: Record<string, unknown>) {
  const gws = (m.gateways ?? {}) as Record<string, Record<string, unknown>>
  for (const [gid, st] of Object.entries(gws)) {
    const g = live.gateways[gid]
    if (!g) continue
    const delta = Number(st.radioReceived ?? 0) - g.radioReceived
    if (g.radioReceived > 0 && delta > 0) {
      const sensors = registry.sensors.filter((s) => s.zoneId === g.zoneId).length
      for (let i = 0; i < Math.min(delta, 4); i++) spawn(g.zoneId, 'radio', Math.floor(Math.random() * sensors))
    }
    const link = Boolean(st.cloudLink)
    if (g.cloudLink === true && !link) addFeed(`${gid} lost its internet link. Saving messages on the device.`, 'network', m.ts as string)
    if (g.cloudLink === false && link) addFeed(`${gid} is back online. Sending ${Number(st.backlog ?? 0)} saved messages.`, 'network', m.ts as string)
    if (!g.stormMode && st.stormMode) addFeed(`Storm mode on at ${gid}: drains now report every minute.`, 'weather', m.ts as string)
    if (g.stormMode && !st.stormMode) addFeed(`Storm mode off at ${gid}.`, 'weather', m.ts as string)
    if (Number(st.localAlarms ?? 0) > g.localAlarms && !link) {
      addFeed(`${gid} sounded a local flood alarm. The cloud can't be reached, so the gateway acts alone.`, 'danger', m.ts as string)
    }
    g.cloudLink = link
    g.backlog = Number(st.backlog ?? 0)
    g.stormMode = Boolean(st.stormMode)
    g.radioReceived = Number(st.radioReceived ?? 0)
    g.localAlarms = Number(st.localAlarms ?? 0)
  }
  live.rain = (m.rain ?? {}) as Record<string, number>
  const zc = (m.controls ?? {}) as Record<string, Partial<ZoneControlState>>
  for (const [z, st] of Object.entries(zc)) {
    if (!live.zoneControls[z]) continue
    live.zoneControls[z] = { weather: (st.weather ?? 'natural') as WeatherMode, waste: (st.waste ?? 'normal') as WasteMode }
  }
}

function onEvent(m: Record<string, unknown>) {
  const ts = m.ts as string
  addFeed(String(m.text), (m.kind as FeedItem['kind']) ?? 'info', ts)
  if (m.action === 'outage') {
    const g = live.gateways[m.gatewayId as string]
    if (g) {
      const start = minuteOfDay(ts)
      live.outages.push({ zoneId: g.zoneId, gatewayId: g.id, start, end: start + Number(m.minutes ?? 40) })
    }
  } else if (m.action === 'restore') {
    const now = minuteOfDay(ts)
    for (const o of live.outages) if (o.gatewayId === m.gatewayId && o.end > now) o.end = now
  }
}

function handle(topic: string, payload: Uint8Array) {
  const text = new TextDecoder().decode(payload)
  let m: Record<string, unknown>
  try {
    m = JSON.parse(text)
  } catch {
    return
  }
  if (topic === 'sca/v1/sim/clock') {
    live.clock = m.ts as string
    live.speed = Number(m.speed ?? 0)
    live.paused = m.paused === true
    live.scenario = String(m.scenario ?? '')
    return
  }
  if (topic === 'sca/v1/sim/state') return onSimState(m)
  if (topic === 'sca/v1/sim/events') return onEvent(m)
  arrivals.push(Date.now())
  live.lastMessage = { topic, body: JSON.stringify(m, null, 2) }
  if (topic.startsWith('sca/v1/gateway/')) return
  const zoneId = topic.split('/')[2]
  const gw = Object.values(live.gateways).find((g) => g.zoneId === zoneId)
  if (gw) {
    if (m.buffered === true) gw.bufferedSeen++
    else if (typeof m.ts === 'string') gw.lastHeardTs = m.ts
    spawn(zoneId, 'uplink')
  }
  if (topic.endsWith('/reading')) onReading(m, zoneId)
}

/*
 * Playback (snapshot build): replays MQTT messages recorded from a real run, in their original
 * timing (the run was recorded at 60x). The speed buttons change the playback rate.
 */
const recordings = import.meta.glob('../snapshot/live.json', { import: 'default' })
let playbackRate = 2 // start at 120x so the storm arrives within a minute or two
let playing = false
async function playback() {
  if (playing) return
  playing = true
  const rec = ((await recordings['../snapshot/live.json']?.()) ?? []) as [number, string, string][]
  live.connected = rec.length > 0
  const enc = new TextEncoder()
  for (;;) {
    let i = 0
    let t = rec[0]?.[0] ?? 0
    while (i < rec.length) {
      while (i < rec.length && rec[i][0] <= t) {
        handle(rec[i][1], enc.encode(rec[i][2]))
        i++
      }
      live.speed = 60 * playbackRate
      await new Promise((r) => window.setTimeout(r, 100))
      t += 0.1 * playbackRate
    }
    await new Promise((r) => window.setTimeout(r, 3000)) // then start the recording again
  }
}

let client: MqttClient | undefined
export function connect() {
  if (SNAPSHOT) {
    void playback()
    window.setInterval(() => {
      const cutoff = Date.now() - 60_000
      while (arrivals.length && arrivals[0] < cutoff) arrivals.shift()
      live.perMinute = arrivals.length
    for (const [id, at] of Object.entries(live.pending)) if (Date.now() - at > 30_000) delete live.pending[id]
    }, 1000)
    return
  }
  if (client) return
  client = mqtt.connect(BROKER_URL, { clientId: `live-${Math.random().toString(16).slice(2, 8)}`, reconnectPeriod: 2000 })
  client.on('connect', () => {
    live.connected = true
    client?.subscribe(['sca/v1/+/+/+/reading', 'sca/v1/gateway/+/status', 'sca/v1/sim/#'])
  })
  client.on('close', () => (live.connected = false))
  client.on('message', handle)
  window.setInterval(() => {
    const cutoff = Date.now() - 60_000
    while (arrivals.length && arrivals[0] < cutoff) arrivals.shift()
    live.perMinute = arrivals.length
    for (const [id, at] of Object.entries(live.pending)) if (Date.now() - at > 30_000) delete live.pending[id]
  }, 1000)
}

/* ------------------------------------------------------------------ demo buttons */
function send(topic: string, body: object) {
  client?.publish(topic, JSON.stringify(body), { qos: 1 })
}
const playbackSpeed = (sp: number) => {
  playbackRate = sp / 60
  live.speed = sp
}
export const controls = {
  rain: (zoneId: string | null, peak = 30, hours = 3) => send('sca/v1/sim/control', { action: 'rain', zoneId, peak, hours }),
  outage: (gatewayId: string, minutes = 40) => send('sca/v1/sim/control', { action: 'outage', gatewayId, minutes }),
  restore: (gatewayId: string) => send('sca/v1/sim/control', { action: 'restore', gatewayId }),
  pause: () => {
    live.paused = true
    send('sca/v1/sim/control', { action: 'pause' })
  },
  resume: () => {
    live.paused = false
    send('sca/v1/sim/control', { action: 'resume' })
  },
  speed: (speed: number) => (SNAPSHOT ? playbackSpeed(speed) : send('sca/v1/sim/control', { action: 'speed', speed })),
  /** Hold a zone's weather: natural (the scenario's own), dry, steady rain or a downpour. */
  weather: (zoneId: string, mode: WeatherMode) => {
    live.zoneControls[zoneId] = { ...live.zoneControls[zoneId], weather: mode } // show it at once; the simulator confirms
    send('sca/v1/sim/control', { action: 'weather', zoneId, mode })
  },
  /** Normal use, or heavy use (bins fill 5 times faster). */
  waste: (zoneId: string, mode: WasteMode) => {
    live.zoneControls[zoneId] = { ...live.zoneControls[zoneId], waste: mode }
    send('sca/v1/sim/control', { action: 'waste', zoneId, mode })
  },
  emptyBin: (sensorId: string) => {
    live.pending[sensorId] = Date.now()
    send(`sca/v1/cmd/bin/${sensorId}/emptied`, {})
  },
  cleanDrain: (sensorId: string) => {
    live.pending[sensorId] = Date.now()
    send(`sca/v1/cmd/drain/${sensorId}/cleaned`, {})
  },
  emptyZone: (zoneId: string) => {
    for (const s of Object.values(live.sensors)) if (s.zoneId === zoneId && s.type === 'bin') live.pending[s.id] = Date.now()
    send('sca/v1/sim/control', { action: 'empty_zone', zoneId })
  },
}

export function slot(sensorId: string): number {
  return slotOf.get(sensorId) ?? 0
}
