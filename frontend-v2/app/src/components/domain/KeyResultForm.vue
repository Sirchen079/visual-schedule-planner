<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Goal, KeyResult } from '../../api/goals'
import { listHabits, type Habit } from '../../api/habits'
import { listTags } from '../../api/tasks'
import { useGoalsStore } from '../../stores/goals'
import FormDialog from './FormDialog.vue'

const props = defineProps<{ goal: Goal; entry?: KeyResult }>()
const emit = defineEmits<{ close: [] }>()
const goals = useGoalsStore()
const name = ref(props.entry?.title ?? '')
const kind = ref(props.entry?.kind ?? 'manual')
const target = ref(props.entry?.target_value ?? 100)
const unit = ref(props.entry?.unit ?? '')
const linkedHabit = ref<number>()
const tag = ref('')
const tags = ref<string[]>([])
const habits = ref<Habit[]>([])
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const selected = computed(() => habits.value.find(h => h.id === linkedHabit.value))
const ready = computed(() => name.value.trim() && target.value > 0 && (props.entry || kind.value === 'manual'
  || (kind.value === 'habit_checkins' ? !!selected.value : !!tag.value.trim())))
async function load() {
  const mode = kind.value
  loading.value = true
  error.value = ''
  try {
    if (mode === 'habit_checkins') habits.value = await listHabits()
    if (mode === 'tag_task_count') tags.value = await listTags()
  } catch (e) {
    if (mode === kind.value) error.value = e instanceof Error ? e.message : String(e)
  } finally { if (mode === kind.value) loading.value = false }
}
watch(kind, (mode, old) => {
  const defaults: Record<string, string> = { manual: '', habit_checkins: '次', tag_task_count: '项' }
  if (unit.value === defaults[old]) unit.value = defaults[mode] ?? ''
  void load()
})
async function save() {
  if (!ready.value || busy.value) return
  busy.value = true
  const fields = { title: name.value.trim(), unit: unit.value.trim(), target_value: target.value }
  const source = kind.value === 'habit_checkins'
    ? { link: selected.value?.name, habit_id: selected.value?.id }
    : kind.value === 'tag_task_count' ? { link: tag.value.trim() } : {}
  const ok = props.entry
    ? await goals.editKeyResult(props.entry.id, fields)
    : await goals.addKeyResult(props.goal.id, { ...fields, kind: kind.value, ...source })
  busy.value = false
  if (ok) emit('close')
}
async function remove() {
  if (!props.entry || busy.value) return
  busy.value = true
  const ok = await goals.removeKeyResult(props.entry.id)
  busy.value = false
  if (ok) emit('close')
}
</script>

<template>
  <FormDialog :title="entry ? '编辑关键结果' : '添加关键结果'" :busy="busy"
    :error="goals.actionError ?? ''" @close="emit('close')">
    <form class="kr-form" id="kr-form" @submit.prevent="save">
      <p class="hint full">{{ goal.title }}<template v-if="goal.start_date || goal.end_date">
        · {{ goal.start_date || '不限开始' }} 至 {{ goal.end_date || '不限结束' }}</template>
      </p>
      <label class="full">关键结果标题<input class="in" data-focus v-model="name" required maxlength="200" placeholder="例如读完 12 本书"></label>
      <label class="full">统计方式
        <select v-model="kind" class="in" :disabled="!!entry">
          <option value="manual">手动填写进度</option>
          <option value="habit_checkins">累计习惯打卡次数</option>
          <option value="tag_task_count">统计带标签的已完成任务</option>
        </select>
      </label>
      <p v-if="entry && entry.kind !== 'manual'" class="full hint">按目标起止日期统计 · {{ entry.link }}</p>
      <template v-else-if="!entry">
        <p v-if="loading" class="hint full" role="status">正在读取…</p>
        <p v-else-if="error" class="hint full" role="alert">{{ error }} <button type="button" @click="load">重试</button></p>
        <template v-else-if="kind === 'habit_checkins'">
          <label v-if="habits.length" class="full">关联习惯
            <select v-model="linkedHabit" class="in" required>
              <option :value="undefined" disabled>选择习惯</option>
              <option v-for="h in habits" :key="h.id" :value="h.id">{{ h.name }} · {{ h.period === 'weekly' ? '每周' : '每日' }} {{ h.target_count }} 次 · #{{ h.id }}</option>
            </select>
          </label>
          <p v-else class="hint full">还没有可关联的习惯。<RouterLink to="/habits">去创建习惯</RouterLink></p>
        </template>
        <label v-else-if="kind === 'tag_task_count'" class="full">
          任务标签<input list="goal-tags" v-model="tag" class="in" required maxlength="50" placeholder="选择或输入标签名称">
          <datalist id="goal-tags"><option v-for="t in tags" :value="t" :key="t"/></datalist>
        </label>
      </template>
      <label>目标值<input class="in" v-model.number="target" type="number" min="0" step="any" required></label>
      <label>单位<input class="in" v-model="unit" maxlength="20" placeholder="本、次、项"></label>
      <p v-if="kind !== 'manual' && !entry" class="hint full">仅计算目标日期范围内的记录。未设置起止日期时统计所有记录。</p>
    </form>
    <template #actions>
      <button v-if="entry" class="danger" :disabled="busy" @click="remove">永久删除此项</button>
      <button :disabled="busy" @click="emit('close')">取消</button>
      <button class="submit" form="kr-form" type="submit" :disabled="busy || !ready">{{ entry ? '保存修改' : '添加' }}</button>
    </template>
  </FormDialog>
</template>

<style scoped>
.in { border: 1px solid var(--line); border-radius: 7px; color: var(--ink); }
.danger { margin-right: auto; color: var(--terra-soft); }
</style>
