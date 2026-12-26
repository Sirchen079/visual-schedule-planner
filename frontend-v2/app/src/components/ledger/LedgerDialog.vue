<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from '../AppIcon.vue'

const props = defineProps<{ title: string; busy?: boolean; error?: string; wide?: boolean }>()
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
  panel.value?.querySelector<HTMLElement>(message.includes('金额') ? '[inputmode="decimal"]' : '[data-focus]')?.focus()
})
</script>

<template>
  <dialog ref="panel" class="ledger-dialog" :class="{ wide }" :aria-label="title"
    @keydown.stop @cancel.prevent="!busy && $emit('close')">
    <header>
      <h2>{{ title }}</h2>
      <button type="button" aria-label="关闭" :disabled="busy" @click="$emit('close')">
        <AppIcon name="x" :size="16"/>
      </button>
    </header>
    <div class="dialog-body"><slot /></div>
    <footer v-if="$slots.actions || error">
      <div v-if="error" class="ledger-error" role="alert">{{ error }}</div>
      <div class="dialog-actions" v-if="$slots.actions"><slot name="actions" /></div>
    </footer>
  </dialog>
</template>

<style scoped>
.ledger-dialog {
  width: min(490px, calc(100vw - 32px)); max-width: none; max-height: calc(100dvh - 48px);
  margin: auto; padding: 0; background: var(--bg-raise); color: var(--ink);
  border: 1px solid var(--line-2); border-radius: 12px; box-shadow: var(--shadow-panel);
}
.ledger-dialog[open] { display: flex; flex-direction: column; }
.ledger-dialog.wide { width: min(640px, calc(100vw - 32px)); }
.ledger-dialog::backdrop { background: rgba(18, 13, 9, .46); }
header, .dialog-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
header { padding: 16px 20px 12px; border-bottom: 1px solid var(--line); }
header h2 { font: 600 19px/1.4 var(--serif); max-height: 3em; overflow: auto; overflow-wrap: anywhere; }
header > button { display: grid; place-items: center; width: 32px; height: 32px; flex: none; padding: 0; }
.dialog-body { padding: 16px 20px; overflow: auto; overscroll-behavior: contain; }
footer { padding: 12px 20px; border-top: 1px solid var(--line); }
.dialog-actions { justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
.ledger-error { margin: 0 0 8px; overflow-wrap: anywhere; max-height: 20vh; overflow: auto; }
</style>
