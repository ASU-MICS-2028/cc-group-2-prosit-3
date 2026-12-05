<script setup lang="ts">
/*
 * Live simulation screen (#/live). Watch the simulated sensors in real time
 * and steer the simulation with demo buttons. Talks to the MQTT broker only.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import L from 'leaflet'
import { CloudRain, Droplets, Gauge, Trash2, Waves, Wifi, WifiOff, Wind, Zap } from 'lucide'
import { iconSvg } from '../lib/icon'
import { STATUS_HEX } from '../lib/status'
import { ZONES, connect, controls, hhmm, live, liveStatus, silentMinutes, type LiveSensor, type LiveType } from './liveStore'

onMounted(connect)

const ICONS = { drain: Waves, bin: Trash2, air: Wind, rain: CloudRain }
const UNIT: Record<LiveType, string> = { drain: '%', bin: '%', air: 'µg/m³', rain: 'mm/h' }

const zones = computed(() =>
  ZONES.map((z) => {
    const sensors = Object.values(live.sensors).filter((s) => s.zoneId === z.id)
    const gw = Object.values(live.gateways).find((g) => g.zoneId === z.id)!
    const silent = silentMinutes(gw)
    // The cloud's view: a gateway we stopped hearing from is probably cut off.
    const cutOff = live.clock !== null && silent !== null && silent >= 3
    return {
      ...z,
      gw,
      silent,
      cutOff,
      rain: sensors.find((s) => s.type === 'rain'),
      drains: sensors.filter((s) => s.type === 'drain'),
      bins: sensors.filter((s) => s.type === 'bin'),
      airs: sensors.filter((s) => s.type === 'air'),
    }
  }),
)

const speedChoices = [30, 60, 120, 300]

function fmt(s: LiveSensor): string {
  if (s.value === null) return '—'
  return s.type === 'rain' ? s.value.toFixed(1) : String(Math.round(s.value))
}
function spark(values: number[], max: number): string {
  if (values.length < 2) return ''
  const w = 80
  const h = 22
  return values
    .map((v, i) => `${(i / (values.length - 1)) * w},${h - (Math.min(v, max) / max) * h}`)
    .join(' ')
}

/* ---------------- map ---------------- */
const mapEl = ref<HTMLDivElement>()
let map: L.Map | undefined
const markers = new Map<string, L.Marker>()

function markerHtml(s: LiveSensor): string {
  const st = liveStatus(s.type, s.value)
  const val = s.value === null ? '' : `<span class="pin-val">${fmt(s)}</span>`
  return `<div class="lpin" style="--ring:${STATUS_HEX[st]}">${iconSvg(ICONS[s.type], 13, 2)}</div>${val}`
}

function popupHtml(s: LiveSensor): string {
  const action =
    s.type === 'bin'
      ? `<button data-act="empty" data-id="${s.id}">Empty this bin</button>`
      : s.type === 'drain'
        ? `<button data-act="clean" data-id="${s.id}">De-silt this drain</button>`
        : ''
  return `<div class="lpop"><b>${s.id}</b><br>${s.place}<br>${s.value === null ? 'No reading yet' : `${fmt(s)} ${UNIT[s.type]}`} · battery ${s.battery ?? '?'}%<br>${action}</div>`
}

function drawMarkers() {
  if (!map) return
  for (const s of Object.values(live.sensors)) {
    let m = markers.get(s.id)
    const icon = L.divIcon({ className: 'lpin-wrap', html: markerHtml(s), iconSize: [26, 26], iconAnchor: [13, 13] })
    if (!m) {
      m = L.marker([s.lat, s.lng], { icon, title: `${s.id} ${s.place}` }).addTo(map)
      m.bindPopup(() => popupHtml(s))
      markers.set(s.id, m)
    } else {
      m.setIcon(icon)
    }
  }
}

function onPopupClick(e: MouseEvent) {
  const b = (e.target as HTMLElement).closest('button[data-act]') as HTMLButtonElement | null
  if (!b) return
  if (b.dataset.act === 'empty') controls.emptyBin(b.dataset.id!)
  if (b.dataset.act === 'clean') controls.cleanDrain(b.dataset.id!)
  map?.closePopup()
}

