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
  await page.press('body', 'Escape')
  if (!(await page.locator('#tasks').isVisible())) await page.click('nav .narrow')
  await page.fill('#tasks input', 'Buy milk'); await page.press('#tasks input', 'Enter')
  await page.click('#tasks .tick')
  await page.waitForSelector('#tasks li.done')
  check('tasks work', true)
  await page.evaluate(() => jarvis.show('ideas', 'i1'))
  check('an idea opens', (await page.textContent('#view')).includes('Test it further'))
  check('sending while offline is explained', (await page.evaluate(() => window.maia.call('send', { text: 'hi' }))).error?.includes('not running'))
  check('no page errors', t.errors.filter((e) => !/Content Security|ERR_|Failed to load|Blocked|sandbox|Unsafe|violates/i.test(e)).length === 0, JSON.stringify(t.errors))
} catch (e) { check('finished', false, String(e)) } finally { console.log(data); await app.close(); spy.close() }
process.exit(failed ? 1 : 0)
