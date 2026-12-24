// Her name, conversation and talking over her, with the real models. Uses a speaker and a microphone
// that exist only for this test; the speaker leaks into the microphone, as it does in a room.
import { launch, ROOT } from './drive.mjs'
import { execFileSync, execFile } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
let failed = 0
const check = (name, ok, more = '') => { console.log(ok ? 'ok  ' : 'FAIL', name, more); if (!ok) failed++ }
const pactl = (...a) => execFileSync('pactl', a).toString().trim()
const data = mkdtempSync(path.join(tmpdir(), 'aurora-talk-'))
const LINES = { chat: "I think we should order a pizza tonight.", name: "Aurora, what's the capital of France?", more: 'And what about Spain?', story: 'Tell me a story about a dragon, in ten sentences.', cut: 'No wait, what is seven times six?', split: 'Tell me a joke about a cat,', rest: 'and also one about a dog.', bye: 'Goodbye.' }
execFileSync(`${ROOT}/../.venv/bin/python`, ['-W', 'ignore', '-c', `
import sys,json,base64,wave
sys.path.insert(0,'${ROOT}/..')
from aurora.voice import Voice
v=Voice()
for k,t in json.loads(sys.argv[1]).items():
    pcm,rate=v._speak(t,'am_michael',1.0)
    w=wave.open(f'${data}/{k}.wav','wb');w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(base64.b64decode(pcm));w.close()`, JSON.stringify(LINES)])
const before = [pactl('get-default-sink'), pactl('get-default-source')]
const loaded = []
const load = (...a) => loaded.push(pactl('load-module', ...a))
let t
try {
  load('module-null-sink', 'sink_name=aurora_test_out')
  load('module-null-sink', 'sink_name=aurora_test_mic')
  load('module-remap-source', 'source_name=aurora_test_in', 'master=aurora_test_mic.monitor')
  load('module-loopback', 'source=aurora_test_out.monitor', 'sink=aurora_test_mic', 'latency_msec=20')
  const leak = JSON.parse(pactl('-f', 'json', 'list', 'sink-inputs')).find((x) => String(x.owner_module) === loaded.at(-1))
  if (leak) pactl('set-sink-input-volume', String(leak.index), '45%')
  const say = (k) => new Promise((done) => execFile('paplay', ['-d', 'aurora_test_mic', `${data}/${k}.wav`], done))
  t = await launch({ AURORA_DATA: data, PULSE_SINK: 'aurora_test_out', PULSE_SOURCE: 'aurora_test_in' })
  const { page } = t
  await t.settled()
  await page.evaluate(() => { window.ev = []; window.aurora.on((e, d) => { if (['listen', 'sent', 'audio', 'hush', 'duck', 'turn_done'].includes(e)) ev.push({ e, at: Date.now(), mode: d?.mode, text: d?.text, on: d?.on }) }) })
  await page.waitForFunction(() => document.querySelector('#doing').textContent.includes('Aurora'), null, { timeout: 25000 })
  await page.waitForTimeout(2500)
  const moved = JSON.parse(pactl('-f', 'json', 'list', 'source-outputs')).filter((x) => x.properties['application.process.binary'] === 'electron' || /aurora|jarvis|electron|chrom/i.test(x.properties['application.name'] ?? ''))
  console.log('microphone used:', moved.map((x) => x.source), pactl('list', 'short', 'sources').split('\n').filter((l) => l.includes('aurora')).join(' | '))
  const sent = () => page.evaluate(() => ev.filter((x) => x.e === 'sent').map((x) => x.text))
  const first = async (e, after) => (await page.waitForFunction(([e, after]) => ev.find((x) => x.e === e && x.at > after)?.at, [e, after], { timeout: 20000 })).jsonValue()
  const turn = async (k) => { await say(k); const end = Date.now(); const s = await first('sent', end - 1500), a = await first('audio', s); console.log(`     ${LINES[k]} → understood ${s - end} ms, speaking ${a - end} ms after you stop`); return a - end }
  const quiet = () => page.waitForFunction(() => jarvis.S.mood === 'idle' && !jarvis.sound.speaking, null, { timeout: 60000 })

  await say('chat'); await page.waitForTimeout(1800)
  check('ordinary talk is ignored', (await sent()).length === 0)
  await turn('name')
  check('her name starts a conversation', (await page.evaluate(() => document.body.classList.contains('live'))) && /^What.s the capital of France/i.test((await sent())[0]), JSON.stringify(await sent()))
  await quiet(); await page.waitForTimeout(700)
  await page.screenshot({ path: `${data}/live.png` })
  await turn('more')
  check('no name needed after that', /Spain/.test((await sent())[1]))
  await quiet(); await page.waitForTimeout(700)
  await turn('story'); await page.waitForTimeout(6000)
  const asked = (await sent()).length
  check('she does not interrupt herself', asked <= 4 && (await page.evaluate(() => jarvis.sound.speaking)), JSON.stringify((await sent()).slice(2)))
  const from = Date.now(); say('cut')
  await page.waitForFunction(() => !jarvis.sound.speaking, null, { timeout: 9000, polling: 20 })
  check('talking over her stops her', true, `${Date.now() - from} ms`)
  await page.waitForFunction((n) => ev.filter((x) => x.e === 'sent').length > n, asked, { timeout: 9000 })
  await quiet()
  check('and she answers that instead', /seven times six/i.test((await sent())[asked]) && /42|forty/i.test(await page.evaluate(() => log.lastElementChild.innerText)), JSON.stringify((await sent())[asked]))
  await page.waitForTimeout(700)
  await say('split'); await page.waitForTimeout(550); await say('rest'); await page.waitForTimeout(1500); await quiet()
  check('a pause does not split what you say', (await page.evaluate(() => [...document.querySelectorAll('.msg.user')].at(-1).innerText.match(/cat|dog/gi)?.length)) === 2, JSON.stringify((await sent()).slice(asked + 1)))
  if (process.env.AURORA_DEBUG) console.log(await page.evaluate(() => ev.map((x) => `${((x.at - ev[0].at) / 1000).toFixed(2)} ${x.e} ${x.mode ?? x.text ?? x.on ?? ''}`).join('\n')), await page.evaluate(() => log.innerText))
  await page.waitForTimeout(700)
  await say('bye'); await page.waitForFunction(() => !document.body.classList.contains('live'), null, { timeout: 6000 })
  check('goodbye ends it', !/bye/i.test((await sent()).at(-1)))
  check('no page errors', !t.errors.length, t.errors.join('\n'))
} catch (e) { check('finished', false, e.message); console.log(JSON.stringify(await t?.page.evaluate(() => ev).catch(() => 0))) } finally {
  await t?.app.close()
  for (const m of loaded.reverse()) pactl('unload-module', m)
  check('your sound devices are as they were', pactl('get-default-sink') === before[0] && pactl('get-default-source') === before[1])
}
console.log(data)
process.exit(failed ? 1 : 0)
