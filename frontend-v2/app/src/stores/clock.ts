import { defineStore } from 'pinia'
import { minutesToHm, toIsoDate } from '../utils/date'

/** 各视图共用壳层的本地时钟。只在分钟改变时通知订阅者，唤醒时直接读系统时间。 */
export const useLocalClock = defineStore('local-clock', {
  state: () => ({ now: new Date() }),
  getters: {
    today: state => toIsoDate(state.now),
    minutes: state => state.now.getHours() * 60 + state.now.getMinutes(),
    time(): string { return minutesToHm(this.minutes) },
  },
  actions: {
    sync() {
      const next = new Date()
      if (Math.floor(next.getTime() / 60000) !== Math.floor(this.now.getTime() / 60000)) this.now = next
    },
  },
})
