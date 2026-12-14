<script setup lang="ts">
/*
 * Live simulation (#/live): the simulated sensors in real time, straight from the
 * MQTT broker, plus buttons that steer the simulation during a demo.
 */
import { computed, onMounted } from 'vue'
import { Pause, Play, Wifi, WifiOff } from 'lucide'
import { iconSvg } from '../lib/icon'
import { STATUS_HEX } from '../lib/status'
import DayStrip from './DayStrip.vue'
import EventFeed from './EventFeed.vue'
import LiveMap from './LiveMap.vue'
import NetworkDiagram from './NetworkDiagram.vue'
import ZoneDetail from './ZoneDetail.vue'
import ZoneControls from './ZoneControls.vue'
import SoundToggle from '../components/SoundToggle.vue'
import { LEVEL_WORD, ZONES, connect, controls, hhmm, level, limitsFor, live } from './liveStore'
import { SNAPSHOT } from '../data/backend'
import { basemap } from '../lib/basemap'
import BackButton from '../components/BackButton.vue'
import { homeHref, homeLabel } from '../lib/nav'

onMounted(connect)

const speeds = [30, 60, 120, 300]

const dateLabel = computed(() => {
  if (!live.clock) return 'Waiting for the simulator'
  const d = new Date(live.clock)
  return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' })
})

/* The sensors closest to (or past) their act-now level. */
const closest = computed(() =>
  Object.values(live.sensors)
    .filter((s) => (s.type === 'drain' || s.type === 'bin') && s.value !== null)
    .map((s) => ({ s, ratio: (s.value ?? 0) / limitsFor(s.type).danger, lv: level(s.type, s.value) }))
    .sort((a, b) => b.ratio - a.ratio)
    .slice(0, 6),
)
const zoneName = (id: string) => ZONES.find((z) => z.id === id)?.name ?? id
</script>

<template>
  <div class="live">
    <header class="panel top">
      <div class="brand">
        <h1>Live simulation</h1>
        <p class="label">Readings as they arrive at the MQTT broker</p>
      </div>

      <div class="clock">
        <span class="time mono">{{ hhmm(live.clock) }}<em v-if="live.paused" class="paused-tag">Paused</em></span>
        <span class="label">{{ dateLabel }}<template v-if="live.scenario"> · {{ live.scenario }}</template></span>
      </div>

      <div class="kpi">
        <span class="num mono">{{ live.perMinute }}</span>
        <span class="label">messages in the last minute</span>
      </div>

      <div class="right">
        <span class="tag sim">Simulated data</span>
        <span class="conn" :data-ok="live.connected" :title="live.url">
          <span v-html="iconSvg(live.connected ? Wifi : WifiOff, 14)" />
          {{ SNAPSHOT ? 'Recorded run, playing back' : live.connected ? 'Broker connected' : 'Connecting to broker…' }}
        </span>
        <BackButton />
        <a class="back" :href="homeHref()">{{ homeLabel() }}</a>
      </div>
    </header>

    <nav class="panel bar" aria-label="Demo controls">
      <div class="group">
        <button
          class="play"
          :class="{ paused: live.paused }"
          :disabled="SNAPSHOT"
          :title="live.paused ? 'Start the simulation again' : 'Freeze time: rain, drains and bins stop changing'"
          @click="live.paused ? controls.resume() : controls.pause()"
        >
          <span v-html="iconSvg(live.paused ? Play : Pause, 15)" />{{ live.paused ? 'Resume' : 'Pause' }}
        </button>
      </div>
      <div class="group">
        <span class="label">Speed</span>
        <div class="segmented" role="group" aria-label="Simulation speed">
          <button v-for="sp in speeds" :key="sp" :aria-pressed="live.speed === sp" @click="controls.speed(sp)">{{ sp }}×</button>
        </div>
      </div>
      <div class="group">
        <span class="label">Map</span>
        <div class="segmented" role="group" aria-label="Map background">
          <button :aria-pressed="basemap === 'street'" @click="basemap = 'street'">Street</button>
          <button :aria-pressed="basemap === 'satellite'" @click="basemap = 'satellite'">Satellite</button>
        </div>
      </div>
      <span v-if="SNAPSHOT" class="hint">Playback of a recorded run. The zone controls work when the system runs locally (make up).</span>
      <span v-else class="hint">Change the weather, bins and internet for each zone under its map. Click a bin or drain to empty or de-silt it.</span>
      <SoundToggle />
    </nav>

    <div class="stage">
      <section class="panel map-panel">
        <div v-for="(z, i) in ZONES" :key="z.id" class="zone-col">
          <LiveMap :zone="z.id" :legend="i === 0" />
          <ZoneControls :zone-id="z.id" :name="z.name" />
        </div>
      </section>

      <aside class="side">
        <section class="panel net">
          <h2>How readings travel</h2>
          <p class="label">Sensor → radio → gateway → internet → broker. Blue dots are radio packets; black dots reach the cloud.</p>
          <NetworkDiagram />
        </section>
        <section class="panel near">
          <h2>Closest to the limit</h2>
          <ul>
            <li v-for="{ s, ratio, lv } in closest" :key="s.id">
              <span class="who">
                <b>{{ s.place }}</b>
                <span class="label">{{ s.type === 'drain' ? 'Drain' : 'Bin' }} · {{ zoneName(s.zoneId) }}</span>
              </span>
              <span class="meter"><span :style="{ width: `${Math.min(ratio, 1.25) * 80}%`, background: STATUS_HEX[lv] }" /><i /></span>
              <span class="val mono">{{ Math.round(s.value ?? 0) }}%</span>
              <span class="word" :style="{ color: STATUS_HEX[lv] }">{{ LEVEL_WORD[lv] }}</span>
            </li>
            <li v-if="!closest.length" class="label">No readings yet.</li>
          </ul>
        </section>
      </aside>
    </div>

    <section class="panel strip">
      <div class="strip-head">
        <h2>The day so far</h2>
        <span class="label">Rain and the highest drain level in each zone, every 10 minutes</span>
      </div>
      <DayStrip />
    </section>

    <div class="bottom">
      <ZoneDetail v-for="z in ZONES" :key="z.id" :zone-id="z.id" :name="z.name" :kind="z.kind" @empty="controls.emptyBin" />
      <EventFeed />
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
h2 {
  font-size: 20px;
  font-weight: 500;
}
.top {
  display: grid;
  grid-template-columns: auto auto auto 1fr;
  align-items: center;
  gap: var(--s6);
  padding: var(--s4) var(--s5);
}
.brand h1 {
  font-size: 20px;
  font-weight: 500;
}
.clock {
  display: grid;
  border-left: 1px solid var(--line);
  padding-left: var(--s6);
}
.time {
  font-size: 44px;
  font-weight: 300;
  line-height: 1;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
}
.kpi {
  display: grid;
}
.kpi .num {
  font-size: 28px;
  font-weight: 300;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}
