import { Scene, type Mood } from './scene'
import { Sound } from './audio'
import { $, h, markdown, when } from './dom'
import { drawDials, drawWave, telemetry } from './hud'
import { showArtifact } from './artifact'

declare global { interface Window { maia: { call(m: string, p?: any): Promise<{ result?: any; error?: string }>; open(u: string): void; save(n: string, t: string): Promise<string | false>; on(f: (e: string, d: any) => void): void }; jarvis: any } }

// ---- talking to the core -----------------------------------------------------------------
async function call(method: string, params: any = {}) {
  const r = await window.maia.call(method, params)
  if (r.error) throw new Error(r.error)
  return r.result
}
const go = (method: string, params: any = {}) => call(method, params).catch((e) => { notice(e.message, 'warn'); return undefined })

const S = {
  mood: 'booting' as Mood, shown: 'booting' as Mood, note: '', settings: {} as any, voices: {} as Record<string, string>, models: {} as Record<string, string>, view: '', open: '', chat: null as string | null, workspace: '', model: '', canSpeak: false,
  tasks: [] as any[], reminders: [] as any[], ideas: [] as any[], artifacts: [] as any[], chats: [] as any[], memories: [] as string[], folders: [] as string[], commands: [] as string[], kinds: [] as string[], accounts: { github: false, google: false },
}
const body = document.body
const input = $<HTMLTextAreaElement>('#input'), log = $('#log'), caption = $('#caption')
const sound = new Sound()
let scene: Scene | null = null

function notice(text: string, kind = '', stay = 7000) {
  const el = h(`div.notice${kind ? '.' + kind : ''}`, {}, h('span', {}, text), h('button', { onclick: () => el.remove(), 'aria-label': 'Dismiss' }, '✕'))
  $('#notices').append(el)
  if (stay) setTimeout(() => el.remove(), stay)
}

// ---- mood --------------------------------------------------------------------------------------
const WORDS: Record<Mood, string> = { booting: 'Starting', idle: 'Ready', listening: 'Listening', thinking: 'Thinking', working: 'Working', speaking: 'Speaking', offline: 'Offline' }
const DOING: Record<string, string> = {
  web_search: 'Searching the web', read_page: 'Reading a page', get_weather: 'Checking the weather', run_code: 'Running code', open_app: 'Opening an app', open_link: 'Opening a link',
  list_windows: 'Looking at your windows', focus_window: 'Switching window', media: 'Media', volume: 'Volume', system_status: 'Checking the system', look_at_screen: 'Looking at your screen',
  add_task: 'Adding a task', list_tasks: 'Reading your tasks', update_task: 'Updating a task', set_reminder: 'Setting a reminder', reminders: 'Reminders', save_idea: 'Saving an idea', list_ideas: 'Reading the idea board',
  update_idea: 'Updating an idea', create_artifact: 'Making an artifact', edit_artifact: 'Changing an artifact', list_artifacts: 'Reading artifacts', remember: 'Remembering', read_file: 'Reading a file',
  get_time: 'Checking the time', run_command: 'Running a command', write_file: 'Writing a file', edit_file: 'Editing a file',
  github_open: 'Checking GitHub', github_issues: 'Reading issues', github_read: 'Reading GitHub', github_projects: 'Reading your boards', github_create_issue: 'Creating an issue', github_comment: 'Commenting on GitHub', github_set_issue: 'Changing an issue',
  github_create_pull: 'Opening a pull request', github_merge_pull: 'Merging a pull request', github_create_project: 'Creating a board', github_project_item: 'Changing a board', github_project_update: 'Posting an update', search_mail: 'Searching your mail', read_mail: 'Reading a mail', draft_mail: 'Writing a draft',
  list_events: 'Checking your calendar', add_event: 'Adding an event',
}
const KINDS: Record<string, string> = { comment: 'Comment on GitHub', close: 'Close and reopen on GitHub' }
let thinkingOfText = false
let ears = 'off' // 'wake': waiting for her name, 'live': in a conversation
function mood() {
  // What you hear and say comes before what the model is doing.
  let m = S.mood
  if (m !== 'offline' && m !== 'booting') m = sound.listening || (ears === 'live' && m === 'idle' && !sound.speaking) ? 'listening' : m === 'working' || m === 'thinking' ? m : sound.speaking ? 'speaking' : m
  body.dataset.mood = S.shown = m
  body.classList.toggle('busy', ['thinking', 'working', 'speaking'].includes(S.mood) || sound.speaking)
  if (scene) scene.mood = m
  $('#mood').textContent = WORDS[m]
  if (m === 'working') { if (!thinkingOfText) $('#doing').textContent = DOING[S.note] ?? S.note }
  else if (m === 'offline') $('#doing').textContent = S.note.split('\n')[0]
  else if (m === 'booting') $('#doing').textContent = S.note
  else if (m === 'listening' && !sound.listening) $('#doing').textContent = 'Just talk. Say “goodbye” when you are done'
  else if (m === 'listening') $('#doing').textContent = 'Click the mic again, or let go of F2, when you are done'
  else if (m === 'speaking') $('#doing').textContent = 'F3 stops only her voice, Esc stops everything'
  else if (!thinkingOfText) $('#doing').textContent = ears === 'wake' && m === 'idle' ? 'Say “Maia” to talk' : ''
  input.placeholder = m === 'offline' ? 'Maia is offline' : m === 'booting' ? 'One moment' : MODES[mode].hint
}

