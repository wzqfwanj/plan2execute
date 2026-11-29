<script setup>
// 登录页根组件：账号密码登录，成功后回到计划页
import { ref } from "vue";

const username = ref("");
const password = ref("");
const error = ref("");
const loading = ref(false);

async function submit() {
  if (loading.value) return;
  error.value = "";
  loading.value = true;
  try {
    const response = await fetch("login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: username.value.trim(), password: password.value }),
    });
    const data = await response.json().catch(() => ({}));
    if (response.ok) {
      location.href = "./";
      return;
    }
    error.value = data.error || "登录失败，请重试";
  } catch (err) {
    error.value = "网络异常，请重试";
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <main class="login-main">
    <section class="login">
      <h1>计划</h1>
      <p class="sub">登录后查看你的计划</p>

      <form class="form" @submit.prevent="submit">
        <label class="field">
          <span class="label">账号</span>
          <input
            v-model="username"
            class="input"
            type="text"
            autocomplete="username"
            required
            autofocus
          />
        </label>
        <label class="field">
          <span class="label">密码</span>
          <input
            v-model="password"
            class="input"
            type="password"
            autocomplete="current-password"
            required
          />
        </label>

        <p v-if="error" class="error" role="alert">{{ error }}</p>

        <button class="submit" type="submit" :disabled="loading">
          {{ loading ? "登录中…" : "登录" }}
        </button>
      </form>
    </section>
  </main>
</template>

<style scoped>
.login-main {
  display: grid;
  place-items: center;
  min-height: 100vh;
  max-width: none;
  padding: 40px 20px;
}

.login {
  width: 100%;
  max-width: 320px;
}

.sub {
  margin-bottom: 28px;
}

.form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.field {
  display: block;
}

.label {
  display: block;
  margin-bottom: 6px;
  color: var(--muted);
  font-size: 12px;
}

.input {
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: transparent;
  color: var(--fg);
  font: inherit;
  transition: border-color 120ms ease;
}

.input:focus {
  border-color: var(--muted);
  outline: none;
}

.error {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.submit {
  margin-top: 6px;
  padding: 10px 16px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--hover);
  color: var(--fg);
  font: inherit;
  cursor: pointer;
  transition: background-color 120ms ease, opacity 120ms ease;
}

.submit:hover:not(:disabled) {
  background: var(--line);
}

.submit:focus-visible {
  outline: 1px solid var(--muted);
  outline-offset: 2px;
}

.submit:disabled {
  opacity: 0.5;
  cursor: default;
}
</style>
