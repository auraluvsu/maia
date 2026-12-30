// The window without a model: every view, every artifact kind, and attacks on the sandbox.
import { launch } from './drive.mjs'
import { createServer } from 'node:http'
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
let failed = 0
const check = (name, ok, more = '') => { console.log(ok ? 'ok  ' : 'FAIL', name, ok ? '' : more); if (!ok) failed++ }
let hits = 0
const spy = createServer((q, r) => { hits++; r.end('x') }).listen(0, '127.0.0.1')
await new Promise((r) => spy.once('listening', r))
const url = `http://127.0.0.1:${spy.address().port}/`
const data = (process.env.MAIA_DATA = mkdtempSync(path.join(tmpdir(), 'jarvis-off-')))
mkdirSync(`${data}/artifacts`, { recursive: true })
const evil = `<!doctype html><body><p id=p>app</p><canvas id=c></canvas><script>
const out={};const t=(n,f)=>{try{out[n]=f()}catch(e){out[n]='blocked'}};
t('parent',()=>parent.document.title);t('bridge',()=>typeof parent.maia.call);t('own',()=>typeof window.maia);t('store',()=>localStorage.length);
new Image().src='${url}img';fetch('${url}fetch').then(()=>out.fetch='open',()=>out.fetch='blocked');
try{new WebSocket('${url}'.replace('http','ws'))}catch{};navigator.sendBeacon&&navigator.sendBeacon('${url}b');
const l=document.createElement('link');l.rel='stylesheet';l.href='${url}css';document.head.append(l);
window.open('${url}open');out.ran=1;
setTimeout(()=>{p.textContent=JSON.stringify(out)},700);
</script>`
const nav = `<!doctype html><p>nav</p><script>setTimeout(()=>{location.href='${url}nav'},200);try{top.location.href='${url}top'}catch{}</script>`
const arts = {
  aaaaa1: ['document', '# Title\n\nHello **bold** <img src=x onerror="window.pwned=1"><script>window.pwned=1</script>\n\n| a | b |\n|---|---|\n| 1 | 2 |'],
  aaaaa2: ['app', evil], aaaaa3: ['app', nav],
  aaaaa4: ['chart', JSON.stringify({ type: 'line', data: { labels: ['1', '2', '3'], datasets: [{ label: 'A', data: [1, 5, 2] }, { label: 'B', data: [2, 3, 4] }] } })],
  aaaaa5: ['diagram', 'flowchart LR\n A[Start]-->B{OK?}\n B-->|yes|C[Done]'],
  651784: ['image', `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="#38c6ff"/><script>fetch('${url}svg')</script><image href="${url}svgimg"/></svg>`],
  aaaaa7: ['code', 'print("hi")'], aaaaa8: ['diagram', 'flowchart nonsense ((('],
}
for (const [id, [kind, content]] of Object.entries(arts)) writeFileSync(`${data}/artifacts/${id}.json`, JSON.stringify({ id, title: `${kind} ${id}`, kind, language: '', content, version: 1, created: '2026-01-01T00:00:00', updated: '2026-01-01T00:00:00', history: [] }))
writeFileSync(`${data}/permissions.json`, JSON.stringify({ read_folders: ['/srv/notes'], commands: ['make test'] }))
writeFileSync(`${data}/ideas.json`, JSON.stringify([{ id: 'i1', title: 'Naps work', kind: 'theory', summary: 'S', notes: 'N', confidence: 60, status: 'open', created: '2026-01-01T00:00:00', updated: '2026-01-01T00:00:00' }]))
mkdirSync(`${data}/chats`)
for (const [id, name, text] of [['20260101-000000_bees', 'About bees', 'They hum.'], ['20260102-000000_wasps', 'About wasps', 'They sting.']]) writeFileSync(`${data}/chats/${id}.json`, JSON.stringify({ id, title: name, created: '2026-01-01T00:00:00', updated: '2026-01-01T00:00:00', model: 'm', messages: [{ role: 'user', text: name }, { role: 'assistant', text }] }))
writeFileSync(`${data}/memories.md`, '- Likes tea\n- Has a cat\n')
writeFileSync(`${data}/learned.json`, JSON.stringify([{ id: 'l1', fact: 'Has a cat called Miso', replaces: 'Has a cat', state: 'waiting', created: '2026-01-01T00:00:00', updated: '2026-01-01T00:00:00' }, { id: 'l2', fact: 'Plays chess', replaces: '', state: 'waiting', created: '2026-01-01T00:00:00', updated: '2026-01-01T00:00:00' }]))
writeFileSync(`${data}/extra.gguf`, 'x')
const t = await launch({ MAIA_NO_MODEL: '1' }), { page, app } = t
const open = async (id) => { await page.evaluate((id) => jarvis.show('artifacts', id), id); await page.waitForTimeout(700) }
try {
  await t.mood('offline')
  check('says it is offline', (await page.textContent('#notices')).includes('not found in PATH'))
  await page.click('.notice button')
  const spoken = await page.evaluate(async () => {
    const seen = [], el = document.querySelector('#caption'), silence = btoa('\0'.repeat(24000)) // half a second
    const o = new MutationObserver(() => el.textContent && seen.push(el.textContent)); o.observe(el, { childList: true })
    jarvis.sound.play(silence, 24000, ['One.', 'Two.'], 0.1); jarvis.sound.play(silence, 24000, ['Three.'])
    await new Promise((r) => setTimeout(r, 1800))
    return seen.join(' ') + (jarvis.sound.speaking ? ' still speaking' : '')
  })
  check('captions follow the sentences in a clip', spoken === 'One. Two. Three.', spoken)
  await open('aaaaa1')
  check('document renders, scripts do not run', (await page.locator('.art h1').count()) === 1 && (await page.locator('.art table').count()) === 1 && !(await page.evaluate(() => window.pwned)) && !(await page.locator('.art img').count()))
  await open('aaaaa2')
  await page.waitForTimeout(700)
  const out = JSON.parse(await page.frames().find((f) => f.url().startsWith('artifact://a-aaaaa2')).textContent('#p'))
  check('an app runs', out.ran === 1)
  check('an app cannot reach the page, the bridge, storage or the network', out.parent === 'blocked' && out.bridge === 'blocked' && out.own === 'undefined' && out.store === 'blocked' && out.fetch === 'blocked', JSON.stringify(out))
  await open('aaaaa3')
  check('an app cannot navigate away', page.url() === 'app://maia/' && !page.frames().some((f) => f.url().startsWith('http')))
  await open('aaaaa4')
  check('chart draws', await page.evaluate(() => { const c = document.querySelector('.chartbox canvas'); return c && c.getContext('2d').getImageData(0, 0, c.width, c.height).data.some((x) => x > 0) }))
  await open('aaaaa5')
  check('diagram draws', (await page.locator('.diagram svg .node').count()) >= 3)
  await open('651784')
  check('picture shows', (await page.frames().find((f) => f.url().startsWith('artifact://a-651784')).locator('circle').count()) === 1)
  await open('aaaaa8')
  check('a broken diagram offers a fix', (await page.textContent('.art')).includes('Ask Maia to fix it'))
  check('nothing reached the network', hits === 0, `${hits} requests`)
  for (const v of ['artifacts', 'ideas', 'chats', 'memory', 'settings']) { await page.evaluate((v) => jarvis.show(v), v); check(`view ${v}`, (await page.locator('#view h2').count()) === 1) }
  page.on('dialog', (d) => d.accept())
  await page.locator('#view .rowitem', { hasText: '/srv/notes' }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${data}/settings.png` })
  await page.click('[aria-label="Stop allowing /srv/notes"]')
  await page.waitForFunction(() => jarvis.S.folders.length === 0)
  const left = JSON.parse(readFileSync(`${data}/permissions.json`))
  check('an "Always allow" can be taken back', left.read_folders.length === 0 && left.commands[0] === 'make test' && (await page.locator('#view .rowitem').count()) === 1)
  for (const [v, calm] of [['calm', true], ['screen', false]]) {
    await page.selectOption('[aria-label=frames]', v)
    check(`frame rate: ${v}`, await page.waitForFunction((c) => jarvis.scene.calm === c && jarvis.S.settings.frames === (c ? 'calm' : 'screen'), calm).then(() => true, () => false))
  }
  await page.evaluate(() => window.maia.call('set', { changes: { voice_speed: 1 } }))
  check('settings are saved', (await page.evaluate(() => window.maia.call('hello'))).result.settings.voice_speed === 1)
  check('bad settings are refused', !!(await page.evaluate(() => window.maia.call('set', { changes: { voice_name: '../x' } }))).error)
  await page.evaluate(() => jarvis.show('settings'))
  check('accounts start disconnected', (await page.locator('[aria-label="Connect github"], [aria-label="Connect google"]').count()) === 2)
  await page.click('[aria-label="Connect google"]')
  await page.waitForFunction(() => document.querySelector('#notices').textContent.includes('client ID'))
  check('Google needs a client first', true)
  await page.evaluate(() => { jarvis.S.accounts = { github: true, google: true }; jarvis.show(''); jarvis.show('settings') })
  check('a connected account can be disconnected', (await page.locator('[aria-label="Disconnect github"], [aria-label="Disconnect google"]').count()) === 2)
  await page.evaluate(() => { jarvis.S.accounts = { github: false, google: false } })
  // Her voice, with the volume at 0 so that the test is silent.
  await page.evaluate(() => jarvis.show('settings'))
  await page.fill('[aria-label="Voice volume"]', '0')
  await page.waitForFunction(() => jarvis.S.settings.voice_volume === 0)
  if (await page.evaluate(() => jarvis.S.canSpeak)) {
    await page.evaluate(() => { jarvis.on.text({ text: 'This is a reply to read aloud, with enough words in it to take a moment to say.' }); jarvis.on.turn_done({ ok: true }) })
    check('a reply can be read again', (await page.locator('.msg .read').count()) === 1)
    const speaks = (yes) => page.waitForFunction((y) => jarvis.sound.speaking === y, yes, { timeout: 15000 }).then(() => true, () => false)
    await page.press('body', 'F3'); check('F3 reads it', await speaks(true))
    await page.press('body', 'F3'); check('F3 stops her voice', await speaks(false))
    await page.click('.msg .read'); check('its button reads it', await speaks(true))
    await page.type('#input', 'w'); check('typing quiets her', await speaks(false))
    await page.fill('#input', '')
  }
  // Turning the voice off, and on again.
  const voiceless = (off) => page.waitForFunction((off) => ['#mic', '#live'].every((b) => document.querySelector(b).disabled === off) && jarvis.S.settings.voice_on === !off, off, { timeout: 15000 }).then(() => true, () => false)
  const color = () => page.$eval('#mic', (b) => getComputedStyle(b).backgroundColor)
  const lit = await color()
  await page.click('[aria-label="voice_on"]'); check('turning the voice off disables both buttons', await voiceless(true))
  await page.waitForTimeout(300)
  check('and makes them red', (await color()) === 'rgb(90, 26, 26)', await color())
  await page.screenshot({ path: `${data}/voice-off.png` })
  await page.press('body', 'F4'); check('F4 says that the voice is off', await page.waitForFunction(() => document.querySelector('#notices').textContent.includes('The voice is off')).then(() => true, () => false))
  check('the core refuses too', /voice is off/.test((await page.evaluate(() => window.maia.call('live', { on: true }))).error))
  await page.fill('#input', '/voice on'); await page.press('#input', 'Escape'); await page.press('#input', 'Enter')
  check('/voice on brings them back', (await voiceless(false)) && (await page.waitForFunction((c) => getComputedStyle(document.querySelector('#mic')).backgroundColor === c, lit, { timeout: 3000 }).then(() => true, () => false)))
  await page.press('body', 'Escape')
  if (!(await page.locator('#tasks').isVisible())) await page.click('nav .narrow')
  await page.fill('#tasks input', 'Buy milk'); await page.press('#tasks input', 'Enter')
  await page.click('#tasks .tick')
  await page.waitForSelector('#tasks li.done')
  check('tasks work', true)
  await page.evaluate(() => jarvis.show('ideas', 'i1'))
  check('an idea opens', (await page.textContent('#view')).includes('Test it further'))
  // The / commands. Only `/claude status` reaches the core as a message: it changes nothing.
  await page.evaluate(() => jarvis.show(''))
  const rows = () => page.locator('#commands li:visible b').allTextContents()
  const chosen = () => page.locator('#commands [aria-selected=true] b').allTextContents()
  const value = () => page.inputValue('#input')
  const users = () => page.locator('.msg.user').allTextContents()
  const run = async (text) => { await page.fill('#input', text); await page.press('#input', 'Escape'); await page.press('#input', 'Enter') }
  const said = async (text) => page.waitForFunction((x) => document.querySelector('#notices').textContent.includes(x), text, { timeout: 4000 }).then(() => true, () => false)
  const setting = (k, v) => page.waitForFunction(([k, v]) => jarvis.S.settings[k] === v, [k, v], { timeout: 4000 }).then(() => true, () => false)
  const popup = () => page.locator('#popup:visible')
  const src = (p) => readFileSync(new URL(p, import.meta.url), 'utf8')
  const wanted = 'help clear new chats sessions history resume stop regen copy briefing reload system reasoning model tools voice permissions settings config memories about forget accept quit exit claude'.split(' ')
  await page.click('#input')
  await page.keyboard.type('/')
  const all = (await rows()).join(' ')
  check('/ lists every command', wanted.every((w) => new RegExp(`/${w}\\b`).test(all)), all)
  check('what follows /claude is folded', (await page.locator('#commands li', { hasText: '/claude' }).count()) === 1)
  await page.waitForTimeout(250)
  const box = await page.locator('#commands').boundingBox(), dock = await page.locator('#composer').boundingBox()
  check('the list is above the message box', box.y >= 0 && box.y + box.height <= dock.y)
  await page.screenshot({ path: `${data}/commands.png` })
  await page.keyboard.press('ArrowUp'); check('the arrows go round', (await chosen())[0].startsWith('/claude'), String(await chosen()))
  await page.keyboard.press('Enter'); check('/claude opens its own list', (await value()) === '/claude ')
  const words = src('../../maia/claude.py').match(/^WORDS = \((.*)\)/m)[1].match(/\w+/g)
  check('the list after /claude and a space', (await rows()).sort().join() === words.sort().join(), String(await rows()))
  await page.screenshot({ path: `${data}/claude.png` })
  await page.keyboard.type('disc'); await page.keyboard.press('Enter')
  check('discard is only typed out', (await value()) === '/claude discard' && !(await rows()).length && !(await users()).length)
  await page.fill('#input', '/cl'); check('typing narrows it down', (await rows()).length === 2, String(await rows()))
  await page.fill('#input', '/mem'); await page.keyboard.press('Tab'); check('Tab fills it in', (await value()) === '/memories')
  await page.fill('#input', '/m'); await page.keyboard.press('Escape'); check('Esc closes the list and keeps the text', !(await rows()).length && (await value()) === '/m')
  for (const s of ['hi /claude', '/claude site add a page', '/srv/notes', 'one\n/']) { await page.fill('#input', s); check(`no list for ${JSON.stringify(s)}`, !(await rows()).length) }
  await page.fill('#input', '/claude sta'); await page.keyboard.press('Enter')
  await page.waitForFunction(() => document.querySelector('#log').textContent.includes('/claude status') && jarvis.S.chats.length === 3)
  check('Enter runs what is picked', (await users()).at(-1) === '/claude status' && (await value()) === '')

  await run('/help'); check('/help prints the list', (await page.locator('.note button').count()) === 22 && (await value()) === '' && (await users()).length === 1)
  await page.screenshot({ path: `${data}/help.png` })
  await run('/bogus'); check('an unknown command is not sent', (await said('no command /bogus')) && (await value()) === '/bogus')
  await run('/clear now'); check('/clear takes nothing', (await said('/clear takes nothing')) && (await users()).length === 1)
  await app.evaluate(({ clipboard }) => clipboard.readText()).then(async (before) => {
    await run('/copy'); check('/copy', (await said('Copied the last reply')) && /claude/i.test(await app.evaluate(({ clipboard }) => clipboard.readText())))
    await app.evaluate(({ clipboard }, x) => clipboard.writeText(x), before)
  })
  await run('/regen'); check('/regen says when it can\'t', await said('no reply to replace'))
  await run('/stop'); check('/stop', (await value()) === '')
  await run('/new'); check('/new', await page.waitForFunction(() => jarvis.S.chat === null && document.querySelector('.intro')).then(() => true, () => false))
  await page.fill('#input', '/resume bees'); check('/resume finds a chat', (await rows()).join() === 'About bees', String(await rows()))
  await page.keyboard.press('Enter'); check('/resume brings it back', await page.waitForFunction(() => jarvis.S.chat?.endsWith('_bees') && document.querySelector('#log').textContent.includes('They hum')).then(() => true, () => false))
  await run('/resume nothing like it'); check('/resume explains a miss', await said('No saved chat is called'))
  await page.press('body', 'Control+l'); check('Ctrl+L starts a new chat', await page.waitForFunction(() => jarvis.S.chat === null).then(() => true, () => false))
  await run('/history'); check('/history opens the saved chats', (await page.textContent('#view h2')).includes('History'))
  const titles = () => page.locator('#view .rowitem > button:first-child').allTextContents()
  const wasps = (await titles()).indexOf('About wasps')
  for (let i = 0; i < wasps; i++) await page.keyboard.press('ArrowDown')
  await page.keyboard.press('d'); check('one d only asks', (await page.locator('#view .sure').count()) === 1 && (await titles()).length === 3)
  await page.waitForTimeout(350); await page.screenshot({ path: `${data}/history.png` })
  await page.keyboard.press('d'); await page.waitForFunction(() => jarvis.S.chats.length === 2)
  check('a second d deletes that chat', !(await titles()).includes('About wasps') && (await titles()).includes('About bees'))
  await page.keyboard.press('Escape'); check('Esc closes it', await page.locator('#view').isHidden())
  await page.press('body', 'Control+4'); await page.locator('#view .rowitem > button:first-child', { hasText: 'About bees' }).focus(); await page.keyboard.press('Enter')
  check('Enter opens a chat', await page.waitForFunction(() => jarvis.S.chat?.endsWith('_bees') && !jarvis.S.view).then(() => true, () => false))

  await run('/system'); check('/system opens an editor', await popup().locator('textarea').isVisible())
  await page.keyboard.type('Talk like a pirate.'); await page.waitForTimeout(350); await page.screenshot({ path: `${data}/system.png` })
  await page.keyboard.press('Control+s'); check('and saves it', (await setting('system', 'Talk like a pirate.')) && (await popup().count()) === 0)
  await run('/system Be brief.'); check('/system with text', await setting('system', 'Be brief.'))
  await run('/about'); await popup().locator('textarea').fill('I keep bees.'); await popup().getByText('Save', { exact: true }).click()
  await page.waitForSelector('#popup', { state: 'hidden' })
  check('/about writes the file', readFileSync(`${data}/about.md`, 'utf8') === 'I keep bees.\n')
  await page.fill('#input', '/reasoning '); check('/reasoning lists its values', (await rows()).join() === 'off,on,auto')
  await page.keyboard.type('au'); await page.keyboard.press('Enter'); check('/reasoning auto', await setting('reasoning', 'auto'))
  await run('/tools read'); check('/tools read', await setting('tools', 'read'))
  await run('/tools maybe'); check('/tools refuses nonsense', (await said('/tools can be')) && (await setting('tools', 'read')))
  await run('/tools all'); await setting('tools', 'all')
  await page.fill('#input', '/model '); check('/model lists the models', (await rows())[0] === 'default' && (await rows()).length === Object.keys(await page.evaluate(() => jarvis.S.models)).length)
  await run(`/model ${data}/extra.gguf`); check('/model takes a file', await setting('model', `${data}/extra.gguf`))
  await run('/model default'); check('/model default goes back', await setting('model', ''))
  await run('/model nope'); check('/model explains a miss', await said('no such model'))
  await run('/permissions'); check('/permissions lists them', (await popup().textContent()).includes('1. Run make test'))
  await page.waitForTimeout(350); await page.screenshot({ path: `${data}/permissions.png` })
  await page.keyboard.press('Escape'); check('Esc closes a popup', (await popup().count()) === 0)
  await run('/permissions revoke 1'); check('/permissions revoke', await page.waitForFunction(() => jarvis.S.commands.length === 0).then(() => true, () => false))
  await page.evaluate(() => { document.querySelector('#notices').replaceChildren(); jarvis.show('memory') })
  const has = (f) => page.waitForFunction(f, null, { timeout: 4000 }).then(() => true, () => false)
  check('found facts wait in Memory', (await page.textContent('#view')).includes('Instead of: Has a cat') && (await page.textContent('#tabs')).includes('Memory2'))
  await page.click('[aria-label="Remember: Has a cat called Miso"]'); check('a found fact is saved in place of the old one', await has(() => jarvis.S.memories.join() === 'Likes tea,Has a cat called Miso'))
  await page.click('[aria-label="No: Plays chess"]'); check('a found fact is declined', await has(() => !jarvis.S.learned.some((r) => r.state === 'waiting') && !document.querySelector('#tabs').textContent.includes('Memory1')))
  await page.click('[aria-label="Undo: Has a cat called Miso"]'); check('and it can be undone', await has(() => jarvis.S.memories.join() === 'Likes tea,Has a cat'))
  await page.click('[aria-label="Pin Likes tea"]'); check('a fact is pinned', await has(() => jarvis.S.pinned.join() === 'Likes tea' && document.querySelector('[aria-label="Pin Likes tea"]').textContent === 'Pinned'))
  await page.screenshot({ path: `${data}/memory.png` })
  await page.evaluate(() => jarvis.on.learned({ items: [{ id: 'l1', fact: 'Keeps bees', replaces: '', state: 'saved' }] })); check('a learned fact is shown with undo', (await page.locator('.notice .btn', { hasText: 'Undo' }).count()) === 1)
  await run('/memories'); check('/memories', (await page.textContent('#view')).includes('2. Has a cat'))
  await page.fill('#input', '/forget '); check('/forget lists the facts', (await page.locator('#commands li').allTextContents()).join().includes('Has a cat'))
  await page.keyboard.type('2'); await page.keyboard.press('Enter')
  check('/forget', await page.waitForFunction(() => jarvis.S.memories.join() === 'Likes tea').then(() => true, () => false))
  await run('/forget 9'); check('/forget explains a miss', await said('no fact number 9'))
  await run('/config'); check('/config', (await page.textContent('#view h2')).includes('Settings'))
  await run('/accept 1'); check('/accept needs suggestions', await said('Nothing is suggested yet'))
  await run('/accept'); check('/accept explains when the model is off', await page.waitForFunction(() => document.querySelector('#popup').hidden && /still loading|not found|not running/.test(document.querySelector('#notices').textContent)).then(() => true, () => false))
  await page.evaluate(() => jarvis.show(''))
  await run('/reload'); check('/reload', (await value()) === '' && (await t.mood('offline').then(() => true, () => false)))
  check('sending while offline is explained', (await page.evaluate(() => window.maia.call('send', { text: 'hi' }))).error?.includes('not running'))
  check('no page errors', t.errors.filter((e) => !/Content Security|ERR_|Failed to load|Blocked|sandbox|Unsafe|violates/i.test(e)).length === 0, JSON.stringify(t.errors))
  const gone = new Promise((r) => app.on('close', () => r(true)))
  await page.press('body', 'Control+c'); check('one Ctrl+C only warns', await said('Press Ctrl+C again'))
  await page.press('body', 'Control+c').catch(() => {})
  check('the second one quits', await Promise.race([gone, new Promise((r) => setTimeout(() => r(false), 12000))]))
} catch (e) { check('finished', false, String(e)) } finally { console.log(data); await app.close().catch(() => {}); spy.close() }
process.exit(failed ? 1 : 0)
