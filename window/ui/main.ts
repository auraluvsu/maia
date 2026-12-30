import { Scene, type Mood } from './scene'
import { Sound } from './audio'
import { $, h, markdown, when } from './dom'
import { drawDials, drawWave, telemetry } from './hud'
import { showArtifact } from './artifact'
import { Commands, type Command } from './commands'

declare global { interface Window { maia: { call(m: string, p?: any): Promise<{ result?: any; error?: string }>; open(u: string): void; save(n: string, t: string): Promise<string | false>; quit(): void; on(f: (e: string, d: any) => void): void }; jarvis: any } }

// ---- talking to the core -----------------------------------------------------------------
async function call(method: string, params: any = {}) {
  const r = await window.maia.call(method, params)
  if (r.error) throw new Error(r.error)
  return r.result
}
const go = (method: string, params: any = {}) => call(method, params).catch((e) => { notice(e.message, 'warn'); return undefined })

type Learned = { id: string; fact: string; replaces: string; state: 'waiting' | 'saved' | 'declined' | 'undone'; updated: string }
const S = {
  mood: 'booting' as Mood, shown: 'booting' as Mood, note: '', settings: {} as any, voices: {} as Record<string, string>, models: {} as Record<string, string>, view: '', open: '', ownSystem: '', chat: null as string | null, workspace: '', model: '', canSpeak: false, focus: { on: false, forced: false, held: 0 },
  tasks: [] as any[], reminders: [] as any[], ideas: [] as any[], artifacts: [] as any[], chats: [] as any[], memories: [] as string[], pinned: [] as string[], learned: [] as Learned[], folders: [] as string[], commands: [] as string[], kinds: [] as string[], accounts: { github: false, google: false },
}
const body = document.body
const input = $<HTMLTextAreaElement>('#input'), log = $('#log'), caption = $('#caption')
const sound = new Sound()
let scene: Scene | null = null

function notice(text: string, kind = '', stay = 7000, ...actions: [string, () => void][]) {
  const el = h(`div.notice${kind ? '.' + kind : ''}`, {}, h('span', {}, text), ...actions.map(([name, run]) => h('button.btn', { onclick: () => { el.remove(); run() } }, name)), h('button', { onclick: () => el.remove(), 'aria-label': 'Dismiss' }, '✕'))
  $('#notices').append(el)
  if (stay) setTimeout(() => el.remove(), stay)
}

// ---- mood --------------------------------------------------------------------------------------
const WORDS: Record<Mood, string> = { booting: 'Starting', idle: 'Ready', listening: 'Listening', thinking: 'Thinking', working: 'Working', speaking: 'Speaking', offline: 'Offline' }
const DOING: Record<string, string> = {
  web_search: 'Searching the web', read_page: 'Reading a page', get_weather: 'Checking the weather', run_code: 'Running code', open_app: 'Opening an app', open_link: 'Opening a link',
  list_windows: 'Looking at your windows', focus_window: 'Switching window', media: 'Media', volume: 'Volume', system_status: 'Checking the system', look_at_screen: 'Looking at your screen',
  add_task: 'Adding a task', list_tasks: 'Reading your tasks', update_task: 'Updating a task', set_reminder: 'Setting a reminder', watch_branch: 'Watching a branch', watch_window: 'Watching a window', reminders: 'Reminders', save_idea: 'Saving an idea', list_ideas: 'Reading the idea board',
  update_idea: 'Updating an idea', create_artifact: 'Making an artifact', edit_artifact: 'Changing an artifact', list_artifacts: 'Reading artifacts', remember: 'Remembering', read_file: 'Reading a file',
  get_time: 'Checking the time', more_tools: 'Getting more tools', run_command: 'Running a command', write_file: 'Writing a file', edit_file: 'Editing a file',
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
  written = ''
  suggested = []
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
    if (m.text.trim()) written = m.text.trim()
    log.append(box)
  }
  log.scrollTop = log.scrollHeight
}
let written = '' // the last reply, for /copy
let last = { box: null as HTMLElement | null, text: '' }, reading: HTMLElement | null = null
const VOICE_OFF = 'The voice is off. Turn it on with /voice on, or in Settings.'
/** Show whether the voice is on. While it is off, its buttons are red and do nothing. */
function showVoice() {
  const off = !S.settings.voice_on
  body.classList.toggle('voiceless', off)
  for (const [id, title] of [['#mic', 'Talk: click, or hold F2'], ['#live', 'Conversation: talk back and forth (F4)']]) {
    const b = $<HTMLButtonElement>(id)
    b.disabled = off
    b.title = off ? VOICE_OFF : title
  }
  if (off && sound.listening) sound.finish().then(mood)
}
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
    $('.intro')?.remove() // she may speak first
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
  ask: { name: 'Ask', hint: 'Ask Maia anything, or type / for commands', wrap: (t: string) => t },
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
  const did = commands.take(text)
  if (did === 'keep') return
  if (did === 'done') { if (input.value.trim() === text) { input.value = ''; grow() } return }
  const full = /^\/claude\b/i.test(text) ? text : MODES[mode].wrap(text)
  sound.hush()
  try { await call('send', { text: full }) } catch (e: any) { notice(e.message, 'warn'); return }
  if (input.value.trim() === text) { input.value = ''; grow() }
  if (mode !== 'ask') { mode = 'ask'; drawModes(); mood() }
}
function grow() { input.style.height = 'auto'; input.style.height = `${Math.min(180, input.scrollHeight)}px`; commands.draw() }

