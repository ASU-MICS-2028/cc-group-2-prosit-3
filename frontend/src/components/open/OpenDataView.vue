<script setup lang="ts">
/*
 * Open data portal (public, no login): zone status in plain words, SDG 11 indicators,
 * and hourly zone averages to download (CC BY 4.0).
 * Zone level only, delayed by one hour, nothing about any person or device.
 * All numbers come from SIMULATED sensors in this prototype.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../../data/backend'
import { ZONES } from '../../data/mock'
import { STATUS_HEX } from '../../lib/status'
import BackButton from '../BackButton.vue'
import { homeHref, homeLabel } from '../../lib/nav'

interface ZoneStatus {
  zoneId: string
  zoneName: string
  flood: { status: keyof typeof STATUS_HEX; words: string }
  air: { status: keyof typeof STATUS_HEX; words: string; pm25: number | null }
}
interface SdgZone {
  zoneId: string
  pm25Mean: number | null
  airDaysOverWho24h: number
  airDays: number
  binFullShare: number | null
  binsEmptied: number
  floodHours: number
  peopleWarned: number
}
interface Sdg {
  period: { from: string; to: string; days: number }
  guidelines: { pm25Annual: number; pm25Daily: number }
  zones: SdgZone[]
}
interface HourRow {
  hour: string
  zoneId: string
  type: string
  avg: number
  max: number
  readings: number
}

const status = ref<ZoneStatus[]>([])
const sdg = ref<Sdg | null>(null)
const rows = ref<HourRow[]>([])
const days = ref(30)
const failed = ref(false)

const zoneName = (id: string) => ZONES.find((z) => z.id === id)?.name ?? id

async function load() {
  try {
    const [st, s, h] = await Promise.all([
      Promise.all(ZONES.map((z) => api<ZoneStatus>(`/zones/${z.id}/status`))),
      api<Sdg>(`/open/sdg?days=${days.value}`),
      api<{ rows: HourRow[] }>('/open/hourly?days=1'),
    ])
    status.value = st
    sdg.value = s
    rows.value = h.rows
    failed.value = false
  } catch {
    failed.value = true
  }
}
let timer: number | undefined
onMounted(() => {
  load()
  timer = window.setInterval(load, 30_000)
})
onBeforeUnmount(() => window.clearInterval(timer))

// The last 24 hours as a small table: one row per zone and sensor type, the latest hour first.
const latestHour = computed(() => rows.value.at(-1)?.hour)
const latestRows = computed(() => rows.value.filter((r) => r.hour === latestHour.value))
const UNIT: Record<string, string> = { drain: '% full', bin: '% full', air: 'µg/m³ PM2.5', rain: 'mm/h' }
const TYPE: Record<string, string> = { drain: 'Drains', bin: 'Bins', air: 'Air', rain: 'Rain' }

const pct = (x: number | null) => (x === null ? '–' : `${Math.round(x * 100)}%`)
const dateText = (iso?: string) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')
</script>

<template>
  <div class="open">
    <header class="head">
      <div>
        <p class="label">SmartCity Accra · open data</p>
        <h1>How are East Legon and Makola doing?</h1>
        <p class="label">
          Zone averages only, published one hour late. No names, phone numbers or device IDs.
          <b>Prototype: every number here comes from simulated sensors.</b>
        </p>
      </div>
      <div class="head-actions">
        <BackButton />
        <a class="btn outline" :href="homeHref()">{{ homeLabel() }}</a>
      </div>
    </header>

    <p v-if="failed" class="panel note">The open data service is not reachable right now. Start the backend (make up) and reload.</p>

    <!-- Right now, in plain words -->
    <section class="grid2">
      <article v-for="z in status" :key="z.zoneId" class="panel zone">
        <h2 class="title">{{ z.zoneName }}</h2>
        <div class="pair">
          <span class="label">Flooding</span>
          <span class="chip" :style="{ color: STATUS_HEX[z.flood.status], borderColor: STATUS_HEX[z.flood.status] }">
            <i :style="{ background: STATUS_HEX[z.flood.status] }" />{{ z.flood.words }}
          </span>
        </div>
        <div class="pair">
          <span class="label">Air</span>
          <span class="chip" :style="{ color: STATUS_HEX[z.air.status], borderColor: STATUS_HEX[z.air.status] }">
            <i :style="{ background: STATUS_HEX[z.air.status] }" />{{ z.air.words }}
            <template v-if="z.air.pm25 !== null"> · PM2.5 {{ z.air.pm25 }}</template>
          </span>
        </div>
      </article>
    </section>

    <!-- SDG 11 -->
    <section v-if="sdg" class="panel sdg">
      <div class="sdg-head">
        <div>
          <h2 class="title">SDG 11: Sustainable cities</h2>
          <p class="label">
            {{ dateText(sdg.period.from) }} to {{ dateText(sdg.period.to) }}. Local stand-ins for the official
            indicators, which are measured nationally once a year. Simulated data.
          </p>
        </div>
        <div class="segmented" role="group" aria-label="Period">
          <button v-for="d in [7, 30, 90]" :key="d" :aria-pressed="days === d" @click="days = d; load()">{{ d }} days</button>
        </div>
      </div>

      <table>
        <thead>
          <tr>
            <th>Indicator</th>
            <th v-for="z in sdg.zones" :key="z.zoneId">{{ zoneName(z.zoneId) }}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>
              <b>11.6.2</b> Air quality: average PM2.5
              <span class="label">WHO guideline {{ sdg.guidelines.pm25Annual }} µg/m³ (yearly)</span>
            </td>
            <td v-for="z in sdg.zones" :key="z.zoneId" class="num">{{ z.pm25Mean ?? '–' }} <span class="label">µg/m³</span></td>
          </tr>
          <tr>
            <td>
              <b>11.6.2</b> Days above the WHO daily guideline
              <span class="label">{{ sdg.guidelines.pm25Daily }} µg/m³ over 24 hours</span>
            </td>
            <td v-for="z in sdg.zones" :key="z.zoneId" class="num">{{ z.airDaysOverWho24h }} of {{ z.airDays }}</td>
          </tr>
          <tr>
            <td>
              <b>11.6.1</b> Waste not under control
              <span class="label">share of hours a bin was over 90% full (lower is better)</span>
            </td>
            <td v-for="z in sdg.zones" :key="z.zoneId" class="num">{{ pct(z.binFullShare) }}</td>
          </tr>
          <tr>
            <td>
              <b>11.6.1</b> Bins emptied through the platform
              <span class="label">collections confirmed in the collector app</span>
            </td>
            <td v-for="z in sdg.zones" :key="z.zoneId" class="num">{{ z.binsEmptied }}</td>
          </tr>
          <tr>
            <td>
              <b>11.5</b> Hours with a drain at flood level
              <span class="label">any drain 80% full or more</span>
            </td>
            <td v-for="z in sdg.zones" :key="z.zoneId" class="num">{{ z.floodHours }}</td>
          </tr>
          <tr>
            <td>
              <b>11.5</b> People warned by SMS
              <span class="label">approved alerts delivered</span>
            </td>
            <td v-for="z in sdg.zones" :key="z.zoneId" class="num">{{ z.peopleWarned.toLocaleString() }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- Download -->
    <section class="panel data">
      <div class="sdg-head">
        <div>
          <h2 class="title">Hourly zone averages</h2>
          <p class="label">Licence CC BY 4.0. Latest published hour: {{ latestHour?.slice(11, 16) ?? '–' }} (one hour behind).</p>
        </div>
        <div class="links">
          <a class="btn outline" href="/api/v1/open/hourly?days=7&format=csv">Download 7 days (CSV)</a>
          <a class="btn outline" href="/api/v1/open/hourly?days=90&format=csv">90 days (CSV)</a>
          <a class="btn outline" href="/api/v1/open/hourly?days=7" target="_blank" rel="noopener">JSON</a>
        </div>
      </div>
      <table v-if="latestRows.length">
        <thead>
          <tr><th>Zone</th><th>Type</th><th>Average</th><th>Highest</th><th>Readings</th></tr>
        </thead>
        <tbody>
          <tr v-for="r in latestRows" :key="r.zoneId + r.type">
            <td>{{ zoneName(r.zoneId) }}</td>
            <td>{{ TYPE[r.type] ?? r.type }}</td>
            <td class="num">{{ r.avg }} <span class="label">{{ UNIT[r.type] }}</span></td>
            <td class="num">{{ r.max }}</td>
            <td class="num">{{ r.readings }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- Archive: daily indicators from the MapReduce batch layer -->
    <section class="panel data">
      <div class="sdg-head">
        <div>
          <h2 class="title">Daily indicators, full archive</h2>
          <p class="label">
            One row per zone per day: mean PM2.5, days over the WHO 24-hour guideline, bin-full share,
            flood drain-hours, rain and sensor uptime. Worked out from every stored reading by our
            MapReduce batch jobs. Licence CC BY 4.0.
          </p>
        </div>
        <div class="links">
          <a class="btn outline" href="/api/v1/open/daily?format=csv">Download all days (CSV)</a>
          <a class="btn outline" href="/api/v1/open/daily" target="_blank" rel="noopener">JSON</a>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.head-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  align-self: start;
}
.open {
  max-width: 1080px;
  margin: 0 auto;
  padding: var(--s6) var(--s5);
  display: flex;
  flex-direction: column;
  gap: var(--s5);
}
.head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--s5);
}
h1 {
  font-size: 28px;
  font-weight: 600;
  letter-spacing: -0.02em;
  margin: var(--s1) 0 var(--s2);
}
.grid2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: var(--s4);
}
.zone {
  padding: var(--s5);
  display: flex;
  flex-direction: column;
  gap: var(--s3);
}
.pair {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: var(--s2);
  padding: 4px 12px;
  border: 1px solid;
  border-radius: var(--r-pill);
  font-size: 14px;
  font-weight: 500;
}
.chip i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.sdg,
.data {
  padding: var(--s5);
}
.sdg-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--s4);
  margin-bottom: var(--s4);
  flex-wrap: wrap;
}
.links {
  display: flex;
  gap: var(--s2);
  flex-wrap: wrap;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}
th {
  text-align: left;
  font-weight: 500;
  color: var(--ink-muted);
  padding: var(--s2) var(--s3);
  border-bottom: 1px solid var(--line);
}
td {
  padding: var(--s3);
  border-bottom: 1px solid var(--line);
  vertical-align: top;
}
td .label {
  display: block;
  margin-top: 2px;
}
.num {
  font-family: var(--font-mono);
  white-space: nowrap;
}
.num .label {
  display: inline;
  font-family: var(--font-sans);
}
.note {
  padding: var(--s4);
}
.btn {
  display: inline-flex;
  align-items: center;
  padding: 6px 14px;
  border: 1px solid var(--line);
  border-radius: var(--r-pill);
  color: var(--ink);
  background: var(--surface);
  text-decoration: none;
  font-size: 13px;
  white-space: nowrap;
}
.btn:hover {
  border-color: var(--ink);
}
</style>
