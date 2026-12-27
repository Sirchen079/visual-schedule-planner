<script setup lang="ts">
/**
 * 输入区：附件（POST /ai/attachments multipart → attachment_ids 随消息）+ 发送/停止。
 * 审批 pending 或 run 进行中时发送禁用；409 冲突给友好提示（可关闭）。
 */
import { computed, inject, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { DRAFT_ATTACHMENT_LIMIT, useConversationStore } from '../../stores/conversation'
import type { LibraryFile } from '../../api/files'
import LibraryPicker from '../LibraryPicker.vue'
import { useRunStore } from '../../stores/run'
import { CHAT_FOCUS_KEY } from '../../composables/hotkeyPorts'
import AppIcon from '../AppIcon.vue'
import { http } from '../../api/http'
import { useResearchContext } from '../../stores/researchContext'

const props = defineProps<{ modelName?: string; needsModel?: boolean }>()
const emit = defineEmits<{ configure: [] }>()
const run = useRunStore()
const conv = useConversationStore()
const research = useResearchContext()
const useProject = ref(true)
watch(() => research.project?.id, () => { useProject.value = true })

const text = computed({ get: () => conv.draftText, set: value => { conv.draftText = value; conv.saveDraft(true) } })
const ownsRun = computed(() => run.conversationId === conv.activeId)
const fileInput = ref<HTMLInputElement | null>(null)
const picking = ref(false)
const remaining = computed(() => DRAFT_ATTACHMENT_LIMIT - conv.draftAttachments.length - conv.pendingUploads)
const ta = ref<HTMLTextAreaElement | null>(null)
// 光标停在草稿末尾时，窗口变窄会增加折行，继续显示正在编辑的最后一行。
let draftWidth = 0
useResizeObserver(ta, ([entry]) => {
  const el = ta.value
  const width = entry.contentRect.width
  if (el && width !== draftWidth && document.activeElement === el &&
      el.selectionStart === el.value.length) el.scrollTop = el.scrollHeight
  draftWidth = width
})
const draggingFiles = ref(false)
const attachmentsDisabled = computed(() => run.isActive || conv.sending || conv.loading || conv.initializing || !!conv.remoteRunId)
/** 计划模式：AI 先给 plan_card，批准后才执行（POST /ai/chat/stream body.plan_mode） */
const planMode = ref(false)
const brainstormMode = computed({ get: () => conv.activeBrainstormMode, set: value => conv.setBrainstormMode(value) })
function togglePlan(): void {
  planMode.value = !planMode.value
  if (planMode.value) brainstormMode.value = false
}
function toggleBrainstorm(): void {
  brainstormMode.value = !brainstormMode.value
  if (brainstormMode.value) planMode.value = false
}
watch(() => conv.viewVersion, () => {
  planMode.value = false
  picking.value = false
})

/* c 键全局聚焦入口：App 级 provide 注册表（CHAT_FOCUS_KEY），本组件挂载时登记
 * textarea 聚焦函数、卸载时注销。不用组件间直接 import / window 事件——注册表由壳层持有，
 * 方向单一且可在单测中直调。 */
const chatFocusRegistry = inject(CHAT_FOCUS_KEY, null)
let deregisterChatFocus: (() => void) | null = null
onMounted(() => {
  deregisterChatFocus = chatFocusRegistry?.register(focusTa) ?? null
})
onUnmounted(() => {
  deregisterChatFocus?.()
  deregisterChatFocus = null
})

/** 聚焦并把光标落到文本末尾（按 c 即续写，不打断已有草稿）。 */
function focusTa(): void {
  const el = ta.value
  if (!el) return
  el.focus()
  const end = el.value.length
  el.setSelectionRange(end, end)
}
defineExpose({ focusTa })

// run 活跃/远端 run 时仍可发送：本地活跃 run 走运行中插话（steering，下一次工具调用后当轮消化），
// 远端 run 走 v1 排队（QueueBar 可见），sendMessage 内部自动分流
const answering = computed(() => ownsRun.value && (run.phase === 'awaiting_approval' || run.phase === 'awaiting_input'))
const canSend = computed(() => text.value.trim().length > 0 && !conv.sending && !conv.loading &&
  !run.connecting && !answering.value && !run.conflict && !conv.uploading && !conv.initializing)
const sendLabel = computed(() => {
  if (run.phase === 'streaming' && ownsRun.value) return '补充到当前任务（Enter）'
  if (run.isActive || conv.remoteRunId) return '加入待发队列（Enter）'
  return props.needsModel ? '配置模型后发送，保留草稿' : '发送（Enter）'
})

const microtext = computed<string | null>(() => {
  if (conv.error) return conv.error
  if (conv.persistenceError) return conv.persistenceError
  if (conv.remoteRunId && !run.hasLiveStream()) return '此会话正在另一个窗口执行，已保存的进度会自动同步。'
  if (!ownsRun.value) return run.isActive ? '另一个会话正在执行，可返回该会话查看或停止。' : null
  if (run.conflict) return run.conflictMessage
  if (run.phase === 'awaiting_input') return run.error?.message ?? run.notice ?? '请回答上方问题；提交后继续原任务，也可以明确跳过。'
  // 审批待决期出现的错误（如 resume 被拒 ResumeBlockedOut）优先于常规等待提示展示
  if (run.phase === 'awaiting_approval' && run.error) return run.error.message
  // 信息级微文本（非错误）：ready_to_resume=false 的「同批还有 N 项待决」优先于常规等待文案
  if (run.phase === 'awaiting_approval' && run.notice) return run.notice
  if (run.phase === 'awaiting_approval')
    return '审批待决 — 发送已暂停，批准或拒绝后知时将继续执行'
  if (run.phase === 'streaming') return '按 Enter 补充要求。若本轮来不及处理，会排到下一条。'
  if (props.needsModel && text.value.trim()) return '尚未启用模型。打开配置会保留这段草稿。'
  if (run.phase === 'error' && run.error) return run.error.message
  // consumed 幂等等信息级提示在 done 后依然可见（低优先级，不遮错误）
  if (run.notice) return run.notice
  if (conv.error) return conv.error
  return null
})

const microTone = computed(() =>
  run.conflict || run.phase === 'error' || (run.phase === 'awaiting_approval' && !!run.error) ? 'warn' : 'info',
)

function send(): void {
  if (!canSend.value) return
  if (props.needsModel && !run.isActive && !conv.remoteRunId) {
    emit('configure')
    return
  }
  const message = text.value.trim()
  if (run.isActive || conv.remoteRunId) {
    // 插话/排队路径：不消费附件盘与一次性模式（计划/头脑风暴留待直发生效），草稿由入队方清理
    void conv.sendMessage(message)
    return
  }
  const attachmentIds = conv.attachmentIds
  conv.stageSentEcho(conv.draftAttachments) // 时间线 sent 回显附件 chip
  // 草稿和附件仅在服务端 run_started 确认接收后清理。
  const planModeOn = planMode.value
  planMode.value = false // 计划模式是一次性意图：随本条消息生效
  void conv.sendMessage(message, { attachmentIds, planMode: planModeOn, brainstormMode: brainstormMode.value, researchProjectId: useProject.value ? research.project?.id : undefined })
}

async function stopRemote(): Promise<void> {
  const cid = conv.activeId, rid = conv.remoteRunId
  if (!rid) return
  try { await http.post(`/ai/runs/${rid}/cancel`); if (conv.activeId === cid) await conv.syncState() }
  catch (e) { if (conv.activeId === cid) conv.error = e instanceof Error ? e.message : '停止失败' }
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    send()
  }
}

