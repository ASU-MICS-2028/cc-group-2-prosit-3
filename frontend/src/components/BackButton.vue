<script setup lang="ts">
/* "← Back": the previous page in the app, or `fallback` when there is none. Alt+← works too. */
import { onBeforeUnmount, onMounted } from 'vue'
import { goBack } from '../lib/nav'

const props = defineProps<{ fallback?: string; label?: string; dark?: boolean }>()

function onKey(e: KeyboardEvent) {
  if (e.altKey && e.key === 'ArrowLeft' && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
    e.preventDefault()
    goBack(props.fallback)
  }
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <button type="button" class="back" :class="{ dark }" :title="'Go back (Alt + ←)'" @click="goBack(fallback)">
    <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3L5 8l5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" /></svg>
    {{ label ?? 'Back' }}
  </button>
</template>

<style scoped>
.back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
  border-radius: var(--r-pill);
  padding: 7px 14px 7px 10px;
  font-size: 13px;
  white-space: nowrap;
}
.back:hover {
  border-color: var(--ink);
}
.back svg {
  width: 15px;
  height: 15px;
}
.dark {
  background: transparent;
  color: #fff;
  border-color: rgb(255 255 255 / 0.3);
}
</style>
