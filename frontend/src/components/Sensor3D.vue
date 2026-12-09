<script setup lang="ts">
/*
 * 3D view of one sensor, opened by clicking it on the map. Drag to turn it, scroll or pinch to zoom.
 *   drain: a concrete drain cut open, with the water at the measured level and the watch/danger marks
 *   bin:   a see-through bin filled to the measured level
 *   air:   the sensor on its pole in a cloud of particles; the thicker the cloud, the higher the PM2.5
 * The model follows the reading live (and the timeline when looking back in time).
 * three.js is loaded only when this opens, so the dashboard itself stays as fast as before.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type * as THREE_NS from 'three'
import type { Reading } from '../types'
import { STATUS_HEX, STATUS_LABEL, THRESHOLDS } from '../lib/status'

const props = defineProps<{ reading: Reading; hour: number }>()
const emit = defineEmits<{ close: [] }>()

const host = ref<HTMLDivElement>()
const loading = ref(true)
const failed = ref(false)

const s = computed(() => props.reading.sensor)
const t = computed(() => THRESHOLDS[s.value.type])
const TYPE_LABEL = { drain: 'Drain water level', bin: 'Bin fill', air: 'Air quality (PM2.5)' } as const
const DEVICE = {
  drain: 'Ultrasonic level sensor above the drain',
  bin: 'Fill sensor under the bin lid',
  air: 'PM2.5 sensor on a street pole',
} as const
const valueText = computed(() => (props.reading.value === null ? 'No data' : `${props.reading.value}`))
const hh = computed(() => `${String(props.hour).padStart(2, '0')}:00`)

/** 0..1 fill (drain, bin) or 0..1 cloud density (air, 0 to 100 µg/m³). */
function level(r: Reading): number {
  if (r.value === null) return 0
  return Math.min(1, Math.max(0, r.value / 100)) // % for drains and bins; µg/m³ out of 100 for air
}

/* ---------- three.js scene ---------- */
let THREE: typeof THREE_NS
let renderer: THREE_NS.WebGLRenderer | undefined
let scene: THREE_NS.Scene
let camera: THREE_NS.PerspectiveCamera
let controls: { update: () => void; dispose: () => void } | undefined
let frame = 0
let resize: ResizeObserver | undefined
let shown = 0 // the level currently drawn, eased towards the reading
let target = 0
let fill: THREE_NS.Mesh | undefined // drain water / bin contents
let fillMat: THREE_NS.MeshStandardMaterial | undefined
let fillHeight = 1 // full height of the drain or bin
let fillBase = 0
let particles: THREE_NS.Points | undefined
let particleSpeeds: Float32Array | undefined
const clock = { t0: performance.now() }

const statusColor = () => STATUS_HEX[props.reading.status]

function mat(color: string | number, extra: Partial<THREE_NS.MeshStandardMaterialParameters> = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0.05, ...extra })
}
function box(w: number, h: number, d: number, m: THREE_NS.Material, x = 0, y = 0, z = 0) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m)
  mesh.position.set(x, y, z)
  mesh.castShadow = true
  mesh.receiveShadow = true
  scene.add(mesh)
  return mesh
}
/** A thin coloured band around the inside at a given height: the watch or danger mark. */
function mark(y: number, w: number, d: number, color: string) {
  const g = new THREE.EdgesGeometry(new THREE.BoxGeometry(w, 0.001, d))
  const line = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color }))
  line.position.y = y
  scene.add(line)
}

