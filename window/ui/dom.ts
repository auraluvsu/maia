import { marked } from 'marked'
import DOMPurify from 'dompurify'

type Kid = Node | string | null | undefined | false
export const $ = <T extends HTMLElement = HTMLElement>(q: string, root: ParentNode = document) => root.querySelector(q) as T
/** Build an element. Text is always text, never HTML. */
export function h(spec: string, props: Record<string, any> = {}, ...kids: Kid[]): HTMLElement {
  const [tag, ...cls] = spec.split('.')
  const el = document.createElement(tag || 'div')
  if (cls.length) el.className = cls.join(' ')
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k in el && !k.startsWith('aria')) (el as any)[k] = v
    else el.setAttribute(k, v)
  }
  el.append(...(kids.filter((x) => x !== null && x !== undefined && x !== false) as (Node | string)[]))
  return el
}
/** Markdown to clean HTML. No pictures: they could call out to the internet. */
export function markdown(el: HTMLElement, text: string) {
  el.innerHTML = DOMPurify.sanitize(marked.parse(text, { async: false, gfm: true, breaks: true }) as string,
    { FORBID_TAGS: ['img', 'style', 'form', 'input', 'button', 'iframe', 'video', 'audio', 'svg'], FORBID_ATTR: ['style', 'id', 'class'] })
}
export const bytes = (n: number) => { const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1000 && i < 4) { n /= 1024; i++ } return `${n < 10 && i ? n.toFixed(1) : Math.round(n)} ${u[i]}` }
export function when(iso: string) {
  const d = new Date(iso.length === 10 ? iso + 'T00:00' : iso), now = new Date()
  const day = new Date(d).setHours(0, 0, 0, 0) - new Date(now).setHours(0, 0, 0, 0)
  const n = Math.round(day / 864e5), time = iso.length > 10 ? ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''
  return (n === 0 ? 'Today' : n === 1 ? 'Tomorrow' : n === -1 ? 'Yesterday' : d.toLocaleDateString([], { day: 'numeric', month: 'short', ...(d.getFullYear() !== now.getFullYear() && { year: 'numeric' }) })) + time
}
/** A canvas sized for the screen's pixels, with its context and CSS size. */
export function pen(c: HTMLCanvasElement) {
  const r = devicePixelRatio, w = c.clientWidth, hgt = c.clientHeight
  if (c.width !== Math.round(w * r) || c.height !== Math.round(hgt * r)) { c.width = Math.round(w * r); c.height = Math.round(hgt * r) }
  const g = c.getContext('2d')!
  g.setTransform(r, 0, 0, r, 0, 0)
  g.clearRect(0, 0, w, hgt)
  return { g, w, h: hgt }
}
