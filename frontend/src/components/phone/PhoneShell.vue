<script setup lang="ts">
import type { Role } from '../../types'
import { session } from '../../stores/session'
import UserMenu from '../UserMenu.vue'
import BackButton from '../BackButton.vue'

/* Shows a phone app inside a phone outline on a laptop; full screen on a real phone. */
defineProps<{ role: Role; caption: string }>()
</script>

<template>
  <div class="stage">
    <div class="demo-bar">
      <BackButton :fallback="role === 'citizen' ? '#/login' : '#/collector'" />
      <b class="name">SmartCity Accra</b>
      <template v-if="role === 'citizen'">
        <span class="label">Citizen app · no sign-in needed</span>
        <a class="link" href="#/open">Open data</a>
        <a class="link" :href="session.user ? '#/' : '#/login'">{{ session.user ? 'Back to my dashboard' : 'Staff sign in' }}</a>
      </template>
      <template v-else>
        <a class="link" href="#/open">Open data</a>
        <a class="link" href="#/live">Live simulation</a>
      </template>
      <span class="tag">Simulated data</span>
      <UserMenu v-if="role !== 'citizen'" compact />
    </div>
    <p class="label caption">{{ caption }}</p>
    <div class="phone">
      <div class="screen">
        <slot />
      </div>
    </div>
  </div>
</template>

<style scoped>
.stage {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--s3);
  padding: var(--s4);
}
.demo-bar {
  display: flex;
  align-items: center;
  gap: var(--s3);
  flex-wrap: wrap;
  justify-content: center;
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 6px 6px 6px 16px;
}
.name {
  font-weight: 500;
}
.link {
  padding: 6px 12px;
  border-radius: var(--r-pill);
  border: 1px solid var(--line);
  color: inherit;
  text-decoration: none;
  font-size: 13px;
}
.link:hover {
  border-color: var(--ink);
}
.tag {
  font-size: 12px;
  padding: 6px 12px;
  border-radius: var(--r-pill);
  border: 1px dashed var(--ink-muted);
}
.caption {
  text-align: center;
  max-width: 420px;
}
.phone {
  width: 390px;
  height: min(820px, calc(100vh - 140px));
  min-height: 640px;
  border: 10px solid var(--ink);
  border-radius: 48px;
  background: var(--canvas);
  overflow: hidden;
}
.screen {
  height: 100%;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  font-size: 16px;
}

@media (max-width: 500px) {
  .stage {
    padding: 0;
    gap: 0;
  }
  .demo-bar {
    border-radius: 0;
    width: 100%;
  }
  .caption {
    display: none;
  }
  .phone {
    width: 100%;
    height: calc(100vh - 52px);
    min-height: 0;
    border: 0;
    border-radius: 0;
  }
}
</style>
