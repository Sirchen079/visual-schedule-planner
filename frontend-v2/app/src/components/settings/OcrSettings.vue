<script setup lang="ts">
/**
 * 设置 · 扫描件 OCR 区块：
 * - 扫描件 PDF 的逐页 OCR 模型（openai_compat 视觉端点，如硅基流动 DeepSeek-OCR）；
 *   未配置时扫描页无法识别，资料库的识别失败行会引导来这里。
 * - 同一地址下省略 api_key 保留密钥，填写替换，确认移除才发送空字符串。
 * - 加载 GET /api/settings/ocr 回填 base_url/model；保存 PUT 部分更新。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import DomainState from '../domain/DomainState.vue'
import { getOcrConfig, sameBaseUrl, updateOcrConfig, type OcrConfig } from '../../api/settings'

const config = ref<OcrConfig | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const baseUrl = ref('')
const model = ref('')
const keyInput = ref('')
const saving = ref(false)
const savedNote = ref('')
const saveError = ref<string | null>(null)
const keyField = ref<HTMLInputElement>()
const removeButton = ref<HTMLButtonElement>()
const cancelButton = ref<HTMLButtonElement>()
const confirmingRemoval = ref(false)
const addressChanged = computed(() => config.value?.has_api_key && !sameBaseUrl(baseUrl.value, config.value.base_url))
const needsKey = computed(() => addressChanged.value && !keyInput.value.trim())
const keyMessage = '服务地址已更改，请填写新服务的密钥，或先移除原密钥。'
const props = defineProps<{ active?: boolean }>()
watch(() => props.active, () => { confirmingRemoval.value = false })
watch([baseUrl, model, keyInput], () => {
  savedNote.value = ''
  saveError.value = null
  confirmingRemoval.value = false
}, { flush: 'sync' })

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const c = await getOcrConfig()
    config.value = c
    baseUrl.value = c.base_url
    model.value = c.model
    keyInput.value = '' // 密钥永不回填
  } catch (e) {
    error.value = e instanceof Error ? e.message : '扫描件 OCR 设置读取失败'
  } finally {
    loading.value = false
  }
}

function showRemoval(visible: boolean) {
  confirmingRemoval.value = visible
  void nextTick(() => (visible ? cancelButton : removeButton).value?.focus())
}

async function save(remove = false): Promise<void> {
  if (saving.value || !config.value || remove !== confirmingRemoval.value) return
  if (!remove && needsKey.value) {
    saveError.value = keyMessage
    keyField.value?.focus()
    return
  }
  if (!remove && (config.value.has_api_key || keyInput.value.trim()) && (!baseUrl.value.trim() || !model.value.trim())) {
    saveError.value = '请填写 OCR 服务地址和模型名称。'
    return
  }
  saving.value = true
  saveError.value = null
  savedNote.value = ''
  try {
    const key = keyInput.value.trim()
    const updated = await updateOcrConfig(remove ? {
      base_url: config.value.base_url, model: config.value.model, api_key: '',
    } : {
      base_url: baseUrl.value.trim(),
      model: model.value.trim(),
      ...(key ? { api_key: key } : {}),
    })
    config.value = updated
    if (remove) {
      confirmingRemoval.value = false
      savedNote.value = '已移除本机密钥。重新填写并保存后可继续识别扫描页。'
      void nextTick(() => keyField.value?.focus())
      return
    }
    baseUrl.value = updated.base_url
    model.value = updated.model
    keyInput.value = ''
    savedNote.value = updated.has_api_key
      ? '扫描件 OCR 设置已保存'
      : '已保存。尚未配置 API Key，扫描页暂时无法识别'
  } catch (e) {
    saveError.value = e instanceof Error ? e.message : '扫描件 OCR 设置保存失败'
  } finally {
    saving.value = false
  }
}

onMounted(() => { void load() })
</script>

<template>
  <section id="settings-ocr" class="ocr-panel" aria-labelledby="ocr-title">
    <header class="o-head">
      <span id="ocr-title" class="o-title">扫描件 OCR</span>
      <span class="o-side">
        <span
          class="badge"
          :data-tone="config?.has_api_key ? 'ok' : undefined"
        >{{ config?.has_api_key ? '已保存' : '未配置' }}</span>
      </span>
    </header>

    <p class="f-hint">
      资料库阅读和搜索只使用本机内容。主动识别或把扫描件发给助手时，知时会将待识别页的图片发送到下方的视觉模型服务。请使用兼容 OpenAI 的接口。识别失败后，可在资料库点“重试未识别页”。
    </p>

    <DomainState
      :loading="loading"
      loading-text="正在读取扫描件 OCR 设置…"
      :error="error"
      :empty="false"
      @retry="load()"
    />

    <form v-if="config" class="ocr-form" @submit.prevent="save()" @keydown.esc="confirmingRemoval && !saving && showRemoval(false)">
      <p v-if="saveError && saveError !== keyMessage" class="form-error" role="alert">{{ saveError }}</p>
      <div class="form-row">
        <label class="f-label" for="ocr-base-url">Base URL</label>
        <input
          id="ocr-base-url"
          :disabled="saving"
          v-model="baseUrl"
          class="t-input grow"
          placeholder="https://api.siliconflow.cn/v1"
          autocomplete="off"
          spellcheck="false"
        />
      </div>
      <div class="form-row">
        <label class="f-label" for="ocr-model">模型</label>
        <input
          id="ocr-model"
          :disabled="saving"
          v-model="model"
          class="t-input grow"
          placeholder="deepseek-ai/DeepSeek-OCR"
          autocomplete="off"
          spellcheck="false"
        />
      </div>
      <div class="form-row">
        <label class="f-label" for="ocr-api-key">API Key</label>
        <input
          id="ocr-api-key"
          ref="keyField"
          :disabled="saving"
          aria-describedby="ocr-key-note"
          :aria-invalid="saveError === keyMessage"
          v-model="keyInput"
          type="password"
          class="t-input grow"
          autocomplete="new-password"
          :placeholder="addressChanged ? '填写新服务的密钥' : config.has_api_key ? '留空则保留已保存的密钥' : 'sk-…'"
        />
      </div>
      <span id="ocr-key-note" class="f-hint" :class="{ 'form-error': saveError === keyMessage }" role="status">
        {{ needsKey ? keyMessage : config.has_api_key && !addressChanged ? '留空保留本机密钥，填写新值后保存即可替换。' : '密钥保存在本机凭据存储中，保存后不再显示。' }}
      </span>
      <div v-if="confirmingRemoval" class="form-row foot">
        <span id="ocr-remove-note" class="f-hint" role="alert">移除本机密钥后将暂停识别。已保存的地址和模型不变。</span>
        <button ref="cancelButton" type="button" class="act" aria-describedby="ocr-remove-note" :disabled="saving" @click="showRemoval(false)">取消</button>
        <button type="button" class="act danger" :disabled="saving" @click="save(true)">{{ saving ? '移除中…' : '确认移除' }}</button>
      </div>
      <div v-else class="form-row foot">
        <button v-if="config.has_api_key" ref="removeButton" type="button" class="act danger" :disabled="saving" @click="showRemoval(true)">移除密钥</button>
        <button id="ocr-save" type="submit" class="act" :disabled="saving">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </div>
      <span v-if="savedNote" class="saved-note" role="status">{{ savedNote }}</span>
    </form>
  </section>
</template>

<style scoped>
/* 与设置页 .panel 同一套纸张观感（组件自带样式，不依赖父页 scoped 类） */
.ocr-panel {
  border: 1px solid var(--line);
  border-radius: var(--radius-m);
  background: var(--bg-raise);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  scroll-margin-top: 76px;
}
.ocr-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.o-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  padding-bottom: 8px;
}
.o-title {
  font-family: var(--serif);
  font-size: 14.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--ink-2);
}
.o-side {
  display: flex;
  align-items: center;
  gap: 10px;
}
.f-label {
  min-width: 72px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink-2);
  flex: none;
}
.f-hint {
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.6;
}
.form-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.form-row.foot {
  justify-content: flex-end;
}
.act.danger { color: var(--terra-soft) }
#ocr-remove-note { flex-basis: 100% }
.form-error {
  font-size: 12px;
  color: var(--terra-soft);
}
.t-input {
  font-family: var(--mono);
  font-size: 12.5px;
  color: var(--ink);
  background: var(--bg-app);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 5px 9px;
}
.t-input:focus {
  outline: none;
  border-color: var(--line-hover);
}
.t-input.grow {
  flex: 1 1 200px;
  min-width: 0;
}
.badge {
  flex: none;
  font-family: var(--mono);
  font-size: 10.5px;
  color: var(--ink-3);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-pill);
  padding: 0 8px;
  line-height: 16px;
}
.badge[data-tone='ok'] {
  color: var(--amber-soft);
  border-color: var(--amber-border-dim);
}
.act {
  flex: none;
  min-height: 30px;
  font-size: 12px;
  color: var(--amber-soft);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 3px 10px;
}
.act:hover {
  border-color: var(--line-hover);
}
.act:focus-visible, .t-input:focus-visible {
  outline: 2px solid var(--amber);
  outline-offset: 2px;
}
#ocr-save { background: var(--amber-wash); border-color: var(--amber-border); font-weight: 600 }
.act:disabled {
  opacity: var(--ctl-disabled-opacity, 0.5);
  cursor: default;
}
.saved-note {
  font-size: 11px;
  color: var(--ok);
}
</style>
