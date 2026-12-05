<script setup lang="ts">
/*
 * The simulated day so far, one band per zone: rain as bars (blue), the highest
 * drain level as a line, the 80% "act now" level dashed, and internet outages hatched.
 */
import { computed } from 'vue'
import { ZONES, live } from './liveStore'

const W = 1200
const LEFT = 120
const RIGHT = 16
const BAND = 64
const GAP = 18
const TOP = 8
const plotW = W - LEFT - RIGHT
const x = (minute: number) => LEFT + (minute / 1440) * plotW

const bands = computed(() =>
  ZONES.map((z, i) => {
    const y0 = TOP + i * (BAND + GAP)
    const rows = live.timeline[z.id] ?? []
    const drainPts = rows
      .filter((b) => b.drainMax !== null)
      .map((b) => `${x(b.t + 5).toFixed(1)},${(y0 + BAND - (Math.min(b.drainMax!, 100) / 100) * BAND).toFixed(1)}`)
      .join(' ')
    const bars = rows.map((b) => ({
      x: x(b.t) + 0.5,
      h: (Math.min(b.rain, 40) / 40) * BAND * 0.9,
      y0,
    }))
    const outages = live.outages
      .filter((o) => o.zoneId === z.id)
      .map((o) => ({ x: x(o.start), w: Math.max(2, x(Math.min(o.end, 1440)) - x(o.start)) }))
    const peak = rows.reduce((m, b) => Math.max(m, b.drainMax ?? 0), 0)
    return { ...z, y0, drainPts, bars, outages, peak }
  }),
)
const H = TOP + ZONES.length * (BAND + GAP) + 14
const nowX = computed(() => (live.clock ? x(Number(live.clock.slice(11, 13)) * 60 + Number(live.clock.slice(14, 16))) : null))
const ticks = [0, 3, 6, 9, 12, 15, 18, 21, 24]
const barW = plotW / 144 - 1
</script>

<template>
  <svg :viewBox="`0 0 ${W} ${H}`" class="strip" role="img" aria-label="Today so far: rain and highest drain level per zone, with internet outages">
    <defs>
      <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="6" stroke="#c9482d" stroke-width="1.2" opacity="0.45" />
      </pattern>
    </defs>
    <g v-for="b in bands" :key="b.id">
      <text :x="0" :y="b.y0 + 18" class="name">{{ b.name }}</text>
      <text :x="0" :y="b.y0 + 34" class="sub">peak drain {{ Math.round(b.peak) }}%</text>
      <rect :x="LEFT" :y="b.y0" :width="plotW" :height="BAND" class="bg" />
      <rect v-for="(o, i) in b.outages" :key="i" :x="o.x" :y="b.y0" :width="o.w" :height="BAND" fill="url(#hatch)" />
      <text v-for="(o, i) in b.outages" :key="`t${i}`" :x="o.x + 4" :y="b.y0 + 11" class="out">no internet</text>
      <rect v-for="(bar, i) in b.bars" :key="`r${i}`" :x="bar.x" :y="b.y0 + BAND - bar.h" :width="barW" :height="bar.h" class="rain" />
      <line :x1="LEFT" :x2="LEFT + plotW" :y1="b.y0 + BAND * 0.2" :y2="b.y0 + BAND * 0.2" class="limit" />
      <polyline :points="b.drainPts" class="drain" />
    </g>
    <g>
      <template v-for="t in ticks" :key="t">
        <line :x1="x(t * 60)" :x2="x(t * 60)" :y1="H - 14" :y2="H - 10" class="tick" />
        <text :x="x(t * 60)" :y="H - 1" class="sub" text-anchor="middle">{{ String(t).padStart(2, '0') }}:00</text>
      </template>
    </g>
    <line v-if="nowX" :x1="nowX" :x2="nowX" :y1="TOP - 4" :y2="H - 12" class="now" />
  </svg>
  <div class="key">
    <span><i class="sw rain" /> Rain (mm/h)</span>
    <span><i class="sw drain" /> Highest drain level</span>
    <span><i class="sw limit" /> 80% act-now level</span>
    <span><i class="sw out" /> Internet cut</span>
  </div>
</template>

<style scoped>
.strip {
  width: 100%;
  display: block;
}
.name {
  font-size: 14px;
  font-weight: 500;
  fill: var(--ink);
}
.sub {
  font-size: 11px;
  fill: var(--ink-muted);
  font-family: var(--font-mono);
}
.out {
  font-size: 10px;
  fill: var(--danger);
  font-family: var(--font-mono);
}
.bg {
  fill: var(--canvas);
  rx: 6px;
}
.rain {
  fill: var(--water);
  opacity: 0.75;
}
.drain {
  fill: none;
  stroke: var(--ink);
  stroke-width: 1.6;
  stroke-linejoin: round;
}
.limit {
  stroke: var(--danger);
  stroke-dasharray: 4 4;
  stroke-width: 1;
}
.tick {
  stroke: var(--ink-muted);
}
.now {
  stroke: var(--ink);
  stroke-width: 1;
}
.key {
  display: flex;
  gap: var(--s5);
  font-size: 12px;
  color: var(--ink-muted);
  margin-top: var(--s2);
  flex-wrap: wrap;
}
.key span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.sw {
  display: inline-block;
  width: 14px;
  height: 8px;
  border-radius: 2px;
}
.sw.rain {
  background: var(--water);
}
.sw.drain {
  height: 2px;
  background: var(--ink);
}
.sw.limit {
  height: 0;
  border-top: 1.5px dashed var(--danger);
}
.sw.out {
  background: repeating-linear-gradient(45deg, rgb(201 72 45 / 0.45) 0 1px, transparent 1px 4px);
  height: 10px;
}
</style>
