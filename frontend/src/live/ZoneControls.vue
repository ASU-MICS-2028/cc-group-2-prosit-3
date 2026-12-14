<script setup lang="ts">
/*
 * Demo controls for one zone, shown right under that zone's map so the effect is easy to follow.
 * Each row is a set of options; the highlighted one is what the simulator is doing now
 * (the simulator reports it back, so everyone watching sees the same state).
 */
import { computed } from 'vue'
import { CloudDrizzle, CloudLightning, RotateCcw, Sun, Trash2, Truck, Wifi, WifiOff } from 'lucide'
import { iconSvg } from '../lib/icon'
import { SNAPSHOT } from '../data/backend'
import { controls, live, type WasteMode, type WeatherMode } from './liveStore'

const props = defineProps<{ zoneId: string; name: string }>()

const state = computed(() => live.zoneControls[props.zoneId] ?? { weather: 'natural', waste: 'normal' })
const gateway = computed(() => Object.values(live.gateways).find((g) => g.zoneId === props.zoneId))
const online = computed(() => gateway.value?.cloudLink !== false)
const rainNow = computed(() => live.rain[props.zoneId] ?? 0)
const binFill = computed(() => {
  const v = Object.values(live.sensors).filter((s) => s.zoneId === props.zoneId && s.type === 'bin' && s.value !== null).map((s) => s.value as number)
  return v.length ? Math.round(v.reduce((a, b) => a + b, 0) / v.length) : null
})

const weatherOptions: { mode: WeatherMode; label: string; icon: typeof Sun; tip: string }[] = [
  { mode: 'natural', label: 'Natural', icon: RotateCcw, tip: "Follow the day's own weather" },
  { mode: 'dry', label: 'Dry', icon: Sun, tip: 'Stop all rain' },
  { mode: 'rain', label: 'Rain', icon: CloudDrizzle, tip: 'Steady rain, about 12 mm/h' },
  { mode: 'downpour', label: 'Downpour', icon: CloudLightning, tip: 'Heavy rain, about 40 mm/h' },
]
const wasteOptions: { mode: WasteMode; label: string; tip: string }[] = [
  { mode: 'normal', label: 'Normal use', tip: 'Bins fill at the usual rate' },
  { mode: 'heavy', label: 'Heavy use', tip: 'Bins fill fast, about 1% every simulated minute, like a busy market day' },
]

function setInternet(on: boolean) {
  const gid = gateway.value?.id
  if (!gid || on === online.value) return
  if (on) controls.restore(gid)
  else controls.outage(gid, 60)
}
</script>

<template>
  <section class="zc" :aria-label="`Controls for ${name}`">
    <header>
      <h3>{{ name }}</h3>
      <div class="now">
        <span :data-on="rainNow > 0.5" title="Rain right now">
          <span v-html="iconSvg(CloudDrizzle, 14)" /><b class="mono">{{ rainNow.toFixed(1) }}</b> mm/h
        </span>
        <span title="Average bin fill in this zone">
          <span v-html="iconSvg(Trash2, 14)" /><b class="mono">{{ binFill ?? '–' }}</b>{{ binFill === null ? '' : '%' }} full
        </span>
        <span :data-bad="!online" title="Gateway's internet link">
          <span v-html="iconSvg(online ? Wifi : WifiOff, 14)" />{{ online ? 'Online' : 'Offline' }}
        </span>
      </div>
    </header>

    <div class="row">
      <span class="label">Weather</span>
      <div class="seg weather" role="radiogroup" :aria-label="`Weather over ${name}`">
        <button
          v-for="o in weatherOptions"
          :key="o.mode"
          role="radio"
          :aria-checked="state.weather === o.mode"
          :data-mode="o.mode"
          :disabled="SNAPSHOT"
          :title="o.tip"
          @click="controls.weather(zoneId, o.mode)"
        >
          <span v-html="iconSvg(o.icon, 14)" />{{ o.label }}
        </button>
      </div>
    </div>

    <div class="row">
      <span class="label">Bins</span>
      <div class="seg waste" role="radiogroup" :aria-label="`Bin use in ${name}`">
        <button
          v-for="o in wasteOptions"
          :key="o.mode"
          role="radio"
          :aria-checked="state.waste === o.mode"
          :data-mode="o.mode"
          :disabled="SNAPSHOT"
          :title="o.tip"
          @click="controls.waste(zoneId, o.mode)"
        >
          {{ o.label }}
        </button>
      </div>
      <button class="action" :disabled="SNAPSHOT" title="The collection crew empties every bin in this zone" @click="controls.emptyZone(zoneId)">
        <span v-html="iconSvg(Truck, 14)" />Empty all bins
      </button>
    </div>

    <div class="row">
      <span class="label">Internet</span>
      <div class="seg net" role="radiogroup" :aria-label="`Internet at ${name}`">
        <button role="radio" :aria-checked="online" data-mode="online" :disabled="SNAPSHOT" @click="setInternet(true)">
          <span v-html="iconSvg(Wifi, 14)" />Online
        </button>
        <button role="radio" :aria-checked="!online" data-mode="cut" :disabled="SNAPSHOT" title="The gateway keeps readings and sends them when the link returns" @click="setInternet(false)">
          <span v-html="iconSvg(WifiOff, 14)" />Cut
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.zc {
  display: grid;
  gap: 10px;
  padding: var(--s3) var(--s3) var(--s3);
  border-top: 1px solid var(--line);
  container-type: inline-size;
}
header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--s2);
}
h3 {
  font-size: 15px;
  font-weight: 600;
}
.now {
  display: flex;
  flex-wrap: wrap;
  gap: var(--s3);
  font-size: 12px;
  color: var(--ink-muted);
}
.now > span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.now b {
  color: var(--ink);
  font-weight: 600;
}
.now [data-on='true'] {
  color: var(--water);
}
.now [data-bad='true'] {
  color: var(--danger);
  font-weight: 600;
}
.row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--s2);
}
.row > .label {
  width: 58px;
  font-size: 12px;
}
.seg {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 3px;
  background: var(--canvas);
  border-radius: var(--r-pill);
}
.seg button,
.action {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 0;
  background: transparent;
  padding: 5px 11px;
  border-radius: var(--r-pill);
  font-size: 12.5px;
  color: var(--ink);
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.seg button:hover:not([aria-checked='true']):not(:disabled) {
  background: var(--surface);
}
.seg button[aria-checked='true'] {
  background: var(--ink);
  color: #fff;
}
.seg button[aria-checked='true'][data-mode='dry'] {
  background: var(--watch);
}
.seg button[aria-checked='true'][data-mode='rain'] {
  background: var(--water);
}
.seg button[aria-checked='true'][data-mode='downpour'] {
  background: #2f5f8f;
}
.seg button[aria-checked='true'][data-mode='heavy'] {
  background: var(--watch);
}
.seg button[aria-checked='true'][data-mode='online'] {
  background: var(--safe);
}
.seg button[aria-checked='true'][data-mode='cut'] {
  background: var(--danger);
}
.action {
  border: 1px solid var(--line);
  background: var(--surface);
}
.action:hover:not(:disabled) {
  border-color: var(--ink);
}
button:disabled {
  opacity: 0.5;
  cursor: default;
}
/* Narrow zone cards (two maps side by side on a small screen): label above, options full width */
@container (max-width: 460px) {
  .row > .label {
    width: 100%;
  }
  .seg {
    border-radius: var(--r-card);
  }
  .seg button,
  .action {
    padding: 5px 9px;
  }
  header {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
  }
}
</style>
