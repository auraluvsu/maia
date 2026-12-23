// The instruments on the left: dials, bars and the network trace.
import { $, bytes, h, pen } from './dom'

const now = { cpu: 0, gpu: 0, cores: [] as number[] }
let to: any = null
const net: [number, number][] = Array.from({ length: 60 }, () => [0, 0])

export function telemetry(t: any) {
  to = t
  net.push([t.down, t.up])
  net.shift()
  const g = t.gpu, gb = (n: number) => (n / 2 ** 30).toFixed(1)
  const rows: [string, number, string][] = [['Memory', t.ram / 100, `${gb(t.ram_used)} / ${gb(t.ram_total)} GB`], ['Disk', t.disk / 100, `${bytes(t.disk_free)} free`]]
  if (g) rows.splice(1, 0, ['VRAM', g.used / g.total, `${(g.used / 1024).toFixed(1)} / ${(g.total / 1024).toFixed(1)} GB`])
  const box = $('#bars')
  if (box.childElementCount !== rows.length * 3) box.replaceChildren(...rows.flatMap(([n]) => [h('dt', {}, n), h('div.bar'), h('dd')]))
  rows.forEach(([, v, text], i) => {
    const bar = box.children[i * 3 + 1] as HTMLElement
    bar.style.setProperty('--v', v.toFixed(3))
    bar.style.setProperty('--c', v > 0.93 ? 'var(--amber)' : 'var(--cyan)')
    box.children[i * 3 + 2].textContent = text
  })
  $('#down').textContent = `Down ${bytes(t.down)}/s`
  $('#up').textContent = `Up ${bytes(t.up)}/s`
  const m = Math.floor(t.uptime / 60)
  $('#uptime').textContent = `up ${m >= 1440 ? `${Math.floor(m / 1440)}d ` : ''}${Math.floor((m % 1440) / 60)}h ${m % 60}m`
  const { g: c, w, h: ht } = pen($('#net') as HTMLCanvasElement)
  const top = Math.max(50_000, ...net.flat())
  for (const [i, color] of [[1, '#ffad42'], [0, '#38c6ff']] as const) {
    c.beginPath()
    net.forEach((n, x) => c.lineTo((x / 59) * w, ht - 2 - Math.sqrt(n[i] / top) * (ht - 6)))
    c.strokeStyle = color
    c.lineWidth = 1.3
    c.stroke()
  }
}

function dial(id: string, value: number, name: string, temp: number | null, ticks: number[], spin: number) {
  const { g, w } = pen($(id) as HTMLCanvasElement)
  const c = w / 2, T = Math.PI * 2, from = Math.PI * 0.75, span = Math.PI * 1.5
  g.translate(c, c)
  const ring = (r: number, a: number, b: number, width: number, color: string) => { g.beginPath(); g.arc(0, 0, r, a, b); g.lineWidth = width; g.strokeStyle = color; g.stroke() }
  ring(c - 8, from, from + span, 6, '#0b2c41')
  ring(c - 8, from, from + span * Math.max(0.004, value / 100), 6, value > 90 ? '#ffad42' : '#38c6ff')
  for (let i = 0; i <= 40; i++) {
    const a = from + (span * i) / 40, r = c - 14, l = i % 10 ? 2.5 : 5
    g.beginPath(); g.moveTo(Math.cos(a) * r, Math.sin(a) * r); g.lineTo(Math.cos(a) * (r - l), Math.sin(a) * (r - l)); g.lineWidth = 1; g.strokeStyle = '#2b7ba6'; g.stroke()
  }
  ticks.forEach((v, i) => { // one segment for each core
    const a = (T * i) / ticks.length - T / 4
    ring(c - 25, a + 0.04, a + T / ticks.length - 0.04, 3, `rgba(80,205,255,${0.14 + (v / 100) * 0.86})`)
  })
  ring(c - 2, spin, spin + 0.7, 1.5, '#38c6ff')
  ring(c - 2, spin + Math.PI, spin + Math.PI + 0.7, 1.5, '#38c6ff')
  g.textAlign = 'center'
  g.fillStyle = '#d8f1ff'
  g.font = `600 ${w * 0.2}px "Chakra Petch"`
  g.fillText(`${Math.round(value)}%`, 0, 5)
  g.fillStyle = '#8fb9d0'
  g.font = '12px "Chakra Petch"'
  g.fillText(name + (temp ? ` ${Math.round(temp)}°` : ''), 0, c - 8)
}

let spin = 0
export function drawDials(dt: number) {
  if (!to || !$('#left').offsetParent) return
  const k = 1 - Math.exp(-dt * 4)
  now.cpu += (to.cpu - now.cpu) * k
  now.gpu += ((to.gpu?.util ?? 0) - now.gpu) * k
  now.cores = to.cores.map((v: number, i: number) => (now.cores[i] ?? 0) + (v - (now.cores[i] ?? 0)) * k)
  spin += dt * (0.4 + now.cpu / 25)
  dial('#dial-cpu', now.cpu, 'CPU', to.cpu_temp, now.cores, spin)
  if (to.gpu) dial('#dial-gpu', now.gpu, 'GPU', to.gpu.temp, Array.from({ length: 16 }, (_, i) => (i / 16 < to.gpu.used / to.gpu.total ? 80 : 0)), -spin)
}

export function drawWave(canvas: HTMLCanvasElement, wave: Uint8Array) {
  const { g, w, h: ht } = pen(canvas)
  const n = Math.floor(w / 5)
  for (let i = 0; i < n; i++) {
    let peak = 0
    const at = Math.floor((i / n) * wave.length), step = Math.floor(wave.length / n) || 1
    for (let j = 0; j < step; j++) peak = Math.max(peak, Math.abs(wave[at + j] - 128) / 128)
    const y = Math.max(1.5, Math.min(1, peak * 3) * ht * 0.48)
    g.fillStyle = `rgba(79,227,165,${0.35 + Math.min(0.65, peak * 3)})`
    g.fillRect(i * 5, ht / 2 - y, 2.5, y * 2)
  }
}
