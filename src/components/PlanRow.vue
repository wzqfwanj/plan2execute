<script setup>
// 单条计划：勾选框 + 文字 + 删除按钮
defineProps({
  item: { type: Object, required: true },
});

const emit = defineEmits(["toggle", "remove"]);
</script>

<template>
  <li class="row" :class="{ done: item.done }">
    <label class="check">
      <input
        type="checkbox"
        :checked="item.done"
        :aria-label="item.done ? '标记为未完成' : '标记为已完成'"
        @change="emit('toggle', item)"
      />
      <span class="box" aria-hidden="true"></span>
    </label>
    <span class="text">{{ item.text }}</span>
    <button
      class="del"
      type="button"
      title="删除"
      aria-label="删除这条计划"
      @click="emit('remove', item)"
    >
      ×
    </button>
  </li>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 11px 6px;
  border-bottom: 1px solid var(--line);
  border-radius: 6px;
  transition: background-color 120ms ease;
}

.row:hover {
  background: var(--hover);
}

.check {
  position: relative;
  display: inline-flex;
  flex: none;
  width: 16px;
  height: 16px;
  cursor: pointer;
}

.check input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
}

.box {
  position: relative;
  display: block;
  width: 16px;
  height: 16px;
  border: 1px solid var(--muted);
  border-radius: 3px;
  transition: background-color 120ms ease, border-color 120ms ease;
}

.check input:checked + .box {
  border-color: var(--fg);
  background: var(--fg);
}

.check input:checked + .box::after {
  content: "";
  position: absolute;
  top: 1px;
  left: 5px;
  width: 3px;
  height: 7px;
  border: solid var(--bg);
  border-width: 0 1.5px 1.5px 0;
  transform: rotate(43deg);
}

.check input:focus-visible + .box {
  outline: 1px solid var(--muted);
  outline-offset: 2px;
}

.text {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

.done .text {
  color: var(--muted);
  text-decoration: line-through;
  text-decoration-thickness: 1px;
}

.del {
  flex: none;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: none;
  color: var(--muted);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  opacity: 0.6;
  transition: opacity 120ms ease, color 120ms ease, background-color 120ms ease;
}

.row:hover .del,
.del:focus-visible {
  opacity: 1;
}

.del:hover,
.del:focus-visible {
  color: var(--fg);
  outline: none;
}

@media (hover: none) {
  .del {
    opacity: 0.85;
  }
}
</style>
