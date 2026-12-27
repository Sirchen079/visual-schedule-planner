import { onUnmounted, watch } from 'vue'
import { useRunStore } from '../stores/run'

/** 主窗口显示计时器，随身秘书只发布变更。消息中不含任务内容。 */
export function useTimerSync(refresh?: () => void) {
  const run = useRunStore()
  const changes = new BroadcastChannel('zhishi:timer-changed')
  if (refresh) changes.onmessage = refresh
  watch(() => run.toolCalls.filter(c => c.status === 'ok' &&
    (c.tool === 'start_timer' || c.tool === 'stop_timer')).map(c => c.callId).join(','), ids => {
    if (!ids) return
    if (refresh) refresh()
    else changes.postMessage('changed')
  })
  onUnmounted(() => changes.close())
}
