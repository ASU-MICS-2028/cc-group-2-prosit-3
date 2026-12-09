<script setup lang="ts">
/*
 * Choose a new password from an emailed link (forgot password, admin reset or invitation).
 * OWASP: the token is checked first, the password is typed twice, the same rules apply as
 * everywhere else, and the person then signs in normally (no automatic sign-in).
 * The token is removed from the address bar straight away and the page sends no Referer,
 * so it cannot leak through history or to other sites.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AuthLayout from './AuthLayout.vue'
import PasswordField from './PasswordField.vue'
import { AuthError, checkResetToken, passwordStrength, resetPassword } from '../../stores/session'

const props = defineProps<{ token: string }>()

const state = ref<'checking' | 'ready' | 'invalid' | 'done'>('checking')
const info = ref<{ purpose: 'reset' | 'invite'; email: string; name: string } | null>(null)
const pw = ref('')
const pw2 = ref('')
const busy = ref(false)
const error = ref<string | null>(null)
const invite = computed(() => info.value?.purpose === 'invite')

let meta: HTMLMetaElement | undefined
onMounted(async () => {
  meta = document.createElement('meta')
  meta.name = 'referrer'
  meta.content = 'no-referrer'
  document.head.appendChild(meta)
  history.replaceState(null, '', `${location.pathname}#/reset`) // hide the token
  if (!props.token) {
    state.value = 'invalid'
    return
  }
  try {
    info.value = await checkResetToken(props.token)
    state.value = 'ready'
  } catch {
    state.value = 'invalid'
  }
})
onBeforeUnmount(() => meta?.remove())

async function submit() {
  if (busy.value) return
  error.value = null
  if (passwordStrength(pw.value, info.value?.email).score === 0) {
    error.value = passwordStrength(pw.value, info.value?.email).hint
    return
  }
  if (pw.value !== pw2.value) {
    error.value = "The two passwords don't match."
    return
  }
  busy.value = true
  try {
    await resetPassword(props.token, pw.value)
    state.value = 'done'
  } catch (e) {
    error.value = e instanceof AuthError ? e.message : 'Something went wrong. Try again.'
    if (e instanceof AuthError && e.code === 'invalid_token') state.value = 'invalid'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AuthLayout>
    <p v-if="state === 'checking'" class="label">Checking your link…</p>

    <div v-else-if="state === 'invalid'" class="form">
      <div class="form-head">
        <h2>This link doesn't work any more</h2>
        <p>Reset links work once and expire after 30 minutes (invitations after 3 days). Ask for a new one.</p>
      </div>
      <a class="btn-primary center" href="#/forgot">Send a new link</a>
      <a class="btn-ghost center" href="#/login">Back to sign in</a>
    </div>

    <div v-else-if="state === 'done'" class="form">
      <div class="form-head">
        <h2>{{ invite ? 'Your account is ready' : 'Password changed' }}</h2>
        <p>Sign in with <b>{{ info?.email }}</b> and your new password. Any other devices were signed out.</p>
      </div>
      <a class="btn-primary center" href="#/login">Sign in</a>
    </div>

    <form v-else class="form" @submit.prevent="submit" @input="error = null">
      <div class="form-head">
        <h2>{{ invite ? `Welcome, ${info?.name}` : 'Choose a new password' }}</h2>
        <p>{{ invite ? 'Choose a password to finish setting up your account' : 'For' }} <b>{{ info?.email }}</b>.</p>
      </div>
      <!-- hidden username helps password managers save the new password against the right account -->
      <input type="email" name="email" autocomplete="username" :value="info?.email" hidden readonly />
      <p v-if="error" class="alert error" role="alert">{{ error }}</p>
      <PasswordField id="new-password" v-model="pw" label="New password" autocomplete="new-password" meter :email="info?.email" autofocus />
      <PasswordField id="confirm-password" v-model="pw2" label="Type it again" autocomplete="new-password" />
      <button class="btn-primary" type="submit" :aria-busy="busy">
        {{ busy ? 'Saving…' : invite ? 'Set password' : 'Change password' }}
      </button>
    </form>
  </AuthLayout>
</template>

<style scoped>
.center {
  text-align: center;
  text-decoration: none;
}
</style>