function buildDrain() {
  const concrete = mat('#b9b6ae')
  const W = 2.2, H = 1.6, L = 5, T = 0.22
  // ground on both sides, the channel cut into it
  box(3, 0.3, L, mat('#8c8a84'), -W / 2 - 1.5 - T, H - 0.15, 0)
  box(3, 0.3, L, mat('#8c8a84'), W / 2 + 1.5 + T, H - 0.15, 0)
  box(W + 2 * T, T, L, concrete, 0, -T / 2, 0) // floor
  box(T, H, L, concrete, -W / 2 - T / 2, H / 2, 0) // left wall
  box(T, H, L, concrete, W / 2 + T / 2, H / 2, 0) // right wall
  // water
  fillHeight = H
  fillBase = 0
  fillMat = mat('#2f7fc1', { transparent: true, opacity: 0.78, roughness: 0.15, metalness: 0.1 })
  fill = new THREE.Mesh(new THREE.BoxGeometry(W, 1, L - 0.02), fillMat)
  fill.receiveShadow = true
  scene.add(fill)
  // watch and danger marks painted on the walls
  mark(H * (t.value.watch / 100), W, L, STATUS_HEX.watch)
  mark(H * (t.value.danger / 100), W, L, STATUS_HEX.danger)
  // the sensor: a bracket over the drain with the device looking down
  box(0.12, 0.9, 0.12, mat('#444'), W / 2 + 0.5, H + 0.45, 0)
  box(W / 2 + 0.6, 0.1, 0.12, mat('#444'), W / 4 + 0.2, H + 0.9, 0)
  box(0.42, 0.26, 0.42, mat('#111'), 0, H + 0.75, 0)
  const beam = new THREE.Mesh(
    new THREE.ConeGeometry(0.5, H + 0.6, 24, 1, true),
    new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false }),
  )
  beam.position.set(0, (H + 0.6) / 2, 0)
  scene.add(beam)
  camera.position.set(5.5, 4.2, 6.5)
}

function buildBin() {
  const W = 1.6, H = 2.2, D = 1.6, T = 0.06
  const wall = mat('#2c6e49', { transparent: true, opacity: 0.32, roughness: 0.4, depthWrite: false })
  box(5, 0.1, 4, mat('#8c8a84'), 0, -0.05, 0) // pavement
  box(W, T, D, mat('#2c6e49'), 0, T / 2, 0) // bottom
  box(T, H, D, wall, -W / 2, H / 2, 0)
  box(T, H, D, wall, W / 2, H / 2, 0)
  box(W, H, T, wall, 0, H / 2, -D / 2)
  box(W, H, T, wall, 0, H / 2, D / 2)
  // edges so the bin reads clearly
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(W, H, D)), new THREE.LineBasicMaterial({ color: '#1d4a31' }))
  edges.position.y = H / 2
  scene.add(edges)
  // lid, propped open, with the fill sensor underneath
  const lid = box(W + 0.1, 0.08, D + 0.1, mat('#2c6e49'), 0, 0, 0)
  lid.geometry.translate(0, 0, (D + 0.1) / 2)
  lid.position.set(0, H + 0.04, -D / 2)
  lid.rotation.x = -0.9
  const sensor = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.12, 0.3), mat('#111'))
  sensor.position.set(0, -0.08, D / 2)
  lid.add(sensor)
  // wheels
  for (const x of [-W / 2 + 0.2, W / 2 - 0.2]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.1, 20), mat('#222'))
    w.rotation.z = Math.PI / 2
    w.position.set(x, 0.1, D / 2 + 0.02)
    scene.add(w)
  }
  // contents
  fillHeight = H - 0.1
  fillBase = T
  fillMat = mat('#7a5c3e', { roughness: 0.95 })
  fill = new THREE.Mesh(new THREE.BoxGeometry(W - 0.1, 1, D - 0.1), fillMat)
  fill.castShadow = true
  scene.add(fill)
  mark(fillBase + fillHeight * (t.value.watch / 100), W - 0.05, D - 0.05, STATUS_HEX.watch)
  mark(fillBase + fillHeight * (t.value.danger / 100), W - 0.05, D - 0.05, STATUS_HEX.danger)
  camera.position.set(4.4, 3.9, 5.6)
}

function buildAir() {
  box(6, 0.1, 6, mat('#8c8a84'), 0, -0.05, 0)
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.09, 3.2, 16), mat('#555', { metalness: 0.4, roughness: 0.5 }))
  pole.position.y = 1.6
  pole.castShadow = true
  scene.add(pole)
  box(0.5, 0.36, 0.3, mat('#f4f4f2'), 0.25, 2.8, 0) // sensor housing
  box(0.5, 0.06, 0.34, mat('#111'), 0.25, 2.62, 0) // air inlet
  const panel = box(0.6, 0.04, 0.4, mat('#1b2a4a', { metalness: 0.3, roughness: 0.3 }), 0, 3.3, 0) // solar panel
  panel.rotation.z = 0.35
  // particle cloud
  const N = 1400
  const pos = new Float32Array(N * 3)
  particleSpeeds = new Float32Array(N)
  for (let i = 0; i < N; i++) {
    pos[i * 3] = (Math.random() - 0.5) * 6
    pos[i * 3 + 1] = Math.random() * 3.6
    pos[i * 3 + 2] = (Math.random() - 0.5) * 6
    particleSpeeds[i] = 0.1 + Math.random() * 0.3
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3))
  particles = new THREE.Points(g, new THREE.PointsMaterial({ size: 0.06, color: statusColor(), transparent: true, opacity: 0.8, depthWrite: false }))
  scene.add(particles)
  camera.position.set(4.8, 3.2, 5.6)
}

