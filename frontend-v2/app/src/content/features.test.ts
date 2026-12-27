// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { FEATURE_LESSONS } from './features'
import { GUIDES } from './guides'
import { renderMarkdown } from '../utils/md'

describe('栏目指引与离线使用教程', () => {
  it.each(FEATURE_LESSONS)('$name 的步骤与教程一致，标题能直接跳转', lesson => {
    const sections = GUIDES.usage.filter(section => section.title === lesson.article)
    expect(sections).toHaveLength(1)
    const article = document.createElement('article')
    article.innerHTML = renderMarkdown(sections[0].content)
    expect([...article.querySelectorAll('ol li')].map(li => li.textContent)).toEqual(lesson.steps)
  })
})
