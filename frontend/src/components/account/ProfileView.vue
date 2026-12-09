<script setup lang="ts">
/*
 * My account: personal details (name, job title, phone, alert language) and security
 * (change password, sign-in details). Email, role and zone are set by an administrator,
 * because they decide what the person may see.
 */
import { computed, reactive, ref, watch } from 'vue'
import PasswordField from '../auth/PasswordField.vue'
import BackButton from '../BackButton.vue'
import {
  AuthError, HOME, ROLE_NAME, ZONE_NAME, changePassword, initials, passwordStrength, refreshMe, session, signOut, updateProfile,
} from '../../stores/session'

const props = defineProps<{ tab: 'details' | 'security' }>()
const u = computed(() => session.user!)
void refreshMe()

/* ---------- details ---------- */
const form = reactive({ name: '', jobTitle: '', phone: '', language: 'en' as 'en' | 'tw' | 'ga' })
function fill() {
  if (!u.value) return
  form.name = u.value.name
  form.jobTitle = u.value.jobTitle ?? ''
  form.phone = u.value.phone ?? ''
  form.language = u.value.language
}
fill()
watch(() => u.value?.id, fill)
const dirty = computed(
  () => !!u.value && (form.name !== u.value.name || form.jobTitle !== (u.value.jobTitle ?? '') ||
    form.phone !== (u.value.phone ?? '') || form.language !== u.value.language),
)
const saving = ref(false)
const saved = ref(false)
const detailsError = ref<string | null>(null)
async function saveDetails() {
  if (saving.value || !dirty.value) return
  saving.value = true
  saved.value = false
  detailsError.value = null
  try {
    await updateProfile({ name: form.name, jobTitle: form.jobTitle, phone: form.phone, language: form.language })
    fill()
    saved.value = true
  } catch (e) {
    detailsError.value = e instanceof AuthError ? e.message : 'Could not save. Try again.'
  } finally {
    saving.value = false
  }
}

/* ---------- security ---------- */
const pw = reactive({ current: '', next: '', again: '' })
const pwBusy = ref(false)
const pwDone = ref(false)
const pwError = ref<string | null>(null)
async function savePassword() {
  if (pwBusy.value) return
  pwError.value = null
  pwDone.value = false
  const s = passwordStrength(pw.next, u.value.email)
  if (s.score === 0) return void (pwError.value = s.hint)
  if (pw.next !== pw.again) return void (pwError.value = "The two new passwords don't match.")
  pwBusy.value = true
  try {
    await changePassword(pw.current, pw.next)
    pw.current = pw.next = pw.again = '' // clear the form so password managers notice the change
    pwDone.value = true
  } catch (e) {
    pwError.value = e instanceof AuthError ? e.message : 'Could not change the password. Try again.'
  } finally {
    pwBusy.value = false
  }
}

function signOutNow() {
  signOut('You have signed out.')
  location.hash = '#/login'
}

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Never'
const LANGS = [
  { id: 'en', label: 'English' },
  { id: 'tw', label: 'Twi' },
  { id: 'ga', label: 'Ga' },
] as const
</script>

