import { defineAsyncComponent } from 'vue'

// 有消息或备注需要排版时再加载 Markdown、KaTeX 和公式字体。
export default defineAsyncComponent(() => import('./chat/MarkdownContent.vue'))