// ---- conversation ---------------------------------------------------------------------------------
type Live = { all: string; box: HTMLElement; text: HTMLElement | null; raw: string; thought: HTMLElement | null; steps: Map<string, HTMLDetailsElement>; drawn: number }
let live: Live | null = null
const atEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight < 60
function keepEnd(fn: () => void) { const stick = atEnd(); fn(); if (stick) log.scrollTop = log.scrollHeight }

function step(title: string, detail: string, cls: string) {
  const el = h(`details.step${cls}`, {}, h('summary', {}, title), h('pre', {}, detail)) as HTMLDetailsElement
  return el
}
function intro() {
  const tries = ['What can you see on my screen?', 'Theory: I get more done before noon than after. How could we test that?', 'Build me a small app: a pomodoro timer with a glowing ring', 'Search the news for something in tech I should know, and tell me why it matters']
  return h('div.intro', {}, h('p', {}, 'Ask a question, propose a theory, or start a project. A few to try:'), ...tries.map((t) => h('button', { onclick: () => send(t) }, t)))
}
function showChat(view: any) {
  live = null
  last = { box: null, text: '' }
  S.chat = view.id
  log.replaceChildren()
  if (!view.messages.length) log.append(intro())
  for (const m of view.messages) {
    if (m.role === 'user') { log.append(h('div.msg.user', {}, m.text)); continue }
    const box = h('div.msg')
    for (const t of m.tools) box.append(step(t.summary, t.output, t.ok ? '' : '.bad'))
    const text = h('div.md')
    markdown(text, m.text)
    box.append(text)
    readable(box, m.text)
    log.append(box)
  }
  log.scrollTop = log.scrollHeight
}
let last = { box: null as HTMLElement | null, text: '' }, reading: HTMLElement | null = null
/** Give a finished reply its button, and make it the one F3 reads. */
function readable(box: HTMLElement, text: string) {
  if (!S.canSpeak || !text.trim()) return
  last = { box, text }
  box.append(h('button.read', { title: 'Read this aloud, or stop (F3 for the last reply)', onclick: () => (sound.speaking && reading === box ? quiet() : read(box, text)) }, 'Read aloud'))
}
async function read(box: HTMLElement, text: string) { reading = box; await go('read', { text }) }
/** Stop her voice, but not what she is writing. */
function quiet() { sound.hush(); go('hush') }
function reply(): Live {
  if (!live) {
    live = { all: '', box: h('div.msg'), text: null, raw: '', thought: null, steps: new Map(), drawn: 0 }
    keepEnd(() => log.append(live!.box))
  }
  return live
}
function drawText(force = false) {
  if (!live?.text || (!force && performance.now() - live.drawn < 70)) return
  live.drawn = performance.now()
  keepEnd(() => markdown(live!.text!, live!.raw))
}

const MODES = {
  ask: { name: 'Ask', hint: 'Ask Maia anything, or type /claude to hand over a coding job', wrap: (t: string) => t },
  theory: { name: 'Theory', hint: 'State your theory, and Maia will try to break it', wrap: (t: string) => `I propose a theory. Test it properly, tell me how likely it is to be true, and save it to the idea board.\n\n${t}` },
  project: { name: 'Project', hint: 'Describe a project you have in mind', wrap: (t: string) => `I have an idea for a new project. Shape it into a plan with me: goal, smallest useful version, risks and first three steps. Save it to the idea board.\n\n${t}` },
}
let mode: keyof typeof MODES = 'ask'
function drawModes() {
  $('.modes').replaceChildren(...Object.entries(MODES).map(([k, m]) => h('button', { type: 'button', role: 'radio', 'aria-checked': String(k === mode), onclick: () => { mode = k as any; drawModes(); mood(); input.focus() } }, m.name)))
}
async function send(text = input.value) {
  text = text.trim()
  if (!text) return
  const full = /^\/claude\b/i.test(text) ? text : MODES[mode].wrap(text)
  sound.hush()
  try { await call('send', { text: full }) } catch (e: any) { notice(e.message, 'warn'); return }
  if (input.value.trim() === text) { input.value = ''; grow() }
  if (mode !== 'ask') { mode = 'ask'; drawModes(); mood() }
}
function grow() { input.style.height = 'auto'; input.style.height = `${Math.min(180, input.scrollHeight)}px` }