function pickFile(): void {
  fileInput.value?.click()
}

/** 文件夹附加仅在桌面主窗口可用：widget 页与浏览器直开（无桌面桥）都不显示入口。 */
const hasFolderBridge = conv.surface === 'main' && !!(window as any).zhishiDesktop?.selectDirectory

/** 桥选目录 → 绑定到当前会话；取消选择（空返回）不动 folders。 */
async function pickFolder(): Promise<void> {
  const picked: unknown = await (window as any).zhishiDesktop?.selectDirectory()
  if (typeof picked === 'string' && picked) await conv.attachFolder(picked)
}

async function onFileChange(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  await addFiles(files)
}

function attachSaved(files: LibraryFile[]) {
  conv.addAttachments(files.map(f => ({id:f.id, name:f.original_name})))
  picking.value = false
  void nextTick(focusTa)
}

async function addFiles(files: File[]): Promise<void> {
  if (!files.length) return
  if (attachmentsDisabled.value) {
    conv.error = '请等待当前操作结束后再添加附件。'
    return
  }
  if (files.length > remaining.value) {
    conv.error = `每份草稿最多可添加 ${DRAFT_ATTACHMENT_LIMIT} 个附件。还可添加 ${remaining.value} 个，本次未上传。`
    return
  }
  await Promise.all(files.map(file => conv.uploadAttachment(file)))
}

