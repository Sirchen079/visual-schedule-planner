import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { effectScope, type Ref } from 'vue'
import SettingsView from './SettingsView.vue'
import { useSettingsStore } from '../stores/settings'
import type { AiConfigInfo } from '../api/settings'

const navigation = vi.hoisted(() => ({ replace: vi.fn() }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }), useRouter: () => navigation }))
vi.mock('vue', async importOriginal => ({
  ...await importOriginal<typeof import('vue')>(),
  useSSRContext: () => ({ modules: new Set<string>() }),
}))

interface Form {
  active: Ref<string>; jump(section: string): void
  skillFormOpen: Ref<boolean>; skillName: Ref<string>; skillDesc: Ref<string>
  skillContent: Ref<string>; skillEnabled: Ref<boolean>; skillFormError: Ref<string | null>
  toggleSkillForm(): void; inspectSkill(id: number): Promise<void>; submitSkillForm(): Promise<void>
  configFormOpen: Ref<boolean>; configName: Ref<string>; configModel: Ref<string>
  configBaseUrl: Ref<string>; configApiKey: Ref<string>; configProtocol: Ref<string>
  configContextWindow: Ref<string | number>; configMaxOutputTokens: Ref<string | number>
  configReasoningEffort: Ref<string>; configInputModalities: Ref<string[]>; configFormError: Ref<string | null>; catalogError: Ref<string>
  configCacheMode: Ref<string>; configCacheTtl: Ref<string>; configCacheKey: Ref<boolean | null>
  openConfigCreate(): void; openConfigEdit(c: AiConfigInfo): void; closeConfigForm(): void
  submitConfigForm(): Promise<void>; discoverModels(): Promise<void>
}
const scopes: ReturnType<typeof effectScope>[] = []
it('opens a settings category by URL and keeps an unfinished configuration', () => {
  const f = form()
  expect(f.active.value).toBe('desktop')
  f.openConfigCreate()
  f.configName.value = '我的配置'
  f.jump('assistant')
  expect(navigation.replace).toHaveBeenCalledWith({ path: '/settings', query: { section: 'assistant' } })
  expect(f.configName.value).toBe('我的配置')
})

