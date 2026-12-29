// The list of / commands above the message box, and finding the command in what is typed.
import { h } from './dom'

/** Something that can follow a command: a chat, a model, a number. `fill`: choosing it only types it out. */
export type Value = { value: string; does?: string; id?: string; fill?: boolean }
export type Command = {
  name: string; also?: string[]; args?: string; does: string; key?: string
  values?: () => Value[]
  /** It can't do anything without a value, so choosing it opens the list of them. */
  needs?: string
  /** Find values by any part of them, not only by their start. */
  anywhere?: boolean
  /** Returns false when it could not be done, and the text should stay. Without `run`, the core does it. */
  run?: (arg: string, id?: string) => unknown
}
type Row = { text: string; name: string; more?: string; does?: string; key?: string; now: () => void }

export class Commands {
  private rows: Row[] = []
  private picked = -1
  constructor(private input: HTMLTextAreaElement, private list: HTMLElement, private all: Command[], private warn: (text: string) => void, private send: () => void) {}

  find(name: string) { return this.all.find((c) => c.name === name || c.also?.includes(name)) }

  /** Do what `text` says. 'no': it is an ordinary message. 'keep': it stays in the box. */
  take(text: string): 'no' | 'done' | 'keep' {
    const m = /^\/([a-z]+)(?:\s+([\s\S]*))?$/i.exec(text.trim())
    if (!m) return 'no'
    const c = this.find(m[1].toLowerCase()), arg = m[2]?.trim() ?? ''
    if (!c && arg) return 'no'
    if (!c) { this.warn(`There is no command /${m[1]}. Type / to see them all.`); return 'keep' }
    if (!c.run) return 'no'
    if (arg && !c.args) { this.warn(`/${c.name} takes nothing after it.`); return 'keep' }
    if (!arg && c.needs) { this.open(c); return 'keep' }
    return c.run(arg) === false ? 'keep' : 'done'
  }

  /** Show what fits the text in the box. */
  draw() {
    const typed = this.input.value, gap = typed.search(/\s/)
    this.rows = []
    let pick = -1
    if (/^\/[^\n]*$/.test(typed)) {
      const word = typed.slice(1, gap < 0 ? undefined : gap).toLowerCase()
      if (gap < 0) {
        for (const c of this.all) {
          const name = [c.name, ...(c.also ?? [])].find((n) => n.startsWith(word))
          if (name) this.rows.push({ text: `/${name}${c.args ? ' ' : ''}`, name: `/${name}`, more: word ? c.args : [...(c.also ?? []).map((n) => `/${n}`), c.args ?? ''].join(' ').trim(), does: c.does, key: c.key,
            now: () => (c.values && (c.needs || !c.run) ? this.open(c) : this.go(() => c.run!(''))) })
        }
        // Nothing is picked once a whole command is typed, so that Enter sends it as it is.
        if (!this.find(word)) pick = 0
      } else {
        const c = this.find(word), rest = typed.slice(gap).trim().toLowerCase()
        const fits = (v: Value) => (c!.anywhere ? `${v.value} ${v.does ?? ''}`.toLowerCase().includes(rest) : v.value.toLowerCase().startsWith(rest))
        const values = c?.values?.() ?? []
        for (const v of values.filter(fits)) {
          const text = `/${word} ${v.value}`
          this.rows.push({ text, name: v.value, does: v.does, now: () => (v.fill ? this.type(text) : c!.run ? this.go(() => c!.run!(v.value, v.id)) : (this.type(text), this.send())) })
        }
        if (rest && !values.some((v) => v.value.toLowerCase() === rest)) pick = 0
      }
    }
    this.list.replaceChildren(...this.rows.map((r, i) => h('li', { id: `command-${i}`, role: 'option', onmousedown: (e: Event) => e.preventDefault(), onclick: () => r.now() },
      h('b', {}, r.name, r.more && h('i', {}, ` ${r.more}`)), h('span', {}, r.does), r.key && h('kbd', {}, r.key))))
    this.pick(this.rows.length ? pick : -1)
  }
  close() { this.rows = []; this.pick(-1) }

  /** The keys that work the list while it is open. Returns whether it used this one. */
  key(e: KeyboardEvent) {
    const n = this.rows.length
    if (!n || e.isComposing || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return false
    if (e.key === 'ArrowDown') this.pick((this.picked + 1) % n)
    else if (e.key === 'ArrowUp') this.pick(this.picked < 1 ? n - 1 : this.picked - 1)
    else if (e.key === 'Escape') this.close()
    else if (e.key === 'Tab') { const { text } = this.rows[Math.max(this.picked, 0)]; this.type(text, text.endsWith(' ')) }
    else if (e.key === 'Enter' && this.picked >= 0) this.rows[this.picked].now()
    else return false
    e.preventDefault()
    e.stopPropagation() // Esc would also stop the reply
    return true
  }

  /** Type a command out, and list what can follow it. */
  private open(c: Command) {
    if (c.needs && !c.values!().length) return this.warn(c.needs)
    this.type(`/${c.name} `, true)
  }
  private type(text: string, more = false) {
    this.input.value = text
    this.input.dispatchEvent(new Event('input'))
    if (!more) this.close()
    this.input.focus()
  }
  private go(run: () => unknown) { this.type(''); run() }

  private pick(i: number) {
    this.picked = i
    this.list.hidden = !this.rows.length
    ;[...this.list.children].forEach((el, n) => el.setAttribute('aria-selected', String(n === i)))
    if (i < 0) this.input.removeAttribute('aria-activedescendant')
    else { this.input.setAttribute('aria-activedescendant', `command-${i}`); this.list.children[i].scrollIntoView({ block: 'nearest' }) }
  }
}
