<script setup lang="ts">
import { ref } from 'vue'
import { hhmm, live } from './liveStore'

const showRaw = ref(false)
</script>

<template>
  <section class="panel feed">
    <header>
      <h2>What's happening</h2>
      <button class="toggle" :aria-pressed="showRaw" @click="showRaw = !showRaw">{{ showRaw ? 'Hide' : 'Show' }} last message</button>
    </header>

    <pre v-if="showRaw && live.lastMessage" class="raw"><span class="topic">{{ live.lastMessage.topic }}</span>
{{ live.lastMessage.body }}</pre>

    <p v-if="!live.feed.length" class="empty">
      Nothing yet. Start the simulator with <code>make demo</code>, or press <b>Make it rain</b>.
    </p>
    <ol>
      <li v-for="f in live.feed" :key="f.id" :data-kind="f.kind">
        <time class="mono">{{ hhmm(f.ts) }}</time>
        <span>{{ f.text }}</span>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.feed {
  padding: var(--s5);
  display: flex;
  flex-direction: column;
  gap: var(--s3);
  max-height: 760px;
  min-height: 0;
}
header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
h2 {
  font-size: 20px;
  font-weight: 500;
}
.toggle {
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}
.toggle[aria-pressed='true'] {
  background: var(--ink);
  color: var(--surface);
  border-color: var(--ink);
}
.raw {
  margin: 0;
  font: 11px/1.45 var(--font-mono);
  background: var(--canvas);
  border-radius: var(--r-card);
  padding: 10px 12px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.topic {
  color: var(--water);
}
.empty {
  color: var(--ink-muted);
  font-size: 14px;
}
ol {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow: auto;
  display: grid;
  gap: 2px;
}
li {
  display: grid;
  grid-template-columns: 44px 1fr;
  gap: var(--s2);
  font-size: 13.5px;
  line-height: 1.4;
  padding: 7px 0 7px 10px;
  border-left: 2px solid var(--line);
}
li + li {
  border-top: 1px solid var(--canvas);
}
time {
  color: var(--ink-muted);
  font-size: 12px;
  padding-top: 1px;
}
li[data-kind='danger'] {
  border-left-color: var(--danger);
}
li[data-kind='watch'] {
  border-left-color: var(--watch);
}
li[data-kind='ok'] {
  border-left-color: var(--safe);
}
li[data-kind='weather'] {
  border-left-color: var(--water);
}
li[data-kind='network'] {
  border-left-color: var(--ink);
}
</style>
