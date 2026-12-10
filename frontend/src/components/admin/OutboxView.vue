<script setup lang="ts">
/* SIMULATED email outbox: invitations, reset links and security notices the platform would have
   emailed. On AWS this would be Amazon SES and nobody, admins included, would see the links. */
import { onMounted, ref } from 'vue'
import { loadOutbox, outbox } from '../../stores/admin'

const open = ref<number | null>(null)
onMounted(async () => {
  await loadOutbox()
  open.value = outbox[0]?.id ?? null
})
const when = (iso: string) => new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
</script>

<template>
  <section class="panel card">
    <div class="head">
      <div>
        <h2 class="title">Email outbox</h2>
        <p class="label">Prototype only: emails are recorded here instead of being sent. Open a link to act as the person who received it.</p>
      </div>
      <button class="small" type="button" @click="loadOutbox">Refresh</button>
    </div>
    <p v-if="!outbox.length" class="label empty">No emails yet. Invite someone or reset a password.</p>
    <ul v-else>
      <li v-for="m in outbox" :key="m.id" :class="{ open: open === m.id }">
        <button type="button" class="row" :aria-expanded="open === m.id" @click="open = open === m.id ? null : m.id">
          <span class="subj">{{ m.subject }}</span>
          <span class="label">to {{ m.to }}</span>
          <span class="label when">{{ when(m.sentAt) }}</span>
        </button>
        <div v-if="open === m.id" class="mail">
          <pre>{{ m.body }}</pre>
          <a v-if="m.link" class="btn-primary go" :href="m.link.slice(m.link.indexOf('#'))">Open the link in this browser</a>
          <p v-if="m.link" class="label">Tip: sign out first, or open it in a private window, to see exactly what they see.</p>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.card {
  padding: var(--s5);
  display: grid;
  gap: var(--s3);
}
.head {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: var(--s3);
}
.small {
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 6px 12px;
  font-size: 12px;
}
.empty {
  padding: var(--s5) 0;
}
ul {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: var(--s2);
}
li {
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  overflow: hidden;
}
li.open {
  border-color: var(--ink);
}
.row {
  width: 100%;
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: var(--s3);
  align-items: center;
  text-align: left;
  border: 0;
  background: var(--surface);
  padding: var(--s3) var(--s4);
}
.subj {
  font-weight: 500;
}
.mail {
  padding: 0 var(--s4) var(--s4);
  display: grid;
  gap: var(--s3);
}
pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: var(--font-sans);
  background: var(--canvas);
  border-radius: var(--r-card);
  padding: var(--s4);
}
.go {
  justify-self: start;
  text-decoration: none;
}
@media (max-width: 700px) {
  .row {
    grid-template-columns: 1fr;
  }
}
</style>
