<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import DomainState from '../components/domain/DomainState.vue'
import FormDialog from '../components/domain/FormDialog.vue'
import '../components/domain/RecordForm.css'
import { useLocatedRecord } from '../composables/useLocatedRecord'
import { isAchieved, recentDays, useHabitsStore } from '../stores/habits'
import { restoreHabit, type Habit, type HabitPeriod } from '../api/habits'
import { useLocalClock } from '../stores/clock'

const habits = useHabitsStore()
const clock = useLocalClock()
const stripDays = computed(() => recentDays(clock.today, 14))
const { id: located, locate } = useLocatedRecord('habit', () => habits.items)
const completed = computed(() => habits.items?.filter(isAchieved).length ?? 0)
const creating = ref(false)
const editing = ref<Habit>()
const removed = ref<Habit>()
const submitting = ref(false)
const draft = reactive({ name: '', period: 'daily' as HabitPeriod, target_count: 1, notes: '' })
const periodLabel = { daily: '每日', weekly: '每周' }
const detailId = ref<number>()
const detail = computed(() => habits.items?.find(h => h.id === detailId.value))
const selectedDay = ref('')
const count = (id: number, day: string) => habits.logsByHabit[id]?.[day] ?? 0
const pending = (id: number) => habits.pendingIds.includes(id)

function edit(habit?: Habit) {
  editing.value = habit
  Object.assign(draft, { name: habit?.name ?? '', period: habit?.period ?? 'daily',
    target_count: habit?.target_count ?? 1, notes: habit?.notes ?? '' })
  habits.actionError = null
  creating.value = true
}
function close() {
  creating.value = false
  detailId.value = undefined
  habits.actionError = null
}
async function submit() {
  if (!draft.name.trim() || submitting.value) return
  submitting.value = true
  const input = { ...draft, name: draft.name.trim(), notes: draft.notes.trim() }
  const result = editing.value ? await habits.update(editing.value.id, input) : await habits.create(input)
  submitting.value = false
  if (result) {
    close()
    await locate(typeof result === 'object' ? result.id : editing.value!.id)
  }
}
async function remove(habit: Habit) {
  if (await habits.remove(habit.id)) removed.value = habit
}
async function undo() {
  if (!removed.value) return
  submitting.value = true
  try {
    const restored = await restoreHabit(removed.value.id)
    removed.value = undefined
    await habits.load()
    await locate(restored.id)
  } catch (e) { habits.actionError = e instanceof Error ? e.message : '习惯恢复失败' }
  finally { submitting.value = false }
}
function details(habit: Habit, day = clock.today) {
  selectedDay.value = day
  detailId.value = habit.id
  habits.actionError = null
}
function dotClass(habit: Habit, day: string) {
  const n = count(habit.id, day)
  if (!n) return 'none'
  return habit.period === 'weekly' || n >= habit.target_count ? 'full' : 'part'
}
onMounted(() => { void habits.load() })
</script>

