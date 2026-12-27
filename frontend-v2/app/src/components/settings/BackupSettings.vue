<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { busyLabels, useBackupStore } from '../../stores/backup'
import AppIcon from '../AppIcon.vue'
import BackupSummary from './BackupSummary.vue'

const backup = useBackupStore()
const desktop = !!window.zhishiBackup
const busy = computed(() => !!backup.pending)
const latest = computed(() => backup.data?.latest)
const message = ref<HTMLElement>()
const copies = ref<HTMLElement>()
const stamp = (value: string) => new Date(value).toLocaleString('sv-SE')
const name = (path: string) => path.split(/[\\/]/).pop()

onMounted(() => {
  if (desktop && !backup.data && !backup.pending) void backup.act('state')
})
watch(() => backup.success || backup.error, async value => {
  if (value) {
    await nextTick()
    if (backup.restored && backup.success) {
      copies.value?.focus({ preventScroll: true })
      copies.value?.scrollIntoView?.({ block: 'start' })
    } else message.value?.scrollIntoView?.({ block: 'nearest' })
  }
})
</script>

<template>
  <section id="settings-backup" aria-labelledby="backup-heading">
    <header>
      <h2 id="backup-heading">备份与恢复</h2>
      <button v-if="desktop" type="button" class="quiet" :disabled="busy" @click="backup.act('folder')">
        <AppIcon name="folder" :size="15" />打开数据目录
      </button>
    </header>
    <template v-if="!desktop">
      <p>请在知时桌面版打开「设置 → 备份与恢复」，创建或恢复 ZIP 备份。</p>
      <p>单独运行后端时，请先停止服务，再复制数据目录中的整个 v2 文件夹。</p>
    </template>
    <template v-else>
      <div v-if="backup.data" class="current">
        <div>
          <h3>{{ backup.current ? '正在使用恢复副本' : '正在使用原始数据' }}</h3>
          <p v-if="backup.current">源自 <time>{{ stamp(backup.current.createdAt) }}</time> 的备份。更改只保存在此副本中。</p>
          <p v-else>备份包含已保存的记录、日记与对话草稿、技能和资料附件。</p>
        </div>
        <button v-if="backup.current" :disabled="busy" @click="backup.act('switchData', 'original')">切回原始数据</button>
      </div>
      <div class="actions" v-if="backup.data">
        <button id="create-backup" class="primary" :disabled="busy" @click="backup.act('create')">创建备份</button>
        <button id="restore-backup" :disabled="busy" @click="backup.act('restore')">从备份恢复</button>
      </div>
      <p class="privacy">ZIP 未加密，请妥善保管。只恢复自己创建的备份。</p>

      <div ref="message" class="feedback" aria-live="polite">
        <p v-if="backup.pending" role="status">{{ busyLabels[backup.pending] }}</p>
        <div v-else-if="backup.error" class="error" role="alert">
          <AppIcon name="alert" :size="16" />{{ backup.error }}
          <button v-if="!backup.data" @click="backup.act('state')">重新读取</button>
        </div>
        <p v-else-if="backup.success && !backup.restored" class="success" role="status">
          <AppIcon name="check" :size="16" />{{ backup.success }}
        </p>
      </div>

      <template v-if="backup.data">
        <section class="section" aria-labelledby="latest-heading">
          <h3 id="latest-heading">最近一次备份</h3>
          <template v-if="latest">
            <div class="row">
              <div>
                <time>{{ stamp(latest.createdAt) }}</time>
                <p class="filename" :title="latest.path">{{ name(latest.path) }}</p>
              </div>
              <button :disabled="busy" @click="backup.act('reveal')">在文件夹中显示</button>
            </div>
            <BackupSummary :info="latest" />
          </template>
          <p v-else>这份数据还没有备份记录。创建时可选择保存文件夹。</p>
        </section>

        <section ref="copies" class="section" tabindex="-1" aria-labelledby="copies-heading">
          <h3 id="copies-heading">本机恢复副本</h3>
          <p>知时会将 ZIP 恢复为独立副本。切换时会重启，原始数据会保留。</p>
          <p v-if="backup.restored && backup.success" class="success" role="status">
            <AppIcon name="check" :size="16" />{{ backup.success }}
          </p>
          <ul v-if="backup.data.copies.length" class="copies">
            <li v-for="copy in backup.data.copies" :key="copy.id" :data-copy="copy.id">
              <div class="row">
                <div>
                  <h4>备份于 <time>{{ stamp(copy.createdAt) }}</time></h4>
                  <p>恢复于 <time>{{ stamp(copy.restoredAt) }}</time></p>
                </div>
                <span v-if="copy.id === backup.data.active" class="active"><AppIcon name="check" :size="15" />当前使用</span>
                <button v-else :class="{ primary: copy.id === backup.restored }" :disabled="busy"
                  :aria-label="'切换到副本，恢复于 ' + stamp(copy.restoredAt)" @click="backup.act('switchData', copy.id)">切换到副本</button>
              </div>
              <BackupSummary :info="copy" :expanded="copy.id === backup.restored" />
            </li>
          </ul>
        </section>
        <details class="scope">
          <summary>恢复后需要重新设置什么？</summary>
          <p>请重新配置 AI 模型、联网和 OCR 服务、外部工具及本地文件夹。密钥、工具授权和外部文件夹索引不随备份转移。</p>
          <p>秘书自动安排和定期资料检索默认关闭。待执行的审批已失效。专注或休息计时在副本中截止到备份时刻。</p>
        </details>
      </template>
    </template>
  </section>
