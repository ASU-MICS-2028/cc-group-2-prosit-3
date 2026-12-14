/*
 * A short two-tone alarm for things that need action straight away
 * (a drain or bin reaching "Act now", a gateway's local flood alarm, a new urgent AI suggestion).
 *
 * Browsers only allow sound after the person has clicked or tapped the page once, so the
 * audio is unlocked on the first click anywhere. The on/off choice is remembered per browser.
 */
import { ref, watch } from 'vue'

const KEY = 'sca.alarmSound'
function load(): boolean {
  try {
    return localStorage.getItem(KEY) !== 'off'
  } catch {
    return true
  }
}

export const soundOn = ref(load())
let ctx: AudioContext | null = null
let last = 0
const GAP_MS = 10_000 // at most one alarm every 10 seconds, so a storm does not become noise

export function unlockAudio(): void {
  try {
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AC) return
    ctx ??= new AC()
    if (ctx.state === 'suspended') void ctx.resume()
  } catch {
    /* no audio on this device */
  }
}

watch(soundOn, (on) => {
  try {
    localStorage.setItem(KEY, on ? 'on' : 'off')
  } catch {
    /* private mode */
  }
  if (on) {
    unlockAudio()
    last = 0
    playAlarm(true) // a sample, so people know what it sounds like
  }
})

if (typeof window !== 'undefined') window.addEventListener('pointerdown', unlockAudio, { passive: true })

/** Play the alarm (two rising-falling beeps, about 0.8 s). `force` skips the 10-second gap. */
export function playAlarm(force = false): void {
  if (!soundOn.value) return
  const now = Date.now()
  if (!force && now - last < GAP_MS) return
  last = now
  unlockAudio()
  if (!ctx || ctx.state !== 'running') return
  const t0 = ctx.currentTime + 0.02
  ;[880, 660, 880, 660].forEach((freq, i) => {
    const osc = ctx!.createOscillator()
    const gain = ctx!.createGain()
    const start = t0 + i * 0.19
    osc.type = 'square'
    osc.frequency.value = freq
    gain.gain.setValueAtTime(0.0001, start)
    gain.gain.exponentialRampToValueAtTime(0.09, start + 0.02)
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.17)
    osc.connect(gain).connect(ctx!.destination)
    osc.start(start)
    osc.stop(start + 0.18)
  })
}
