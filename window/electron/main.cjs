// The window. It starts Maia's core (Python) and passes messages between the two over
// the core's stdin and stdout. The page itself has no network access at all.
const { app, BrowserWindow, ipcMain, protocol, session, shell, dialog } = require('electron')
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const { readFile, writeFile } = require('node:fs/promises')
const path = require('node:path')

const ROOT = path.join(__dirname, '..')
const REPO = path.join(ROOT, '..')
const DIST = path.join(ROOT, 'dist')
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.woff': 'font/woff', '.svg': 'image/svg+xml' }
const PAGE_CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data: blob:; media-src blob:; worker-src 'self' blob:; frame-src artifact:; base-uri 'none'; form-action 'none'"
// What Maia made runs apart from the page: its own origin, inline code only, no network.
const ARTIFACT_CSP = "sandbox allow-scripts allow-pointer-lock; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:"

let win = null
let core = null
let next = 1
const pending = new Map()

if (!app.requestSingleInstanceLock()) app.quit()
protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } },
  { scheme: 'artifact', privileges: { standard: true, secure: true } },
])

const tell = (event, data) => { if (win && !win.isDestroyed()) win.webContents.send('event', event, data) }

function startCore() {
  const proc = spawn(path.join(REPO, '.venv/bin/python'), ['-W', 'ignore', '-m', 'maia.bridge'], {
    cwd: REPO, env: { ...process.env, PYTHONUNBUFFERED: '1' },
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  core = proc
  let log = ''
  proc.stderr.on('data', (d) => { log = (log + d).slice(-4000); if (process.env.MAIA_DEBUG) process.stderr.write(d) })
  proc.stdin.on('error', () => {})
  createInterface({ input: proc.stdout }).on('line', (line) => {
    let m
    try { m = JSON.parse(line) } catch { return }
    if (m.event) return tell(m.event, m.data)
    const p = pending.get(m.id)
    if (!p) return
    pending.delete(m.id)
    m.error ? p.reject(new Error(m.error)) : p.resolve(m.result)
  })
  const ended = (why) => {
    if (core !== proc) return
    core = null
    for (const p of pending.values()) p.reject(new Error("Maia's core stopped"))
    pending.clear()
    tell('state', { state: 'offline', note: `Maia's core stopped (${why})\n${log.trim().split('\n').slice(-3).join('\n')}` })
  }
  proc.on('error', (e) => ended(e.message))
  proc.on('exit', (code, signal) => ended(signal || code))
}

function call(method, params) {
  if (!core) {
    if (method !== 'reload' && method !== 'hello') return Promise.reject(new Error('Maia is offline'))
    startCore()
    if (method === 'reload') return Promise.resolve(null)
  }
  const id = next++
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject })
    core.stdin.write(JSON.stringify({ id, method, params }) + '\n')
  })
}

async function servePage(request) {
  const name = decodeURIComponent(new URL(request.url).pathname)
  const file = path.join(DIST, name === '/' ? 'index.html' : name)
  if (!file.startsWith(DIST + path.sep)) return new Response('', { status: 403 })
  try {
    return new Response(await readFile(file), {
      headers: { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'content-security-policy': PAGE_CSP },
    })
  } catch { return new Response('', { status: 404 }) }
}

async function serveArtifact(request) {
  try {
    const art = await call('artifact', { id: new URL(request.url).hostname.replace(/^a-/, '') })
    if (art.kind !== 'app' && art.kind !== 'image') return new Response('', { status: 404 })
    const svg = art.kind === 'image'
    const body = svg ? `<!doctype html><style>html,body{margin:0;height:100%;display:grid;place-items:center;background:#040b14}svg{max-width:96vw;max-height:96vh;width:auto;height:auto}</style>${art.content}` : art.content
    const csp = svg ? ARTIFACT_CSP.replace("'unsafe-inline' 'unsafe-eval'", "'none'") : ARTIFACT_CSP
    return new Response(body, { headers: { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': csp, 'cache-control': 'no-store' } })
  } catch { return new Response('', { status: 404 }) }
}

function createWindow() {
  win = new BrowserWindow({
    width: 1600, height: 950, minWidth: 760, minHeight: 560, backgroundColor: '#02060c', title: 'Maia',
    autoHideMenuBar: true, show: true,
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false, autoplayPolicy: 'no-user-gesture-required' },
  })
  win.removeMenu()
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-navigate', (e) => e.preventDefault())
  win.webContents.on('will-frame-navigate', (e) => { if (!e.url.startsWith('artifact://')) e.preventDefault() })
  win.webContents.on('before-input-event', (e, input) => {
    if (input.type !== 'keyDown') return
    if (input.key === 'F11') { win.setFullScreen(!win.isFullScreen()); e.preventDefault() }
    if (input.key === 'F12' && process.env.MAIA_DEBUG) win.webContents.toggleDevTools()
  })
  win.on('closed', () => { win = null })
  win.loadURL('app://maia/')
}

app.on('second-instance', (_e, argv) => {
  if (!win) return
  if (win.isMinimized()) win.restore()
  if (argv.includes('--talk')) tell('talk', {})
  else win.focus()
})

app.whenReady().then(() => {
  protocol.handle('app', servePage)
  protocol.handle('artifact', serveArtifact)
  const s = session.defaultSession
  s.webRequest.onBeforeRequest((d, done) => done({ cancel: !/^(app|artifact|data|blob|devtools):/.test(d.url) }))
  const mine = (url) => (url || '').startsWith('app://maia')
  s.setPermissionRequestHandler((_w, what, done, d) =>
    done(mine(d.requestingUrl) && ((what === 'media' && !(d.mediaTypes || []).includes('video')) || what === 'clipboard-sanitized-write')))
  s.setPermissionCheckHandler((_w, what, origin) => mine(origin) && ['media', 'clipboard-sanitized-write'].includes(what))
  ipcMain.handle('call', async (e, method, params) => {
    if (!mine(e.senderFrame?.url)) return { error: 'not allowed' }
    try { return { result: await call(String(method), params ?? {}) } } catch (err) { return { error: err.message } }
  })
  ipcMain.handle('open', (e, url) => { if (mine(e.senderFrame?.url) && /^https?:\/\//.test(url)) shell.openExternal(url) })
  ipcMain.handle('quit', (e) => { if (mine(e.senderFrame?.url)) app.quit() })
  ipcMain.handle('save', async (e, name, text) => {
    if (!mine(e.senderFrame?.url)) return false
    const r = await dialog.showSaveDialog(win, { defaultPath: path.join(app.getPath('downloads'), path.basename(String(name))) })
    if (r.canceled) return false
    await writeFile(r.filePath, String(text))
    return r.filePath
  })
  startCore()
  createWindow()
})

app.on('window-all-closed', () => app.quit())
app.on('will-quit', (e) => {
  if (!core) return
  e.preventDefault() // let the core stop the model first
  const proc = core
  core = null
  const kill = setTimeout(() => proc.kill('SIGKILL'), 8000)
  proc.once('exit', () => { clearTimeout(kill); app.quit() })
  proc.stdin.end()
})
