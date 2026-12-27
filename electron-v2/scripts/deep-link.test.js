// 深链白名单单测：main.js 的 internalDeepLink 决定通知 target_path 能否注入
// location.hash（/chat?conversation=N 为 AI 运行通知新增形态）。
// 采用与 main.test.js 相同的 vm 加载方式：mock electron/fs 后导出内部函数。
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function loadMain(Notification) {
  const paths = { appData: 'C:/Users/test/AppData/Roaming', userData: 'unused' }
  const app = {
    isPackaged: true, getPath: (key) => paths[key], setPath: (key, value) => { paths[key] = value },
    requestSingleInstanceLock: () => false, quit() {}, on() {},
  }
  const context = {
    require(name) {
      if (name === 'electron') return { app, Notification }
      if (name === 'fs') return { mkdirSync: () => {} }
      return require(name)
    },
    process: { env: {}, argv: [], resourcesPath: 'C:/Programs/app/resources' },
    __dirname: 'E:/repo/electron-v2', console, setTimeout, clearTimeout, setInterval, clearInterval,
    module: { exports: {} },
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8') +
    '\nmodule.exports = { internalDeepLink, pollNotifications, setup(get, send, show, visible, settings) { getJson = get; widgetRequest = send; showMainWindow = show; mainWindow = visible; desktopSettings = settings } };', context)
  return context.module.exports
}

test('chat conversation deep link is whitelisted', () => {
  const { internalDeepLink } = loadMain()
  assert.equal(internalDeepLink('/chat?conversation=1'), true)
  assert.equal(internalDeepLink('/chat?conversation=42'), true)
})

test('malformed chat targets are rejected', () => {
  const { internalDeepLink } = loadMain()
  for (const bad of ['/chat?conversation=0', '/chat?conversation=-3', '/chat?conversation=1.5',
    '/chat?conversation=12&extra=1', '/chat', '/chat?conversation=abc',
    '/chat?conversation=12 OR 1=1', '//chat?conversation=12', '']) {
    assert.equal(internalDeepLink(bad), false, JSON.stringify(bad))
  }
})

test('existing deep link forms stay whitelisted', () => {
  const { internalDeepLink } = loadMain()
  assert.equal(internalDeepLink('/board?task=9'), true)
  assert.equal(internalDeepLink('/ledger?bill=3'), true)
  assert.equal(internalDeepLink('/calendar?date=2026-09-23&event=5'), true)
  assert.equal(internalDeepLink('/research?project=2'), true)
  assert.equal(internalDeepLink('/research?project=2&followup=7'), true)
})

test('arbitrary internal paths stay rejected', () => {
  const { internalDeepLink } = loadMain()
  assert.equal(internalDeepLink('/settings?section=desktop'), false)
  assert.equal(internalDeepLink('/board?task=9&x=1'), false)
  assert.equal(internalDeepLink('/calendar?date=2026-09-23&event=5&x=1'), false)
})

test('desktop digest summarizes all unread arrivals once and re-resolves the clicked record', async () => {
  const shown = [], listeners = {}, paths = [], calls = []
  const { pollNotifications, setup } = loadMain(class {
    constructor(options) { this.options = options }
    on(name, listener) { listeners[name] = listener }
    show() { shown.push(this.options) }
  })
  const read = async url => {
    calls.push(url)
    return url.endsWith('=0')
      ? { latest: { id: 54, body: '原提醒', title: '核对日程', target_path: '/calendar?date=2026-10-10&event=5' }, count: 72, through_id: 79 }
      : { latest: null, count: 0, through_id: 79 }
  }
  const send = async (url, method) => {
    assert.equal(url, '/api/notifications/54/open')
    assert.equal(method, 'POST')
    return { target_path: '/calendar?date=2027-01-06&event=5' }
  }
  setup(read, send, target => paths.push(target))
  await pollNotifications()
  await pollNotifications()
  assert.equal(shown.length, 1)
  assert.match(shown[0].body, /另有 71 条新通知/)
  assert.deepEqual(calls, ['/api/notifications/pending?after_id=0', '/api/notifications/pending?after_id=79'])
  assert.deepEqual(paths, [])
  await listeners.click()
  assert.deepEqual(paths, ['/calendar?date=2027-01-06&event=5'])
})

test('disabled notifications and a focused window leave unread arrivals pending', async () => {
  const { pollNotifications, setup, internalDeepLink } = loadMain()
  let polls = 0
  const get = () => { polls++ }
  setup(get, null, null, null, { snapshot: () => ({ notifications: false }) })
  await pollNotifications()
  setup(get, null, null, { isDestroyed: () => false, isVisible: () => true, isFocused: () => true })
  await pollNotifications()
  assert.equal(polls, 0)
  assert.equal(internalDeepLink('/trash?task=77'), true)
  assert.equal(internalDeepLink('/trash?task=77&x=1'), false)
  assert.equal(internalDeepLink('/trash?task=0'), false)
})

test('desktop click ignores removed or disallowed targets, even with a stale original link', async () => {
  const shown = [], events = {}, paths = []
  const { pollNotifications, setup } = loadMain(class {
    on(name, listener) { events[name] = listener }
    show() { shown.push(1) }
  })
  const targets = [undefined, '//other.test', null]
  const get = async () => ({ latest: { id: 20, title: '提醒', target_path: '/board?task=4' }, count: 1, through_id: 20 })
  const send = async () => {
    const value = targets.shift()
    if (value === undefined) throw new Error('closed')
    return { target_path: value }
  }
  setup(get, send, path => paths.push(path))
  await pollNotifications()
  for (let i = 0; i < 3; i++) await events.click()
  assert.equal(shown.length, 1)
  assert.deepEqual(paths, [undefined, undefined, undefined])
})