</template>

<style scoped>
#settings-backup {
  padding: 4px 0 16px; color: var(--ink); font-size: 13px; line-height: 1.6;
  container: backup / inline-size; overflow-wrap: anywhere;
}
header, .row, .current, .actions {
  display: flex; align-items: center; justify-content: space-between;
  flex-wrap: wrap; gap: 8px 16px;
}
header { margin-bottom: 16px; }
h2 { font: 600 20px/1.4 var(--serif); }
h3 { font-size: 14px; font-weight: 600; }
h4 { font-weight: 500; font-size: 13px; }
p { margin-top: 4px; max-width: 68ch; color: var(--ink-2); }
.current > div, .row > div { min-width: 0; flex: 1 1 260px; }
.actions { justify-content: flex-start; gap: 8px; margin-top: 14px; }
.privacy { margin-top: 8px; font-size: 12px; color: var(--ink-3); }
button, .active, .feedback > * {
  display: inline-flex; gap: 6px; align-items: center; font: 500 12.5px/1.5 var(--sans);
}
button {
  min-height: 34px; padding: 6px 12px; color: var(--ink); background: var(--bg-raise);
  border: 1px solid var(--line-2); border-radius: var(--radius-s);
}
button:hover:not(:disabled) { border-color: var(--line-hover); background: var(--bg-bubble); }
button.quiet { background: transparent; color: var(--ink-2); }
button.primary { background: var(--btn-new-bg); border-color: transparent; color: var(--btn-new-text); }
button.primary:hover:not(:disabled) { background: var(--btn-new-bg-hover); border-color: transparent; }
button:disabled { opacity: .65; cursor: wait; }
button:focus-visible, summary:focus-visible { outline: 2px solid var(--amber); outline-offset: 3px; }
.current + .actions button { min-height: 36px; padding-inline: 16px; }
.feedback { scroll-margin: 16px; }
.feedback > * { margin-top: 12px; align-items: baseline; }
.feedback :deep(svg) { flex: none; align-self: center; }
.feedback .error { color: var(--terra-soft); }
.active, .success { color: var(--ok); }
.section .success { display: flex; gap: 6px; align-items: center; margin-top: 8px; }
.section .success :deep(svg) { flex: none; }
.section { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--line-2); }
.section:focus { outline: none; }
.section:focus-visible h3 { color: var(--amber-soft); }
.section > .row { margin-top: 8px; }
time { font: 500 12.5px var(--mono); }
.filename, .copies p { font-size: 12px; color: var(--ink-3); }
.filename { user-select: text; }
.copies { margin-top: 12px; }
.copies li { padding: 12px 0; border-top: 1px solid var(--line); }
.copies p time { font-size: 11.5px; }
.scope { margin-top: 12px; font-size: 12.5px; }
.scope summary { width: fit-content; padding-block: 6px; color: var(--amber-soft); cursor: pointer; }
.scope summary:hover { color: var(--ink); }
@container backup (max-width: 440px) {
  .current > div, .row > div { flex-basis: 100%; }
  h2 { font-size: 18px; }
  .current + .actions button { padding-inline: 12px; }
}
</style>