<template>
  <div v-if="u" class="account">
    <aside class="panel summary">
      <span class="avatar" aria-hidden="true">{{ initials(u.name) }}</span>
      <h2>{{ u.name }}</h2>
      <p class="label">{{ u.jobTitle || ROLE_NAME[u.role] }}</p>
      <dl>
        <div><dt>Role</dt><dd>{{ ROLE_NAME[u.role] }}</dd></div>
        <div><dt>Zone</dt><dd>{{ u.zoneId ? ZONE_NAME[u.zoneId] ?? u.zoneId : 'All zones' }}</dd></div>
        <div><dt>Email</dt><dd class="wrap">{{ u.email }}</dd></div>
        <div><dt>Status</dt><dd><span class="dot" /> Active</dd></div>
      </dl>
      <a class="btn-ghost center" :href="HOME[u.role]">Back to my dashboard</a>
      <button class="btn-ghost" type="button" @click="signOutNow">Sign out</button>
    </aside>

    <section class="panel main">
      <div class="tabs" role="tablist" aria-label="Account sections">
        <BackButton class="tab-back" :fallback="HOME[u.role]" />
        <a role="tab" href="#/profile" :aria-selected="props.tab === 'details'">Personal details</a>
        <a role="tab" href="#/profile/security" :aria-selected="props.tab === 'security'">Password and security</a>
      </div>

      <!-- Personal details -->
      <form v-if="props.tab === 'details'" class="form body" @submit.prevent="saveDetails" @input="saved = false">
        <div class="form-head">
          <h2>Personal details</h2>
          <p>How you appear in the audit log and to other officers.</p>
        </div>
        <p v-if="detailsError" class="alert error" role="alert">{{ detailsError }}</p>
        <p v-if="saved" class="alert ok" role="status">Saved.</p>
        <div class="grid">
          <div class="fld">
            <label for="name">Full name</label>
            <input id="name" v-model="form.name" autocomplete="name" required minlength="2" maxlength="80" />
          </div>
          <div class="fld">
            <label for="job">Job title <span class="label">(optional)</span></label>
            <input id="job" v-model="form.jobTitle" autocomplete="organization-title" maxlength="80" placeholder="e.g. Flood desk officer" />
          </div>
          <div class="fld">
            <label for="phone">Work phone <span class="label">(optional)</span></label>
            <input id="phone" v-model="form.phone" type="tel" autocomplete="tel" inputmode="tel" maxlength="20" placeholder="+233 24 123 4567" />
            <span class="help">Only administrators see it. Never shown on alert screens.</span>
          </div>
          <div class="fld">
            <label for="lang">Language for alert previews</label>
            <select id="lang" v-model="form.language">
              <option v-for="l in LANGS" :key="l.id" :value="l.id">{{ l.label }}</option>
            </select>
          </div>
          <div class="fld">
            <label for="email-ro">Email</label>
            <input id="email-ro" :value="u.email" readonly />
            <span class="help">To change it, ask your administrator.</span>
          </div>
          <div class="fld">
            <label for="role-ro">Role and zone</label>
            <input id="role-ro" :value="`${ROLE_NAME[u.role]} · ${u.zoneId ? ZONE_NAME[u.zoneId] ?? u.zoneId : 'All zones'}`" readonly />
            <span class="help">Set by an administrator.</span>
          </div>
        </div>
        <div class="actions">
          <button class="btn-ghost" type="button" :disabled="!dirty" @click="fill(); saved = false">Discard changes</button>
          <button class="btn-primary" type="submit" :disabled="!dirty" :aria-busy="saving">{{ saving ? 'Saving…' : 'Save changes' }}</button>
        </div>
      </form>

      <!-- Password and security -->
      <div v-else class="body sec">
        <form class="form" @submit.prevent="savePassword" @input="pwError = null">
          <div class="form-head">
            <h2>Change password</h2>
            <p>Changing it signs you out on every other device.</p>
          </div>
          <p v-if="u.passwordLocked" class="alert info">
            This is a shared <b>demo account</b>, so its password stays <span class="mono">demo1234</span>.
            To try this, ask the admin to invite you, then use your invitation link.
          </p>
          <template v-else>
            <p v-if="pwError" class="alert error" role="alert">{{ pwError }}</p>
            <p v-if="pwDone" class="alert ok" role="status">Password changed. Other devices were signed out.</p>
            <input type="email" name="email" autocomplete="username" :value="u.email" hidden readonly />
            <PasswordField id="current-password" v-model="pw.current" label="Current password" autocomplete="current-password" />
            <PasswordField id="new-password" v-model="pw.next" label="New password" autocomplete="new-password" meter :email="u.email" />
            <PasswordField id="confirm-password" v-model="pw.again" label="Type the new password again" autocomplete="new-password" />
            <p class="label">Forgot your current password? <a class="text-link" href="#/forgot" @click="signOut('Signed out so you can reset your password.')">Reset it by email</a>.</p>
            <div class="actions">
              <button class="btn-primary" type="submit" :aria-busy="pwBusy">{{ pwBusy ? 'Saving…' : 'Change password' }}</button>
            </div>
          </template>
        </form>

        <div class="facts">
          <h3 class="title">Sign-in details</h3>
          <dl>
            <div><dt>Last signed in</dt><dd>{{ when(u.lastActiveAt) }}</dd></div>
            <div><dt>Password last changed</dt><dd>{{ u.passwordChangedAt ? when(u.passwordChangedAt) : 'Not since the account was created' }}</dd></div>
            <div><dt>Two-step verification</dt><dd>{{ u.mfa ? 'On' : 'Off' }} <span class="label">· handled by Amazon Cognito on AWS (not in this prototype)</span></dd></div>
            <div><dt>Sessions</dt><dd>Sign-ins last 12 hours. Five wrong passwords lock the account for 15 minutes.</dd></div>
          </dl>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.account {
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: var(--s4);
  align-items: start;
}
.summary {
  padding: var(--s6) var(--s5);
  display: grid;
  gap: var(--s3);
  justify-items: center;
  text-align: center;
}
.avatar {
  width: 84px;
  height: 84px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--surface);
  display: grid;
  place-items: center;
  font-size: 30px;
}
.summary h2 {
  font-size: 20px;
  font-weight: 500;
}
dl {
  margin: var(--s3) 0;
  width: 100%;
  display: grid;
  gap: var(--s2);
  text-align: left;
}
dl div {
  display: grid;
  grid-template-columns: 110px 1fr;
  gap: var(--s2);
  padding-bottom: var(--s2);
  border-bottom: 1px solid var(--line);
}
dt {
  color: var(--ink-muted);
}
dd {
  margin: 0;
}
.wrap {
  word-break: break-all;
}
.dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--safe);
}
.summary .btn-ghost {
  width: 100%;
}
.center {
  text-align: center;
  text-decoration: none;
}
.main {
  overflow: hidden;
}
.tabs {
  display: flex;
  gap: var(--s1);
  padding: var(--s3) var(--s4) 0;
  border-bottom: 1px solid var(--line);
}
.tab-back {
  align-self: center;
  margin: 0 var(--s3) var(--s2) 0;
}
.tabs a {
  padding: var(--s3) var(--s4);
  color: var(--ink-muted);
  text-decoration: none;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}
.tabs a[aria-selected='true'] {
  color: var(--ink);
  border-color: var(--ink);
}
.body {
  padding: var(--s6);
  max-width: 820px;
}
.grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s4) var(--s5);
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--s3);
  margin-top: var(--s2);
}
.actions button:disabled {
  opacity: 0.45;
  cursor: default;
}
.sec {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: var(--s6);
  max-width: 980px;
}
.facts {
  display: grid;
  gap: var(--s2);
  align-content: start;
  background: var(--canvas);
  border-radius: var(--r-card);
  padding: var(--s5);
}
.facts dl div {
  grid-template-columns: 1fr;
  gap: 2px;
}
@media (max-width: 980px) {
  .account,
  .sec,
  .grid {
    grid-template-columns: 1fr;
  }
}
</style>
