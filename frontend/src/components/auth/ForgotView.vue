<script setup lang="ts">
/*
 * Forgot password (OWASP): the answer is the same whether or not the email has an account,
 * and nothing about the account changes until the link in the email is used.
 */
import { ref } from 'vue'
import AuthLayout from './AuthLayout.vue'
import BackButton from '../BackButton.vue'
import { AuthError, requestReset } from '../../stores/session'

const email = ref('')
const busy = ref(false)
const sent = ref<string | null>(null)
const error = ref<string | null>(null)

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = null
  try {
    sent.value = (await requestReset(email.value)).message
  } catch (e) {
    error.value = e instanceof AuthError ? e.message : 'Something went wrong. Try again.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AuthLayout>
    <div v-if="sent" class="form">
      <div class="form-head">
        <h2>Check your email</h2>
        <p>{{ sent }}</p>
      </div>
      <p class="alert info">
        <b>Prototype:</b> no real email is sent. An administrator can see the message under
        <b>Admin › Email outbox</b>. The shared demo accounts keep their password, so try this with an invited account.
      </p>
      <a class="btn-primary center" href="#/login">Back to sign in</a>
      <button class="btn-ghost" type="button" @click="sent = null">Use a different email</button>
    </div>

    <form v-else class="form" @submit.prevent="submit">
      <BackButton class="back" fallback="#/login" label="Back to sign in" />
      <div class="form-head">
        <h2>Reset your password</h2>
        <p>Enter the email you sign in with. We'll send a link to choose a new password.</p>
      </div>
      <p v-if="error" class="alert error" role="alert">{{ error }}</p>
      <div class="fld">
        <label for="email">Email</label>
        <input id="email" v-model="email" name="email" type="email" autocomplete="username" required autofocus inputmode="email" />
      </div>
      <button class="btn-primary" type="submit" :aria-busy="busy">{{ busy ? 'Sending…' : 'Send reset link' }}</button>
      <p class="label">Can't get into your email? Ask your administrator to reset your password.</p>
    </form>
  </AuthLayout>
</template>

<style scoped>
.back {
  justify-self: start;
  font-size: 13px;
}
.center {
  text-align: center;
  text-decoration: none;
}
</style>