let capTimer = 0
function say(text: string, hold = 0) {
  caption.textContent = text
  caption.classList.toggle('on', !!text && !S.view)
  clearTimeout(capTimer)
  if (hold) capTimer = window.setTimeout(() => caption.classList.remove('on'), hold)
}
sound.onLine = (t) => { say(t); mood() }
sound.onQuiet = () => { say('', 1); mood() }

// ---- microphone --------------------------------------------------------------------------------------
let micBusy = false
async function talk(on = !sound.listening) {
  if (micBusy || on === sound.listening) return
  micBusy = true
  try {
    if (on) {
      if (S.mood === 'offline' || S.mood === 'booting') return
      await call('stop')
      sound.hush()
      await sound.listen()
      mood()
    } else {
      const pcm = await sound.finish()
      mood()
      if (!pcm) { notice('That was too short to hear. Hold F2, or click the mic, while you talk.'); return }
      thinkingOfText = true
      $('#doing').textContent = 'Working out what you said'
      const text = await call('transcribe', { pcm })
      thinkingOfText = false
      if (text) { if (input.value.trim()) { input.value += ' ' + text; grow() } else await send(text) } else notice("I didn't catch any words.")
    }
  } catch (e: any) {
    notice(e.name === 'NotAllowedError' || e.name === 'NotFoundError' ? 'No microphone is available.' : e.message, 'warn')
  } finally { micBusy = thinkingOfText = false; mood() }
}


// ---- the open microphone: her name, and conversation ------------------------------------------------
async function hear() {
  if (ears === 'off') return sound.close()
  try { await sound.open((pcm, playing) => { window.maia.call('mic', { pcm, playing }) }) }
  catch { notice('No microphone is available, so Maia can\'t hear her name.', 'warn') }
  if ((ears as string) === 'off') sound.close() // it changed meanwhile
}
sound.onLost = () => { if (ears !== 'off') setTimeout(hear, 1500) }
async function converse(on = ears !== 'live') {
  if (on && (S.mood === 'offline' || S.mood === 'booting')) return
  if (on && sound.listening) await sound.finish()
  await go('live', { on })
}

// ---- approvals ------------------------------------------------------------------------------------------
function approval(card: any) {
  const answer = (a: string) => go('answer', { id: card.id, answer: a, text: (el.querySelector('textarea') as HTMLTextAreaElement)?.value ?? '' })
  let detail: HTMLElement
  if (card.editable) detail = h('textarea', { value: card.detail, rows: Math.min(8, card.detail.split('\n').length + 1), 'aria-label': 'Command', spellcheck: false })
  else {
    detail = h('pre')
    if (card.kind === 'change') for (const l of card.detail.split('\n')) detail.append(h(l[0] === '+' ? 'span.add' : l[0] === '-' ? 'span.del' : l[0] === '@' ? 'span.at' : 'span', {}, l + '\n'))
    else detail.textContent = card.detail
  }
  const el = h('div.panel.ask', { id: `ask-${card.id}`, role: 'alertdialog', 'aria-label': card.title }, h('h2', {}, card.title),
    card.danger && h('p.danger', {}, `Careful: this ${card.danger}.`), detail,
    h('div.buttons', {}, h('button.btn.warn', { onclick: () => answer('once') }, 'Approve'), card.always && h('button.btn', { onclick: () => answer('always') }, typeof card.always === 'string' ? card.always : 'Always allow'), h('button.btn', { onclick: () => answer('deny') }, 'Decline')))
  $('#approvals').append(el)
}