<template>
  <section class="habits-view">
    <Teleport defer to="#head-actions">
      <button class="new-btn" data-tour="habits-create" @click="edit()">
        <AppIcon name="plus" :size="14" />新建习惯
      </button>
    </Teleport>

    <header class="hv-head">
      <span class="hv-caption">习惯打卡</span>
      <span class="hv-date">{{ clock.today }}</span>
      <span v-if="habits.items?.length" class="hv-note" role="status">已达标 {{ completed }} / {{ habits.items.length }}</span>
    </header>

    <div v-if="habits.actionError && !creating && !detail" class="action-error" role="alert">
      <AppIcon name="alert" :size="14" /><span>{{ habits.actionError }}</span>
    </div>
    <div v-if="removed" class="record-feedback" role="status">
      <span>已将「{{ removed.name }}」移到回收站，打卡记录已保留。</span>
      <button :disabled="submitting" @click="undo">撤销删除</button>
      <button aria-label="关闭提示" @click="removed = undefined"><AppIcon name="x" :size="14" /></button>
    </div>
    <DomainState :loading="habits.loading && habits.items === null" loading-text="正在读取习惯…"
      :error="habits.error" :empty="!habits.loading && habits.items?.length === 0" empty-title="还没有习惯"
      @retry="habits.load()">
      点“新建习惯”设置每日或每周次数。完成一次就打一次卡。
    </DomainState>

    <div v-if="habits.items?.length" class="cards">
      <article v-for="h in habits.items" :key="h.id" class="habit-card" :class="{ located: located === h.id }"
        :data-habit-id="h.id" :data-done="isAchieved(h)" tabindex="-1">
        <button class="check-btn" :aria-label="'为 ' + h.name + (isAchieved(h) ? ' 再记一次' : ' 打卡')"
          :disabled="pending(h.id)" @click="habits.checkInToday(h.id)">
          <AppIcon :name="isAchieved(h) ? 'check' : 'plus'" :size="18" />
          <span class="cb-text">{{ isAchieved(h) ? '再记一次' : h.status.today_count ? '再打一次' : '打卡' }}</span>
        </button>
        <div class="hc-main">
          <div class="hc-title-row">
            <span class="dot" :style="h.color ? { background: h.color } : undefined" />
            <span class="hc-name">{{ h.name }}</span>
            <span v-if="isAchieved(h)" class="achieved">已达标</span>
          </div>
          <p v-if="h.notes" class="hc-note">{{ h.notes }}</p>
          <div class="hc-stats" aria-live="polite">
            <span class="hc-count">{{ h.period === 'daily' ? '今日' : '本周' }} {{ h.status.period_count }}/{{ h.target_count }} 次</span>
            <span v-if="h.period === 'weekly'">今日 {{ h.status.today_count }} 次</span>
            <span class="hc-streak">连续 <b>{{ h.status.streak }}</b> {{ h.period === 'weekly' ? '周' : '天' }}</span>
          </div>
          <div class="strip" :aria-label="h.name + ' 近 14 天的记录'">
            <button v-for="d in stripDays" :key="d" class="strip-dot" :data-c="dotClass(h, d)" tabindex="-1"
              :class="{ today: d === clock.today }" :disabled="pending(h.id)"
              :aria-label="h.name + ' ' + d + '，' + count(h.id, d) + ' 次'"
              :title="d + ' · ' + count(h.id, d) + ' 次，点此补记或撤销'" @click="details(h, d)" />
          </div>
          <div class="hc-actions">
            <button :disabled="pending(h.id)" @click="details(h)">近 14 天</button>
            <button v-if="h.status.today_count" :disabled="pending(h.id)" :aria-label="'撤销 ' + h.name + ' 今日一次打卡'"
              @click="habits.uncheckToday(h.id)">撤销今日一次</button>
          </div>
        </div>
        <div class="manage">
          <button :aria-label="'编辑习惯 ' + h.name" :disabled="pending(h.id)" @click="edit(h)">编辑</button>
          <button class="del" :aria-label="'删除习惯 ' + h.name" title="移入回收站" :disabled="pending(h.id)" @click="remove(h)">
            <AppIcon name="trash" :size="15" />
          </button>
        </div>
      </article>
    </div>

    <FormDialog v-if="creating" :title="editing ? '编辑习惯' : '新建习惯'" :busy="submitting"
      :error="habits.actionError ?? ''" @close="close">
      <form id="habit-form" class="creator" @submit.prevent="submit">
        <label class="full">习惯名称<input data-focus class="in" v-model="draft.name" placeholder="例如散步、练琴" required maxlength="100"></label>
        <label>打卡周期<select class="in" v-model="draft.period"><option value="daily">每日</option><option value="weekly">每周</option></select></label>
        <label>目标次数<input class="in" v-model.number="draft.target_count" type="number" min="1" required></label>
        <p class="hint full">{{ draft.period === 'weekly' ? '每周一至周日累计打卡次数。' : '按当天累计打卡次数统计。' }}
          {{ editing ? '修改周期或次数后，将按新目标重算连续记录。' : '' }}</p>
        <label class="full">备注<textarea class="in" rows="2" v-model="draft.notes" placeholder="选填" /></label>
      </form>
      <template #actions>
        <button :disabled="submitting" @click="close">取消</button>
        <button class="submit" form="habit-form" type="submit" :disabled="!draft.name.trim() || submitting">{{ editing ? '保存修改' : '创建' }}</button>
      </template>
    </FormDialog>

    <FormDialog v-if="detail" :title="detail.name + ' · 近 14 天'" :busy="pending(detail.id)"
      :error="habits.actionError ?? ''" @close="close">
      <p class="hint">{{ periodLabel[detail.period] }}目标 {{ detail.target_count }} 次。选择日期补记或撤销。</p>
      <div class="day-grid">
        <button v-for="d in stripDays" :key="d" :aria-pressed="selectedDay === d" :disabled="pending(detail.id)"
          :aria-label="d + '，' + count(detail.id, d) + ' 次'" @click="selectedDay = d">
          <span>{{ d === clock.today ? '今天' : d.slice(5).replace('-', '/') }}</span><b>{{ count(detail.id, d) }}</b>
        </button>
      </div>
      <p class="day-total" role="status">{{ selectedDay }} · 已记 {{ count(detail.id, selectedDay) }} 次</p>
      <template #actions>
        <button :disabled="!count(detail.id, selectedDay) || pending(detail.id)"
          @click="habits.record(detail.id, selectedDay, -1)">撤销一次</button>
        <button class="submit" :disabled="pending(detail.id)" @click="habits.record(detail.id, selectedDay, 1)">
          {{ selectedDay === clock.today ? '打卡一次' : '补记一次' }}
        </button>
      </template>
    </FormDialog>
  </section>
</template>
<style scoped>
.habits-view {
  flex: 1;
  min-height: 0;
  padding: 18px 22px 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
}

.new-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--btn-new-text);
  background: var(--btn-new-bg);
  border-radius: var(--radius-pill);
  padding: 5px 13px;
}
.new-btn:hover {
  background: var(--btn-new-bg-hover);
}

