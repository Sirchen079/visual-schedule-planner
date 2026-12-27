// Backups stay on disk. Only native pickers supply archive or directory paths.
const fs = require('node:fs')
const path = require('node:path')
const { execFile } = require('node:child_process')

const ORIGINAL = 'original'
const COPY = /^恢复副本-\d{8}-\d{6}-[a-f0-9]{6}$/
const marker = 'current-data.txt'

function writeLocal(file, text) {
  fs.writeFileSync(file + '.tmp', text, { encoding: 'utf8' })
  fs.renameSync(file + '.tmp', file)
}

function readInfo(folder, file) {
  try { return JSON.parse(fs.readFileSync(path.join(folder, file), 'utf8')) } catch { return null }
}

function dataSets(home) {
  const pointer = path.join(home, marker)
  const stored = fs.existsSync(pointer) ? fs.readFileSync(pointer, 'utf8').trim() : ORIGINAL
  const directory = id => id === ORIGINAL ? home : path.join(home, id)
  function available(id) {
    if (id !== ORIGINAL && (!COPY.test(id) || !fs.existsSync(path.join(directory(id), 'backup-info.json')))) return false
    return fs.existsSync(path.join(directory(id), 'v2', 'backend.db'))
  }
  const active = stored === ORIGINAL || available(stored) ? stored : ORIGINAL
  const root = directory(active)
  const latest = path.join(root, 'last-backup.json')
  function list() {
    const copies = []
    for (const name of fs.readdirSync(home)) {
      if (!COPY.test(name) || !available(name)) continue
      const info = readInfo(directory(name), 'backup-info.json')
      if (info?.id === name) copies.push(info)
    }
    return copies.sort((a, b) => String(b.restoredAt).localeCompare(String(a.restoredAt)))
  }
  function select(id) {
    if (typeof id !== 'string' || !available(id)) throw new Error('这份数据已移走或不完整，请从备份重新恢复。')
    writeLocal(pointer, id)
  }
  function snapshot() {
    return { active, copies: list(), latest: readInfo(root, 'last-backup.json') }
  }
  return { home, root, active, missing: stored !== active, snapshot, select,
    remember: info => writeLocal(latest, JSON.stringify(info)),
  }
}

function runCommand(exe, root, operation, file) {
  return new Promise((resolve, reject) => {
    execFile(exe, [operation, file], {
      windowsHide: true, cwd: root, encoding: 'utf8',
      env: { ...process.env, ZHISHI_DATA_DIR: root, PYTHONIOENCODING: 'utf-8' },
    }, (error, stdout) => {
      let reply
      try { reply = JSON.parse(stdout.trim()) } catch { /* Backend could not start. */ }
      if (error || reply?.ok !== true) {
        reject(new Error(reply?.error || '备份程序未完成，请检查本机的可用空间并重试。'))
      } else resolve(reply.result)
    })
  })
}

function createDesktopBackup({ sets, ipcMain, dialog, shell, guard, getWindow, exe, updates, request,
  restart, run = runCommand }) {
  let busy = false
  const channels = []
  function register(action, execute) {
    const name = 'backup:' + action
    channels.push(name)
    ipcMain.handle(name, (event, value) => {
      guard(event)
      return execute(value)
    })
  }
  async function work(action) {
    if (busy) throw new Error('正在处理数据，请等本次操作完成。')
    if (['preparing', 'installing', 'downloading'].includes(updates.snapshot().status)) {
      throw new Error('正在更新知时，请等更新完成后重试。')
    }
    busy = true
    try { return await action() } finally { busy = false }
  }
  async function pick(options) {
    const result = await dialog.showOpenDialog(getWindow(), options)
    return result.canceled ? null : result.filePaths[0]
  }
  register('state', () => sets.snapshot())
  register('create', () => work(async () => {
    const folder = await pick({ title: '选择保存知时备份的文件夹', buttonLabel: '保存到这里',
      properties: ['openDirectory', 'createDirectory'] })
    if (!folder) return null
    await updates.prepareWindows()
    const info = await run(exe, sets.root, '--backup-to', folder)
    sets.remember(info)
    return sets.snapshot()
  }))
  register('restore', () => work(async () => {
    const file = await pick({ title: '选择知时备份，恢复到独立副本', buttonLabel: '核对并恢复为副本',
      properties: ['openFile'], filters: [{ name: '知时备份', extensions: ['zip'] }] })
    if (!file) return null
    const info = await run(exe, sets.home, '--restore-copy', file)
    return { ...sets.snapshot(), restored: info.id }
  }))
  register('reveal', () => {
    const file = sets.snapshot().latest?.path
    if (!file || !fs.existsSync(file)) throw new Error('在原位置找不到这份备份，文件可能已经移动。')
    shell.showItemInFolder(file)
  })
  register('folder', async () => {
    const error = await shell.openPath(path.join(sets.root, 'v2'))
    if (error) throw new Error('无法打开当前数据目录。')
  })
  register('switch', id => work(async () => {
    if (id === sets.active) return false
    const target = id === ORIGINAL ? '原始数据' : sets.snapshot().copies.find(c => c.id === id)?.id
    if (!target) throw new Error('找不到所选数据，请重新打开备份与恢复。')
    if (await request('/api/focus/current')) throw new Error('专注或休息计时仍在进行，请先结束计时再切换。')
    const { response } = await dialog.showMessageBox(getWindow(), {
      type: 'question', title: '切换数据', message: '重启并切换到' + (id === ORIGINAL ? '原始数据' : '恢复副本') + '？',
      detail: target + '\n当前数据会保留在原处。切换后两份数据各自保存，不会合并。可在「设置 → 备份与恢复」切回。',
      buttons: ['重启并切换', '取消'], defaultId: 1, cancelId: 1,
    })
    if (response !== 0) return false
    await request('/ai/runtime/update-prepare', 'POST', {})
    let changed = false
    try {
      await updates.prepareWindows()
      sets.select(id)
      changed = true
      await restart()
      return true
    } catch (error) {
      try { await request('/ai/runtime/update-cancel', 'POST', {}) } finally {
        if (changed) sets.select(sets.active)
      }
      throw error
    }
  }))

  return { busy: () => busy, dispose() { for (const channel of channels) ipcMain.removeHandler(channel) } }
}

module.exports = { createDesktopBackup, dataSets, runCommand }