function applyReading(first = false) {
  target = level(props.reading)
  if (first) shown = target
  const offline = props.reading.value === null
  if (fillMat) {
    if (s.value.type === 'drain') fillMat.color.set(offline ? '#9aa0a6' : props.reading.status === 'danger' ? '#2a6aa6' : '#2f7fc1')
    else fillMat.color.set(offline ? '#9aa0a6' : props.reading.status === 'danger' ? '#6b3f2a' : '#7a5c3e')
  }
  if (particles) (particles.material as THREE_NS.PointsMaterial).color.set(statusColor())
}

function draw() {
  frame = requestAnimationFrame(draw)
  const time = (performance.now() - clock.t0) / 1000
  shown += (target - shown) * 0.06
  if (fill) {
    const h = Math.max(0.001, fillHeight * shown)
    fill.scale.y = h
    // water moves a little; bin contents stay still
    const bob = s.value.type === 'drain' && shown > 0.01 ? Math.sin(time * 2) * 0.012 : 0
    fill.position.y = fillBase + h / 2 + bob
    fill.visible = shown > 0.002
  }
  if (particles && particleSpeeds) {
    const visible = Math.round(shown * particleSpeeds.length)
    particles.geometry.setDrawRange(0, Math.max(30, visible))
    const p = particles.geometry.attributes.position as THREE_NS.BufferAttribute
    for (let i = 0; i < particleSpeeds.length; i++) {
      p.array[i * 3] += Math.sin(time * 0.5 + i) * 0.002 + particleSpeeds[i] * 0.004 // drift with the wind
      p.array[i * 3 + 1] += Math.cos(time * 0.7 + i) * 0.0015
      if (p.array[i * 3] > 3) p.array[i * 3] = -3
    }
    p.needsUpdate = true
  }
  controls?.update()
  renderer?.render(scene, camera)
}

onMounted(async () => {
  try {
    THREE = await import('three')
    const { OrbitControls } = await import('three/examples/jsm/controls/OrbitControls.js')
    if (!host.value) return
    const w = host.value.clientWidth, h = host.value.clientHeight
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio))
    renderer.setSize(w, h)
    renderer.shadowMap.enabled = true
    host.value.appendChild(renderer.domElement)

    scene = new THREE.Scene()
    camera = new THREE.PerspectiveCamera(40, w / h, 0.1, 100)
    scene.add(new THREE.HemisphereLight('#ffffff', '#8c8a84', 1.6))
    const sun = new THREE.DirectionalLight('#ffffff', 2.2)
    sun.position.set(4, 8, 5)
    sun.castShadow = true
    sun.shadow.mapSize.set(1024, 1024)
    scene.add(sun)

    if (s.value.type === 'drain') buildDrain()
    else if (s.value.type === 'bin') buildBin()
    else buildAir()

    const c = new OrbitControls(camera, renderer.domElement)
    c.enableDamping = true
    c.target.set(0, s.value.type === 'air' ? 1.8 : s.value.type === 'bin' ? 1.3 : 0.9, 0)
    c.minDistance = 3
    c.maxDistance = 14
    c.maxPolarAngle = Math.PI / 2 - 0.05 // stay above the ground
    c.autoRotate = true
    c.autoRotateSpeed = 0.8
    c.addEventListener('start', () => (c.autoRotate = false)) // stop turning once the user takes over
    controls = c

    applyReading(true)
    resize = new ResizeObserver(() => {
      if (!host.value || !renderer) return
      const W = host.value.clientWidth, H = host.value.clientHeight
      renderer.setSize(W, H)
      camera.aspect = W / H
      camera.updateProjectionMatrix()
    })
    resize.observe(host.value)
    loading.value = false
    draw()
  } catch {
    failed.value = true // no WebGL in this browser
    loading.value = false
  }
})

watch(() => [props.reading.value, props.reading.status], () => applyReading())