// ---- side panels --------------------------------------------------------------------------------------------
const drop = (what: string, id: string, name: string, verb = 'Delete') => h('button.x', { 'aria-label': `${verb} ${name}`, title: verb, onclick: async (e: Event) => { e.stopPropagation(); if (confirm(`${verb} “${name}”?`)) set(what, await go('remove', { what, id })) } }, '✕')
function set(what: string, items: any) { if (items) { (S as any)[what] = items; draw(what) } }
function draw(what: string) {
  if (what === 'tasks') {
    const order: any = { doing: 0, todo: 1, done: 2 }, list = [...S.tasks].sort((a, b) => order[a.status] - order[b.status] || (a.due || '9').localeCompare(b.due || '9'))
    const left = list.filter((t) => t.status !== 'done').length
    $('#tasks i').textContent = left ? `${left} open` : ''
    $('#tasks ul').replaceChildren(...(list.length ? list.map((t) => h(`li.${t.status}`, {}, h('button.tick', { 'aria-label': `Mark “${t.title}” ${t.status === 'done' ? 'to do' : 'done'}`, onclick: async () => set('tasks', await go('update', { what: 'tasks', id: t.id, fields: { status: t.status === 'done' ? 'todo' : 'done' } })) }),
      h('span', {}, h('b', {}, t.title), t.due && t.status !== 'done' && h(`small${new Date(t.due.length === 10 ? t.due + 'T23:59' : t.due) < new Date() ? '.late' : ''}`, {}, when(t.due))), drop('tasks', t.id, t.title))) : [h('li', { style: 'display:block' }, h('span.empty', {}, 'Nothing to do.'))]))
  }
  if (what === 'reminders') {
    $('#reminders').hidden = !S.reminders.length
    $('#reminders ul').replaceChildren(...S.reminders.slice(0, 4).map((r) => h('li', { style: 'grid-template-columns:1fr auto' }, h('span', {}, h('b', {}, r.text), h('small', {}, when(r.at))), drop('reminders', r.id, r.text))))
  }
  drawTabs()
  if ((VIEWS.some((v) => v.id === S.view && v.from === what) || (S.view === 'settings' && ['folders', 'commands', 'kinds'].includes(what))) && !S.open) drawView()
}
const VIEWS = [
  { id: '', name: 'Core', from: '' }, { id: 'artifacts', name: 'Artifacts', from: 'artifacts' }, { id: 'ideas', name: 'Ideas', from: 'ideas' },
  { id: 'chats', name: 'History', from: 'chats' }, { id: 'memory', name: 'Memory', from: 'memories' }, { id: 'settings', name: 'Settings', from: '' },
]
function drawTabs() {
  $('#tabs').replaceChildren(h('button.narrow', { 'aria-pressed': String(body.classList.contains('status')), onclick: () => { body.classList.toggle('status'); drawTabs() } }, 'Status'), ...VIEWS.map((v) => h('button', { 'aria-current': String(v.id === S.view), onclick: () => show(v.id) }, v.name, (v.id === 'artifacts' || v.id === 'ideas') && (S as any)[v.id].length > 0 && h('sup', {}, String((S as any)[v.id].length)))))
}
function show(view: string, open = '') {
  S.view = view
  S.open = open
  if (scene) scene.dim = !!view
  if (view) caption.classList.remove('on')
  drawTabs()
  drawView()
}

