// Maia's voice and your microphone, with the loudness of each for the graphics.
async function microphone() {
  // Echo cancellation takes her own voice out, so that you can talk while she does.
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
  const ctx = new AudioContext({ sampleRate: 16000 })
  await ctx.audioWorklet.addModule('/recorder.js')
  const input = ctx.createMediaStreamSource(stream), node = new AudioWorkletNode(ctx, 'recorder', { numberOfOutputs: 0 }), analyser = ctx.createAnalyser()
  analyser.fftSize = 1024
  input.connect(analyser)
  input.connect(node)
  return { stream, ctx, node, analyser }
}

export class Sound {
  onLine: (text: string) => void = () => {}
  onQuiet: () => void = () => {}
  private ctx = new AudioContext({ latencyHint: 'playback', sampleRate: 24000 }) // steady matters more than instant; at the voices' own rate, pieces join without a click
  private out = this.ctx.createAnalyser()
  private volume = this.ctx.createGain()
  private ear: { stream: MediaStream; ctx: AudioContext; analyser: AnalyserNode } | null = null
  private opening = false
  private queue: AudioBufferSourceNode[] = []
  private captions: number[] = []
  private until = 0
  private mic: { stream: MediaStream; ctx: AudioContext; node: AudioWorkletNode; analyser: AnalyserNode; chunks: Float32Array[] } | null = null
  private bins = new Uint8Array(1024)

  constructor() {
    this.out.fftSize = 1024
    this.out.connect(this.volume)
    this.volume.connect(this.ctx.destination)
  }
  get speaking() { return this.queue.length > 0 }
  get listening() { return this.mic !== null }

  private loud = 1
  /** How loud her voice is, from 0 to 1. */
  setVolume(v: number) { this.loud = v; this.duck(false) }

  /** Lower her voice while it is unclear whether you are interrupting. */
  duck(on: boolean) { this.volume.gain.setTargetAtTime(on ? this.loud / 4 : this.loud, this.ctx.currentTime, 0.04) }

  /** Two soft notes: rising when a conversation starts, falling when it ends. */
  chime(up: boolean) {
    void this.ctx.resume()
    ;(up ? [660, 990] : [660, 440]).forEach((f, i) => {
      const o = this.ctx.createOscillator(), g = this.ctx.createGain(), t = this.ctx.currentTime + i * 0.09
      o.frequency.value = f
      g.gain.setValueAtTime(0, t)
      g.gain.linearRampToValueAtTime(0.07, t + 0.015)
      g.gain.exponentialRampToValueAtTime(0.0005, t + 0.28)
      o.connect(g).connect(this.ctx.destination)
      o.start(t)
      o.stop(t + 0.3)
    })
  }

  /** Keep the microphone open and pass on 64 ms of 16-bit 16 kHz audio at a time. */
  async open(send: (pcm: string, playing: boolean) => void) {
    if (this.ear || this.opening) return
    this.opening = true
    try {
      const { stream, ctx, node, analyser } = await microphone()
      let buffer = new Int16Array(1024), at = 0
      node.port.onmessage = (e) => {
        for (const x of e.data as Float32Array) buffer[at++] = Math.max(-1, Math.min(1, x)) * 32767
        if (at < buffer.length) return
        at = 0
        if (!this.mic) send(new Uint8Array(buffer.buffer).toBase64(), this.speaking)
      }
      stream.getTracks()[0].onended = () => { this.close(); this.onLost() }
      this.ear = { stream, ctx, analyser }
    } finally { this.opening = false }
  }
  close() {
    this.ear?.stream.getTracks().forEach((t) => t.stop())
    void this.ear?.ctx.close()
    this.ear = null
  }
  onLost: () => void = () => {}

  /** `parts` are the sentences that begin here, for the captions, and `seconds` how long they all take
   *  when more pieces follow; `pause` is the silence after it (on its own when there is no audio). */
  play(pcm: string, rate: number, parts: string[], pause = 0.25, seconds = 0) {
    const bytes = Uint8Array.fromBase64(pcm) // decoding it in JavaScript held up drawing for 50 ms
    const samples = new Int16Array(bytes.buffer)
    if (!samples.length) { this.until += pause; return }
    const buffer = this.ctx.createBuffer(1, samples.length, rate)
    const ch = buffer.getChannelData(0)
    for (let i = 0; i < samples.length; i++) ch[i] = samples[i] / 32768
    const source = this.ctx.createBufferSource()
    source.buffer = buffer
    source.connect(this.out)
    void this.ctx.resume()
    const at = Math.max(this.ctx.currentTime + 0.03, this.until)
    source.start(at)
    this.until = at + buffer.duration + pause
    const total = parts.reduce((n, p) => n + p.length, 0) || 1
    let before = 0
    if (parts.length) this.captions = this.captions.concat(parts.map((p) => {
      const when = at - this.ctx.currentTime + (seconds || buffer.duration) * before / total
      before += p.length
      return window.setTimeout(() => this.onLine(p), when * 1000)
    }))
    this.queue.push(source)
    source.onended = () => {
      this.queue = this.queue.filter((q) => q !== source)
      if (!this.queue.length) this.onQuiet()
    }
  }

  hush() {
    const had = this.queue.length > 0
    this.captions.forEach(clearTimeout)
    this.captions = []
    for (const q of this.queue) { q.onended = null; q.stop() }
    this.queue = []
    this.until = 0
    this.duck(false)
    if (had) this.onQuiet()
  }

  async listen() {
    if (this.mic) return
    const { stream, ctx, node, analyser } = await microphone()
    const chunks: Float32Array[] = []
    node.port.onmessage = (e) => { if (chunks.length < 16000 * 120 / 128) chunks.push(e.data) }
    this.mic = { stream, ctx, node, analyser, chunks }
  }

  /** Stop recording: 16-bit 16 kHz audio as base64, or '' if it was too short. */
  async finish(): Promise<string> {
    const mic = this.mic
    this.mic = null
    if (!mic) return ''
    mic.stream.getTracks().forEach((t) => t.stop())
    void mic.ctx.close()
    const length = mic.chunks.reduce((n, c) => n + c.length, 0)
    if (length < 16000 * 0.35) return ''
    const pcm = new Int16Array(length)
    let at = 0
    for (const c of mic.chunks) for (const x of c) pcm[at++] = Math.max(-1, Math.min(1, x)) * 32767
    const bytes = new Uint8Array(pcm.buffer)
    let text = ''
    for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768))
    return btoa(text)
  }

  /** The current waveform (bytes around 128) and its loudness from 0 to 1. */
  read(live = false): { wave: Uint8Array; level: number } {
    const from = this.mic?.analyser ?? (this.speaking ? this.out : live && this.ear ? this.ear.analyser : null)
    if (!from) return { wave: this.bins.fill(128), level: 0 }
    from.getByteTimeDomainData(this.bins)
    let sum = 0
    for (const b of this.bins) sum += ((b - 128) / 128) ** 2
    return { wave: this.bins, level: Math.min(1, Math.sqrt(sum / this.bins.length) * (from === this.out ? 4 : 6)) }
  }
}
