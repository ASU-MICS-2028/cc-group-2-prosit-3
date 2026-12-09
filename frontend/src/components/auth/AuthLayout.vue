<script setup lang="ts">
/* Two-column frame for the sign-in, forgot and reset pages: what the platform is on the left,
   the form on the right. On phones the form comes first so the keyboard never hides the button. */
</script>

<template>
  <div class="auth">
    <aside class="story">
      <a class="brand" href="#/login">
        <svg class="mark" viewBox="0 0 32 32" aria-hidden="true">
          <circle cx="16" cy="16" r="15" fill="#fff" />
          <path d="M7 18c2 1.5 3.5 1.5 5.5 0s3.5-1.5 5.5 0 3.5 1.5 5.5 0" stroke="#111" stroke-width="2" fill="none" stroke-linecap="round" />
          <circle cx="16" cy="11" r="3" fill="#111" />
        </svg>
        <span>SmartCity Accra</span>
      </a>
      <div class="pitch">
        <h1>Clean drains, clean air, fewer floods.</h1>
        <p>
          Early warnings for Accra's AMA and NADMO teams, built on simulated IoT sensors, machine learning and
          a person approving every alert.
        </p>
        <ul>
          <li><b>Flooding</b> Drain levels and a 2-hour flood forecast</li>
          <li><b>Waste</b> Bin fill and smarter collection routes</li>
          <li><b>Air</b> PM2.5 now and for the next 48 hours</li>
        </ul>
      </div>
      <nav class="public" aria-label="Public pages">
        <span class="label">No account needed</span>
        <a href="#/open">Open data</a>
        <a href="#/citizen">Citizen app</a>
        <a href="#/live">Live simulation</a>
      </nav>
    </aside>

    <main class="form-side">
      <div class="card">
        <slot />
      </div>
      <p class="label foot">
        Prototype for ICS 534 at Ashesi University. All sensor data is simulated. Accounts are fake; no real
        personal data is stored (Ghana Data Protection Act, Act 843).
      </p>
    </main>
  </div>
</template>

<style scoped>
.auth {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(360px, 5fr) 6fr;
}
.story {
  background:
    radial-gradient(1200px 600px at -10% 110%, rgb(110 151 191 / 0.45), transparent 60%),
    radial-gradient(800px 500px at 110% -10%, rgb(47 158 85 / 0.25), transparent 60%),
    #111;
  color: #fff;
  padding: var(--s7) var(--s7) var(--s6);
  display: flex;
  flex-direction: column;
  gap: var(--s7);
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: var(--s3);
  color: inherit;
  text-decoration: none;
  font-size: 18px;
  font-weight: 500;
}
.mark {
  width: 34px;
  height: 34px;
}
.pitch {
  margin-top: auto;
  display: grid;
  gap: var(--s4);
  max-width: 460px;
}
h1 {
  font-size: 38px;
  line-height: 1.1;
  font-weight: 500;
  letter-spacing: -0.02em;
}
.pitch p {
  color: rgb(255 255 255 / 0.75);
  font-size: 15px;
}
ul {
  list-style: none;
  padding: 0;
  margin: var(--s2) 0 0;
  display: grid;
  gap: var(--s2);
}
li {
  display: flex;
  gap: var(--s3);
  color: rgb(255 255 255 / 0.8);
}
li b {
  min-width: 72px;
  color: #fff;
  font-weight: 500;
}
.public {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--s3);
}
.public .label {
  color: rgb(255 255 255 / 0.6);
}
.public a {
  color: #fff;
  text-decoration: none;
  border: 1px solid rgb(255 255 255 / 0.3);
  border-radius: var(--r-pill);
  padding: 6px 14px;
  font-size: 13px;
}
.public a:hover {
  border-color: #fff;
}
.form-side {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--s5);
  padding: var(--s6) var(--s5);
}
.card {
  width: min(440px, 100%);
}
.foot {
  max-width: 440px;
  text-align: center;
}
@media (max-width: 860px) {
  .auth {
    grid-template-columns: 1fr;
  }
  .form-side {
    order: -1;
    justify-content: flex-start;
  }
  .story {
    padding: var(--s6) var(--s5);
    gap: var(--s5);
  }
  .pitch {
    margin-top: 0;
  }
  h1 {
    font-size: 28px;
  }
}
</style>