function top(title: string, ...buttons: (HTMLElement | false)[]) {
  return h('h2', {}, title, h('span', {}, ...buttons, h('button.btn', { onclick: () => (S.open ? show(S.view) : show('')) }, S.open ? 'Back' : 'Close')))
}
let drawing = 0
async function drawView() {
  const box = $('#view'), me = ++drawing
  box.hidden = !S.view
  if (!S.view) return box.replaceChildren()
  if (S.view === 'artifacts' && S.open) {
    const art = await go('artifact', { id: S.open })
    if (me !== drawing) return
    if (!art) return show('artifacts')
    const ext: any = { document: 'md', app: 'html', chart: 'json', diagram: 'mmd', image: 'svg', code: ({ python: 'py', javascript: 'js', typescript: 'ts', rust: 'rs', bash: 'sh' } as any)[art.language] ?? (art.language || 'txt') }
    const holder = h('div.art'), source = h('button.btn', { onclick: () => { const raw = source.textContent === 'Source'; source.textContent = raw ? 'View' : 'Source'; raw ? (holder.className = 'art', holder.replaceChildren(h('pre', {}, art.content))) : showArtifact(holder, art, ask) } }, 'Source')
    const ask = (problem: string) => { if (S.mood === 'idle') send(`The artifact “${art.title}” (${art.id}) has this problem: ${problem}. Fix it with edit_artifact.`) }
    box.replaceChildren(top(art.title, h('small.tag', {}, `${art.kind} v${art.version}`), art.kind !== 'code' && source,
      h('button.btn', { onclick: () => navigator.clipboard.writeText(art.content).then(() => notice('Copied.', '', 2000)) }, 'Copy'),
      h('button.btn', { onclick: async () => { const f = await window.maia.save(`${art.title.replace(/[^\w -]+/g, '').trim() || 'artifact'}.${ext[art.kind]}`, art.content); if (f) notice(`Saved to ${f}`) } }, 'Save')), holder)
    showArtifact(holder, art, ask)
  } else if (S.view === 'artifacts') {
    box.replaceChildren(top('Artifacts'), h('div.scroll.cards', {}, ...(S.artifacts.length ? S.artifacts.map((a) => h('div.card', { tabIndex: 0, role: 'button', onclick: () => show('artifacts', a.id), onkeydown: (e: KeyboardEvent) => e.key === 'Enter' && show('artifacts', a.id) }, h('b', {}, a.title), h('p', {}, `${a.kind[0].toUpperCase()}${a.kind.slice(1)}, version ${a.version}`), h('small', {}, when(a.updated)), drop('artifacts', a.id, a.title)))
      : [h('p.empty', {}, 'Nothing yet. Ask for a document, chart, diagram or small app and it appears here.')])))
  } else if (S.view === 'ideas' && S.open) {
    const i = S.ideas.find((x) => x.id === S.open)
    if (!i) return show('ideas')
    const notes = h('div.md')
    markdown(notes, i.notes || '*No notes yet.*')
    box.replaceChildren(top(i.title, h('button.btn.main', { onclick: () => { show(''); send(i.kind === 'theory' ? `Let's test my theory “${i.title}” (idea ${i.id}) further. Read it, find new evidence or run a simulation, then update it.` : `Let's move my project “${i.title}” (idea ${i.id}) forward. Read it, then add the next step as a task and tell me how to start.`) } }, i.kind === 'theory' ? 'Test it further' : 'Take the next step')),
      h('div.scroll', {}, h('p', {}, h(`span.tag.${i.kind}`, {}, i.kind), ' ', h(`span.tag.${i.status}`, {}, i.status), i.confidence != null && `  ${i.confidence}% likely`), h('p', {}, i.summary), notes))
  } else if (S.view === 'ideas') {
    box.replaceChildren(top('Theories and projects'), h('div.scroll.cards', {}, ...(S.ideas.length ? [...S.ideas].reverse().map((i) => h('div.card', { tabIndex: 0, role: 'button', onclick: () => show('ideas', i.id), onkeydown: (e: KeyboardEvent) => e.key === 'Enter' && show('ideas', i.id) }, h('b', {}, i.title), h(`span.tag.${i.kind}`, {}, i.kind), ' ', h(`span.tag.${i.status}`, {}, i.status), h('p', {}, i.summary),
      i.confidence != null && h('div.meter', { title: `${i.confidence}% likely` }, h('i', { style: `width:${i.confidence}%` })), drop('ideas', i.id, i.title))) : [h('p.empty', {}, 'Choose Theory or Project above the message box, then describe your idea.')])))
  } else if (S.view === 'chats') {
    box.replaceChildren(top('History'), h('div.scroll', {}, ...(S.chats.length ? S.chats.map((c) => h('div.rowitem', {}, h('button', { onclick: async () => { const v = await go('open_chat', { id: c.id }); if (v) { showChat(v); show('') } } }, c.title), h('small.tag', {}, c.id === S.chat ? 'open' : when(c.updated)), drop('chats', c.id, c.title))) : [h('p.empty', {}, 'No saved chats.')])))
  } else if (S.view === 'memory') {
    box.replaceChildren(top('What Maia remembers about you'), h('div.scroll', {}, ...(S.memories.length ? S.memories.map((m) => h('div.rowitem', {}, h('span', {}, m), drop('memories', m, m))) : [h('p.empty', {}, 'Nothing yet. Say “remember that…” and approve it.')])))
  } else {
    const s = S.settings
    const save = async (c: any) => { const r = await go('set', { changes: c }); if (r) S.settings = r; if ('place' in c) weather(); scene!.calm = S.settings.frames === 'calm'; drawView() }
    const toggle = (k: string) => h('button.switch', { role: 'switch', 'aria-checked': String(s[k]), 'aria-label': k, onclick: () => save({ [k]: !s[k] }) })
    const row = (name: string, note: string, el: HTMLElement) => h('div.setting', {}, h('div', {}, name, h('small', {}, note)), el)
    const pick = (k: string, from: Record<string, string>) => { const el = h('select', { 'aria-label': k, onchange: (e: any) => save({ [k]: e.target.value }) }, ...Object.entries(from).map(([v, t]) => h('option', { value: v }, t))) as HTMLSelectElement; el.value = s[k]; return el }
    const text = (k: string, hint: string) => h('input', { value: s[k], placeholder: hint, 'aria-label': k, onchange: (e: any) => save({ [k]: e.target.value.trim() }) })
    const allowed = (what: 'folders' | 'commands', verb: string) => S[what].map((x) => h('div.rowitem', {}, h('span', {}, `${verb} ${x}`), drop(what, x, x, 'Stop allowing')))
    box.replaceChildren(top('Settings'), h('div.scroll', {},
      row('Speak replies', S.canSpeak ? 'Read out on this computer' : 'The voice files are missing', toggle('voice')), row('Voice', 'Changing to or from a natural voice reloads the model', pick('voice_name', S.voices)),
      row('Speaking speed', s.voice_name.startsWith('qwen_') ? 'Natural voices set their own pace' : `${s.voice_speed}×`, h('input', { type: 'range', min: '0.7', max: '1.5', step: '0.01', value: String(s.voice_speed), 'aria-label': 'Speaking speed', onchange: (e: any) => save({ voice_speed: +e.target.value }) })),
      row('Voice volume', `${Math.round(s.voice_volume * 100)}%`, h('input', { type: 'range', min: '0', max: '1', step: '0.05', value: String(s.voice_volume), 'aria-label': 'Voice volume', oninput: (e: any) => sound.setVolume(+e.target.value), onchange: (e: any) => save({ voice_volume: +e.target.value }) })),
      row('Answer to “Maia”', 'Keeps the microphone open. What it hears stays on this computer, and is dropped unless you say her name first.', toggle('wake')),
      row('Think before answering', 'Slower, better at hard questions. Reloads the model.', toggle('thinking')),
      row('Project folder', 'Where files can be read freely, and changed when you approve', text('workspace', '')), row('Your town', 'For the weather panel', text('place', 'Not set')),
      row('Frame rate', 'Matching the screen is smoothest; saving power makes replies about 10% faster', pick('frames', { screen: 'Match the screen', calm: 'Save power' })),
      row('Graphics', 'Takes effect the next time you open Maia', pick('quality', { high: 'High', light: 'Light' })),
      row('Model', 'Changing it reloads, and she keeps the thread of the chat', pick('model', S.models)), row('Reload', S.model, h('button.btn', { style: 'justify-self:start', onclick: () => go('reload') }, 'Reload')),
      h('h3', {}, 'Accounts'), ...accounts(row),
      h('h3', {}, 'Always allowed'), ...allowed('folders', 'Read'), ...allowed('commands', 'Run'), ...S.kinds.map((k) => { const name = KINDS[k] ?? k; return h('div.rowitem', {}, h('span', {}, name), drop('kinds', k, name, 'Stop allowing')) }), !S.folders.length && !S.commands.length && !S.kinds.length && h('p.empty', {}, 'Nothing. What you answer “Always allow” to is listed here.')))
  }
}
// Kept outside the view, which is drawn again on every change.
const google = { id: '', secret: '', busy: '', turn: 0 }
const GOOGLE_SETUP = 'https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp,tasksmcp&clientType=desktop&isAgent=true'
function accounts(row: (name: string, note: string, el: HTMLElement) => HTMLElement) {
  const change = async (method: string, params: any) => {
    const turn = ++google.turn
    google.busy = params.name; drawView()
    const r = await go(method, params)
    if (turn === google.turn) google.busy = '' // not when you started over
    if (r) { S.accounts = r; if (params.name === 'google') google.id = google.secret = '' }
    if (S.view === 'settings') drawView()
  }
  const button = (name: string, text: string, method: string, params: () => any = () => ({})) => h('button.btn', { style: 'justify-self:start', disabled: google.busy === name && name !== 'google', 'aria-label': `${text} ${name}`, onclick: () => change(method, { name, ...params() }) }, google.busy !== name ? text : name === 'google' ? 'Open the page again' : 'One moment')
  const field = (k: 'id' | 'secret', hint: string) => h('input', { type: k === 'secret' ? 'password' : 'text', value: google[k], placeholder: hint, 'aria-label': `Google ${hint}`, autocomplete: 'off', spellcheck: false, oninput: (e: any) => { google[k] = e.target.value } })
  return [
    row('GitHub', S.accounts.github ? 'Connected. Maia tells you when others open something, and asks before changing anything.' : 'Issues, pull requests and project boards. Signs in as the gh command does.', S.accounts.github ? button('github', 'Disconnect', 'disconnect') : button('github', 'Connect', 'connect')),
    S.accounts.google ? row('Gmail and Calendar', 'Connected. Maia can read, and asks before saving a draft or an event. She can’t send mail.', button('google', 'Disconnect', 'disconnect'))
      : row('Gmail and Calendar', google.busy === 'google' ? 'Sign in on the page that opened in your browser' : 'First make your own Google client, then paste its ID and secret here', h('div.stack', {},
        h('button.btn', { style: 'justify-self:start', onclick: () => window.maia.open(GOOGLE_SETUP) }, 'Make a Google client'), field('id', 'client ID'), field('secret', 'client secret'), button('google', 'Connect', 'connect', () => ({ id: google.id, secret: google.secret })))),
  ]
}
async function weather() {
  const w = await call('weather').catch(() => null)
  $('#weather').hidden = !w
  if (!w) return
  $('#weather i').textContent = w.place.split(',')[0]
  $('#weather div').replaceChildren(h('div.wx', {}, h('b', {}, `${Math.round(w.now.temp)}°`), h('span', {}, `${w.now.sky}, feels like ${Math.round(w.now.feels)}°. ${Math.round(w.days[0].low)}° to ${Math.round(w.days[0].high)}°, ${w.days[0].rain ?? 0}% rain`)))
}
let playing = ''
function media(p: any) {
  const key = JSON.stringify(p)
  if (key === playing) return
  playing = key
  $('#media').hidden = !p?.title
  if (!p?.title) return
  $('#media b').textContent = p.title
  $('#media span').textContent = p.artist || p.player
  $('#media .buttons').replaceChildren(...[['previous', 'Back'], ['toggle', p.status === 'Playing' ? 'Pause' : 'Play'], ['next', 'Next']].map(([a, t]) => h('button.btn', { onclick: async () => media(await go('media', { action: a })) }, t)))
}

