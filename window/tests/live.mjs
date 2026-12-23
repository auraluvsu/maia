// The whole thing with the real model: voice in, voice out, tools, artifacts, recovery.
import { launch, ROOT } from './drive.mjs'
import { execFileSync, execSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
let failed = 0
const check = (name, ok, more = '') => { console.log(ok ? 'ok  ' : 'FAIL', name, more); if (!ok) failed++ }
const data = (process.env.AURORA_DATA = mkdtempSync(path.join(tmpdir(), 'jarvis-live-')))
// The microphone plays this instead of the room: Aurora's own voice asking something.
execFileSync(`${ROOT}/../.venv/bin/python`, ['-W', 'ignore', '-c', `
import sys,base64,wave,numpy as np
sys.path.insert(0,'${ROOT}/..')
from aurora.voice import Voice
pcm,rate=Voice()._speak('Add a task to water the plants.','af_heart',1.0)
w=wave.open('${data}/mic.wav','wb');w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(b'\\0'*rate+base64.b64decode(pcm)+b'\\0'*rate*8);w.close()`])
const t = await launch({}, ['--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${data}/mic.wav`]), { page, app } = t
await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setFullScreen(true))
const last = () => page.evaluate(() => log.lastElementChild.innerText)
const part = process.argv[2]
try {
  await t.settled()
  if (part !== 'b') {
    await page.keyboard.down('F2')
    await t.mood('listening')
    await page.waitForTimeout(3900)
    await page.screenshot({ path: `${data}/listening.png` })
    await page.keyboard.up('F2')
    await page.waitForFunction(() => jarvis.S.tasks.length === 1, null, { timeout: 25000 })
    check('heard speech and added the task', /plant/i.test(await page.textContent('#tasks ul')), await page.evaluate(() => document.querySelector('.msg.user').innerText))
    await t.settled()
    await t.ask('Set a reminder to stand up in 3 seconds.')
    await page.waitForSelector('.notice.ring', { timeout: 9000 })
    check('a reminder rings', true)
    await page.click('.modes button:nth-child(2)')
    await t.ask('In a group of 23 people, there is a better than even chance that two share a birthday.', 60000)
    check('a theory is tested and saved', (await page.evaluate(() => jarvis.S.ideas.length)) >= 1, await page.evaluate(() => [...document.querySelectorAll('.msg:last-child .step summary')].map((x) => x.innerText).join(' | ')))
    await page.evaluate(() => jarvis.show('ideas', jarvis.S.ideas[0].id))
    await page.screenshot({ path: `${data}/idea.png` })
  } else {
    await t.ask('Build a small app: a stopwatch with start, stop and reset buttons and a glowing ring. Keep the code short.', 70000)
    const frame = page.frames().find((f) => f.url().startsWith('artifact://'))
    check('an app is built and opens', !!frame && (await frame.locator('button').count()) >= 2)
    await page.waitForTimeout(500)
    await page.screenshot({ path: `${data}/app.png` })
    const number = String(1000 + Math.floor(Math.random() * 9000)) // it can only know this by looking
    await page.evaluate((n) => { const b = document.createElement('div'); b.id = 'eyetest'; b.textContent = n; b.style.cssText = 'position:fixed;left:38%;top:35%;padding:30px 60px;background:#fff;color:#000;font:700 90px sans-serif;z-index:99'; document.body.append(b) }, number)
    await t.ask('Look at my screen: what number is in the white box?', 60000)
    await page.evaluate(() => document.querySelector('#eyetest').remove())
    const locked = (() => { try { execSync('pgrep -x hyprlock'); return true } catch { return false } })()
    if (locked) check('it says the screen is locked (unlock it to test seeing)', /lock/i.test(await last()), (await last()).slice(0, 160))
    else check('it can see the screen', (await last()).replace(/\D/g, ' ').includes(number), (await last()).slice(0, 160))
    execSync(`pkill -KILL -P $(pgrep -f 'aurora.bridge$' | tail -1) -f 'llama server' || true`)
    await page.waitForFunction(() => jarvis.S.mood === 'offline', null, { timeout: 8000 })
    check('a crash is noticed', true)
    await page.evaluate(() => window.aurora.call('reload'))
    await t.settled(30000)
    await t.ask('What did I ask you to build earlier? One short sentence.')
    check('it recovers and remembers the chat', /stopwatch/i.test(await last()), (await last()).slice(0, 120))
  }
  check('no page errors', t.errors.length === 0, JSON.stringify(t.errors).slice(0, 400))
} catch (e) { check('finished', false, String(e).slice(0, 500)); await page.screenshot({ path: `${data}/fail.png` }) } finally { console.log(data); await app.close() }
await new Promise((r) => setTimeout(r, 800))
let left = ''
try { left = execSync(`pgrep -af 'aurora.bridge$'`).toString() } catch {}
check('nothing keeps running after closing', !left, left)
process.exit(failed ? 1 : 0)