onMounted(() => {
  if (!mapEl.value) return
  map = L.map(mapEl.value, { zoomControl: true, attributionControl: true })
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors',
    maxZoom: 19,
    className: 'tiles-muted',
  }).addTo(map)
  const all: [number, number][] = []
  for (const z of ZONES) {
    L.polygon(z.outline, { color: '#111111', weight: 1.5, fill: false, interactive: false }).addTo(map)
    all.push(...z.outline)
  }
  map.fitBounds(L.latLngBounds(all), { padding: [30, 30] })
  drawMarkers()
  mapEl.value.addEventListener('click', onPopupClick)
})
onBeforeUnmount(() => map?.remove())
watch(() => Object.values(live.sensors).map((s) => `${s.value}`).join(), drawMarkers)

function focus(zoneId: string) {
  const z = ZONES.find((x) => x.id === zoneId)
  if (z && map) map.flyToBounds(L.latLngBounds(z.outline), { padding: [30, 30], duration: 0.6 })
}
function showAll() {
  map?.flyToBounds(L.latLngBounds(ZONES.flatMap((z) => z.outline)), { padding: [30, 30], duration: 0.6 })
}
</script>

<template>
  <div class="live">
    <!-- Top bar: what is running -->
    <header class="panel bar">
      <div class="title-block">
        <h1>Live simulation</h1>
        <p class="label">Sensor messages straight from the MQTT broker · all data simulated</p>
      </div>
      <div class="stat">
        <span class="label">Simulated time</span>
        <span class="big mono">{{ hhmm(live.clock) }}</span>
        <span class="label">{{ live.clock ? live.clock.slice(0, 10) : 'waiting for simulator' }}</span>
      </div>
      <div class="stat">
        <span class="label">Speed</span>
        <span class="big mono">{{ live.speed ? `${live.speed}×` : '—' }}</span>
        <span class="label">{{ live.scenario || '—' }}</span>
      </div>
      <div class="stat">
        <span class="label">Messages / min</span>
        <span class="big mono">{{ live.perMinute }}</span>
        <span class="label">real time</span>
      </div>
      <div class="conn" :data-ok="live.connected">
        <span v-html="iconSvg(live.connected ? Wifi : WifiOff, 16)" />
        {{ live.connected ? 'Connected to broker' : 'Not connected' }}
        <span class="label mono">{{ live.url }}</span>
      </div>
    </header>

    <!-- Demo controls -->
    <section class="panel controls" aria-label="Demo controls">
      <span class="label">Demo controls</span>
      <button @click="controls.rain(null)"><span v-html="iconSvg(CloudRain, 15)" /> Make it rain (both zones)</button>
      <button @click="controls.rain('makola', 40, 3)"><span v-html="iconSvg(Zap, 15)" /> Heavy storm over Makola</button>
      <button @click="controls.outage('GW-MK-01', 40)"><span v-html="iconSvg(WifiOff, 15)" /> Cut Makola internet (40 min)</button>
      <button @click="controls.restore('GW-MK-01')"><span v-html="iconSvg(Wifi, 15)" /> Restore Makola</button>
      <div class="segmented" role="group" aria-label="Simulation speed">
        <button v-for="sp in speedChoices" :key="sp" :aria-pressed="live.speed === sp" @click="controls.speed(sp)">{{ sp }}×</button>
      </div>
      <span class="hint">Tip: click a bin or drain on the map to empty or de-silt it.</span>
    </section>

    <div class="grid">
      <!-- Map -->
      <section class="panel map-panel">
        <div class="map-head">
          <span class="label">Map</span>
          <div class="segmented">
            <button @click="showAll">Both zones</button>
            <button v-for="z in ZONES" :key="z.id" @click="focus(z.id)">{{ z.name }}</button>
          </div>
        </div>
        <div ref="mapEl" class="map" />
      </section>

      <!-- What's happening -->
      <section class="panel feed">
        <span class="label">What's happening</span>
        <p v-if="!live.feed.length" class="empty">Start the simulator (<code>make demo</code>) or press a demo button.</p>
        <ol>
          <li v-for="f in live.feed" :key="f.id" :data-kind="f.kind">
            <span class="mono time">{{ hhmm(f.ts) }}</span>
            <span>{{ f.text }}</span>
          </li>
        </ol>
      </section>
    </div>

    <!-- One column per zone -->
    <div class="zones">
      <section v-for="z in zones" :key="z.id" class="panel zone">
        <header class="zone-head">
          <div>
            <h2>{{ z.name }}</h2>
            <span class="label">{{ z.kind }}</span>
          </div>
          <div class="gw" :data-state="z.cutOff ? 'cut' : z.gw.online === false ? 'off' : 'on'">
            <span v-html="iconSvg(z.cutOff || z.gw.online === false ? WifiOff : Wifi, 15)" />
            <span v-if="z.cutOff">{{ z.gw.id }}: no messages for {{ z.silent }} min (internet down?)</span>
            <span v-else-if="z.gw.online === false">{{ z.gw.id }} offline</span>
            <span v-else>{{ z.gw.id }} online</span>
            <span v-if="z.gw.stormMode" class="chip storm">Storm mode</span>
            <span v-if="z.gw.bufferedSeen" class="chip">{{ z.gw.bufferedSeen }} buffered msgs received</span>
          </div>
        </header>

        <div class="rain" v-if="z.rain">
          <span v-html="iconSvg(Droplets, 18)" />
          <span class="label">Rain</span>
          <span class="big mono">{{ fmt(z.rain) }}</span><span class="label">mm/h</span>
          <svg class="spark" viewBox="0 0 80 22" aria-hidden="true"><polyline :points="spark(z.rain.history, 40)" /></svg>
        </div>

        <h3 class="label"><span v-html="iconSvg(Waves, 14)" /> Drains (water level)</h3>
        <ul class="bars">
          <li v-for="s in z.drains" :key="s.id">
            <span class="name" :title="s.place">{{ s.id }}</span>
            <span class="track"><span class="fill" :style="{ width: `${s.value ?? 0}%`, background: STATUS_HEX[liveStatus('drain', s.value)] }" /><span class="mark w" /><span class="mark d" /></span>
            <span class="mono val">{{ fmt(s) }}%</span>
          </li>
        </ul>

        <h3 class="label"><span v-html="iconSvg(Trash2, 14)" /> Bins (how full)</h3>
        <ul class="bars">
          <li v-for="s in z.bins" :key="s.id">
            <span class="name" :title="s.place">{{ s.id }}</span>
            <span class="track"><span class="fill" :style="{ width: `${s.value ?? 0}%`, background: STATUS_HEX[liveStatus('bin', s.value)] }" /></span>
            <span class="mono val">{{ s.value === null ? 'no data' : `${fmt(s)}%` }}</span>
          </li>
        </ul>

        <h3 class="label"><span v-html="iconSvg(Gauge, 14)" /> Air (PM2.5)</h3>
        <ul class="airs">
          <li v-for="s in z.airs" :key="s.id" :style="{ borderColor: STATUS_HEX[liveStatus('air', s.value)] }">
            <span class="name">{{ s.id }}</span>
            <span class="big mono">{{ fmt(s) }}</span><span class="label">µg/m³</span>
            <svg class="spark" viewBox="0 0 80 22" aria-hidden="true"><polyline :points="spark(s.history, 200)" /></svg>
          </li>
        </ul>
      </section>

      <!-- Raw messages -->
      <section class="panel raw">
        <span class="label">Raw MQTT messages (newest first)</span>
        <ol class="mono">
          <li v-for="r in live.raw" :key="r.id">
            <span class="topic">{{ r.topic }}</span>
            <span class="body">{{ r.body }}</span>
          </li>
        </ol>
      </section>
    </div>
  </div>