// ---- what the core tells us -------------------------------------------------------------------------------------
function showModel(name: string) {
  S.model = name
  $('#model').textContent = `${name.replace(/(-UD)?-I?Q\d.*$/, '')}, on this computer`
}
const on: Record<string, (d: any) => void> = {
  state(d) {
    S.mood = d.state
    S.note = d.note
    if (d.state !== 'booting') body.classList.add('up')
    if (d.state === 'offline') { notice(`Maia is offline. ${d.note}\nUse Reload in Settings to start again.`, 'warn', 0); live = null }
    mood()
  },
  telemetry(d) { telemetry(d); media(d.playing) },
  sent(d) { live = null; $('.intro')?.remove(); if (!d.again) log.append(h('div.msg.user', {}, d.text)); else log.lastElementChild?.classList.contains('user') || log.lastElementChild?.remove(); log.scrollTop = log.scrollHeight },
  taken_back() { live = null; while (log.lastElementChild) { const mine = log.lastElementChild.classList.contains('user'); log.lastElementChild.remove(); if (mine) break } },
  thought(d) {
    const l = reply()
    if (!l.thought) { l.thought = h('details.step.thought', {}, h('summary', {}, 'Thinking'), h('pre')); l.box.append(l.thought) }
    keepEnd(() => $('pre', l.thought!).append(d.text))
  },
  text(d) {
    const l = reply()
    if (!l.text) { l.text = h('div.md'); l.raw = ''; l.all += '\n\n'; l.box.append(l.text) }
    l.raw += d.text
    l.all += d.text
    drawText()
    if (!S.settings.voice) say(l.raw.replace(/[*_`#]/g, '').split(/(?<=[.!?])\s+/).slice(-2).join(' ').slice(-170), 5000)
  },
  writing(d) {
    thinkingOfText = true
    $('#doing').textContent = `${DOING[d.name] ?? d.name}, ${d.size.toLocaleString()} characters`
    if (d.name === 'create_artifact' || d.name === 'write_file') say(d.tail.replace(/\\n|\\t|\\"/g, ' ').replace(/\s+/g, ' ').slice(-110), 1500)
  },
  tool(d) {
    thinkingOfText = false
    drawText(true)
    const l = reply()
    let args = d.args
    try { args = JSON.stringify(JSON.parse(d.args), null, 1).replace(/\\n/g, '\n') } catch {}
    const el = step(DOING[d.name] ?? d.name, args, '.run')
    l.steps.set(d.id, el)
    l.text = null
    keepEnd(() => l.box.append(el))
  },
  tool_done(d) {
    const el = live?.steps.get(d.id)
    if (!el) return
    el.classList.remove('run')
    el.classList.toggle('bad', !d.ok)
    $('summary', el).textContent = d.summary
    $('pre', el).textContent = d.output
  },
  turn_done(d) {
    thinkingOfText = false
    drawText(true)
    if (d.error) keepEnd(() => reply().box.append(h('p.fail', {}, `That failed: ${d.error}`)))
    else if (live && d.tps) keepEnd(() => live!.box.append(h('div.stats', {}, `${d.seconds} s, ${d.tokens} tokens at ${d.tps}/s`)))
    if (live) { const { box, all } = live; reading = box; keepEnd(() => readable(box, all)) }
    live = null
  },
  model(d) { showModel(d.name); if (S.view === 'settings') drawView() },
  audio(d) { sound.play(d.pcm, d.rate, d.parts, d.pause, d.seconds) },
  hush() { sound.hush(); mood() },
  approval, approval_done(d) { document.getElementById(`ask-${d.id}`)?.remove() },
  changed(d) {
    set(d.what, d.items)
    if (d.what === 'chats') S.chat = d.id
    if (d.what === 'artifacts' && d.id) { live?.box.append(h('div.step', {}, h('button', { onclick: () => show('artifacts', d.id) }, `Open “${d.items.find((x: any) => x.id === d.id)?.title ?? 'artifact'}”`))); show('artifacts', d.id) }
  },
  reminder(d) { notice(`${d.late ? 'Missed: ' : ''}${d.text}`, 'ring', 0) },
  notice(d) { notice(d.text, d.level) },
  talk() { talk() },
  listen(d) {
    if (d.mode === 'live') sound.chime(true)
    else if (ears === 'live') sound.chime(false)
    ears = d.mode
    body.classList.toggle('live', ears === 'live')
    $('#live').setAttribute('aria-pressed', String(ears === 'live'))
    hear()
    mood()
  },
  duck(d) { sound.duck(d.on) },
  hearing(d) { say(d.text, 4000) },
}
window.maia.on((e, d) => on[e]?.(d))

// ---- input ----------------------------------------------------------------------------------------------------------
const halt = () => { sound.hush(); go('stop') }
$('#composer').addEventListener('submit', (e) => { e.preventDefault(); if (body.classList.contains('busy') && !input.value.trim()) halt(); else send() })
input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send() } })
input.addEventListener('input', () => { grow(); if (sound.speaking) quiet() })
$('#mic').addEventListener('click', () => talk())
$('#live').addEventListener('click', () => converse())
$('#fresh').addEventListener('click', async () => { const v = await go('new_chat'); if (v) showChat(v); input.focus() })
$('#again').addEventListener('click', () => go('regenerate'))
$('#tasks form').addEventListener('submit', async (e) => { e.preventDefault(); const i = $<HTMLInputElement>('#tasks input'); if (i.value.trim()) { set('tasks', await go('add_task', { title: i.value.trim() })); i.value = '' } })
addEventListener('keydown', (e) => {
  if (e.key === 'F2' && !e.repeat) talk(true)
  if (e.key === 'F3' && !e.repeat) { e.preventDefault(); if (sound.speaking) quiet(); else if (last.box) read(last.box, last.text) }
  if (e.key === 'F4' && !e.repeat) converse()
  if (e.key === 'Escape') { if (body.classList.contains('busy')) halt(); else if (sound.listening) sound.finish().then(mood); else if (ears === 'live') converse(false); else if (S.view) S.open ? show(S.view) : show('') }
  if (e.ctrlKey && /^[1-6]$/.test(e.key)) { e.preventDefault(); show(VIEWS[+e.key - 1].id) }
  if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test((e.target as Element).tagName)) { e.preventDefault(); input.focus() }
})
addEventListener('keyup', async (e) => { if (e.key === 'F2') { while (micBusy) await new Promise((r) => setTimeout(r, 30)); talk(false) } })
document.addEventListener('click', (e) => { const a = (e.target as Element).closest?.('a'); if (a) { e.preventDefault(); if (/^https?:/.test(a.href)) window.maia.open(a.href) } })

function clock() { const d = new Date(); $('#time').textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }); $('#date').textContent = d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) }
clock()
setInterval(clock, 1000)
setInterval(weather, 20 * 60_000)

// ---- start --------------------------------------------------------------------------------------------------------------
async function start() {
  const d = await call('hello')
  Object.assign(S, { accounts: d.accounts, settings: d.settings, voices: d.voices, models: d.models, canSpeak: d.can_speak, workspace: d.workspace, model: d.model, tasks: d.tasks, reminders: d.reminders, ideas: d.ideas, artifacts: d.artifacts, chats: d.chats, memories: d.memories, folders: d.folders, kinds: d.kinds, commands: d.commands })
  scene = new Scene($('#scene') as HTMLCanvasElement, $('#stage'), S.settings.quality === 'high')
  scene.calm = S.settings.frames === 'calm'
  scene.onFrame.push((dt) => {
    const { wave, level } = sound.read(ears === 'live')
    scene!.level = level
    drawDials(dt)
    if (S.shown === 'listening') drawWave($('#wave') as HTMLCanvasElement, wave)
  })
  sound.setVolume(S.settings.voice_volume)
  showModel(d.model)
  drawModes()
  showChat(d.chat)
  for (const w of ['tasks', 'reminders']) draw(w)
  d.waiting.forEach(approval)
  on.state({ state: d.state, note: d.note })
  if (d.listen !== ears) on.listen({ mode: d.listen })
  weather()
  window.jarvis = { S, scene, show, sound, on }
}
start().catch((e) => notice(`Maia could not start: ${e.message}`, 'warn', 0))
