// Showing an artifact. Apps and pictures run in a sandboxed frame (see electron/main.cjs);
// the other kinds are data that this page draws itself.
import { h, markdown } from './dom'

// (The "a-" is there because a host of digits only, like 651784, is read as an IP address.)
const COLORS = ['#38c6ff', '#ffad42', '#4fe3a5', '#b79bff', '#ff7d90', '#f2e36b', '#6f9dff', '#e58be0']

export async function showArtifact(box: HTMLElement, art: any, fix: (problem: string) => void) {
  box.className = 'art'
  try {
    if (art.kind === 'document') { box.classList.add('md'); box.replaceChildren(); markdown(box, art.content) }
    else if (art.kind === 'code') box.replaceChildren(h('pre', {}, art.content))
    else if (art.kind === 'app' || art.kind === 'image') box.replaceChildren(h('iframe', { src: `artifact://a-${art.id}/?v=${art.version}`, title: art.title, sandbox: 'allow-scripts allow-pointer-lock' }))
    else if (art.kind === 'chart') await chart(box, art)
    else if (art.kind === 'diagram') await diagram(box, art)
  } catch (e: any) {
    const why = String(e.message ?? e).slice(0, 400)
    box.replaceChildren(h('p.fail', {}, `This ${art.kind} can't be drawn: ${why}`), h('div.buttons', {}, h('button.btn.main', { onclick: () => fix(why) }, 'Ask Aurora to fix it')))
  }
}

async function chart(box: HTMLElement, art: any) {
  const { Chart, registerables } = await import('chart.js')
  Chart.register(...registerables)
  Chart.defaults.color = '#a9cfe2'
  Chart.defaults.borderColor = '#0f3550'
  Chart.defaults.font.family = 'Chakra Petch'
  Chart.defaults.font.size = 13
  const c = JSON.parse(art.content), canvas = document.createElement('canvas')
  const round = ['pie', 'doughnut', 'polarArea'].includes(c.type)
  ;(c.data.datasets ?? []).forEach((d: any, i: number) => {
    const color = COLORS[i % COLORS.length], line = ['line', 'scatter', 'radar', 'bubble'].includes(d.type ?? c.type)
    d.backgroundColor = round ? (d.data ?? []).map((_: any, j: number) => COLORS[j % COLORS.length]) : line ? color + '30' : color
    d.borderColor = round ? '#04111d' : color
    d.borderWidth = line || round ? 2 : 0
    if (line) d.pointBackgroundColor = color
  })
  const o = (c.options ??= {})
  o.responsive = true
  o.maintainAspectRatio = false
  o.plugins ??= {}
  o.plugins.legend = { ...o.plugins.legend, display: round || (c.data.datasets?.length ?? 0) > 1 }
  o.plugins.title = { display: false }
  for (const s of Object.values(o.scales ?? {}) as any[]) { delete s.grid; if (s.ticks) delete s.ticks.color; if (s.title) delete s.title.color }
  box.replaceChildren(h('div.chartbox', {}, canvas))
  new Chart(canvas, c)
}

let count = 0
async function diagram(box: HTMLElement, art: any) {
  const mermaid = (await import('mermaid')).default
  mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'base', fontFamily: 'Chakra Petch', suppressErrorRendering: true, themeVariables: {
    darkMode: true, background: '#04111d', primaryColor: '#0b3550', primaryTextColor: '#d8f1ff', primaryBorderColor: '#38c6ff', lineColor: '#6cc9f0', secondaryColor: '#3f2a0c', tertiaryColor: '#07202f', textColor: '#d8f1ff', fontSize: '15px' } })
  const { svg } = await mermaid.render(`diagram${++count}`, art.content)
  const el = h('div.diagram')
  el.innerHTML = svg // made by Mermaid in strict mode, which cleans the labels
  box.replaceChildren(el)
}