// ---- the / commands -----------------------------------------------------------------------------------
const THINKING = { off: 'Answer at once', on: 'Slower, better at hard questions', auto: 'As the model prefers' } as Record<string, string>
const TOOLS = { all: 'Look things up and, when you approve, change them', read: 'Only look things up', off: 'No tools' } as Record<string, string>
const VOICE = { on: 'Talk and be read to. A natural voice on the graphics card reloads the model', off: 'Frees the memory of the speech models. You can still type' } as Record<string, string>
const APPROVE = { on: 'Events, mail drafts, project files and GitHub go ahead without a click. Commands, merging and unknown addresses still ask', off: 'Ask before every change' } as Record<string, string>
const FOCUS = { on: 'From now on, until you change it', auto: 'After 30 minutes in your work apps', off: 'Tell me everything at once' } as Record<string, string>
const now = (is: boolean, text = '') => (is ? ['In use', text].filter(Boolean).join('. ') : text)
const choices = (k: string, from: Record<string, string>) => () => Object.entries(from).map(([value, does]) => ({ value, does: now(S.settings[k] === value, does) }))
const LIST: Command[] = [
  { name: 'help', does: 'Print this list in the chat', run: help },
  { name: 'clear', also: ['new'], does: 'Start a new chat (the last one stays saved)', key: 'Ctrl+L', run: newChat },
  { name: 'chats', also: ['sessions', 'history'], does: 'Browse saved chats', run: () => show('chats') },
  { name: 'resume', args: '<chat>', does: 'Bring back a saved chat', needs: 'There are no saved chats.', anywhere: true, run: resume,
    values: () => S.chats.map((c) => ({ value: c.title, does: now(c.id === S.chat, when(c.updated)), id: c.id })) },
  { name: 'stop', does: 'Stop the reply that is generating', key: 'Ctrl+Q', run: () => { halt() } },
  { name: 'regen', does: 'Replace the last reply with a new one', run: async () => { if ((await go('regenerate')) === false) notice('There is no reply to replace.') } },
  { name: 'copy', does: 'Copy the last reply as Markdown', key: 'Ctrl+Y', run: copyLast },
  { name: 'briefing', does: 'What matters today: calendar, mail, GitHub, tasks and weather', run: briefing },
  { name: 'focus', args: '[on|auto|off]', does: 'Hold back what can wait while you work', needs: 'There is nothing to choose from.', run: focus,
    values: () => Object.entries(FOCUS).map(([value, does]) => ({ value, does: now(value === (S.focus.forced ? 'on' : S.settings.focus), does) })) },
  { name: 'reload', does: 'Restart the model, keeping the chat', run: () => { go('reload') } },
  { name: 'system', args: '[text]', does: 'Show or replace the system prompt', run: (t) => { t ? saved({ system: t }, 'Your system prompt is changed.') : editSystem() } },
  { name: 'reasoning', args: '[auto|on|off]', does: 'Whether the model thinks first', needs: 'There is nothing to choose from.', values: choices('reasoning', THINKING), run: (v) => choose('reasoning', v, THINKING) },
  { name: 'model', args: '[name|path]', does: 'Switch to another model', needs: 'There is nothing to choose from.', anywhere: true, run: useModel,
    values: () => Object.entries(S.models).map(([id, label]) => ({ value: id || 'default', does: now(id === S.settings.model, id && label.startsWith(`${id}, `) ? label.slice(id.length + 2) : label), id })) },
  { name: 'tools', args: '[all|read|off]', does: 'What the model may do', needs: 'There is nothing to choose from.', values: choices('tools', TOOLS), run: (v) => choose('tools', v, TOOLS) },
  { name: 'voice', args: '[on|off]', does: 'Turn the voice on, or off to free memory', run: voice,
    values: () => Object.entries(VOICE).map(([value, does]) => ({ value, does: now(S.settings.voice_on === (value === 'on'), does) })) },
  { name: 'auto', args: '[on|off]', does: 'Let Maia make changes without asking each time', run: autoMode,
    values: () => Object.entries(APPROVE).map(([value, does]) => ({ value, does: now((S.settings.approve === 'auto') === (value === 'on'), does) })) },
  { name: 'permissions', args: '[revoke <n>]', does: 'See or take back what is always allowed', run: permissions,
    values: () => allowed().map((a, i) => ({ value: `revoke ${i + 1}`, does: a.text, fill: true })) },
  { name: 'settings', also: ['config'], does: 'See and change the settings', run: () => show('settings') },
  { name: 'memories', does: 'What Maia remembers about you', run: () => show('memory') },
  { name: 'about', does: 'Write what Maia should always know about you', run: editAbout },
  { name: 'forget', args: '<number>', does: 'Forget a remembered fact', needs: 'Nothing is remembered yet.', run: forget,
    values: () => S.memories.map((m, i) => ({ value: String(i + 1), does: m, fill: true })) },
  { name: 'accept', args: '<numbers|all>', does: 'Save facts suggested from this chat', run: accept,
    values: () => (suggested.length ? [{ value: 'all', does: 'Save every one' }, ...suggested.map((f, i) => ({ value: String(i + 1), does: f }))] : []) },
  { name: 'quit', also: ['exit'], does: 'Quit Maia', key: 'Ctrl+C twice', run: () => window.maia.quit() },
  // The core does these (claude.py). "discard" can't be undone, so it is only typed out.
  { name: 'claude', args: 'PROJECT what to do', does: 'Hand a coding job to Claude', values: () => [
    { value: 'status', does: 'See how the jobs are going' }, { value: 'diff', does: 'See what Claude changed' },
    { value: 'accept', does: 'Put the changes in your project, after you approve them' }, { value: 'stop', does: 'Stop the job, and keep what it did so far' },
    { value: 'discard', does: 'Delete the work Claude did', fill: true }] },
]
const commands = new Commands(input, $('#commands'), LIST, (text) => notice(text, 'warn'), () => send())

