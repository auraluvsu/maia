// The holographic core: one WebGL scene behind the whole interface.
import * as THREE from 'three'
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js'

export type Mood = 'booting' | 'idle' | 'listening' | 'thinking' | 'working' | 'speaking' | 'offline'
type Look = { color: number; accent: number; spin: number; energy: number; glow: number; sweep: number }
const LOOKS: Record<Mood, Look> = {
  booting: { color: 0x1c7fc4, accent: 0x49d8ff, spin: 2.4, energy: 0.5, glow: 0.5, sweep: 1 },
  idle: { color: 0x1a9fff, accent: 0xffa53a, spin: 0.45, energy: 0.16, glow: 0.8, sweep: 0 },
  listening: { color: 0x3df0e0, accent: 0xeafffb, spin: 0.7, energy: 0.3, glow: 1.05, sweep: 0 },
  thinking: { color: 0x3f8cff, accent: 0xa9d4ff, spin: 2.6, energy: 0.62, glow: 1.0, sweep: 0.6 },
  working: { color: 0x22a8ff, accent: 0xffa53a, spin: 1.7, energy: 0.42, glow: 1.0, sweep: 1 },
  speaking: { color: 0x2fc4ff, accent: 0xffb861, spin: 0.9, energy: 0.3, glow: 1.1, sweep: 0 },
  offline: { color: 0x9c2b2b, accent: 0xff5a44, spin: 0.08, energy: 0.03, glow: 0.45, sweep: 0 },
}

const NOISE = /* glsl */ `
vec4 perm(vec4 x){return mod(((x*34.)+1.)*x,289.);}
float noise(vec3 p){vec3 a=floor(p),d=p-a;d=d*d*(3.-2.*d);vec4 b=a.xxyy+vec4(0,1,0,1);vec4 k1=perm(b.xyxy),k2=perm(k1.xyxy+b.zzww);
vec4 c=k2+a.zzzz;vec4 k3=perm(c),k4=perm(c+1.);vec4 o1=fract(k3/41.),o2=fract(k4/41.);vec4 o3=o2*d.z+o1*(1.-d.z);vec2 o4=o3.yw*d.x+o3.xz*(1.-d.x);return o4.y*d.y+o4.x*(1.-d.y);}`
const FLAT = /* glsl */ `varying vec2 p;void main(){p=uv*2.-1.;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`

const SPHERE_V = /* glsl */ `${NOISE}
attribute float seed;uniform float uTime,uLevel,uEnergy,uForm,uPx;varying float vA;varying float vHot;
void main(){vec3 n=normalize(position);
float a=noise(n*2.1+uTime*.35),b=noise(n*5.3-uTime*.8);
float lift=(a-.5)*(.16+uEnergy*.42)+(b-.5)*(.03+uLevel*.55);
float r=1.+lift+uLevel*.07;
vec3 far=n*(3.2+seed*4.)+vec3(sin(seed*40.),cos(seed*31.),sin(seed*23.))*1.4;
vec3 q=mix(far,n*r,smoothstep(seed*.45,.55+seed*.45,uForm));
vec4 mv=modelViewMatrix*vec4(q,1.);vec3 nn=normalize(normalMatrix*n);
float rim=1.-abs(nn.z);vHot=clamp(lift*3.2+uLevel*.35,0.,1.);
vA=(.16+.84*pow(rim,1.7))*(nn.z<0.?.45:1.)*(.45+.55*seed);
gl_PointSize=uPx*(.7+seed*1.1+vHot*1.3)*(5./-mv.z);gl_Position=projectionMatrix*mv;}`
const SPHERE_F = /* glsl */ `uniform vec3 uColor;varying float vA;varying float vHot;
void main(){float d=length(gl_PointCoord-.5);if(d>.5)discard;float s=smoothstep(.5,.0,d);
gl_FragColor=vec4(mix(uColor,vec3(.86,.97,1.),vHot*.8)*1.25,s*min(1.,vA*1.25));}`

