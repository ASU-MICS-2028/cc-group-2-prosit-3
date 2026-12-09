<script setup lang="ts">
/*
 * Sign in. Follows web.dev's sign-in form guidance: real <form>, labels above inputs,
 * type="email" + autocomplete="username", current-password, Show password, a visible
 * "Forgot password?" link, one generic error message that keeps what was typed, and the
 * button blocked only while the request runs.
 */
import { ref } from 'vue'
import AuthLayout from './AuthLayout.vue'
import PasswordField from './PasswordField.vue'
import { AuthError, DEMO_ACCOUNTS, DEMO_PASSWORD, HOME, session, signIn } from '../../stores/session'

const props = defineProps<{ next?: string }>()

const email = ref('')
const password = ref('')
const remember = ref(true)
const busy = ref(false)
const error = ref<string | null>(null)

function go(role: keyof typeof HOME) {
  const next = props.next && props.next !== '#/login' ? props.next : HOME[role]
  location.hash = next
}

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = null
  try {
    const u = await signIn(email.value, password.value, remember.value)
    go(u.role)
  } catch (e) {
    error.value = e instanceof AuthError ? e.message : 'Something went wrong. Try again.'
    password.value = ''
  } finally {
    busy.value = false
  }
}

async function demo(addr: string) {
  email.value = addr
  password.value = DEMO_PASSWORD
  await submit()
}
</script>

<template>
  <AuthLayout>
    <form class="form" novalidate @submit.prevent="submit">
      <div class="form-head">
        <h2>Sign in</h2>
        <p>For AMA, NADMO, waste collection and admin staff.</p>
      </div>

      <p v-if="session.notice && !error" class="alert info" role="status">{{ session.notice }}</p>
      <p v-if="error" class="alert error" role="alert">
        {{ error }}
        <a v-if="!error.startsWith('Can')" class="text-link" href="#/forgot">Reset your password</a>
      </p>

      <div class="fld">
        <label for="email">Email</label>
        <input id="email" v-model="email" name="email" type="email" autocomplete="username" required autofocus inputmode="email" />
      </div>
      <PasswordField id="current-password" v-model="password" label="Password" autocomplete="current-password" />

      <div class="between">
        <label class="check"><input v-model="remember" type="checkbox" /> Keep me signed in</label>
        <a class="text-link" href="#/forgot">Forgot password?</a>
      </div>

      <button class="btn-primary" type="submit" :aria-busy="busy">{{ busy ? 'Signing in…' : 'Sign in' }}</button>
      <p class="label">New staff are invited by an administrator, so there is no sign-up form.</p>
    </form>

    <section class="demo" aria-labelledby="demo-title">
      <h3 id="demo-title">Try a demo account</h3>
      <p class="label">Shared accounts for the class demo. Password <span class="mono">{{ DEMO_PASSWORD }}</span>.</p>
      <div class="demo-grid">
        <button v-for="d in DEMO_ACCOUNTS" :key="d.email" type="button" class="demo-btn" :disabled="busy" @click="demo(d.email)">
          <b>{{ d.label }}</b>
          <span class="label">{{ d.detail }}</span>
        </button>
      </div>
    </section>
  </AuthLayout>
</template>

<style scoped>
.between {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--s3);
  flex-wrap: wrap;
}
.demo {
  margin-top: var(--s6);
  padding-top: var(--s5);
  border-top: 1px solid var(--line);
  display: grid;
  gap: var(--s2);
}
.demo h3 {
  font-size: 15px;
  font-weight: 500;
}
.demo-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s2);
  margin-top: var(--s2);
}
.demo-btn {
  text-align: left;
  display: grid;
  gap: 2px;
  padding: var(--s3) var(--s4);
  border-radius: var(--r-card);
  border: 1px solid var(--line);
  background: var(--surface);
}
.demo-btn:hover {
  border-color: var(--ink);
}
.demo-btn b {
  font-weight: 500;
}
@media (max-width: 420px) {
  .demo-grid {
    grid-template-columns: 1fr;
  }
}
</style>