function help() {
  $('.intro')?.remove()
  // A note: only on the screen, not part of the chat.
  log.append(h('div.msg.note', {}, ...LIST.map((c) => h('button', { onclick: () => { input.value = `/${c.name}${c.args ? ' ' : ''}`; grow(); input.focus() } },
    h('b', {}, [c.name, ...(c.also ?? [])].map((n) => `/${n}`).join(', '), c.args && h('i', {}, ` ${c.args}`)), h('span', {}, c.does, c.key && ` (${c.key})`)))))
  log.scrollTop = log.scrollHeight
}
async function briefing() {
  notice('Putting your briefing together…', '', 4000)
  if ((await go('briefing')) === false) notice('There is nothing to brief you on. Connect an account or set your town in Settings.')
}
async function newChat() { const v = await go('new_chat'); if (v) { showChat(v); show('') } input.focus() }
async function openChat(id: string) { const v = await go('open_chat', { id }); if (v) { showChat(v); show('') } }
function resume(title: string, id?: string) {
  const wanted = title.toLowerCase()
  const chat = S.chats.find((c) => c.id === (id ?? title)) ?? S.chats.find((c) => c.title.toLowerCase() === wanted) ?? S.chats.find((c) => c.title.toLowerCase().includes(wanted))
  if (!chat) { notice(`No saved chat is called “${title}”.`, 'warn'); return false }
  openChat(chat.id)
}
function copyLast() { written ? navigator.clipboard.writeText(written).then(() => notice('Copied the last reply.', '', 2000), () => notice('That could not be copied.', 'warn')) : notice('There is no reply to copy yet.') }

/** Change settings, here and in the core. */
async function save(changes: any) {
  const r = await go('set', { changes })
  if (!r) return false
  S.settings = r
  showVoice()
  body.classList.toggle('auto', r.approve === 'auto')
  if (r.model) S.models[r.model] ??= r.model // a file, given by its path
  if ('place' in changes) weather()
  scene!.calm = r.frames === 'calm'
  if (S.view === 'settings') drawView()
  return true
}
function autoMode(v: string) {
  v = v.toLowerCase() || (S.settings.approve === 'auto' ? 'off' : 'on')
  if (!(v in APPROVE)) { notice('/auto can be on or off.', 'warn'); return false }
  saved({ approve: v === 'on' ? 'auto' : 'ask' }, `Auto mode ${v}. ${APPROVE[v]}.`)
}
async function focus(v: string) {
  v = v.toLowerCase()
  if (!(v in FOCUS)) { notice('/focus can be on, auto or off.', 'warn'); return }
  const r = await go('focus', { mode: v })
  if (!r) return
  if (v !== 'on') S.settings.focus = v
  showFocus(r)
  if (S.view === 'settings') drawView()
  notice(`Focus: ${v}. ${FOCUS[v]}.`, '', 4000)
}
function showFocus(f: typeof S.focus) {
  S.focus = f
  const el = $('#focus')
  el.hidden = !f.on && !f.held
  el.textContent = `${f.on ? 'Focus' : 'Waiting'}${f.held ? `, ${f.held} held` : ''}`
  el.title = f.held ? 'Show what is held now' : 'What can wait is held back. /focus changes it'
}
function voice(v: string) {
  v = v.toLowerCase() || (S.settings.voice_on ? 'off' : 'on')
  if (!(v in VOICE)) { notice('/voice can be on or off.', 'warn'); return false }
  saved({ voice_on: v === 'on' }, `Voice ${v}. ${VOICE[v]}.`)
}
async function saved(changes: any, text: string) { const ok = await save(changes); if (ok) notice(text, '', 4000); return ok }
function choose(k: string, v: string, from: Record<string, string>) {
  v = v.toLowerCase()
  if (!(v in from)) { notice(`/${k} can be ${Object.keys(from).join(', ')}.`, 'warn'); return false }
  saved({ [k]: v }, `${k === 'tools' ? 'Tools' : 'Thinking first'}: ${v}. ${from[v]}.`)
}
function useModel(name: string, id?: string) {
  const wanted = name.toLowerCase()
  const model = id ?? (wanted === 'default' ? '' : Object.keys(S.models).find((m) => m.toLowerCase() === wanted) ?? name)
  if (model === S.settings.model) { notice('That model is already in use.'); return }
  saved({ model }, `Switching to ${model || 'the model in your config file'}.`)
}