// Every flat instrument ring, drawn in polar coordinates so it stays sharp at any size.
const RINGS_F = /* glsl */ `varying vec2 p;uniform vec3 uColor,uAccent;uniform float uPhase,uLevel,uSweep,uForm,uWork,uTime;
const float TAU=6.2831853;
float band(float r,float c,float w){float f=fwidth(r);return smoothstep(w+f,w-f*.2,abs(r-c));}
float arc(float a,float from,float len){float x=fract((a-from)/TAU);float f=fwidth(x);f=f>.4?.001:f;return smoothstep(0.,f+.0008,x)*smoothstep(len+f+.0008,len,x);}
float dash(float a,float n,float duty){float x=fract(a/TAU*n);float f=min(fwidth(a/TAU*n),.5);return smoothstep(duty+f,duty-f,abs(x-.5)*2.);}
void main(){float r=length(p)*2.35;float a=atan(p.y,p.x);float inside=step(r,2.3);
float f=clamp(uForm*1.6-r*.3,0.,1.);vec3 c=vec3(0.);
c+=uColor*band(r,1.32,.004)*.55;
c+=uColor*band(r,1.40,.026)*dash(a+uPhase*.35,120.,.32)*.6;
c+=uColor*band(r,1.40,.036)*dash(a+uPhase*.35,12.,.035)*1.6;
float t=a-uPhase*.8;
c+=uColor*band(r,1.525,.030)*(arc(t,0.,.21)+arc(t,2.5,.13)+arc(t,4.2,.17))*.62;
c+=uColor*band(r,1.575,.004)*arc(-t*1.,1.,.72)*.9;
float o=a+uPhase*1.25;
c+=uAccent*band(r,1.635,.013)*(arc(o,0.,.09+uWork*.16)+arc(o,3.3,.045))*1.35;
c+=uColor*band(r,1.74,.003)*.4;
c+=uColor*band(r,1.79,.034)*dash(a-uPhase*.16,72.,.12)*.5;
c+=uColor*band(r,1.865,.016)*(arc(a-uPhase*.5,.6,.12)+arc(a-uPhase*.5,3.74,.12))*.9;
float bars=.5+.5*sin(floor(a/TAU*96.)*12.9898+uTime*6.);
c+=uColor*step(1.945,r)*step(r,1.95+.16*bars*uLevel)*dash(a,96.,.42)*.8;
c+=uColor*band(r,2.16,.0025)*.24;
c+=uAccent*band(r,2.16,.012)*(arc(a+uPhase*.22,1.2,.012)+arc(a+uPhase*.22,2.77,.012)+arc(a+uPhase*.22,4.34,.012)+arc(a+uPhase*.22,5.91,.012));
float s=fract((a+uPhase*1.7)/TAU);
c+=uColor*pow(1.-s,9.)*.3*uSweep*smoothstep(1.05,1.2,r)*smoothstep(1.95,1.8,r);
gl_FragColor=vec4(c*f*inside,1.);}`

const GLOW_F = /* glsl */ `varying vec2 p;uniform vec3 uColor;uniform float uLevel,uGlow,uForm;
void main(){float r=length(p);float g=exp(-r*r*46.)*(.34+uLevel*.6)+exp(-r*r*7.)*.10+exp(-pow((r-.41)*16.,2.))*.10;
vec3 c=mix(uColor,vec3(.85,.97,1.),exp(-r*r*70.)*.8);gl_FragColor=vec4(c*g*uGlow*uForm*smoothstep(1.,.6,r),1.);}`

const FLOOR_F = /* glsl */ `varying vec2 p;uniform vec3 uColor,uAccent;uniform float uTime,uLevel,uForm;
float line(float x,float w){float f=fwidth(x);return smoothstep(w+f,w,abs(x));}
void main(){float r=length(p),a=atan(p.y,p.x);float fade=smoothstep(1.,.12,r)*smoothstep(.02,.1,r);
float k=r*13.-uTime*.22;float w=abs(fract(k)-.5);float rings=line(.5-w,.018)*(.3+.7*step(.25,fract(a/6.2831853*(6.+floor(k))+floor(k)*.37)));
float spokes=line(abs(fract(a/6.2831853*36.)-.5)*r,.0022)*.28;
float wave=exp(-pow((r-fract(uTime*.16))*22.,2.))*(.35+uLevel);
gl_FragColor=vec4((uColor*(rings*.8+spokes+wave*.55)+uAccent*rings*step(.985,fract(sin(floor(k)*91.)*43.+a*.2))*.7+uColor*exp(-r*r*34.)*.42)*fade*uForm,1.);}`

