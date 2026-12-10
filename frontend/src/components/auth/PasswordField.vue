<script setup lang="ts">
/*
 * Password input with Show/Hide (web.dev sign-in form guidance) and, for new passwords,
 * a strength meter that follows the server's rules (length first, no common passwords).
 */
import { computed, ref } from 'vue'
import { passwordStrength } from '../../stores/session'

const props = defineProps<{
  id: string
  label: string
  autocomplete: 'current-password' | 'new-password'
  /** Show the strength meter and rules (new passwords only). */
  meter?: boolean
  email?: string
  autofocus?: boolean
}>()
const model = defineModel<string>({ required: true })
const shown = ref(false)
const strength = computed(() => passwordStrength(model.value, props.email))
const WORD = ['Not allowed', 'Weak', 'Fair', 'Good', 'Strong']
</script>

<template>
  <div class="field">
    <div class="row">
      <label :for="id">{{ label }}</label>
      <button
        type="button"
        class="toggle"
        :aria-controls="id"
        :aria-label="shown ? 'Hide password.' : 'Show password as plain text. Warning: this will display your password on the screen.'"
        @click="shown = !shown"
      >
        {{ shown ? 'Hide' : 'Show' }}
      </button>
    </div>
    <input
      :id="id"
      v-model="model"
      :name="id"
      :type="shown ? 'text' : 'password'"
      :autocomplete="autocomplete"
      :autofocus="autofocus"
      :aria-describedby="meter ? `${id}-rules` : undefined"
      required
      maxlength="128"
      spellcheck="false"
      autocapitalize="off"
    />
    <div v-if="meter" :id="`${id}-rules`" class="meter" :data-score="model ? strength.score : -1" aria-live="polite">
      <div class="bars" aria-hidden="true"><i /><i /><i /><i /></div>
      <span>
        <b v-if="model">{{ WORD[strength.score] }}.</b>
        {{ strength.hint }}
      </span>
    </div>
  </div>
</template>

<style scoped>
.field {
  display: grid;
  gap: 6px;
}
.row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}
label {
  font-weight: 500;
}
.toggle {
  border: 0;
  background: none;
  padding: 0;
  font-size: 13px;
  color: var(--ink-muted);
  text-decoration: underline;
  text-underline-offset: 3px;
}
input {
  font: inherit;
  font-size: 16px; /* 16px stops phones zooming in */
  padding: 12px 14px;
  border: 1px solid #c9c9c4;
  border-radius: var(--r-card);
  background: var(--surface);
  width: 100%;
}
input:focus {
  outline: 2px solid var(--ink);
  outline-offset: 1px;
}
.meter {
  display: grid;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-muted);
}
.bars {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 4px;
}
.bars i {
  height: 4px;
  border-radius: 2px;
  background: var(--line);
}
[data-score='0'] .bars i:nth-child(-n + 1) {
  background: var(--danger);
}
[data-score='1'] .bars i:nth-child(-n + 1) {
  background: var(--danger);
}
[data-score='2'] .bars i:nth-child(-n + 2) {
  background: var(--watch);
}
[data-score='3'] .bars i:nth-child(-n + 3) {
  background: var(--safe);
}
[data-score='4'] .bars i {
  background: var(--safe);
}
</style>