function onPaste(e: ClipboardEvent): void {
  const data = e.clipboardData
  if (!data) return
  // files 和 items 通常包含同一张截图，只读取其中一个，避免重复上传。
  const files = data.files.length ? Array.from(data.files) : Array.from(data.items)
    .filter(item => item.kind === 'file').map(item => item.getAsFile()).filter((file): file is File => !!file)
  if (!files.length) return
  e.preventDefault()
  const pastedText = data.getData('text/plain')
  if (pastedText && ta.value) {
    ta.value.setRangeText(pastedText, ta.value.selectionStart, ta.value.selectionEnd, 'end')
    ta.value.dispatchEvent(new Event('input', { bubbles: true }))
  }
  void addFiles(files.map(file => {
    if (!file.type.startsWith('image/') || (file.name && !/^image\.(png|jpe?g|webp|bmp)$/i.test(file.name))) return file
    const extension = file.type.split('/')[1]?.replace('jpeg', 'jpg') || 'png'
    return new File([file], `截图-${new Date().toISOString().replace(/[:.]/g, '-')}.${extension}`, { type: file.type })
  }))
}

function onDragOver(e: DragEvent): void {
  if (!e.dataTransfer?.types.includes('Files')) return
  e.preventDefault()
  e.dataTransfer.dropEffect = attachmentsDisabled.value ? 'none' : 'copy'
  draggingFiles.value = !attachmentsDisabled.value
}

function onDragLeave(e: DragEvent): void {
  if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node | null)) draggingFiles.value = false
}

function onDrop(e: DragEvent): void {
  draggingFiles.value = false
  if (!e.dataTransfer?.types.includes('Files')) return
  e.preventDefault()
  void addFiles(Array.from(e.dataTransfer.files))
}

</script>