const BEAM_F = /* glsl */ `varying vec2 p;uniform vec3 uColor;uniform float uTime,uLevel,uForm;
void main(){float x=abs(p.x),y=p.y*.5+.5;float g=exp(-x*x*(60.+y*160.))*.5+exp(-x*42.)*.45;
g*=pow(1.-y,1.5)*(.55+uLevel*.8)*(.93+.07*sin(y*46.-uTime*7.));gl_FragColor=vec4(uColor*g*uForm,1.);}`

const ORBIT_V = /* glsl */ `attribute float seed;uniform float uPhase,uPx,uForm;uniform float uR,uDir;varying float vA;
void main(){float a=position.x;float lead=fract((a-uPhase*uDir)/6.2831853);
float w=(fract(seed*71.)-.5);vec3 q=vec3(cos(a)*uR,sin(a)*uR,0.)*(1.+w*.035);q.z+=(fract(seed*133.)-.5)*.05;
vA=(.1+.9*pow(uDir>0.?1.-lead:lead,3.))*uForm*(.4+.6*seed);
vec4 mv=modelViewMatrix*vec4(q,1.);gl_PointSize=uPx*(.7+seed*1.4)*(5./-mv.z);gl_Position=projectionMatrix*mv;}`
const ORBIT_F = /* glsl */ `uniform vec3 uTint;varying float vA;void main(){float d=length(gl_PointCoord-.5);gl_FragColor=vec4(uTint*1.5,smoothstep(.5,.05,d)*vA);}`

const DUST_V = /* glsl */ `attribute float seed;uniform float uTime,uPx;varying float vA;
void main(){vec3 q=position;q.y=mod(q.y+uTime*(.03+seed*.05)+5.,10.)-5.;q.x+=sin(uTime*.2+seed*30.)*.15;vec4 mv=modelViewMatrix*vec4(q,1.);
vA=(.12+.3*seed)*(.6+.4*sin(uTime*(.5+seed)+seed*60.));gl_PointSize=uPx*(.6+seed)*(5./-mv.z);gl_Position=projectionMatrix*mv;}`

export class Scene {
  mood: Mood = 'booting'
  level = 0 // loudness of whoever is talking, 0 to 1
  dim = false // something is open in front of the core
  calm = false // draw fewer frames than the screen can show
  fps = 0
  frameMs = 0
  private renderer: THREE.WebGLRenderer
  private composer: EffectComposer
  private bloom: UnrealBloomPass
  private camera = new THREE.PerspectiveCamera(35, 1, 0.1, 60)
  private core = new THREE.Group()
  private cage: THREE.LineSegments
  private shell: THREE.Points
  private orbits: THREE.Points[] = []
  private u: Record<string, { value: any }>
  private look = { ...LOOKS.booting, c: new THREE.Color(LOOKS.booting.color), a: new THREE.Color(LOOKS.booting.accent) }
  private offset = { x: 0, y: 0 }
  private mouse = { x: 0, y: 0 }
  private smooth = 0
  private size = 1
  private scale = 1

