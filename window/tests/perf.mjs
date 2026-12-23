// Frame times in each state, with the real model working on the same GPU.
import { launch } from './drive.mjs'
const t = await launch(), { page, app } = t
await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setFullScreen(true))
let bad = 0, hz = 0
async function measure(name, ms) {
  const r = await page.evaluate(async (ms) => {
    const at = [], f = () => at.push(performance.now())
    jarvis.scene.onFrame.push(f)
    await new Promise((r) => setTimeout(r, ms))
    jarvis.scene.onFrame.splice(jarvis.scene.onFrame.indexOf(f), 1)
    const g = at.slice(1).map((x, i) => x - at[i]).sort((a, b) => a - b), q = (p) => +g[Math.floor(p * (g.length - 1))].toFixed(1)
    return { fps: +(1000 * g.length / (at.at(-1) - at[0])).toFixed(1), median: q(0.5), p99: q(0.99), worst: q(1), over25ms: g.filter((x) => x > 25).length, cpuPerFrame: +jarvis.scene.frameMs.toFixed(2) }
  }, ms)
  console.log(name.padEnd(12), JSON.stringify(r))
  if (r.fps < hz * 0.85) bad++
}
try {
  await t.settled()
  await page.waitForTimeout(5000)
  hz = await page.evaluate(() => new Promise((r) => { let n = 0, s = performance.now(); const f = () => (++n < 200 ? requestAnimationFrame(f) : r(Math.round(200000 / (performance.now() - s)))); f() }))
  console.log('refresh', hz, 'Hz')
  await measure('idle', 5000)
  await page.evaluate(() => window.aurora.call('set', { changes: { voice: false } }))
  await page.fill('#input', 'Write a detailed 400 word essay about the history of robots.')
  await page.press('#input', 'Enter')
  await page.waitForTimeout(1200)
  await measure('generating', 6000)
  // Frames drawn back to back, waiting for the GPU each time: what a frame really costs.
  const cost = await page.evaluate(() => {
    const s = jarvis.scene, gl = s.renderer.getContext(), px = new Uint8Array(4), t = []
    for (let i = 0; i < 150; i++) { const a = performance.now(); s.frame(1 / 60); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); t.push(performance.now() - a) }
    t.sort((a, b) => a - b)
    return { median: +t[75].toFixed(2), p95: +t[142].toFixed(2), worst: +t[149].toFixed(2) }
  })
  console.log('GPU + CPU ms for one frame while generating', JSON.stringify(cost), 'budget', +(1000 / hz).toFixed(1))
  if (cost.median > 1000 / hz) bad++
  await page.press('#input', 'Escape')
  await page.evaluate(() => window.aurora.call('set', { changes: { voice: true } }))
  await page.fill('#input', 'Tell me a short story in 8 sentences.')
  await page.press('#input', 'Enter')
  await t.mood('speaking')
  await measure('speaking', 9000)
} finally { console.log('errors', t.errors); await app.close() }
process.exit(bad ? 1 : 0)
