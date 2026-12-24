// Shared by the window tests: starts the real app on throwaway data.
import { _electron } from 'playwright-core'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
export const ROOT = path.join(import.meta.dirname, '..')
export async function launch(env = {}, args = []) {
  const data = env.AURORA_DATA || process.env.AURORA_DATA || mkdtempSync(path.join(tmpdir(), 'jarvis-test-'))
  // e.g. AURORA_SETTINGS='{"voice_name":"qwen_emma"}' to test with another voice or model
  if (process.env.AURORA_SETTINGS) writeFileSync(path.join(data, 'jarvis.json'), process.env.AURORA_SETTINGS)
  const app = await _electron.launch({ executablePath: path.join(ROOT, 'node_modules/electron/dist/electron'), args: [ROOT, `--user-data-dir=${data}/profile`, ...args], env: { ...process.env, AURORA_DATA: data, ...env } })
  app.process().stderr.on('data', (d) => process.env.AURORA_DEBUG && process.stderr.write(d))
  const page = await app.firstWindow()
  page.setDefaultTimeout(9000)
  const errors = []
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', (e) => errors.push(String(e)))
  const mood = (m, timeout = 60000) => page.waitForFunction((m) => document.body.dataset.mood === m, m, { timeout })
  const settled = async (timeout = 60000) => { await page.waitForFunction(() => window.jarvis?.S.mood === 'idle', null, { timeout }) }
  const ask = async (text, timeout) => { await page.fill('#input', text); await page.press('#input', 'Enter'); await page.waitForFunction(() => window.jarvis.S.mood !== 'idle', null, { timeout: 5000 }); await settled(timeout) }
  return { app, page, errors, mood, settled, ask, data }
}