<template>
  <div class="inputzone">
    <LibraryPicker v-if="picking" mode="chat" :existing="conv.attachmentIds" :available="remaining"
      @close="picking = false" @picked="attachSaved" />
    <label v-if="research.project" class="project-context"><input v-model="useProject" type="checkbox">结合当前项目：{{ research.project.title }}</label>
    <button v-if="!ownsRun && run.isActive && run.conversationId" class="session-link" @click="conv.select(run.conversationId)">返回正在执行的会话</button>
    <button v-if="conv.remoteRunId && !run.hasLiveStream()" class="session-link" @click="stopRemote">停止此会话的运行</button>
    <button v-if="conv.sessionState?.can_resume && ownsRun && !run.hasLiveStream()" class="session-link" @click="run.openResumeStream()">继续待恢复的任务</button>
    <div class="inputbox" :data-disabled="run.isActive" :data-dragging="draggingFiles"
      @dragover="onDragOver" @dragleave="onDragLeave" @drop="onDrop">
      <!-- 文件夹 + 附件 chips -->
      <div v-if="conv.folders.length || conv.draftAttachments.length || conv.uploading" class="chips">
        <span v-for="f in conv.folders" :key="'folder-' + f.id" class="chip" :title="f.root_path">
          <AppIcon name="folder" :size="11" />
          <span class="chip-name">{{ f.label }}</span>
          <button class="chip-x" :title="'移除文件夹 ' + f.label" :disabled="attachmentsDisabled" @click="conv.detachFolder(f.id)">
            <AppIcon name="x" :size="11" />
          </button>
        </span>
        <span v-for="a in conv.draftAttachments" :key="a.id" class="chip" :title="a.name">
          <span class="chip-name">{{ a.name }}</span>
          <button class="chip-x" :title="'移除附件 ' + a.name" :aria-label="'移除附件 ' + a.name" @click="conv.removeAttachment(a.id)">
            <AppIcon name="x" :size="11" />
          </button>
        </span>
        <span v-if="conv.uploading" class="chip uploading" role="status">正在上传并解析 {{ conv.pendingUploads }} 个附件…</span>
      </div>
      <textarea
        ref="ta"
        v-model="text"
        class="ta"
        rows="1"
        aria-label="对话输入框"
        :placeholder="answering ? '可以先写下下一条消息…' : run.isActive ? '补充要求…' : brainstormMode ? '想讨论什么？写下你的想法…' : '告诉知时要做什么…'"
        :disabled="conv.initializing"
        @keydown="onKeydown"
        @blur="conv.flushWorkspace()"
        @paste="onPaste"
      />
      <div class="row">
        <button class="ibtn" title="添加附件（也可粘贴截图或拖入文件）" :disabled="attachmentsDisabled" @click="pickFile">
          <AppIcon name="paperclip" :size="16" />
        </button>
        <input ref="fileInput" type="file" multiple class="file-hidden" @change="onFileChange" />
        <button class="ibtn" title="从资料库选择" aria-label="从资料库添加附件" aria-haspopup="dialog"
          :disabled="attachmentsDisabled || conv.uploading" @click="picking = true">
          <AppIcon name="library" :size="16" />
        </button>
        <button
          v-if="hasFolderBridge"
          class="ibtn"
          :title="conv.activeId === null ? '发送第一条消息后可附加文件夹' : '附加文件夹（知时可读取其中文件）'"
          :disabled="attachmentsDisabled || conv.activeId === null"
          @click="pickFolder"
        >
          <AppIcon name="folder" :size="16" />
        </button>
        <button
          class="plan-toggle"
          :data-on="planMode ? '' : null"
          title="计划模式：知时先给出执行计划，你批准后才开始执行"
          @click="togglePlan"
        >
          计划
        </button>
        <button
          class="plan-toggle"
          :data-on="brainstormMode ? '' : null"
          :aria-pressed="brainstormMode"
          title="头脑风暴：逐轮问清想法和决策，再次点击退出"
          @click="toggleBrainstorm"
        >头脑风暴</button>
        <button class="model-chip" :title="modelName ? '当前模型 ' + modelName + '，点击管理' : '打开 AI 模型配置'"
          @click="emit('configure')"><span>{{ modelName || (needsModel ? '未启用' : 'AI 模型') }}</span>
          <AppIcon name="settings" :size="12" />
        </button>
        <!-- 进行中：停止（POST /ai/runs/{run_id}/cancel，幂等）；空闲：发送 -->
        <button
          v-if="run.isActive && ownsRun"
          class="send stop"
          title="停止当前任务"
          @click="run.cancel()"
        >
          <AppIcon name="stop" :size="16" />
        </button>
        <button v-if="!(run.isActive && ownsRun) || (canSend && !answering)" class="send"
          :disabled="!canSend" :title="sendLabel" :aria-label="sendLabel" @click="send">
          <AppIcon name="send" :size="16" />
        </button>
      </div>
    </div>
    <div v-if="microtext" class="microtext" :data-tone="microTone">
      <span>{{ microtext }}</span>
      <button v-if="run.conflict" class="dismiss" title="知道了" @click="run.dismissConflict()">
        <AppIcon name="x" :size="12" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.session-link { font-size:12px; color:var(--amber); padding:6px 0; display:block; }
.project-context { display:flex; gap:7px; align-items:center; color:var(--amber); font-size:12px; padding:0 0 10px; overflow-wrap:anywhere; }
.project-context input { accent-color:var(--amber); }
.inputzone {
  flex: none;
  padding: 12px 22px 14px;
}
.inputbox {
  border: 1px solid var(--line-2);
  border-radius: var(--radius-l);
  background: var(--bg-raise);
  padding: 11px 12px 9px;
  box-shadow: var(--shadow-input);
}
.inputbox[data-disabled='true'] {
  /* 浅色 --inputbox-disabled-opacity=1（整组 opacity 会把占位文字压到 <4.5:1）；暗色 fallback 0.75 不变 */
  opacity: var(--inputbox-disabled-opacity, 0.75);
}
.inputbox[data-dragging='true'] {
  border-color: var(--amber);
  background: var(--amber-wash);
}
.chips {
  max-height: min(116px, 20dvh);
  overflow: auto;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 4px 8px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-2);
  border: 1px solid var(--line-2);
  background: var(--bg-sink);
  border-radius: var(--radius-pill);
  padding: 3px 10px;
  max-width: min(240px, 100%);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chip-name { overflow:hidden; text-overflow:ellipsis; }