function form(): Form {
  const scope = effectScope(); scopes.push(scope)
  // Exercise the actual SFC setup and its store requests without a browser environment.
  return scope.run(() => (SettingsView as unknown as { setup: (props: object, context: object) => Form }).setup({}, { expose: () => {} }))!
}
const existing: AiConfigInfo = {
  id: 7, name: '研究模型', model: 'unclassified-model', provider_kind: 'openai_compat',
  base_url: 'https://models.example/v1', enabled: true, has_api_key: true,
  context_window: 128000, max_output_tokens: 8192, input_modalities: ['text', 'image'],
  request_limit: 42, price_input: 2.5, price_output: 8,
}
beforeEach(() => {
  setActivePinia(createPinia())
  vi.stubGlobal('document', { getElementById: () => null })
  // Lifecycle registration is intentionally outside a mounted renderer in this setup-level test.
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

describe('skill settings form', () => {
  it('creates enabled skills and retains drafts when a version conflict rejects an edit', async () => {
    const store = useSettingsStore()
    const add = vi.spyOn(store, 'addSkill').mockResolvedValue(true)
    const f = form(); f.toggleSkillForm()
    f.skillName.value = '周报'; f.skillDesc.value = '每周汇报时'; f.skillContent.value = '列出具体进度'
    await f.submitSkillForm()
    expect(add).toHaveBeenCalledWith({ name: '周报', description: '每周汇报时', content: '列出具体进度', enabled: true })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      id: 7, name: '周报', description: '每周汇报时', content: '旧规则', enabled: false,
      is_builtin: false, resources: [], revision: 'old-version',
    }))))
    await f.inspectSkill(7)
    f.skillContent.value = '保留我的修改'
    const edit = vi.spyOn(store, 'editSkill').mockImplementation(async () => {
      store.actionError = '技能已变化，请重新读取'; return false
    })
    await f.submitSkillForm()
    expect(edit).toHaveBeenCalledWith(7, expect.objectContaining({ expected_revision: 'old-version', enabled: false }))
    expect(f.skillFormOpen.value).toBe(true)
    expect(f.skillContent.value).toBe('保留我的修改')
    expect(f.skillFormError.value).toContain('重新读取')
  })

  it('never submits builtin skills through the form', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      id: 1, name: '内置', description: '用途', content: '规则', enabled: true,
      is_builtin: true, resources: [], revision: 'builtin',
    }))))
    const edit = vi.spyOn(useSettingsStore(), 'editSkill')
    const f = form(); await f.inspectSkill(1); await f.submitSkillForm()
    expect(edit).not.toHaveBeenCalled()
  })
})
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('AI model settings form', () => {
  it('loads, changes and clears thinking effort while retaining rejected drafts', async () => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig').mockResolvedValue(false)
    const f = form(); f.openConfigEdit({ ...existing, reasoning_effort: 'high' })
    expect(f.configReasoningEffort.value).toBe('high')
    f.configReasoningEffort.value = 'low'; await f.submitConfigForm()
    expect(save).toHaveBeenLastCalledWith(7, expect.objectContaining({ reasoning_effort: 'low' }))
    expect(f.configReasoningEffort.value).toBe('low'); expect(f.configFormOpen.value).toBe(true)
    f.configReasoningEffort.value = ''; await f.submitConfigForm()
    expect(save).toHaveBeenLastCalledWith(7, expect.objectContaining({ reasoning_effort: null }))
  })
  it('requires a compatible effort after changing to Anthropic without discarding the draft', async () => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig').mockResolvedValue(true)
    const f = form(); f.openConfigEdit({ ...existing, reasoning_effort: 'minimal' })
    f.configProtocol.value = 'anthropic'; await f.submitConfigForm()
    expect(save).not.toHaveBeenCalled(); expect(f.configFormError.value).toContain('思考程度')
    expect(f.configReasoningEffort.value).toBe('minimal')
    f.configReasoningEffort.value = 'high'; await f.submitConfigForm()
    expect(save).not.toHaveBeenCalled()
    expect(f.configFormError.value).toContain('请填写')
    f.configApiKey.value = 'new-credential'
    await f.submitConfigForm()
    expect(save).toHaveBeenCalledWith(7, expect.objectContaining({ provider_kind: 'anthropic', reasoning_effort: 'high', api_key: 'new-credential' }))
  })
  it('keeps a key for the same service and blocks changing or clearing its URL without a replacement', async () => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig').mockResolvedValue(true)
    const f = form(); f.openConfigEdit(existing)
    for (const url of ['https://other.example/v1', '']) {
      f.configBaseUrl.value = url
      f.configApiKey.value = '  '
      await f.submitConfigForm()
      expect(save).not.toHaveBeenCalled()
      expect(f.configFormError.value).toContain('密钥')
      expect(f.configFormOpen.value).toBe(true)
    }
    f.configBaseUrl.value = ` ${existing.base_url}/ `
    f.configModel.value = 'updated'
    await f.submitConfigForm()
    expect(save).toHaveBeenCalledWith(7, expect.objectContaining({ api_key: null, model: 'updated' }))
  })
  it('creates text-only with null token limits without inferring from the model name', async () => {
    const s = useSettingsStore(), save = vi.spyOn(s, 'addConfig').mockResolvedValue(8)
    const f = form(); f.openConfigCreate(); f.configName.value = '新模型'; f.configModel.value = 'vision-audio-video-pro'
    await f.submitConfigForm()
    expect(save).toHaveBeenCalledWith({ name: '新模型', model: 'vision-audio-video-pro', provider_kind: 'openai_compat', base_url: null, api_key: null, context_window: null, max_output_tokens: null, input_modalities: ['text'], reasoning_effort: null, prompt_cache_mode: 'auto', prompt_cache_ttl: '5m', prompt_cache_key: null })
    expect(f.configFormOpen.value).toBe(false)
  })
  it('edits all capabilities and preserves existing prices / request limit without echoing a secret', async () => {
    const s = useSettingsStore(), save = vi.spyOn(s, 'saveConfig').mockResolvedValue(true)
    const f = form(); f.openConfigEdit(existing)
    expect(f.configApiKey.value).toBe('')
    expect(f.configContextWindow.value).toBe(128000)
    f.configContextWindow.value = ''; f.configMaxOutputTokens.value = ''; f.configInputModalities.value = ['text', 'audio', 'video']
    await f.submitConfigForm()
    expect(save).toHaveBeenCalledWith(7, {
      name: existing.name, model: existing.model, provider_kind: existing.provider_kind, base_url: existing.base_url,
      api_key: null, context_window: null, max_output_tokens: null, input_modalities: ['text', 'audio', 'video'], reasoning_effort: null,
      price_input: 2.5, price_output: 8, request_limit: 42,
      prompt_cache_mode: 'auto', prompt_cache_ttl: '5m', prompt_cache_key: null,
    })
    expect(existing.input_modalities).toEqual(['text', 'image'])
  })
  it('preserves saved cache options and permits disabling explicit cache parameters', async () => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig').mockResolvedValue(false)
    const f = form(); f.openConfigEdit({ ...existing, prompt_cache_mode: 'anthropic_compat', prompt_cache_ttl: '1h', prompt_cache_key: true })
    expect(f.configCacheMode.value).toBe('anthropic_compat')
    expect(f.configCacheTtl.value).toBe('1h'); expect(f.configCacheKey.value).toBe(true)
    await f.submitConfigForm()
    expect(save).toHaveBeenLastCalledWith(7, expect.objectContaining({ prompt_cache_mode: 'anthropic_compat', prompt_cache_ttl: '1h', prompt_cache_key: true }))
    f.configCacheMode.value = 'disabled'; f.configCacheKey.value = false
    await f.submitConfigForm()
    expect(save).toHaveBeenLastCalledWith(7, expect.objectContaining({ prompt_cache_mode: 'disabled', prompt_cache_key: false }))
  })
  it.each([
    [1023, '', '上下文窗口'], [10000001, '', '上下文窗口'], [1024.5, '', '上下文窗口'],
    ['', 0, '最大输出'], ['', 1000001, '最大输出'], ['', 1.5, '最大输出'],
    [1024, 1024, '须小于'], [1024, 1025, '须小于'],
  ])('rejects invalid limits context=%s / output=%s', async (context, output, error) => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig')
    const f = form(); f.openConfigEdit(existing); f.configContextWindow.value = context; f.configMaxOutputTokens.value = output
    await f.submitConfigForm(); expect(save).not.toHaveBeenCalled(); expect(f.configFormError.value).toContain(error)
  })
  it('requires text input and retains all draft fields on a failed save', async () => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig').mockResolvedValue(false)
    const f = form(); f.openConfigEdit(existing); f.configInputModalities.value = []
    await f.submitConfigForm(); expect(save).not.toHaveBeenCalled(); expect(f.configFormError.value).toContain('必须保留文本')
    f.configInputModalities.value = ['image', 'audio', 'video']
    await f.submitConfigForm(); expect(save).not.toHaveBeenCalled(); expect(f.configFormError.value).toContain('必须保留文本')
    f.configInputModalities.value = ['text']; f.configApiKey.value = 'replacement-key'
    await f.submitConfigForm(); expect(f.configFormOpen.value).toBe(true); expect(f.configApiKey.value).toBe('replacement-key')
    expect(save.mock.calls[0]?.[1].api_key).toBe('replacement-key')
    f.closeConfigForm(); f.openConfigCreate()
    expect(f.configApiKey.value).toBe(''); expect(f.configInputModalities.value).toEqual(['text']); expect(f.configContextWindow.value).toBe('')
  })
  it('uses conservative legacy defaults and accepts exact valid bounds', async () => {
    const save = vi.spyOn(useSettingsStore(), 'saveConfig').mockResolvedValue(true)
    const f = form(); f.openConfigEdit({ id: 1, name: 'old', model: 'vision', provider_kind: 'openai_compat', enabled: false })
    expect(f.configInputModalities.value).toEqual(['text']); expect(f.configContextWindow.value).toBe(''); expect(f.configMaxOutputTokens.value).toBe('')
    f.configContextWindow.value = 10000000; f.configMaxOutputTokens.value = 1000000
    await f.submitConfigForm(); expect(save).toHaveBeenCalled()
  })
  it('blocks saved-key discovery after URL or provider change, permits an explicit key', async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ models: [], truncated: false })))
    vi.stubGlobal('fetch', fetch)
    const f = form(); f.openConfigEdit(existing); f.configBaseUrl.value = 'https://different.example/v1'
    await f.discoverModels(); expect(fetch).not.toHaveBeenCalled(); expect(f.catalogError.value).toContain('请填写')
    f.configBaseUrl.value = existing.base_url!; f.configProtocol.value = 'anthropic'
    await f.discoverModels(); expect(fetch).not.toHaveBeenCalled()
    f.configApiKey.value = 'explicit-key'; await f.discoverModels(); expect(fetch).toHaveBeenCalledOnce()
  })
})
