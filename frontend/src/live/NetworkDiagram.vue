<script setup lang="ts">
/*
 * How a reading travels: sensors -> (LoRaWAN radio) -> gateway -> (internet) -> broker.
 * Dots move when messages really move. When a zone's internet is cut, packets pile
 * up at its gateway (the backlog) and the uplink turns into a broken line.
 */
import { computed } from 'vue'
import { STATUS_HEX } from '../lib/status'
import { ZONES, level, live, silentMinutes } from './liveStore'

const ROW_Y: Record<string, number> = { makola: 62, 'east-legon': 178 }
const GW_X = 160
const CLOUD = { x: 300, y: 120 }

const rows = computed(() =>
  ZONES.map((z) => {
    const y = ROW_Y[z.id] ?? 62
    const sensors = Object.values(live.sensors).filter((s) => s.zoneId === z.id)
    const gw = Object.values(live.gateways).find((g) => g.zoneId === z.id)!
    const dots = sensors.map((s, i) => ({
      id: s.id,
      x: 18 + (i % 4) * 20,
      y: y - 22 + Math.floor(i / 4) * 22,
      color: STATUS_HEX[level(s.type, s.value)],
    }))
    const cut = gw.cloudLink === false
    const silent = silentMinutes(gw)
    return { ...z, y, dots, gw, cut, silent }
  }),
)

function packetStyle(p: { zoneId: string; leg: string; slot: number }) {
  const r = rows.value.find((x) => x.id === p.zoneId)
  if (!r) return {}
  if (p.leg === 'radio') {
    const d = r.dots[p.slot] ?? r.dots[0]
    return { '--x0': `${d.x}px`, '--y0': `${d.y}px`, '--dx': `${GW_X - d.x}px`, '--dy': `${r.y - d.y}px` }
  }
  return { '--x0': `${GW_X + 70}px`, '--y0': `${r.y}px`, '--dx': `${CLOUD.x - GW_X - 70}px`, '--dy': `${CLOUD.y - r.y}px` }
}
</script>

<template>
  <svg class="net" viewBox="0 0 400 240" role="img" aria-label="Sensors send readings by radio to their zone's gateway, which forwards them over the internet to the MQTT broker.">
    <!-- uplinks first so packets and nodes sit on top -->
    <g v-for="r in rows" :key="`link-${r.id}`">
      <line :x1="96" :y1="r.y" :x2="GW_X" :y2="r.y" class="radio-link" />
      <path
        :d="`M ${GW_X + 70} ${r.y} C ${GW_X + 105} ${r.y}, ${CLOUD.x - 35} ${CLOUD.y}, ${CLOUD.x} ${CLOUD.y}`"
        class="uplink"
        :class="{ cut: r.cut }"
      />
      <g v-if="r.cut" :transform="`translate(${(GW_X + 70 + CLOUD.x) / 2 - 6}, ${(r.y + CLOUD.y) / 2 - 6})`">
        <line x1="0" y1="0" x2="12" y2="12" class="x" />
        <line x1="12" y1="0" x2="0" y2="12" class="x" />
      </g>
      <text :x="(96 + GW_X) / 2" :y="r.y - 6" class="tiny" text-anchor="middle">radio</text>
    </g>

    <!-- packets in flight -->
    <circle
      v-for="p in live.packets"
      :key="p.id"
      r="3"
      class="pkt"
      :class="[p.leg, { stop: p.leg === 'uplink' && rows.find((r) => r.id === p.zoneId)?.cut }]"
      :style="packetStyle(p)"
    />

    <!-- sensors -->
    <g v-for="r in rows" :key="`zone-${r.id}`">
      <text x="18" :y="r.y - 36" class="zone">{{ r.name }}</text>
      <circle v-for="d in r.dots" :key="d.id" :cx="d.x" :cy="d.y" r="5.5" :fill="d.color" class="dot"><title>{{ d.id }}</title></circle>

      <!-- gateway -->
      <rect :x="GW_X" :y="r.y - 17" width="70" height="34" rx="8" class="node" :class="{ cut: r.cut }" />
      <text :x="GW_X + 35" :y="r.y - 2" class="node-label" text-anchor="middle">{{ r.gw.id }}</text>
      <text :x="GW_X + 35" :y="r.y + 10" class="tiny" text-anchor="middle">{{ r.gw.stormMode ? 'storm mode' : 'gateway' }}</text>
      <g v-if="r.gw.backlog > 0">
        <rect :x="GW_X + 8" :y="r.y + 21" width="54" height="17" rx="8.5" class="backlog" />
        <text :x="GW_X + 35" :y="r.y + 33" class="backlog-text" text-anchor="middle">{{ r.gw.backlog }} saved</text>
      </g>
    </g>

    <!-- broker -->
    <rect :x="CLOUD.x" :y="CLOUD.y - 26" width="84" height="52" rx="10" class="node cloud" />
    <text :x="CLOUD.x + 42" :y="CLOUD.y - 6" class="node-label inv" text-anchor="middle">Broker</text>
    <text :x="CLOUD.x + 42" :y="CLOUD.y + 8" class="tiny inv" text-anchor="middle">MQTT · cloud</text>
    <text :x="CLOUD.x + 42" :y="CLOUD.y + 44" class="tiny" text-anchor="middle">→ ingest → database</text>
  </svg>