</template>

<style scoped>
.live {
  display: grid;
  gap: var(--s4);
  padding: var(--s4);
  max-width: 1680px;
  margin: 0 auto;
}
.bar {
  display: flex;
  align-items: center;
  gap: var(--s6);
  padding: var(--s4) var(--s5);
  flex-wrap: wrap;
}
.title-block h1 {
  font-size: 20px;
  font-weight: 500;
}
.stat {
  display: grid;
  gap: 2px;
}
.big {
  font-size: 24px;
  line-height: 1.1;
}
.conn {
  margin-left: auto;
  display: grid;
  grid-template-columns: auto auto;
  align-items: center;
  gap: 2px var(--s2);
  color: var(--danger);
}
.conn[data-ok='true'] {
  color: var(--safe);
}
.conn .label {
  grid-column: 1 / -1;
}
.controls {
  display: flex;
  align-items: center;
  gap: var(--s2);
  padding: var(--s3) var(--s5);
  flex-wrap: wrap;
}
.controls > button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 7px 14px;
  cursor: pointer;
}
.controls > button:hover {
  border-color: var(--ink);
}
.hint {
  color: var(--ink-muted);
  font-size: 13px;
  margin-left: auto;
}
.grid {
  display: grid;
  grid-template-columns: 1fr minmax(320px, 420px);
  gap: var(--s4);
}
.map-panel {
  padding: var(--s3);
  display: grid;
  gap: var(--s2);
}
.map-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.map {
  height: 440px;
  border-radius: var(--r-card);
}
.feed {
  padding: var(--s4);
  display: flex;
  flex-direction: column;
  gap: var(--s2);
  max-height: 500px;
}
.feed ol {
  list-style: none;
  padding: 0;
  margin: 0;
  overflow: auto;
  display: grid;
  gap: 6px;
}
.feed li {
  display: grid;
  grid-template-columns: 44px 1fr;
  gap: var(--s2);
  font-size: 14px;
  padding: 6px 8px;
  border-radius: 8px;
  border-left: 3px solid var(--line);
  background: var(--canvas);
}
.feed li[data-kind='danger'] {
  border-left-color: var(--danger);
  background: var(--danger-tint);
}
.feed li[data-kind='watch'] {
  border-left-color: var(--watch);
  background: var(--watch-tint);
}
.feed li[data-kind='ok'] {
  border-left-color: var(--safe);
}
.feed li[data-kind='weather'] {
  border-left-color: var(--water);
}
.feed li[data-kind='network'] {
  border-left-color: var(--ink);
}
.time {
  color: var(--ink-muted);
}
.empty {
  color: var(--ink-muted);
  font-size: 14px;
}
.zones {
  display: grid;
  grid-template-columns: 1fr 1fr minmax(320px, 420px);
  gap: var(--s4);
  align-items: start;
}
.zone {
  padding: var(--s4) var(--s5);
  display: grid;
  gap: var(--s3);
}
.zone-head {
  display: grid;
  gap: var(--s2);
}
.zone-head h2 {
  font-size: 18px;
  font-weight: 500;
}
.gw {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
  color: var(--safe);
}
.gw[data-state='cut'],
.gw[data-state='off'] {
  color: var(--danger);
  font-weight: 500;
}
.chip {
  font-size: 12px;
  border-radius: var(--r-pill);
  padding: 2px 8px;
  background: var(--canvas);
  color: var(--ink);
  font-weight: 400;
}
.chip.storm {
  background: var(--water);
  color: #fff;
}
.rain {
  display: flex;
  align-items: baseline;
  gap: var(--s2);
  color: var(--water);
}
.rain .big {
  color: var(--ink);
}
.zone h3 {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: var(--s2);
}
.bars {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 6px;
}
.bars li {
  display: grid;
  grid-template-columns: 76px 1fr 64px;
  align-items: center;
  gap: var(--s2);
  font-size: 13px;
}
.track {
  position: relative;
  height: 12px;
  background: var(--canvas);
  border-radius: var(--r-pill);
  overflow: hidden;
}
.fill {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: var(--r-pill);
  transition: width 0.6s ease, background 0.6s ease;
}
.mark {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1px;
  background: var(--ink);
  opacity: 0.35;
}
.mark.w {
  left: 60%;
}
.mark.d {
  left: 80%;
}
.val {
  text-align: right;
}
.airs {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s2);
}
.airs li {
  border: 1px solid var(--line);
  border-left-width: 4px;
  border-radius: 10px;
  padding: 8px 10px;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 6px;
}
.airs .name {
  width: 100%;
  font-size: 12px;
  color: var(--ink-muted);
}
.spark {
  width: 80px;
  height: 22px;
  margin-left: auto;
}
.spark polyline {
  fill: none;
  stroke: currentColor;
  stroke-width: 1.5;
}
.airs .spark {
  color: var(--ink-muted);
}
.raw {
  padding: var(--s4);
  display: grid;
  gap: var(--s2);
  align-content: start;
}
.raw ol {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
  font-size: 11.5px;
}
.raw li {
  display: grid;
  gap: 2px;
  padding: 6px 8px;
  background: var(--canvas);
  border-radius: 8px;
  overflow-wrap: anywhere;
}
.topic {
  color: var(--water);
}
@media (max-width: 1200px) {
  .grid,
  .zones {
    grid-template-columns: 1fr;
  }
}
</style>

<style>
.lpin {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: #fff;
  border: 3px solid var(--ring);
  display: grid;
  place-items: center;
  color: #111;
  transition: border-color 0.5s;
}
.pin-val {
  position: absolute;
  left: 24px;
  top: 4px;
  font: 500 11px var(--font-mono);
  background: rgb(255 255 255 / 0.9);
  padding: 0 4px;
  border-radius: 4px;
  white-space: nowrap;
}
.lpop button {
  margin-top: 6px;
  border: 0;
  background: #111;
  color: #fff;
  border-radius: 999px;
  padding: 5px 12px;
  cursor: pointer;
}
</style>
