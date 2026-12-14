<script setup lang="ts">
/* One zone up close: rain, each drain as a small tank, each bin, the air sensors. */
import { computed } from 'vue'
import { STATUS_HEX } from '../lib/status'
import { LEVEL_WORD, hhmm, level, live, silentMinutes } from './liveStore'

const props = defineProps<{ zoneId: string; name: string; kind: string }>()

const sensors = computed(() => Object.values(live.sensors).filter((s) => s.zoneId === props.zoneId))
const drains = computed(() => sensors.value.filter((s) => s.type === 'drain'))
const bins = computed(() => sensors.value.filter((s) => s.type === 'bin'))
const airs = computed(() => sensors.value.filter((s) => s.type === 'air'))
const rain = computed(() => sensors.value.find((s) => s.type === 'rain'))
const gw = computed(() => Object.values(live.gateways).find((g) => g.zoneId === props.zoneId)!)
const silent = computed(() => silentMinutes(gw.value))
const link = computed(() => {
  if (gw.value.cloudLink === false) return { word: 'No internet', state: 'danger', note: `${gw.value.backlog} readings waiting on the gateway` }
  if (silent.value !== null && silent.value >= 3) return { word: 'Quiet', state: 'watch', note: `nothing received for ${silent.value} min` }
  if (gw.value.cloudLink === null) return { word: 'Waiting', state: 'offline', note: 'no data yet' }
  return { word: 'Online', state: 'safe', note: gw.value.stormMode ? 'storm mode: drains every minute' : 'drains every 5 min' }
})
const lastTs = computed(() => sensors.value.reduce<string | null>((m, s) => (s.ts && (!m || s.ts > m) ? s.ts : m), null))

const shortPlace = (p: string) => p.replace(/ (drain|culvert|stream|channel|bin bay)$/i, '')
function spark(values: number[], max: number) {
  if (values.length < 2) return ''
  return values.map((v, i) => `${((i / (values.length - 1)) * 72).toFixed(1)},${(20 - (Math.min(v, max) / max) * 20).toFixed(1)}`).join(' ')
}
</script>

<template>
  <section class="panel zone">
    <header>
      <div>
        <h2>{{ name }}</h2>
        <p class="label">{{ kind }} · last reading <span class="mono">{{ hhmm(lastTs) }}</span></p>
      </div>
      <span class="chip" :data-s="link.state" :title="link.note">
        <i :style="{ background: STATUS_HEX[link.state as 'safe'] }" />{{ link.word }}
      </span>
    </header>
    <p class="link-note">{{ link.note }}</p>

    <div class="rain">
      <span class="label">Rain now</span>
      <span class="hero mono">{{ rain?.value === null || rain?.value === undefined ? '–' : rain.value.toFixed(1) }}</span>
      <span class="label">mm/h</span>
    </div>

    <h3 class="label">Drains · water level</h3>
    <div class="tanks">
      <figure v-for="d in drains" :key="d.id" :title="`${d.id} ${d.place}`">
        <svg viewBox="0 0 54 78" class="tank" :data-s="level('drain', d.value)">
          <rect x="1" y="1" width="52" height="70" rx="7" class="shell" />
          <rect x="2" :y="71 - ((d.value ?? 0) / 100) * 69" width="50" :height="((d.value ?? 0) / 100) * 69" rx="5" class="water" />
          <line x1="0" x2="54" :y1="71 - 0.8 * 69" :y2="71 - 0.8 * 69" class="l80" />
          <line x1="0" x2="54" :y1="71 - 0.6 * 69" :y2="71 - 0.6 * 69" class="l60" />
          <text x="27" y="44" text-anchor="middle" class="tank-val">{{ d.value === null ? '–' : Math.round(d.value) }}</text>
        </svg>
        <figcaption>
          <span class="mono id">{{ d.id }}</span>
          <span class="where">{{ shortPlace(d.place) }}</span>
          <span class="word" :style="{ color: STATUS_HEX[level('drain', d.value)] }">{{ LEVEL_WORD[level('drain', d.value)] }}</span>
        </figcaption>
      </figure>
    </div>

    <h3 class="label">Bins · how full</h3>
    <ul class="bins">
      <li v-for="b in bins" :key="b.id" :title="b.place">
        <span class="mono id">{{ b.id }}</span>
        <span class="bar"><span :style="{ width: `${b.value ?? 0}%`, background: STATUS_HEX[level('bin', b.value)] }" /></span>
        <span class="mono v">{{ b.value === null ? 'no data' : `${Math.round(b.value)}%` }}</span>
        <button class="act" :class="{ busy: live.pending[b.id] }" :disabled="!!live.pending[b.id]" title="Send a collector (demo)" @click="$emit('empty', b.id)">
          {{ live.pending[b.id] ? 'Emptying…' : 'Empty' }}
        </button>
      </li>
    </ul>

    <h3 class="label">Air · PM2.5 (µg/m³, limit 35)</h3>
    <div class="airs">
      <div v-for="a in airs" :key="a.id" class="air">
        <span class="mono id">{{ a.id }}</span>
        <span class="num mono">{{ a.value === null ? '–' : Math.round(a.value) }}</span>
        <span class="word" :style="{ color: STATUS_HEX[level('air', a.value)] }">{{ LEVEL_WORD[level('air', a.value)] }}</span>
        <svg viewBox="0 0 72 20" class="spark"><polyline :points="spark(a.history, 160)" /></svg>
      </div>
    </div>
  </section>
