<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Status } from '../../types'
import {
  ROLE_LABEL,
  ZONE_LABEL,
  inviteUser,
  sendReset,
  setStatus,
  users,
  type AccountStatus,
  type StaffRole,
  type ZoneScope,
} from '../../stores/admin'
import StatusChip from '../StatusChip.vue'

/* Staff accounts (brief §7.6). Citizens are not listed: they stay anonymous. */
const STATUS_CHIP: Record<AccountStatus, { status: Status; label: string }> = {
  active: { status: 'safe', label: 'Active' },
  invited: { status: 'watch', label: 'Invited' },
  suspended: { status: 'offline', label: 'Suspended' },
}
// Roles that can approve alerts or manage the system must use MFA.
const needsMfa = (r: StaffRole) => r !== 'collector'

const RANK: Record<AccountStatus, number> = { invited: 0, suspended: 1, active: 2 }
const rows = computed(() => [...users].sort((a, b) => RANK[a.status] - RANK[b.status] || a.id.localeCompare(b.id)))

/* Messages after an action (reset sent, invite failed…) */
const note = ref<{ text: string; ok: boolean } | null>(null)
async function reset(u: (typeof users)[number]) {
  const text = await sendReset(u)
  note.value = { text, ok: text.startsWith('Reset link sent') }
}

/* Invite form */
const name = ref('')
const email = ref('')
const inviting = ref(false)
const role = ref<StaffRole>('collector')
const zone = ref<ZoneScope>('makola')
// Field workers are tied to one zone. Officers and admins cover all zones.
watch(role, (r) => (zone.value = r === 'collector' ? 'makola' : 'all'))
const zoneChoices = computed<ZoneScope[]>(() => (role.value === 'collector' ? ['makola', 'east-legon'] : ['all']))
const canInvite = computed(() => name.value.trim().length >= 3 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()))
async function invite() {
  if (!canInvite.value || inviting.value) return
  inviting.value = true
  const err = await inviteUser(name.value.trim(), email.value.trim(), role.value, zone.value)
  inviting.value = false
  note.value = err ? { text: err, ok: false } : { text: `Invitation sent to ${email.value.trim()}. See Email outbox.`, ok: true }
  if (!err) {
    name.value = ''
    email.value = ''
  }
}
</script>

<template>
  <div class="grid">
    <section class="panel card">
      <h2 class="title">Staff accounts</h2>
      <p v-if="note" class="alert" :class="note.ok ? 'ok' : 'error'" role="status">{{ note.text }}</p>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Role</th>
              <th>Zone</th>
              <th>Status</th>
              <th>MFA</th>
              <th>Last active</th>
              <th><span class="sr">Action</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in rows" :key="u.id">
              <td>
                {{ u.name }}
                <span v-if="u.locked" class="lock">Locked</span>
                <div class="mono label">{{ u.id }}<template v-if="u.email"> · {{ u.email }}</template></div>
              </td>
              <td>{{ ROLE_LABEL[u.role] }}</td>
              <td>{{ ZONE_LABEL[u.zone] }}</td>
              <td><StatusChip :status="STATUS_CHIP[u.status].status" :label="STATUS_CHIP[u.status].label" /></td>
              <td>
                <span v-if="u.mfa">On</span>
                <span v-else-if="needsMfa(u.role)" class="warn">Off: required for this role</span>
                <span v-else class="label">Off</span>
              </td>
              <td>{{ u.lastActive }}</td>
              <td class="act">
                <button v-if="u.status === 'active' && u.role !== 'admin'" class="small" @click="setStatus(u, 'suspended')">
                  Suspend
                </button>
                <button v-else-if="u.status === 'suspended'" class="small" @click="setStatus(u, 'active')">Reactivate</button>
                <button v-if="u.status !== 'suspended'" class="small" :title="u.status === 'invited' ? 'Send the invitation link again' : 'Email a one-time link to choose a new password'" @click="reset(u)">
                  {{ u.status === 'invited' ? 'Resend invite' : u.locked ? 'Unlock + reset' : 'Reset password' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="label">
        Citizens are not listed. They use the app anonymously or subscribe to SMS. Their phone numbers are stored
        encrypted in the backend and are never shown here (Act 843).
      </p>
    </section>

    <form class="panel card invite" @submit.prevent="invite">
      <h2 class="title">Invite a staff member</h2>
      <label>
        <span class="label">Name or team label</span>
        <input v-model="name" placeholder="e.g. Team Makola 3" />
      </label>
      <label>
        <span class="label">Work email</span>
        <input v-model="email" type="email" autocomplete="off" placeholder="name@ama.gov.gh" />
      </label>
      <label>
        <span class="label">Role</span>
        <select v-model="role">
          <option v-for="(label, id) in ROLE_LABEL" :key="id" :value="id">{{ label }}</option>
        </select>
      </label>
      <label>
        <span class="label">Zone</span>
        <select v-model="zone">
          <option v-for="z in zoneChoices" :key="z" :value="z">{{ ZONE_LABEL[z] }}</option>
        </select>
      </label>
      <p class="label">
        {{ role === 'collector' ? 'Field workers are tied to one zone.' : 'Officers and admins must turn on MFA at first sign-in.' }}
      </p>
      <button class="primary" type="submit" :disabled="!canInvite || inviting">{{ inviting ? 'Sending…' : 'Send invite' }}</button>
      <p class="label">They get an email with a link (valid 3 days) to choose a password. Prototype: see Email outbox.</p>
    </form>
  </div>
</template>

<style scoped>
.lock {
  margin-left: 6px;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: var(--r-pill);
  background: var(--danger-tint);
  color: var(--danger);
}
.act {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.grid {
  display: grid;
  grid-template-columns: 1fr 320px;
  gap: var(--s4);
  align-items: start;
}
.card {
  padding: var(--s5);
  display: grid;
  gap: var(--s3);
  min-width: 0;
}
.scroll {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
th {
  text-align: left;
  font-weight: 400;
  color: var(--ink-muted);
  font-size: 12px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}
td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--line);
}
.warn {
  color: var(--danger);
}
.act {
  text-align: right;
  white-space: nowrap;
}
.small {
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-pill);
  padding: 6px 12px;
  font-size: 12px;
}
.invite label {
  display: grid;
  gap: 4px;
}
input,
select {
  font: inherit;
  padding: 10px 12px;
  border-radius: var(--r-card);
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
}
.primary {
  border: 0;
  background: var(--ink);
  color: var(--surface);
  border-radius: var(--r-pill);
  padding: 10px 16px;
}
.primary:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
@media (max-width: 1100px) {
  .grid {
    grid-template-columns: 1fr;
  }
}
</style>
