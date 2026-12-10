<script setup lang="ts">
/* The signed-in person's menu (top right): profile, security, switch demo account, sign out. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ROLE_NAME, ZONE_NAME, initials, session, signOut } from '../stores/session'

/** Compact: avatar only (used on the phone apps' bar). */
defineProps<{ compact?: boolean }>()

const open = ref(false)
const root = ref<HTMLElement>()
const u = computed(() => session.user)
const scope = computed(() => (u.value?.zoneId ? ZONE_NAME[u.value.zoneId] ?? u.value.zoneId : 'All zones'))

function onDoc(e: MouseEvent) {
  if (open.value && root.value && !root.value.contains(e.target as Node)) open.value = false
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') open.value = false
}
onMounted(() => {
  document.addEventListener('click', onDoc)
  document.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDoc)
  document.removeEventListener('keydown', onKey)
})

function out(message: string) {
  signOut(message)
  location.hash = '#/login'
}
</script>

<template>
  <div v-if="u" ref="root" class="menu">
    <button class="trigger" :class="{ compact }" type="button" aria-haspopup="menu" :aria-expanded="open" @click="open = !open">
      <span class="avatar" aria-hidden="true">{{ initials(u.name) }}</span>
      <span v-if="!compact" class="who">
        <span>{{ u.name }}</span>
        <span class="label">{{ ROLE_NAME[u.role] }} · {{ scope }}</span>
      </span>
      <svg v-if="!compact" class="chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" /></svg>
    </button>

    <div v-if="open" class="drop" role="menu">
      <div class="head">
        <b>{{ u.name }}</b>
        <span class="label">{{ u.email }}</span>
        <span v-if="u.demoAccount" class="pill">Shared demo account</span>
      </div>
      <a role="menuitem" href="#/profile" @click="open = false">My profile</a>
      <a role="menuitem" href="#/profile/security" @click="open = false">Password and security</a>
      <button v-if="u.demoAccount" role="menuitem" type="button" @click="out('Pick another demo account.')">Switch demo account</button>
      <hr />
      <button role="menuitem" type="button" class="danger" @click="out('You have signed out.')">Sign out</button>
    </div>
  </div>
</template>

<style scoped>
.menu {
  position: relative;
}
.trigger {
  display: flex;
  align-items: center;
  gap: var(--s2);
  border: 1px solid transparent;
  background: none;
  border-radius: var(--r-pill);
  padding: 4px 10px 4px 4px;
  text-align: left;
}
.trigger:hover,
.trigger[aria-expanded='true'] {
  border-color: var(--line);
}
.trigger.compact {
  padding: 2px;
}
.avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--surface);
  display: grid;
  place-items: center;
  font-size: 13px;
}
.who {
  display: grid;
  line-height: 1.25;
}
.chev {
  width: 14px;
  height: 14px;
  color: var(--ink-muted);
}
.drop {
  position: absolute;
  right: 0;
  top: calc(100% + 8px);
  z-index: 1500;
  min-width: 260px;
  background: var(--surface);
  border-radius: var(--r-card);
  box-shadow: 0 0 0 1px var(--line), 0 16px 40px rgb(0 0 0 / 0.12);
  padding: var(--s2);
  display: grid;
}
.head {
  display: grid;
  gap: 2px;
  padding: var(--s2) var(--s3) var(--s3);
  border-bottom: 1px solid var(--line);
  margin-bottom: var(--s1);
}
.pill {
  justify-self: start;
  margin-top: 4px;
  font-size: 11px;
  padding: 2px 8px;
  border-radius: var(--r-pill);
  border: 1px dashed var(--ink-muted);
}
.drop a,
.drop button {
  text-align: left;
  border: 0;
  background: none;
  padding: 10px var(--s3);
  border-radius: 8px;
  color: var(--ink);
  text-decoration: none;
  font-size: 14px;
}
.drop a:hover,
.drop button:hover {
  background: var(--canvas);
}
.danger {
  color: var(--danger) !important;
}
hr {
  border: 0;
  border-top: 1px solid var(--line);
  margin: var(--s1) 0;
  width: 100%;
}
</style>