.hv-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
}
.hv-caption {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--ink-2);
}
.hv-date {
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--ink-3);
}
.hv-note {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--ink-3);
}

.action-error {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--terra-soft);
  border: 1px dashed var(--terra-dashed);
  border-radius: var(--radius-s);
  padding: 8px 12px;
}


.in {
  font-family: var(--sans);
  font-size: 13px;
  color: var(--ink);
  background: var(--bg-sink);
  border: 1px solid var(--line-2);
  border-radius: var(--radius-s);
  padding: 6px 10px;
  box-shadow: var(--shadow-input);
}
.in::placeholder {
  color: var(--ink-faint);
}
.in:focus {
  outline: none;
  border-color: var(--line-hover);
}
.submit {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--btn-ok-text);
  background: var(--amber);
  border-radius: var(--radius-s);
  padding: 6px 14px;
}
.submit:disabled {
  background: var(--send-idle-bg);
  color: var(--send-idle-text);
  cursor: default;
}

.cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 438px), 1fr));
  gap: 14px;
}
.habit-card {
  display: flex;
  gap: 14px;
  align-items: center;
  border: 1px solid var(--line-2);
  background: var(--bg-raise);
  border-radius: var(--radius-m);
  padding: 14px;
}
.habit-card[data-done='true'] {
  border-color: var(--line-hover);
}

.check-btn {
  flex: none;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  width: 72px;
  height: 72px;
  border-radius: var(--radius-m);
  border: 1.5px solid var(--line-hover);
  color: var(--ink-2);
}
.check-btn:hover {
  border-color: var(--amber-dim);
  color: var(--amber-soft);
}
.check-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
.habit-card[data-done='true'] .check-btn {
  background: var(--ok);
  border-color: var(--ok);
  color: var(--bg-app);
}
.cb-text {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.06em;
}

.hc-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.hc-title-row {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--amber);
  flex: none;
}
.hc-name {
  font-size: 14.5px;
  font-weight: 600;
  color: var(--ink);
}
.hc-period {
  font-size: 11.5px;
  color: var(--ink-3);
}
.hc-stats {
  display: flex;
  gap: 14px;
  font-size: 12px;
  color: var(--ink-3);
}
.hc-streak b {
  font-family: var(--serif);
  font-size: 14px;
  color: var(--amber-soft);
}

/* 打卡带：14 格方块 */
.strip {
  display: flex;
  gap: 4px;
}
.strip-dot {
  width: min(20px, calc((100% - 52px)/14));
  height: 20px;
  border-radius: 4px;
  background: var(--bg-sink);
  border: 1px solid var(--line);
}
.strip-dot[data-c='part'] {
  background: var(--amber-wash);
  border-color: var(--amber-border-weak);
}
.strip-dot[data-c='full'] {
  background: var(--amber-dim);
  border-color: var(--amber-dim);
}

.del {
  flex: none;
  color: var(--ink-3);
  border-radius: var(--radius-s);
  padding: 3px;
}
.del:hover {
  color: var(--terra-soft);
}
.hc-title-row, .hc-stats, .hc-actions, .hv-head { flex-wrap: wrap; row-gap: 4px; }
.hc-name, .hc-note { overflow-wrap: anywhere; }
.hc-note { color: var(--ink-2); line-height: 1.6; font-size: 12px; white-space: pre-wrap; }
.hc-count { color: var(--ink); font-variant-numeric: tabular-nums; }
.strip-dot:hover, .strip-dot.today { border-color: var(--amber); }
.strip-dot.today { box-shadow: 0 0 0 1px var(--amber-border); }
.achieved { color: var(--ok); font-weight: 600; font-size: 12px; }
.hc-actions, .manage { display: flex; gap: 8px; }
.manage { align-self: flex-start; }
.hc-actions button, .manage button {
  color: var(--ink-2); font-size: 12px; padding: 5px 6px; border-radius: 7px; min-height: 28px;
}
.hc-actions button:first-child { color: var(--amber-soft); margin-left: -6px; }
.hc-actions button:hover, .manage button:hover { background: var(--ink-wash); }
.manage .del:hover { color: var(--terra-soft); }
.day-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; margin: 16px 0; }
.day-grid button { display: grid; gap: 8px; padding: 10px 0; border-radius: 7px; border: 1px solid var(--line); font: 12px var(--mono); color: var(--ink-2); }
.day-grid button[aria-pressed="true"] { background: var(--amber-wash); border-color: var(--amber); color: var(--amber-soft); }
.day-grid button:hover { border-color: var(--line-hover); }
.day-total { text-align: center; font: 13px var(--mono); }
.habits-view { container-type: inline-size; }
@container (max-width: 485px) {
  .habit-card { display: grid; grid-template-columns: 1fr auto; }
  .hc-main { grid-column: 1 / -1; grid-row: 1; }
  .check-btn { width: fit-content; height: 36px; flex-direction: row; padding: 0 12px; }
  .manage { align-self: center; }
}
@media(max-width: 424px) {
  .day-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
</style>
