import { defineStore } from 'pinia'
import type { InboxKind, InboxStatus } from '../api/inbox'

// Leave the original text out of the URL. Returning from a target keeps the last list and position.
export const useInboxStore = defineStore('inbox', {
  state: () => ({
    status: 'pending' as InboxStatus | null,
    kind: null as InboxKind | null,
    query: '',
    uncertain: false,
    offset: 0,
    position: 0,
    incoming: null as { id: number; term: string } | null,
  }),
})