</template>

<style scoped>
.zone {
  padding: var(--s5);
  display: grid;
  gap: var(--s3);
  align-content: start;
}
header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: var(--s3);
}
h2 {
  font-size: 20px;
  font-weight: 500;
}
.link-note {
  font-size: 12px;
  color: var(--ink-muted);
  margin-top: -8px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: var(--r-pill);
  padding: 4px 10px;
  font-size: 13px;
  background: var(--canvas);
  white-space: nowrap;
}
.chip i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.chip[data-s='danger'] {
  background: var(--danger-tint);
  color: var(--danger);
  font-weight: 500;
}
.rain {
  display: flex;
  align-items: baseline;
  gap: var(--s2);
}
.hero {
  font-size: 56px;
  font-weight: 300;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
}
h3 {
  margin-top: var(--s2);
}
.tanks {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--s3);
}
figure {
  margin: 0;
  display: grid;
  gap: 6px;
}
.tank {
  width: 100%;
  max-width: 72px;
}
.shell {
  fill: var(--canvas);
  stroke: var(--line);
  stroke-width: 1.5;
}
.tank[data-s='danger'] .shell {
  stroke: var(--danger);
  stroke-width: 2;
}
.tank[data-s='watch'] .shell {
  stroke: var(--watch);
}
.water {
  fill: var(--water);
  opacity: 0.8;
  transition: y 0.8s ease, height 0.8s ease;
}
.l80 {
  stroke: var(--danger);
  stroke-dasharray: 3 3;
}
.l60 {
  stroke: var(--watch);
  stroke-dasharray: 3 3;
}
.tank-val {
  font: 500 15px var(--font-mono);
  fill: var(--ink);
}
figcaption {
  display: grid;
  font-size: 11.5px;
  line-height: 1.35;
}
.id {
  font-size: 11px;
  color: var(--ink-muted);
}
.where {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.word {
  font-weight: 500;
}
.bins {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}
.bins li {
  display: grid;
  grid-template-columns: 70px 1fr 54px auto;
  align-items: center;
  gap: var(--s2);
  font-size: 13px;
}
.bar {
  height: 10px;
  background: var(--canvas);
  border-radius: var(--r-pill);
  overflow: hidden;
}
.bar span {
  display: block;
  height: 100%;
  border-radius: var(--r-pill);
  transition: width 0.8s ease, background 0.5s;
}
.v {
  text-align: right;
  font-size: 12px;
}
.act {
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  font-size: 11px;
  padding: 2px 8px;
  cursor: pointer;
  color: var(--ink-muted);
}
.act:hover {
  border-color: var(--ink);
  color: var(--ink);
}
.act.busy {
  border-color: var(--water);
  color: var(--water);
  cursor: progress;
}
.airs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s2);
}
.air {
  display: grid;
  grid-template-columns: auto 1fr;
  align-items: baseline;
  gap: 0 var(--s2);
  background: var(--canvas);
  border-radius: var(--r-card);
  padding: 10px 12px;
}
.air .id {
  grid-column: 1 / -1;
}
.num {
  font-size: 28px;
  font-weight: 300;
}
.spark {
  grid-column: 1 / -1;
  width: 100%;
  height: 20px;
}
.spark polyline {
  fill: none;
  stroke: var(--ink-muted);
  stroke-width: 1.2;
}
</style>
