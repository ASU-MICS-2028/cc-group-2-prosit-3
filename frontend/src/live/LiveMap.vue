<script setup lang="ts">
/*
 * The two pilot zones lit, the rest of Accra dimmed. Each sensor is a pin whose
 * ring takes its status colour; a thin ring ripples out each time a reading arrives.
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import L from 'leaflet'
import { CloudRain, Trash2, Waves, Wind } from 'lucide'
import { iconSvg } from '../lib/icon'
import { STATUS_HEX } from '../lib/status'
import { attachBasemap, basemap, dimStyle } from '../lib/basemap'
import { LEVEL_WORD, ZONES, controls, level, live, type LiveSensor } from './liveStore'

const props = defineProps<{ zone: string; legend?: boolean }>()
const el = ref<HTMLDivElement>()
let map: L.Map | undefined
const markers = new Map<string, { m: L.Marker; key: string }>()
let stopBasemap: (() => void) | undefined
let dim: L.Polygon | undefined
const ICONS = { drain: Waves, bin: Trash2, air: Wind, rain: CloudRain }
const UNIT = { drain: '%', bin: '%', air: 'µg/m³', rain: 'mm/h' }

function fmt(s: LiveSensor) {
  if (s.value === null) return ''
  return s.type === 'rain' ? s.value.toFixed(1) : String(Math.round(s.value))
}

function html(s: LiveSensor) {
  const st = level(s.type, s.value)
  // Same pin as the dashboard map (design brief: black circle, icon, status ring)
  const ripple = s.value !== null ? `<span class="ripple" style="--c:${STATUS_HEX[st]}"></span>` : ''
  const tag = s.value === null ? '' : `<span class="tag">${fmt(s)}</span>`
  return `<div class="pin" style="--ring:${STATUS_HEX[st]}">${iconSvg(ICONS[s.type], 13, 2)}${ripple}</div>${tag}`
}

function popup(s: LiveSensor) {
  const st = level(s.type, s.value)
  const val = s.value === null ? 'No reading yet' : `${fmt(s)} ${UNIT[s.type]} · <b style="color:${STATUS_HEX[st]}">${LEVEL_WORD[st]}</b>`
  const act =
    s.type === 'bin' ? `<button data-act="empty" data-id="${s.id}">Empty this bin</button>`
      : s.type === 'drain' ? `<button data-act="clean" data-id="${s.id}">De-silt this drain</button>` : ''
  return `<div class="pop"><span class="pid">${s.id}</span><b>${s.place}</b><span>${val}</span><span class="meta">battery ${s.battery ?? '?'}% · ${s.ts ? s.ts.slice(11, 16) : '--:--'}</span>${act}</div>`
}

function draw() {
  if (!map) return
  for (const s of Object.values(live.sensors)) {
    if (s.zoneId !== props.zone) continue
    const key = `${s.pulse}|${s.value}`
    const cur = markers.get(s.id)
    if (cur && cur.key === key) continue
    const icon = L.divIcon({ className: 'pin-wrap lm', html: html(s), iconSize: [30, 30], iconAnchor: [15, 15] })
    if (cur) {
      cur.m.setIcon(icon)
      cur.key = key
      if (cur.m.isPopupOpen()) cur.m.setPopupContent(popup(s))
    } else {
      const m = L.marker([s.lat, s.lng], { icon, title: `${s.id} ${s.place}` }).addTo(map)
      m.bindPopup(() => popup(s), { closeButton: false, offset: [0, -6] })
      markers.set(s.id, { m, key })
    }
  }
}


function onClick(e: MouseEvent) {
  const b = (e.target as HTMLElement).closest('button[data-act]') as HTMLButtonElement | null
  if (!b) return
  if (b.dataset.act === 'empty') controls.emptyBin(b.dataset.id!)
  else controls.cleanDrain(b.dataset.id!)
  map?.closePopup()
}

onMounted(() => {
  if (!el.value) return
  map = L.map(el.value, { zoomControl: false, attributionControl: true, zoomSnap: 0.25 })
  L.control.zoom({ position: 'topright' }).addTo(map)
  stopBasemap = attachBasemap(map, (b) => dim?.setStyle(dimStyle(b))) // street map or satellite
  const world: [number, number][] = [[85, -180], [85, 180], [-85, 180], [-85, -180]]
  dim = L.polygon([world, ...ZONES.map((z) => z.outline)], { stroke: false, ...dimStyle(basemap.value), interactive: false }).addTo(map)
  for (const z of ZONES) {
    L.polygon(z.outline, { color: '#111111', weight: 1.5, fill: false, interactive: false }).addTo(map)
    const top = z.outline.reduce((a, b) => (b[0] > a[0] ? b : a))
    L.marker(top, { interactive: false, icon: L.divIcon({ className: 'zone-label', html: `<span>${z.name}</span>`, iconSize: [0, 0] }) }).addTo(map)
  }
  const outline = ZONES.find((z) => z.id === props.zone)?.outline ?? ZONES[0].outline
  map.fitBounds(L.latLngBounds(outline), { padding: [36, 36], maxZoom: 17 })
  draw()
  el.value.addEventListener('click', onClick)
})
onBeforeUnmount(() => {
  stopBasemap?.()
  map?.remove()
})
watch(() => Object.values(live.sensors).map((s) => s.pulse).join(), draw)
</script>

<template>
  <div class="wrap">
    <div ref="el" class="map" />
    <div v-if="legend" class="legend">
      <span><i style="background: #2f9e55" />Normal</span>
      <span><i style="background: #d9901a" />Watch</span>
      <span><i style="background: #c9482d" />Act now</span>
      <span><i style="background: #a3a3a0" />No data</span>
      <span class="sep" />
      <span v-html="iconSvg(Waves, 13) + ' Drain'" />
      <span v-html="iconSvg(Trash2, 13) + ' Bin'" />
      <span v-html="iconSvg(Wind, 13) + ' Air'" />
      <span v-html="iconSvg(CloudRain, 13) + ' Rain'" />
    </div>
  </div>
</template>

<style scoped>
.wrap {
  position: relative;
  height: 100%;
  min-height: 300px;
}
.map {
  position: absolute;
  inset: 0;
  border-radius: var(--r-card);
}
.legend {
  position: absolute;
  left: 12px;
  bottom: 12px;
  z-index: 500;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  background: var(--surface);
  border-radius: var(--r-card);
  padding: 8px 12px;
  font-size: 12px;
  max-width: calc(100% - 24px);
}
.legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.legend i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.legend .sep {
  width: 1px;
  height: 14px;
  background: var(--line);
}
</style>

<style>
.lm .tag {
  position: absolute;
  left: 34px;
  top: 7px;
  font: 500 11px var(--font-mono);
  background: #fff;
  border-radius: 4px;
  padding: 0 4px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.lm .ripple {
  position: absolute;
  inset: -5px;
  border-radius: 50%;
  border: 1.5px solid var(--c);
  animation: lm-ripple 1.1s ease-out forwards;
  pointer-events: none;
}
@keyframes lm-ripple {
  from {
    transform: scale(1);
    opacity: 0.7;
  }
  to {
    transform: scale(2.4);
    opacity: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .lm .ripple {
    display: none;
  }
}
.leaflet-popup-content-wrapper {
  border-radius: 12px;
  box-shadow: none;
  border: 1px solid #e5e5e1;
}
.pop {
  display: grid;
  gap: 2px;
  font: 13px var(--font-sans);
  min-width: 170px;
}
.pop .pid,
.pop .meta {
  font: 11px var(--font-mono);
  color: #6b6b68;
}
.pop button {
  margin-top: 8px;
  border: 0;
  background: #111;
  color: #fff;
  border-radius: 999px;
  padding: 6px 12px;
  cursor: pointer;
  justify-self: start;
}
</style>
