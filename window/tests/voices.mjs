// Changing the voice and the model in Settings, with the real ones. Needs the Qwen voice files.
import { launch } from './drive.mjs'
let failed = 0
const check = (name, ok, more = '') => { console.log(ok ? 'ok  ' : 'FAIL', name, more); if (!ok) failed++ }
const t = await launch(), { page } = t
try {
  await t.settled()
  await page.evaluate(() => { window.pieces = 0; window.aurora.on((e, d) => { if (e === 'audio' && d.pcm) window.pieces++ }) })
  await page.evaluate(() => jarvis.show('settings'))
  const names = await page.$$eval('[aria-label=model] option', (all) => all.map((o) => o.value))
  check('the models are listed', names.length > 1, names.join(' | '))
  const change = async (what, value) => { await page.selectOption(`[aria-label=${what}]`, value); await t.mood('booting', 5000); await t.settled(90000) }
  await change('voice_name', 'qwen_emma')
  await t.ask('Say hello in one sentence.')
  await page.waitForFunction(() => window.pieces > 1 && jarvis.sound.speaking, null, { timeout: 8000 }) // the text is done first
  check('the natural voice speaks in pieces', true)
  check('without falling back to Kokoro', !(await page.evaluate(() => document.body.innerText.includes('Kokoro speaks'))))
  const big = process.argv[2]
  if (big) {
    await change('model', big)
    check('the model changed', (await page.evaluate(() => jarvis.S.model)) === big)
    const label = await page.textContent('#model')
    check('the label names it', label.startsWith(big.replace(/(-UD)?-I?Q\d.*$/, '')), label)
    await t.ask('What did I just ask you to say? One short sentence.', 90000)
    const answer = await page.evaluate(() => log.lastElementChild.innerText)
    check('it knows the chat so far', /hello/i.test(answer), answer.slice(0, 120))
  }
  await change('voice_name', 'bf_emma')
  check('and back to Kokoro', true)
  check('no page errors', t.errors.length === 0, JSON.stringify(t.errors).slice(0, 400))
} catch (e) { check('finished', false, String(e).slice(0, 500)) } finally { await t.app.close() }
process.exit(failed ? 1 : 0)