type Allowed = { what: 'folders' | 'commands' | 'kinds'; id: string; text: string }
const allowed = (): Allowed[] => [
  ...S.folders.map((id) => ({ what: 'folders' as const, id, text: `Read ${id}` })), ...S.commands.map((id) => ({ what: 'commands' as const, id, text: `Run ${id}` })),
  ...S.kinds.map((id) => ({ what: 'kinds' as const, id, text: KINDS[id] ?? id }))]
function permissions(arg: string) {
  if (!arg) {
    const draw = () => {
      const all = allowed()
      popup('Always allowed', h('div.scroll', {}, ...(all.length ? all.map((a, i) => h('div.rowitem', {}, h('span', {}, `${i + 1}. ${a.text}`), h('button.btn', { 'aria-label': `Revoke ${a.text}`, onclick: async () => { await take(a); draw() } }, 'Revoke')))
        : [h('p.empty', {}, 'Nothing. What you answer “Always allow” to is listed here.')])))
    }
    return draw()
  }
  const n = /^revoke\s+(\d+)$/i.exec(arg)?.[1], one = n && allowed()[+n - 1]
  if (!one) { notice(n ? `There is no number ${n} in /permissions.` : 'Use /permissions, or /permissions revoke and a number.', 'warn'); return false }
  take(one).then((ok) => ok && notice(`No longer always allowed: ${one.text}`))
}
async function take(a: Allowed) { const items = await go('remove', { what: a.what, id: a.id }); set(a.what, items); return !!items }

function forget(arg: string) {
  const fact = /^\d+$/.test(arg) && S.memories[+arg - 1]
  if (!fact) { notice(`There is no fact number ${arg}. /memories lists them.`, 'warn'); return false }
  go('remove', { what: 'memories', id: fact }).then((items) => { if (items) { set('memories', items); notice(`Forgotten: ${fact}`) } })
}
let suggested: string[] = []
async function keep(facts: string[]) {
  const items = await go('accept', { facts })
  if (!items) return
  set('memories', items)
  suggested = suggested.filter((f) => !facts.includes(f))
  notice(`Remembered ${facts.length === 1 ? facts[0] : `${facts.length} facts`}`)
}
function accept(arg: string) {
  if (!arg) { suggest(); return }
  if (!suggested.length) { notice('Nothing is suggested yet. /accept on its own reads this chat for facts.', 'warn'); return false }
  const words = arg.toLowerCase().split(/[\s,]+/).filter(Boolean)
  const facts = words[0] === 'all' && words.length === 1 ? [...suggested] : [...new Set(words)].map((w) => (/^\d+$/.test(w) ? suggested[+w - 1] : undefined))
  if (facts.some((f) => !f)) { notice(`Use numbers from 1 to ${suggested.length}, or all.`, 'warn'); return false }
  keep(facts as string[])
}
async function suggest() {
  const chat = S.chat
  if (!suggested.length) {
    const box = popup('Worth remembering?', h('p.empty', {}, 'Reading this chat for lasting facts about you…'))
    const facts = await go('suggest')
    if (chat === S.chat && facts) suggested = facts
    if (!box.isConnected) return // closed meanwhile
    if (!facts) return closePopup()
  }
  if (!suggested.length) { popup('Worth remembering?', h('p.empty', {}, 'Nothing new in this chat.')); return }
  const rows = suggested.map((f, i) => ({ f, box: h('input', { type: 'checkbox', checked: true }) as HTMLInputElement, i }))
  popup('Worth remembering?', h('div.scroll', {}, ...rows.map((r) => h('label.rowitem', {}, r.box, h('span', {}, `${r.i + 1}. ${r.f}`)))),
    h('button.btn.main', { onclick: () => { const facts = rows.filter((r) => r.box.checked).map((r) => r.f); closePopup(); if (facts.length) keep(facts) } }, 'Remember these'))
}

