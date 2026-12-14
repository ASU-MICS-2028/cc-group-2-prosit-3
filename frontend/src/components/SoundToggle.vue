<script setup lang="ts">
/* Alarm sound on/off. Shown in the staff header and on the live simulation page. */
import { Bell, BellOff } from 'lucide'
import { iconSvg } from '../lib/icon'
import { soundOn } from '../lib/alarm'
</script>

<template>
  <button
    class="sound"
    type="button"
    :aria-pressed="soundOn"
    :title="soundOn ? 'Alarm sound is on: a short alarm plays when something needs action now. Click to mute.' : 'Alarm sound is off. Click to turn it on.'"
    @click="soundOn = !soundOn"
  >
    <span v-html="iconSvg(soundOn ? Bell : BellOff, 15)" />
    {{ soundOn ? 'Alarm sound on' : 'Alarm sound off' }}
  </button>
</template>

<style scoped>
.sound {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 5px 12px;
  font-size: 12.5px;
  color: var(--ink-muted);
  cursor: pointer;
  white-space: nowrap;
}
.sound[aria-pressed='true'] {
  color: var(--ink);
  border-color: var(--ink);
}
.sound:hover {
  border-color: var(--ink);
}
</style>