</template>

<style scoped>
.net {
  width: 100%;
  height: auto;
  display: block;
}
.zone {
  font-size: 12px;
  font-weight: 500;
  fill: var(--ink);
}
.tiny {
  font-size: 9.5px;
  fill: var(--ink-muted);
  font-family: var(--font-mono);
}
.tiny.inv {
  fill: #cfcfcb;
}
.dot {
  stroke: #fff;
  stroke-width: 1.5;
  transition: fill 0.5s;
}
.radio-link {
  stroke: var(--line);
  stroke-width: 1.5;
  stroke-dasharray: 2 4;
}
.uplink {
  fill: none;
  stroke: var(--ink);
  stroke-width: 1.5;
  transition: stroke 0.3s;
}
.uplink.cut {
  stroke: var(--danger);
  stroke-dasharray: 5 5;
}
.x {
  stroke: var(--danger);
  stroke-width: 2.5;
  stroke-linecap: round;
}
.node {
  fill: var(--surface);
  stroke: var(--ink);
  stroke-width: 1.5;
}
.node.cut {
  stroke: var(--danger);
}
.node.cloud {
  fill: var(--ink);
}
.node-label {
  font: 500 10.5px var(--font-mono);
  fill: var(--ink);
}
.node-label.inv {
  fill: #fff;
  font-family: var(--font-sans);
  font-size: 12px;
}
.backlog {
  fill: var(--danger);
}
.backlog-text {
  font: 500 9.5px var(--font-mono);
  fill: #fff;
}
.pkt {
  cx: 0;
  cy: 0;
  transform: translate(var(--x0), var(--y0));
  animation: travel 0.9s ease-in forwards;
}
.pkt.radio {
  fill: var(--water);
}
.pkt.uplink {
  fill: var(--ink);
}
.pkt.stop {
  animation: travel-stop 0.9s ease-in forwards;
}
@keyframes travel {
  from {
    transform: translate(var(--x0), var(--y0));
    opacity: 1;
  }
  85% {
    opacity: 1;
  }
  to {
    transform: translate(calc(var(--x0) + var(--dx)), calc(var(--y0) + var(--dy)));
    opacity: 0;
  }
}
@keyframes travel-stop {
  from {
    transform: translate(var(--x0), var(--y0));
  }
  to {
    transform: translate(calc(var(--x0) + var(--dx) * 0.3), calc(var(--y0) + var(--dy) * 0.3));
    opacity: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .pkt {
    display: none;
  }
}
</style>