// ---- small windows inside the app -----------------------------------------------------------------------
let unsaved = () => false
/** Open one, in place of any that is open. Returns its content. */
function popup(title: string, content: HTMLElement, ...buttons: HTMLElement[]) {
  unsaved = () => false
  body.classList.remove('status') // in a narrow window it would cover this
  drawTabs()
  $('#popup').replaceChildren(h('h2', {}, title), content, h('div.buttons', {}, ...buttons, h('button.btn', { onclick: () => closePopup(true) }, 'Close')))
  $('#popup').setAttribute('aria-label', title)
  $('#popup').hidden = false
  ;($('#popup textarea') ?? $('#popup .btn')).focus()
  return content
}
function closePopup(ask = false) {
  if (ask && unsaved() && !confirm('Close without saving what you wrote?')) return
  unsaved = () => false
  $('#popup').hidden = true
  $('#popup').replaceChildren()
  input.focus()
}
function edit(title: string, note: string, text: string, hint: string, done: (text: string) => Promise<boolean>, ...more: HTMLElement[]) {
  const box = h('textarea', { value: text, placeholder: hint, 'aria-label': title }) as HTMLTextAreaElement
  const finish = async () => { if (await done(box.value.trim())) closePopup() }
  box.addEventListener('keydown', (e) => { if (e.ctrlKey && (e.key === 's' || e.key === 'Enter')) { e.preventDefault(); finish() } })
  popup(title, h('div.edit', {}, h('p.empty', {}, note), box), h('button.btn.main', { title: 'Ctrl+S', onclick: finish }, 'Save'), ...more)
  unsaved = () => box.value !== text
  box.setSelectionRange(text.length, text.length)
}
function editSystem() {
  const mine = S.settings.system
  edit('System prompt', `Added to Maia's own instructions. ${mine || !S.ownSystem ? 'Leave it empty to add nothing' + (S.ownSystem ? ' but what is in your config file.' : '.') : 'This is the one in your config file.'}`, mine || S.ownSystem, 'For example: Answer in British English.',
    (t) => saved({ system: t === S.ownSystem ? '' : t }, 'Your system prompt is changed.'))
}
async function editAbout() {
  const text = await go('about')
  if (text === undefined) return
  edit('About you', 'What Maia should always know about you, in your own words. Markdown is fine.', text, 'My name, what I work on, how I like my answers…',
    async (t) => { const ok = (await go('about', { text: t })) !== undefined; if (ok) notice('Saved. Maia knows it from now on.', '', 4000); return ok })
}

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
  if (on && !S.settings.voice_on) { notice(VOICE_OFF, 'warn'); return }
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
  if (on && !S.settings.voice_on) { notice(VOICE_OFF, 'warn'); return }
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
  if ((VIEWS.some((v) => v.id === S.view && v.from === what) || (S.view === 'settings' && ['folders', 'commands', 'kinds'].includes(what)) || (S.view === 'memory' && ['pinned', 'learned'].includes(what))) && !S.open) drawView()
}
const VIEWS = [
  { id: '', name: 'Core', from: '' }, { id: 'artifacts', name: 'Artifacts', from: 'artifacts' }, { id: 'ideas', name: 'Ideas', from: 'ideas' },
  { id: 'chats', name: 'History', from: 'chats' }, { id: 'memory', name: 'Memory', from: 'memories' }, { id: 'settings', name: 'Settings', from: '' },
]
/** The small number on a tab: how many there are or, for memories, how many wait for an answer. */
const badge = (view: string): number => (view === 'memory' ? S.learned.filter((r) => r.state === 'waiting').length : view === 'artifacts' || view === 'ideas' ? S[view].length : 0)
function drawTabs() {
  $('#tabs').replaceChildren(h('button.narrow', { 'aria-pressed': String(body.classList.contains('status')), onclick: () => { body.classList.toggle('status'); drawTabs() } }, 'Status'), ...VIEWS.map((v) => h('button', { 'aria-current': String(v.id === S.view), onclick: () => show(v.id) }, v.name, badge(v.id) > 0 && h('sup', {}, String(badge(v.id))))))
}
function show(view: string, open = '') {
  S.view = view
  S.open = open
  if (scene) scene.dim = !!view
  if (view) { caption.classList.remove('on'); body.classList.remove('status') }
  drawTabs()
  drawView()
  if (view === 'chats') chatRow(0)
}

