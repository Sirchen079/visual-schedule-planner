<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ title: string; busy?: boolean; error?: string; wide?: boolean; errorField?: string }>()
defineEmits<{ close: [] }>()
const panel = ref<HTMLDialogElement>()
onMounted(() => {
  const el = panel.value!
  el.showModal()
  const field = el.querySelector<HTMLInputElement>('[data-focus]')
  field?.focus()
  field?.select()
})
onBeforeUnmount(() => panel.value?.close())
watch(() => props.error, async message => {
  if (!message) return
  await nextTick()
  panel.value?.querySelector<HTMLElement>(props.errorField || '[data-focus]')?.focus()
})
</script>

<template>
  <dialog ref="panel" class="form-dialog" :class="{ wide }" :aria-label="title"
    @keydown.stop @cancel.prevent="!busy && $emit('close')">
    <header>
      <h2>{{ title }}</h2>
      <button type="button" aria-label="关闭" :disabled="busy" @click="$emit('close')">
        <AppIcon name="x" :size="16"/>
      </button>
    </header>
    <div class="dialog-body"><slot /></div>
    <footer v-if="$slots.actions || error">
      <div v-if="error" class="form-error" role="alert">{{ error }}</div>
      <div class="dialog-actions" v-if="$slots.actions"><slot name="actions" /></div>
    </footer>
  </dialog>
</template>

<style scoped>
.form-dialog {
  width: min(490px, calc(100vw - 32px)); max-width: none; max-height: calc(100dvh - 48px);
  margin: auto; padding: 0; background: var(--bg-raise); color: var(--ink);
  border: 1px solid var(--line-2); border-radius: 12px; box-shadow: var(--shadow-panel);
}
.form-dialog[open] { display: flex; flex-direction: column; }
.form-dialog.wide { width: min(640px, calc(100vw - 32px)); }
.form-dialog::backdrop { background: rgba(18, 13, 9, .46); }
header, .dialog-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
header { padding: 16px 20px 12px; border-bottom: 1px solid var(--line); }
header h2 { font: 600 19px/1.4 var(--serif); max-height: 3em; overflow: auto; overflow-wrap: anywhere; }
header > button { display: grid; place-items: center; width: 32px; height: 32px; flex: none; padding: 0; }
header > button:hover { background: var(--ink-wash); border-radius: 7px; }
header > button:focus-visible { outline: 2px solid var(--amber); }
.dialog-body { padding: 16px 20px; overflow: auto; overscroll-behavior: contain; }
footer { padding: 12px 20px; border-top: 1px solid var(--line); }
.dialog-actions { justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
.form-error { color: var(--terra-soft); font-size: 13px; line-height: 1.6; margin: 0 0 8px; overflow-wrap: anywhere; max-height: 20vh; overflow: auto; }
</style>