.chip svg, .chip-x { flex:none; }
.chip.uploading {
  color: var(--amber-soft);
  border-color: var(--amber-border-dim);
}
.chip-x {
  display: flex;
  color: var(--ink-3);
  padding: 5px;
  margin: -4px -5px -4px -3px;
}
.chip-x:hover {
  color: var(--terra-soft);
}
.ta {
  display: block;
  field-sizing: content;
  width: 100%;
  border: none;
  outline: none;
  resize: none;
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 14px;
  line-height: 1.6;
  padding: 2px 4px 12px;
  min-height: 36px;
  max-height: min(140px, 23dvh);
}
.ta::placeholder {
  color: var(--ink-faint);
}
.ta:disabled {
  color: var(--ink-3);
  cursor: not-allowed;
}
.row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.ibtn {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--ink-3);
  flex: none;
}
.ibtn:hover:not(:disabled) {
  background: var(--ink-wash);
  color: var(--ink-2);
}
.ibtn:disabled {
  /* 浅色 --ctl-disabled-opacity=0.75（图标须 ≥3:1）；暗色 fallback 0.45 不变 */
  opacity: var(--ctl-disabled-opacity, 0.45);
  cursor: not-allowed;
}
.file-hidden {
  display: none;
}
.plan-toggle {
  white-space: nowrap;
  flex: none;
  margin-left: 6px;
  font-size: 12px;
  color: var(--ink-3);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 4px 11px;
  user-select: none;
}
.plan-toggle:hover {
  color: var(--ink-2);
  border-color: var(--line-hover);
}
.plan-toggle[data-on] {
  color: var(--amber-soft);
  border-color: var(--amber-border);
  background: var(--amber-wash);
}
.model-chip {
  min-width: 36px;
  max-width: 145px;
  margin-left: 6px;
  font-size: 12px;
  color: var(--ink-2);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 4px 11px;
  display: flex;
  align-items: center;
  gap: 5px;
  background: var(--bg-sink);
  user-select: none;
}
.model-chip span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.model-chip svg { flex: none; }
.model-chip:hover { color: var(--ink); border-color: var(--amber-border); }
.send.stop + .send { margin-left: 2px; }
@container chat (max-width: 450px) {
  .inputzone { padding: 10px 12px 12px; }
  .plan-toggle, .model-chip { margin-left: 0; padding-inline: 8px; }
  .inputbox { padding-inline: 9px; }
  .model-chip { max-width: 84px; }
  .row:has(.stop + .send) .model-chip span { display: none; }
}
@container chat (max-width: 365px) {
  .model-chip span { display:none; }
  .model-chip { min-width:30px; min-height:28px; }
  .plan-toggle { padding-inline:6px; }
}
@container chat (max-width: 355px) {
  .row:has(.stop + .send) .ibtn:disabled { display:none; }
}
@container chat (max-width: 315px) {
  .row { flex-wrap:wrap; }
}
.send {
  margin-left: auto;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--btn-ok-bg);
  color: var(--btn-ok-text);
  flex: none;
}
.send:hover {
  filter: brightness(1.05);
}
.send:disabled {
  background: var(--send-idle-bg);
  color: var(--send-idle-text);
  /* 浅色 --ctl-disabled-opacity=0.75（空闲图标须 ≥3:1）；暗色 fallback 0.45 不变 */
  opacity: var(--ctl-disabled-opacity, 0.45);
  cursor: not-allowed;
  filter: none;
}
.send.stop {
  background: var(--send-idle-bg);
  color: var(--terra-soft);
  opacity: 1;
}
.microtext {
  margin-top: 8px;
  font-size: 12px;
  letter-spacing: 0.02em;
  padding-left: 2px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.microtext[data-tone='info'] {
  color: var(--ink-2);
}
.microtext[data-tone='warn'] {
  color: var(--terra-soft);
  font-weight: 500;
}
.dismiss {
  color: var(--ink-3);
  display: flex;
  padding: 2px;
  flex: none;
}
.dismiss:hover {
  color: var(--ink-2);
}
</style>