// History by keyboard: the arrows move, Enter opens, d twice deletes.
const chatRows = () => [...document.querySelectorAll<HTMLElement>('#view .rowitem > button:first-child')]
function chatRow(i: number) { const rows = chatRows(); rows[Math.max(0, Math.min(i, rows.length - 1))]?.focus() }
$('#view').addEventListener('keydown', async (e) => {
  if (S.view !== 'chats' || e.ctrlKey || e.altKey || e.metaKey) return
  const i = chatRows().indexOf(document.activeElement as HTMLElement), sure = $('#view .sure')
  sure?.classList.remove('sure')
  if (i < 0) return
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); chatRow(i + (e.key === 'ArrowDown' ? 1 : -1)) }
  if (e.key !== 'd' || e.repeat) return
  const row = chatRows()[i].parentElement!
  if (sure !== row) { row.classList.add('sure'); return }
  const items = await go('remove', { what: 'chats', id: S.chats[i].id })
  if (items && S.view === 'chats') { set('chats', items); chatRow(i) }
})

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
    const linked = S.ideas.filter((x) => (i.links ?? []).includes(x.id))
    const notes = h('div.md')
    markdown(notes, i.notes || '*No notes yet.*')
    box.replaceChildren(top(i.title, h('button.btn.main', { onclick: () => { show(''); send(i.kind === 'theory' ? `Let's test my theory “${i.title}” (idea ${i.id}) further. Read it, find new evidence or run a simulation, then update it.` : `Let's move my project “${i.title}” (idea ${i.id}) forward. Read it, then add the next step as a task and tell me how to start.`) } }, i.kind === 'theory' ? 'Test it further' : 'Take the next step')),
      h('div.scroll', {}, h('p', {}, h(`span.tag.${i.kind}`, {}, i.kind), ' ', h(`span.tag.${i.status}`, {}, i.status), i.confidence != null && `  ${i.confidence}% likely`), h('p', {}, i.summary),
        linked.length > 0 && h('p.near', {}, h('span', {}, 'Linked with'), ...linked.map((x) => h('button', { onclick: () => show('ideas', x.id) }, x.title))), notes))
  } else if (S.view === 'ideas') {
    box.replaceChildren(top('Theories and projects'), h('div.scroll.cards', {}, ...(S.ideas.length ? [...S.ideas].reverse().map((i) => h('div.card', { tabIndex: 0, role: 'button', onclick: () => show('ideas', i.id), onkeydown: (e: KeyboardEvent) => e.key === 'Enter' && show('ideas', i.id) }, h('b', {}, i.title), h(`span.tag.${i.kind}`, {}, i.kind), ' ', h(`span.tag.${i.status}`, {}, i.status), h('p', {}, i.summary),
      i.confidence != null && h('div.meter', { title: `${i.confidence}% likely` }, h('i', { style: `width:${i.confidence}%` })), drop('ideas', i.id, i.title))) : [h('p.empty', {}, 'Choose Theory or Project above the message box, then describe your idea.')])))
  } else if (S.view === 'chats') {
    box.replaceChildren(top('History', S.chats.length > 0 && h('small', {}, 'Enter opens, d twice deletes')), h('div.scroll', {}, ...(S.chats.length ? S.chats.map((c) => h('div.rowitem', {}, h('button', { onclick: () => openChat(c.id) }, c.title), h('small.tag', {}, c.id === S.chat ? 'open' : when(c.updated)), drop('chats', c.id, c.title))) : [h('p.empty', {}, 'No saved chats.')])))
  } else if (S.view === 'memory') {
    const answer = (r: Learned, a: string, name: string, cls = '') => h(`button.btn${cls}`, { 'aria-label': `${name}: ${r.fact}`, onclick: () => go('learned', { id: r.id, answer: a }) }, name)
    const text = (r: Learned) => h('span', {}, r.fact, r.replaces && h('small', {}, `Instead of: ${r.replaces}`))
    const waiting = S.learned.filter((r) => r.state === 'waiting'), saved = S.learned.filter((r) => r.state === 'saved').slice(-10).reverse()
    const pin = (m: string) => { const on = S.pinned.includes(m); return h(`button.pin${on ? '.on' : ''}`, { 'aria-pressed': String(on), 'aria-label': `Pin ${m}`, title: on ? 'Pinned: always in mind' : 'Pin, to always keep it in mind', onclick: async () => set('pinned', await go('pin', { fact: m, on: !on })) }, on ? 'Pinned' : 'Pin') }
    box.replaceChildren(top('What Maia remembers about you'), h('div.scroll', {},
      ...(waiting.length ? [h('h3', {}, 'Worth remembering?'), ...waiting.map((r) => h('div.rowitem', {}, text(r), answer(r, 'save', 'Remember', '.main'), answer(r, 'decline', 'No'))), h('h3', {}, 'Remembered')] : []),
      ...(S.memories.length ? S.memories.map((m, i) => h('div.rowitem', {}, h('span', {}, `${i + 1}. ${m}`), pin(m), drop('memories', m, m))) : [h('p.empty', {}, 'Nothing yet. Say “remember that…” and approve it.')]),
      ...(saved.length ? [h('h3', {}, 'Lately learned from your chats'), ...saved.map((r) => h('div.rowitem', {}, text(r), h('small.tag', {}, when(r.updated)), answer(r, 'undo', 'Undo')))] : [])))
  } else {
    const s = S.settings
    const toggle = (k: string) => h('button.switch', { role: 'switch', 'aria-checked': String(s[k]), 'aria-label': k, onclick: () => save({ [k]: !s[k] }) })
    const row = (name: string, note: string, el: HTMLElement) => h('div.setting', {}, h('div', {}, name, h('small', {}, note)), el)
    const pick = (k: string, from: Record<string, string>) => { const el = h('select', { 'aria-label': k, onchange: (e: any) => save({ [k]: e.target.value }) }, ...Object.entries(from).map(([v, t]) => h('option', { value: v }, t))) as HTMLSelectElement; el.value = s[k]; return el }
    const text = (k: string, hint: string) => h('input', { value: s[k], placeholder: hint, 'aria-label': k, onchange: (e: any) => save({ [k]: e.target.value.trim() }) })
    const always = allowed()
    const button = (text: string, name: string, onclick: () => void) => h('button.btn', { style: 'justify-self:start', 'aria-label': name, onclick }, text)
    box.replaceChildren(top('Settings'), h('div.scroll', {},
      row('Voice on', 'Turn it off to free the memory of the speech models. Then you can only type. Turning a natural voice back on may reload the model', toggle('voice_on')),
      row('Speak replies', S.canSpeak ? 'Read out on this computer' : 'The voice files are missing', toggle('voice')), row('Voice', 'Changing to or from a natural voice reloads the model', pick('voice_name', S.voices)),
      row('Speaking speed', s.voice_name.startsWith('qwen_') ? 'Natural voices set their own pace' : `${s.voice_speed}×`, h('input', { type: 'range', min: '0.7', max: '1.5', step: '0.01', value: String(s.voice_speed), 'aria-label': 'Speaking speed', onchange: (e: any) => save({ voice_speed: +e.target.value }) })),
      row('Voice volume', `${Math.round(s.voice_volume * 100)}%`, h('input', { type: 'range', min: '0', max: '1', step: '0.05', value: String(s.voice_volume), 'aria-label': 'Voice volume', oninput: (e: any) => sound.setVolume(+e.target.value), onchange: (e: any) => save({ voice_volume: +e.target.value }) })),
      row('Answer to “Maia”', 'Keeps the microphone open. What it hears stays on this computer, and is dropped unless you say her name first.', toggle('wake')),
      row('Think before answering', 'Slower, better at hard questions. Reloads the model.', pick('reasoning', { off: 'Off', on: 'On', auto: 'As the model prefers' })),
      row('Tools', 'What Maia may do. Changes still wait for your approval', pick('tools', { all: 'Look things up and change them', read: 'Only look things up', off: 'None' })),
      row('Approve by itself', 'Events, mail drafts, project files and GitHub go ahead without a click. Once a chat has read a web page, mail or issue, files and GitHub ask again. Commands, merging and unknown addresses always ask', pick('approve', { ask: 'Ask me every time', auto: 'Auto mode' })),
      row('System prompt', S.settings.system || S.ownSystem ? 'You added your own instructions' : 'Add your own instructions', button('Edit', 'Edit the system prompt', editSystem)),
      row('About you', 'What Maia should always know', button('Edit', 'Edit about you', editAbout)),
      row('Learn about you', 'When a chat goes quiet, look in what you wrote for lasting facts', pick('learn', { ask: 'Ask me before saving', self: 'Save by itself, with undo', off: 'Only when I say so' })),
      row('Focus', 'After 30 minutes in your work apps, only approvals, failures and builds interrupt you. The rest waits until you take a break', pick('focus', { auto: 'Notice it', off: 'Off' })),
      row('Work apps', 'Parts of their names, with commas between', text('focus_apps', 'None')),
      row('Project folder', 'Where files can be read freely, and changed when you approve', text('workspace', '')), row('Your town', 'For the weather panel', text('place', 'Not set')),
      row('Daily briefing', 'When it is due. If you are away then, it waits until you are back. Leave it empty for none', text('briefing', 'None')),
      row('Prepare for meetings', 'Ten minutes before one, collect what Maia knows about it. Needs your calendar', toggle('prepare')),
      row('Watch builds', 'Say when a build or test run of over 30 seconds in the project folder has ended, in any terminal', toggle('builds')),
      row('Frame rate', 'Matching the screen is smoothest; saving power makes replies about 10% faster', pick('frames', { screen: 'Match the screen', calm: 'Save power' })),
      row('Graphics', 'Takes effect the next time you open Maia', pick('quality', { high: 'High', light: 'Light' })),
      row('Model', 'Changing it reloads, and she keeps the thread of the chat', pick('model', S.models)), row('Reload', S.model, h('button.btn', { style: 'justify-self:start', onclick: () => go('reload') }, 'Reload')),
      h('h3', {}, 'Accounts'), ...accounts(row),
      h('h3', {}, 'Always allowed'), ...always.map((a) => h('div.rowitem', {}, h('span', {}, a.text), drop(a.what, a.id, a.what === 'kinds' ? a.text : a.id, 'Stop allowing'))), !always.length && h('p.empty', {}, 'Nothing. What you answer “Always allow” to is listed here.')))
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
  sent(d) { live = null; suggested = []; $('.intro')?.remove(); if (!d.again) log.append(h('div.msg.user', {}, d.text)); else { const old = [...log.children].filter((x) => !x.classList.contains('note')).at(-1); if (!old?.classList.contains('user')) old?.remove() }; log.scrollTop = log.scrollHeight },
  taken_back() { live = null; written = ''; while (log.lastElementChild) { const mine = log.lastElementChild.classList.contains('user'); log.lastElementChild.remove(); if (mine) break } },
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
    if (!S.settings.voice || !S.settings.voice_on) say(l.raw.replace(/[*_`#]/g, '').split(/(?<=[.!?])\s+/).slice(-2).join(' ').slice(-170), 5000)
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
    if (live) { const { box, all } = live; if (all.trim()) written = all.trim(); reading = box; keepEnd(() => readable(box, all)) }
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
  learned(d) {
    const found: Learned[] = d.items
    if (found[0].state === 'waiting') { if (S.view !== 'memory') notice(found.length === 1 ? `Worth remembering? ${found[0].fact}` : `Worth remembering? I noticed ${found.length} things about you.`, '', 10000, ['Look', () => show('memory')]) }
    else for (const r of found) notice(`Remembered: ${r.fact}`, '', 10000, ['Undo', () => go('learned', { id: r.id, answer: 'undo' })])
  },
  idea_near(d) {
    const line = h('div.msg.near', {}, h('span', {}, `This is close to your ${d.kind} “${d.title}”${d.created ? `, from ${when(d.created.slice(0, 10))}` : ''}.`),
      h('button', { onclick: () => show('ideas', d.id) }, 'Open'), h('button', { onclick: async () => { if (await go('link_idea', { id: d.id })) line.replaceChildren(h('span', {}, `Linked to “${d.title}”.`)) } }, 'Link'))
    keepEnd(() => log.append(line))
  },
  reminder(d) { notice(`${d.late ? 'Missed: ' : ''}${d.text}`, 'ring', 0) },
  notice(d) {
    const act = (a: { url?: string; project?: string }) => (a.url ? window.maia.open(a.url) : go('open_project', { name: a.project }))
    notice(d.text, d.level, d.stay ? 0 : undefined, ...(d.actions ?? []).map((a: any): [string, () => void] => [a.name, () => act(a)]))
  },
  focus(d) { showFocus(d) },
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
input.addEventListener('keydown', (e) => { if (commands.key(e)) return; if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send() } })
input.addEventListener('blur', () => commands.close())
input.addEventListener('focus', () => commands.draw())
input.addEventListener('input', () => { grow(); if (sound.speaking) quiet() })
$('#mic').addEventListener('click', () => talk())
$('#live').addEventListener('click', () => converse())
$('#focus').addEventListener('click', () => { if (S.focus.held) go('held') })
$('#fresh').addEventListener('click', newChat)
$('#again').addEventListener('click', () => go('regenerate'))
$('#tasks form').addEventListener('submit', async (e) => { e.preventDefault(); const i = $<HTMLInputElement>('#tasks input'); if (i.value.trim()) { set('tasks', await go('add_task', { title: i.value.trim() })); i.value = '' } })
let leaving = 0
addEventListener('keydown', (e) => {
  if (!$('#popup').hidden && e.key === 'Escape') return closePopup(true)
  if (e.ctrlKey && !e.shiftKey && !e.altKey && !e.metaKey && !e.repeat) {
    const k = e.key.toLowerCase(), popped = !$('#popup').hidden
    if (k === 'l' && !popped) { e.preventDefault(); newChat() }
    if (k === 'q') { e.preventDefault(); halt() }
    if (k === 'y' && !popped) { e.preventDefault(); copyLast() }
    // With something selected, Ctrl+C copies as everywhere. Otherwise it quits, the second time.
    const field = document.activeElement as HTMLTextAreaElement
    if (k === 'c' && !popped && !getSelection()?.toString() && !(field?.selectionEnd > field?.selectionStart)) {
      if (performance.now() - leaving < 2000 && leaving) window.maia.quit()
      else { leaving = performance.now(); notice('Press Ctrl+C again to quit.', '', 2000) }
    }
  }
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
  Object.assign(S, { accounts: d.accounts, ownSystem: d.own_system, settings: d.settings, voices: d.voices, models: d.models, canSpeak: d.can_speak, workspace: d.workspace, model: d.model, tasks: d.tasks, reminders: d.reminders, ideas: d.ideas, artifacts: d.artifacts, chats: d.chats, memories: d.memories, pinned: d.pinned, learned: d.learned, folders: d.folders, kinds: d.kinds, commands: d.commands })
  scene = new Scene($('#scene') as HTMLCanvasElement, $('#stage'), S.settings.quality === 'high')
  scene.calm = S.settings.frames === 'calm'
  scene.onFrame.push((dt) => {
    const { wave, level } = sound.read(ears === 'live')
    scene!.level = level
    drawDials(dt)
    if (S.shown === 'listening') drawWave($('#wave') as HTMLCanvasElement, wave)
  })
  sound.setVolume(S.settings.voice_volume)
  showVoice()
  body.classList.toggle('auto', d.settings.approve === 'auto')
  showFocus(d.focus)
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
