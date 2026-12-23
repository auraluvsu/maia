// Aurora's voice and your microphone, with the loudness of each for the graphics.
export class Sound {
  onLine: (text: string) => void = () => {}
  onQuiet: () => void = () => {}
  private ctx = new AudioContext({ latencyHint: 'playback' }) // steady matters more than instant
  private out = this.ctx.createAnalyser()
  private queue: { source: AudioBufferSourceNode; timers: number[] }[] = []
  private until = 0
  private mic: { stream: MediaStream; ctx: AudioContext; node: AudioWorkletNode; analyser: AnalyserNode; chunks: Float32Array[] } | null = null
  private bins = new Uint8Array(1024)

  constructor() {
    this.out.fftSize = 1024
    this.out.connect(this.ctx.destination)
  }
  get speaking() { return this.queue.length > 0 }
  get listening() { return this.mic !== null }

  /** `parts` are the sentences in the clip, for the caption; `pause` is the silence after it. */
  play(pcm: string, rate: number, parts: string[], pause = 0.25) {
    const bytes = Uint8Array.fromBase64(pcm) // decoding it in JavaScript held up drawing for 50 ms
    const samples = new Int16Array(bytes.buffer)
    if (!samples.length) return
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
    const timers = parts.map((p) => {
      const when = at - this.ctx.currentTime + buffer.duration * before / total
      before += p.length
      return window.setTimeout(() => this.onLine(p), when * 1000)
    })
    const item = { source, timers }
    this.queue.push(item)
    source.onended = () => {
      this.queue = this.queue.filter((q) => q !== item)
      if (!this.queue.length) this.onQuiet()
    }
  }

  hush() {
    const had = this.queue.length > 0
    for (const q of this.queue) { q.timers.forEach(clearTimeout); q.source.onended = null; q.source.stop() }
    this.queue = []
    this.until = 0
    if (had) this.onQuiet()
  }

  async listen() {
    if (this.mic) return
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
    const ctx = new AudioContext({ sampleRate: 16000 })
    await ctx.audioWorklet.addModule('/recorder.js')
    const input = ctx.createMediaStreamSource(stream), node = new AudioWorkletNode(ctx, 'recorder', { numberOfOutputs: 0 }), analyser = ctx.createAnalyser()
    analyser.fftSize = 1024
    const chunks: Float32Array[] = []
    node.port.onmessage = (e) => { if (chunks.length < 16000 * 120 / 128) chunks.push(e.data) }
    input.connect(analyser)
    input.connect(node)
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
  read(): { wave: Uint8Array; level: number } {
    const from = this.mic?.analyser ?? (this.speaking ? this.out : null)
    if (!from) return { wave: this.bins.fill(128), level: 0 }
    from.getByteTimeDomainData(this.bins)
    let sum = 0
    for (const b of this.bins) sum += ((b - 128) / 128) ** 2
    return { wave: this.bins, level: Math.min(1, Math.sqrt(sum / this.bins.length) * (this.mic ? 6 : 4)) }
  }
}
