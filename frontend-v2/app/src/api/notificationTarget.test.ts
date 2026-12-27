import { describe, expect, it } from 'vitest'
import { notificationTarget } from './notificationTarget'

describe('notification targets', () => {
  it('supports task reminders, legacy task ids and research followups', () => {
    expect(notificationTarget('/board?task=12')).toBe('/board?task=12')
    expect(notificationTarget('', 12)).toBe('/board?task=12')
    expect(notificationTarget('/research?project=1&followup=2')).toBe('/research?project=1&followup=2')
  })
  it('rejects external URLs, malformed ids and extra route parameters', () => {
    for (const value of ['//evil.test', 'https://evil.test', '/board?task=0', '/board?task=-2', '/board?task=2&next=x', '/board?task=2#extra']) {
      expect(notificationTarget(value, 1)).toBeUndefined()
    }
    expect(notificationTarget('', -1)).toBeUndefined()
  })
})

it('opens research material updates and rejects invalid project targets', () => {
  expect(notificationTarget('/research?project=12')).toBe('/research?project=12')
  for (const value of ['/research?project=0', '/research?project=2&next=x', '/research?project=2\n', '/research?project=999999999999999999']) {
    expect(notificationTarget(value)).toBeUndefined()
  }
})

it('opens a bill notification and rejects malformed destinations', () => {
  expect(notificationTarget('/ledger?bill=12')).toBe('/ledger?bill=12')
  for (const value of ['/ledger?bill=0', '/ledger?bill=2&next=x', '/ledger?bill=2\n', '/ledger?bill=999999999999999999']) {
    expect(notificationTarget(value)).toBeUndefined()
  }
})

it('opens an AI conversation notification and rejects malformed destinations', () => {
  expect(notificationTarget('/chat?conversation=12')).toBe('/chat?conversation=12')
  for (const value of ['/chat?conversation=0', '/chat?conversation=2&next=x', '/chat?conversation=abc', '/chat?conversation=999999999999999999']) {
    expect(notificationTarget(value)).toBeUndefined()
  }
})

it('可定位回收站中的任务和恢复后的看板记录', () => {
  expect(notificationTarget('/trash?task=12', 12)).toBe('/trash?task=12')
  expect(notificationTarget('/board?task=12', 12)).toBe('/board?task=12')
  for (const path of ['/trash?task=-1', '/trash?task=1&next=x', '/trash?task=0', '/trash?task=999999999999999999']) {
    expect(notificationTarget(path, 12)).toBeUndefined()
  }
})