.right {
  justify-self: end;
  display: flex;
  align-items: center;
  gap: var(--s3);
}
.tag {
  border-radius: var(--r-pill);
  padding: 4px 10px;
  font-size: 12px;
  background: var(--canvas);
}
.conn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--danger);
}
.conn[data-ok='true'] {
  color: var(--safe);
}
.back {
  font-size: 13px;
  color: var(--ink);
  text-decoration: none;
  border: 1px solid var(--line);
  border-radius: var(--r-pill);
  padding: 5px 12px;
}
.back:hover {
  border-color: var(--ink);
}
.bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--s3) var(--s6);
  padding: var(--s3) var(--s5);
}
.group {
  display: flex;
  align-items: center;
  gap: var(--s2);
}
.group > button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 6px 14px;
  font-size: 13px;
  cursor: pointer;
}
.group > button:hover {
  border-color: var(--ink);
}
.group > button.play {
  background: var(--ink);
  border-color: var(--ink);
  color: #fff;
  font-weight: 500;
}
.group > button.play.paused {
  background: var(--safe);
  border-color: var(--safe);
}
.paused-tag {
  margin-left: 10px;
  font-style: normal;
  font-size: 13px;
  font-weight: 600;
  vertical-align: middle;
  padding: 3px 10px;
  border-radius: var(--r-pill);
  background: var(--watch-tint);
  color: var(--watch);
  font-family: var(--font-sans);
}
.group > button.on {
  background: var(--danger);
  border-color: var(--danger);
  color: #fff;
}
.stage {
  display: grid;
  grid-template-columns: 1fr 420px;
  gap: var(--s4);
  min-height: 640px;
}
.map-panel {
  padding: var(--s2);
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s2);
}
.zone-col {
  display: grid;
  grid-template-rows: 1fr auto;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  overflow: hidden;
}
.hint {
  margin-left: auto;
  font-size: 12px;
  color: var(--ink-muted);
}
.side {
  display: grid;
  gap: var(--s4);
  align-content: start;
}
.net,
.near {
  padding: var(--s5);
  display: grid;
  gap: var(--s2);
}
.near ul {
  list-style: none;
  margin: var(--s2) 0 0;
  padding: 0;
  display: grid;
  gap: var(--s3);
}
.near li {
  display: grid;
  grid-template-columns: 1fr 70px 40px 56px;
  align-items: center;
  gap: var(--s2);
  font-size: 13px;
}
.who {
  display: grid;
  min-width: 0;
}
.who b {
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.meter {
  position: relative;
  height: 8px;
  background: var(--canvas);
  border-radius: var(--r-pill);
}
.meter span {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: var(--r-pill);
  transition: width 0.8s ease;
}
.meter i {
  position: absolute;
  left: 80%;
  top: -3px;
  bottom: -3px;
  width: 1px;
  background: var(--ink);
}
.val {
  text-align: right;
}
.word {
  font-weight: 500;
  font-size: 12px;
}
.strip {
  padding: var(--s5);
  display: grid;
  gap: var(--s3);
}
.strip-head {
  display: flex;
  align-items: baseline;
  gap: var(--s3);
}
.bottom {
  display: grid;
  grid-template-columns: 1fr 1fr 400px;
  gap: var(--s4);
  align-items: start;
}
@media (max-width: 1280px) {
  .stage,
  .bottom {
    grid-template-columns: 1fr;
  }
  .top {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