  constructor(private canvas: HTMLCanvasElement, private stage: HTMLElement, high: boolean) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'high-performance' })
    this.renderer.setClearColor(0x000102)
    this.scale = high ? 1 : 0.7
    this.u = {
      uTime: { value: 0 }, uLevel: { value: 0 }, uEnergy: { value: 0.3 }, uForm: { value: 0 }, uPhase: { value: 0 }, uSweep: { value: 0 },
      uWork: { value: 0 }, uGlow: { value: 1 }, uPx: { value: 2 }, uColor: { value: this.look.c }, uAccent: { value: this.look.a },
    }
    const scene = new THREE.Scene()
    const add = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending }
    const flat = (frag: string, w: number, h: number) =>
      new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.ShaderMaterial({ ...add, side: THREE.DoubleSide, uniforms: this.u, vertexShader: FLAT, fragmentShader: frag }))
    const points = (n: number, at: (i: number, seed: number) => [number, number, number], v: string, f: string, extra = {}) => {
      const pos = new Float32Array(n * 3), seeds = new Float32Array(n)
      for (let i = 0; i < n; i++) { seeds[i] = Math.random(); pos.set(at(i, seeds[i]), i * 3) }
      const g = new THREE.BufferGeometry()
      g.setAttribute('position', new THREE.BufferAttribute(pos, 3))
      g.setAttribute('seed', new THREE.BufferAttribute(seeds, 1))
      const m = new THREE.Points(g, new THREE.ShaderMaterial({ ...add, uniforms: { ...this.u, ...extra }, vertexShader: v, fragmentShader: f }))
      m.frustumCulled = false
      return m
    }
    const n = high ? 9000 : 4500
    this.shell = points(n, (i) => {
      const y = 1 - (2 * (i + 0.5)) / n, r = Math.sqrt(1 - y * y), a = i * Math.PI * (3 - Math.sqrt(5))
      return [Math.cos(a) * r, y, Math.sin(a) * r]
    }, SPHERE_V, SPHERE_F)
    this.cage = new THREE.LineSegments(new THREE.WireframeGeometry(new THREE.IcosahedronGeometry(0.8, 3)),
      new THREE.LineBasicMaterial({ ...add, color: 0xffffff, opacity: 0.1 }))
    this.core.add(flat(GLOW_F, 4.8, 4.8), this.cage, this.shell)
    const orbit = (r: number, tilt: [number, number, number], dir: number, accent: boolean) => {
      const o = points(1500, (i) => [(i / 1500) * Math.PI * 2, 0, 0], ORBIT_V, ORBIT_F, { uR: { value: r }, uDir: { value: dir }, uTint: accent ? this.u.uAccent : this.u.uColor })
      o.rotation.set(...tilt)
      this.orbits.push(o)
      this.core.add(o)
    }
    orbit(1.5, [1.22, 0.42, 0], 1, true)
    orbit(1.68, [1.38, -0.5, 0], -1, false)
    const rings = flat(RINGS_F, 4.7, 4.7)
    rings.position.z = -0.5
    this.core.add(rings)
    this.core.position.y = 0.18
    const floor = flat(FLOOR_F, 9, 9)
    floor.rotation.x = -Math.PI / 2 + 0.06
    floor.position.y = -2.0
    const beam = flat(BEAM_F, 1.7, 2.7)
    beam.position.set(0, -0.68, -0.3)
    const dust = points(420, () => [(Math.random() - 0.5) * 18, (Math.random() - 0.5) * 10, -Math.random() * 8], DUST_V, SPHERE_F.replace('varying float vHot;', 'const float vHot=0.;'))
    scene.add(dust, floor, beam, this.core)
    this.camera.position.z = 9

    this.composer = new EffectComposer(this.renderer)
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.5, 0.5, 0.1)
    this.composer.addPass(new RenderPass(scene, this.camera))
    this.composer.addPass(this.bloom)
    this.composer.addPass(new OutputPass())
    addEventListener('resize', () => this.resize())
    addEventListener('pointermove', (e) => { this.mouse.x = e.clientX / innerWidth - 0.5; this.mouse.y = e.clientY / innerHeight - 0.5 })
    this.resize()
    this.place(1)
    this.loop()
  }

  private resize() {
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5) * this.scale)
    this.renderer.setSize(innerWidth, innerHeight, false)
    this.composer.setPixelRatio(this.renderer.getPixelRatio())
    this.composer.setSize(innerWidth, innerHeight)
    this.bloom.setSize((innerWidth * this.renderer.getPixelRatio()) / 2, (innerHeight * this.renderer.getPixelRatio()) / 2)
    this.camera.aspect = innerWidth / innerHeight
    this.stageRect = this.stage.getBoundingClientRect()
  }
  private stageRect = new DOMRect()

  /** Keep the core in the middle of the stage, wherever the panels leave it. */
  private place(k: number) {
    const s = this.stageRect
    this.offset.x += (innerWidth / 2 - (s.x + s.width / 2) - this.offset.x) * k
    this.offset.y += (innerHeight / 2 - (s.y + s.height / 2) - this.offset.y) * k
    // 5 world units must fit in the stage's shorter side.
    const perUnit = innerHeight / (2 * Math.tan((35 * Math.PI) / 360) * 9)
    const want = (Math.min(s.width, s.height * 1.04) / 4.9 / perUnit) * (this.dim ? 0.8 : 1)
    this.size += (want - this.size) * k
    this.camera.zoom = Math.max(0.1, this.size)
    this.camera.setViewOffset(innerWidth, innerHeight, this.offset.x, this.offset.y, innerWidth, innerHeight)
  }

  /** Runs at the screen's refresh rate. With `calm` it is the lowest even fraction of that
   *  which is still about 60 or more: 70 on a 280 Hz screen. */
  private loop() {
    let last = 0, then = 0, count = 0, frames = 0, since = 0, busy = 0
    let gap = 1000 / 60
    const gaps: number[] = []
    const tick = (now: number) => {
      requestAnimationFrame(tick)
      const d = now - last
      last = now
      if (d > 0 && d < 60) {
        gaps.push(d)
        if (gaps.length > 40) { gap = [...gaps].sort((a, b) => a - b)[20]; gaps.length = 0 }
      }
      if (this.calm && ++count % Math.max(1, Math.floor(1000 / gap / 59)) !== 0) return
      const dt = Math.min(0.1, (now - then) / 1000)
      then = now
      const t = performance.now()
      this.frame(dt)
      busy += performance.now() - t
      frames++
      if (now - since > 1000) {
        this.fps = Math.round((frames * 1000) / (now - since))
        this.frameMs = busy / frames
        frames = busy = 0
        since = now
        this.stageRect = this.stage.getBoundingClientRect()
      }
      for (const f of this.onFrame) f(dt)
    }
    requestAnimationFrame(tick)
  }
  onFrame: ((dt: number) => void)[] = []

  private frame(dt: number) {
    const to = LOOKS[this.mood], l = this.look, u = this.u
    const k = 1 - Math.exp(-dt * 3.2)
    for (const key of ['spin', 'energy', 'glow', 'sweep'] as const) l[key] += (to[key] - l[key]) * k
    l.c.lerp(tmp.setHex(to.color), k)
    l.a.lerp(tmp.setHex(to.accent), k)
    this.smooth += (this.level - this.smooth) * (1 - Math.exp(-dt * (this.level > this.smooth ? 26 : 9)))
    u.uTime.value += dt * (0.6 + l.energy * 1.6)
    u.uPhase.value += dt * l.spin * 0.55
    u.uLevel.value = this.smooth
    u.uEnergy.value = l.energy
    u.uSweep.value = l.sweep
    u.uGlow.value = l.glow
    u.uWork.value += ((this.mood === 'working' ? 1 : 0) - u.uWork.value) * k
    u.uForm.value += ((this.mood === 'booting' ? 0.62 : 1) - u.uForm.value) * (1 - Math.exp(-dt * 1.3))
    u.uPx.value = 3.1 * this.renderer.getPixelRatio() * this.size * (innerHeight / 950)
    this.shell.rotation.y += dt * l.spin * 0.22
    this.cage.rotation.y -= dt * l.spin * 0.3
    this.cage.rotation.x += dt * l.spin * 0.08
    ;(this.cage.material as THREE.LineBasicMaterial).color.copy(l.c)
    this.cage.scale.setScalar(1 + this.smooth * 0.16)
    this.orbits[0].rotation.z += dt * l.spin * 0.07
    this.orbits[1].rotation.z -= dt * l.spin * 0.05
    this.core.rotation.y += (this.mouse.x * 0.24 - this.core.rotation.y) * k
    this.core.rotation.x += (this.mouse.y * 0.16 - this.core.rotation.x) * k
    this.bloom.strength = 0.3 + l.glow * 0.2 + this.smooth * 0.35
    this.place(1 - Math.exp(-dt * 6))
    this.composer.render(dt)
  }
}
const tmp = new THREE.Color()
