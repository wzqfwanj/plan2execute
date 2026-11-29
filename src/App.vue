<script setup>
// 计划页根组件：左侧计划列表 + 右侧 AI 助手面板
import { computed, onMounted, ref } from "vue";
import AiChatPanel from "./components/AiChatPanel.vue";
import PlanRow from "./components/PlanRow.vue";

const items = ref([]);
const draft = ref("");
const error = ref("");
const loading = ref(true);
const saving = ref(false);
const inputEl = ref(null);
let errorTimer = 0;

const suggestions = [
  { label: "还有什么没做", prompt: "我现在还有哪些计划没做完？" },
  { label: "加一条计划", prompt: "帮我加一条计划：明天交周报" },
  { label: "总结一下", prompt: "总结一下我的计划情况" },
];

const doneCount = computed(() => items.value.filter((item) => item.done).length);

function showError(message) {
  error.value = message;
  clearTimeout(errorTimer);
  if (message) {
    errorTimer = setTimeout(() => {
      error.value = "";
    }, 4000);
  }
}

async function api(path, options) {
  const response = await fetch(path, {
    ...options,
    headers: options && options.body ? { "Content-Type": "application/json" } : undefined,
  });
  if (response.status === 401) {
    location.href = "login";
    throw new Error("未登录");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "请求失败，请重试");
  }
  return data;
}

// 未完成在前，同组内新条目在上
function sortItems() {
  items.value.sort((a, b) => {
    if (a.done !== b.done) return a.done ? 1 : -1;
    return b.id - a.id;
  });
}

async function loadPlans() {
  try {
    const data = await api("api/plans");
    items.value = data.items || [];
  } catch (err) {
    showError(err.message);
  } finally {
    loading.value = false;
  }
}

async function add() {
  const text = draft.value.trim();
  if (!text || saving.value) return;
  saving.value = true;
  try {
    const data = await api("api/plans", { method: "POST", body: JSON.stringify({ text }) });
    items.value.push(data.item);
    sortItems();
    draft.value = "";
    showError("");
  } catch (err) {
    showError(err.message);
  } finally {
    saving.value = false;
    inputEl.value?.focus();
  }
}

async function toggle(item) {
  try {
    const data = await api(`api/plans/${item.id}`, {
      method: "PATCH",
      body: JSON.stringify({ done: !item.done }),
    });
    item.done = data.item.done;
    sortItems();
  } catch (err) {
    showError(err.message);
    // 失败时强制重渲染，把勾选框状态还原
    items.value = items.value.slice();
  }
}

async function remove(item) {
  if (!window.confirm(`删除「${item.text}」？`)) return;
  try {
    await api(`api/plans/${item.id}`, { method: "DELETE" });
    items.value = items.value.filter((entry) => entry.id !== item.id);
  } catch (err) {
    showError(err.message);
  }
}

async function logout() {
  try {
    await fetch("logout", { method: "POST" });
  } finally {
    location.href = "login";
  }
}

onMounted(loadPlans);
</script>

<template>
  <main class="page">
    <header class="head">
      <div>
        <h1>计划</h1>
        <p class="sub">写下一行计划，勾选即完成</p>
      </div>
      <button class="logout" type="button" @click="logout">退出</button>
    </header>

    <div class="content layout">
      <section class="plans-col">
        <form class="add" @submit.prevent="add">
          <input
            ref="inputEl"
            v-model="draft"
            class="add-input"
            type="text"
            maxlength="500"
            placeholder="写一条计划，回车添加"
            aria-label="新计划"
            :disabled="saving"
          />
          <button class="add-btn" type="submit" :disabled="saving || !draft.trim()">添加</button>
        </form>

        <p v-if="error" class="error" role="alert">{{ error }}</p>

        <ul v-if="items.length" class="list">
          <PlanRow
            v-for="item in items"
            :key="item.id"
            :item="item"
            @toggle="toggle"
            @remove="remove"
          />
        </ul>
        <p v-else-if="!loading" class="empty">还没有计划。写下第一条吧。</p>

        <p v-if="items.length" class="counter">{{ doneCount }} / {{ items.length }} 已完成</p>
      </section>

      <section class="chat-col">
        <AiChatPanel
          api="api/ai/chat"
          history-api="api/ai/chat/history"
          title="计划助手"
          welcome="我是计划助手：可以回答计划相关的问题，也能按你的意思新增或勾选计划。"
          :suggestions="suggestions"
          placeholder="问点什么，或说「加一条：明天交周报」"
          @changed="loadPlans"
        />
      </section>
    </div>
  </main>
</template>

<style scoped>
.page {
  max-width: 1120px;
}

.head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.logout {
  flex: none;
  margin-top: 2px;
  padding: 2px 0;
  border: 0;
  background: none;
  color: var(--muted);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.logout:hover,
.logout:focus-visible {
  color: var(--fg);
  outline: none;
}

.layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 400px;
  gap: 32px;
  align-items: start;
}

.plans-col {
  min-width: 0;
}

.chat-col {
  position: sticky;
  top: 24px;
  min-width: 0;
}

.add {
  display: flex;
  gap: 10px;
}

.add-input {
  flex: 1;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: transparent;
  color: var(--fg);
  font: inherit;
  transition: border-color 120ms ease;
}

.add-input::placeholder {
  color: var(--muted);
}

.add-input:focus {
  border-color: var(--muted);
  outline: none;
}

.add-btn {
  flex: none;
  padding: 10px 18px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--hover);
  color: var(--fg);
  font: inherit;
  cursor: pointer;
  transition: background-color 120ms ease, opacity 120ms ease;
}

.add-btn:hover:not(:disabled) {
  background: var(--line);
}

.add-btn:focus-visible {
  outline: 1px solid var(--muted);
  outline-offset: 2px;
}

.add-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.error {
  margin: 10px 0 0;
  color: var(--muted);
  font-size: 12px;
}

.list {
  margin: 22px 0 0;
  padding: 0;
  list-style: none;
}

.counter {
  margin: 14px 0 0;
  color: var(--muted);
  font-size: 12px;
  text-align: right;
}

.empty {
  margin: 26px 0 0;
  color: var(--muted);
  font-size: 13px;
}

@media (max-width: 960px) {
  .layout {
    grid-template-columns: 1fr;
    gap: 28px;
  }

  .chat-col {
    position: static;
  }
}

@media (max-width: 560px) {
  .add {
    flex-direction: column;
  }

  .add-btn {
    width: 100%;
  }
}
</style>
