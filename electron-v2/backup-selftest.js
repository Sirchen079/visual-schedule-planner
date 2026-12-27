// Only --smoke-quit --backup-selftest starts this test. All data is synthetic.
// Switch via the actual renderer IPC and restart the packaged app. The OS file
// chooser and confirmation are replaced in the test process only.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { setTimeout: delay } = require('node:timers/promises')

async function run({ mainWindow, widget, dialog, getJson, request, sets }) {
  const qa = process.env.ZHISHI_BACKUP_QA
  assert(qa && path.isAbsolute(qa))
  assert.equal(path.resolve(sets.home), path.join(qa, 'data'))
  assert.equal(path.resolve(process.env.ZHISHI_SHELL_USER_DATA_DIR), path.join(qa, 'user'))
  const stagePath = path.join(qa, 'stage')
  const stage = fs.readFileSync(stagePath, 'utf8')
  assert(['seed', 'copy', 'original', 'reopen'].includes(stage))
  const js = (source, win = mainWindow) => win.webContents.executeJavaScript(source, true)
  const wait = async (source, win = mainWindow) => {
    for (let step = 0; step < 300; step++) {
      if (!win.webContents.isLoading() && await js(source, win)) return
      if (await js('!!document.querySelector("#settings-backup [role=alert]")', win)) {
        throw new Error(await js('document.querySelector("#settings-backup [role=alert]").textContent', win))
      }
      await delay(100)
    }
    throw new Error('Timed out waiting for ' + source)
  }
  const click = selector => js('document.querySelector(' + JSON.stringify(selector) + ').click()')
  const shot = async name => {
    await js('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))')
    fs.writeFileSync(path.join(qa, name + '.png'), (await mainWindow.webContents.capturePage()).toPNG())
  }
  const log = message => fs.appendFileSync(path.join(qa, 'checks.log'), stage + ' ' + message + '\n')
  const titles = async () => (await getJson('/api/tasks')).map(t => t.title).sort()
  const seed = '原始任务'
  const after = '备份后才创建'
  const changed = '只写入副本'
  const add = title => request('/api/tasks', 'POST', { title })
  const status = () => js('window.zhishiBackup.state()')
  log('started active=' + sets.active + ' pid=' + process.pid)
  await wait('!!window.zhishiBackup')
  widget.show()
  const small = widget.getWindow()
  await wait('!!window.zhishiWidget && !!document.querySelector(".widget-chat textarea:enabled")', small)
  assert(await js('!window.zhishiBackup', small))
  if (stage === 'seed') {
    assert.deepEqual(await titles(), [])
    await wait('!!document.querySelector("button.skip")')
    await click('button.skip')
    await wait('!document.querySelector("button.skip")')
  }
  await js("location.hash='/settings?section=backup'")
  await wait('!!document.querySelector("#create-backup:enabled")')
  const before = await status()
  dialog.showMessageBox = async (_parent, options) => {
    assert.equal(options.buttons[0], '重启并切换')
    assert.equal(options.cancelId, 1)
    log('native confirmation ' + options.message)
    return { response: 0 }
  }
  async function restart(next, selector) {
    fs.writeFileSync(stagePath, next)
    log('restarting to ' + next)
    await click(selector)
    // The actual switch closes this renderer and restarts the app. If the
    // request is rejected the window stays alive and this failure is reported.
    while (!mainWindow.isDestroyed()) {
      await delay(100)
      if (!mainWindow.isDestroyed() && await js('!!document.querySelector("#settings-backup [role=alert]")')) {
        throw Error(await js('document.querySelector("#settings-backup [role=alert]").textContent'))
      }
    }
  }

  if (stage === 'seed') {
    assert.equal(before.active, 'original')
    assert.equal(before.copies.length, 0)
    await add(seed)
    await js(`(async () => {
      const fd = new FormData()
      fd.append('file', new File(['校对附件内容'], '资料.txt', {type:'text/plain'}))
      const a = await fetch('/api/files', {method:'POST', body:fd})
      const d = await fetch('/api/journal/drafts/2026-12-14', {method:'PUT',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({content:'未发布日记', mood:null, base_updated_at:null})})
      if (!a.ok || !d.ok) throw Error('seed failed')
    })()`)
    const fill = `(text => {
      const input=document.querySelector('textarea.ta')
      input.value=text
      input.dispatchEvent(new Event('input',{bubbles:true}))
    })`
    await wait('!!document.querySelector("textarea.ta:enabled")')
    await js(fill + "('主窗草稿')")
    await js(fill + "('悬浮窗草稿')", small)
    dialog.showOpenDialog = async (_parent, options) => {
      const file = options.properties.includes('openFile')
      return { canceled: false, filePaths: [file ? sets.snapshot().latest.path : qa] }
    }
    await click('#create-backup')
    await wait('!!document.querySelector("#settings-backup .filename")')
    const { latest } = await status()
    assert.equal(latest.counts.tasks, 1)
    assert.equal(latest.counts.journal_drafts, 1)
    assert.equal(latest.counts.files, 1)
    assert(fs.statSync(latest.path).size === latest.size)
    await add(after)
    await click('#restore-backup')
    await wait('!!document.querySelector(".copies li details[open]")')
    const state = await status()
    assert.equal(state.active, 'original')
    assert.equal(state.copies.length, 1)
    assert.deepEqual(state.copies[0].counts, latest.counts)
    assert.deepEqual(await titles(), [seed, after].sort())
    await shot('ready')
    log('backup OK ' + JSON.stringify(latest.counts))
    await restart('copy', '.copies button')
    return true
  }
  assert.equal(before.copies.length, 1)
  assert.equal((await getJson('/api/journal/drafts'))[0].content, '未发布日记')
  assert.equal((await getJson('/ai/workspaces/main')).state.drafts.new.text, '主窗草稿')
  assert.equal((await getJson('/ai/workspaces/widget')).state.drafts.new.text, '悬浮窗草稿')
  const files = await getJson('/api/files')
  assert.equal(files.length, 1)
  assert.equal(fs.readFileSync(path.join(sets.root, 'v2', files[0].storage_path), 'utf8'), '校对附件内容')
  log('both drafts, file, journal verified')
  if (stage === 'original') {
    assert.equal(before.active, 'original')
    assert.deepEqual(await titles(), [seed, after].sort())
    assert(before.latest)
    await shot('original')
    await restart('reopen', '.copies button')
    return true
  }
  assert.equal(before.active, before.copies[0].id)
  assert.equal(before.latest, null)
  await wait('!!document.querySelector(".copy-link")')
  if (stage === 'copy') {
    assert.deepEqual(await titles(), [seed])
    await add(changed)
    await shot('copy')
    await restart('original', '#settings-backup .current button')
    return true
  }
  assert.deepEqual(await titles(), [seed, changed].sort())
  log('BACKUP_SWITCH_PASS')
  return false
}

module.exports = { run }