function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
onMounted(() => window.addEventListener('keydown', onKey))

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  cancelAnimationFrame(frame)
  resize?.disconnect()
  controls?.dispose()
  scene?.traverse((o) => {
    const m = o as THREE_NS.Mesh
    m.geometry?.dispose()
    const mt = m.material as THREE_NS.Material | THREE_NS.Material[] | undefined
    if (Array.isArray(mt)) mt.forEach((x) => x.dispose())
    else mt?.dispose()
  })
  renderer?.dispose()
})
</script>

<template>
  <div class="backdrop" @click.self="emit('close')">
    <section class="sheet" role="dialog" aria-modal="true" :aria-label="`3D view of sensor ${s.id}`">
      <header>
        <div>
          <p class="mono">{{ s.id }} · {{ TYPE_LABEL[s.type] }}</p>
          <h2>{{ s.place }}</h2>
        </div>
        <button class="close" aria-label="Close 3D view" @click="emit('close')">✕</button>
      </header>

      <div class="stage">
        <div ref="host" class="canvas" />
        <p v-if="loading" class="note">Loading 3D view…</p>
        <p v-if="failed" class="note">This browser cannot show 3D graphics (WebGL is off).</p>
        <div class="reading">
          <span class="big">{{ valueText }}</span>
          <span v-if="reading.value !== null" class="unit">{{ reading.unit }}</span>
          <span class="chip" :style="{ '--c': STATUS_HEX[reading.status] }">{{ STATUS_LABEL[reading.status] }}</span>
          <p class="label">at {{ hh }} · limit {{ t.danger }} {{ reading.unit }}</p>
        </div>
        <p class="hint">Drag to turn · scroll or pinch to zoom</p>
      </div>

      <footer>
        <span v-if="s.type !== 'air'"><i class="sw" :style="{ background: STATUS_HEX.watch }" /> Watch at {{ t.watch }}{{ reading.unit }}</span>
        <span v-if="s.type !== 'air'"><i class="sw" :style="{ background: STATUS_HEX.danger }" /> Act now at {{ t.danger }}{{ reading.unit }}</span>
        <span v-if="s.type === 'air'">Thicker cloud = more PM2.5 (WHO 24 h guideline 15 µg/m³)</span>
        <span>{{ DEVICE[s.type] }}</span>
        <span>Battery {{ s.battery }}% · updated {{ s.lastSeenMin }} min ago</span>
        <span class="muted">Simulated sensor</span>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.backdrop {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: rgb(0 0 0 / 0.45);
  display: grid;
  place-items: center;
  padding: 16px;
}
.sheet {
  width: min(760px, 100%);
  background: var(--surface);
  border-radius: var(--r-card);
  overflow: hidden;
  box-shadow: 0 20px 60px rgb(0 0 0 / 0.3);
}
header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  padding: 16px 20px 8px;
}
h2 {
  margin: 2px 0 0;
  font-size: 20px;
  font-weight: 500;
}
.mono {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink-muted);
}
.close {
  border: 0;
  background: var(--bg, #f2f2f0);
  width: 36px;
  height: 36px;
  border-radius: 50%;
  font-size: 15px;
  cursor: pointer;
}
.stage {
  position: relative;
  height: min(440px, 58vh);
  background: linear-gradient(#eef1f4, #dfe3e6);
}
.canvas {
  position: absolute;
  inset: 0;
  cursor: grab;
}
.canvas:active {
  cursor: grabbing;
}
.note {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  margin: 0;
  color: var(--ink-muted);
}
.reading {
  position: absolute;
  left: 16px;
  top: 12px;
  background: rgb(255 255 255 / 0.88);
  border-radius: 12px;
  padding: 8px 12px;
  pointer-events: none;
}
.big {
  font-size: 34px;
  line-height: 1;
}
.unit {
  margin: 0 8px 0 4px;
  color: var(--ink-muted);
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  padding: 3px 9px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--c) 14%, white);
  vertical-align: 6px;
}
.chip::before {
  content: '';
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--c);
}
.label {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--ink-muted);
}
.hint {
  position: absolute;
  right: 12px;
  bottom: 8px;
  margin: 0;
  font-size: 12px;
  color: var(--ink-muted);
  pointer-events: none;
}
footer {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  padding: 12px 20px 16px;
  font-size: 12px;
}
.sw {
  display: inline-block;
  width: 14px;
  height: 3px;
  vertical-align: middle;
  margin-right: 4px;
}
.muted {
  color: var(--ink-muted);
}
</style>
