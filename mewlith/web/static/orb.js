// The animated assistant orb in the chat, in the launch intro's look: AutoMoto is a
// violet particle sphere, Mew a blue particle ring (around the sphere when both
// work). A compact orb replaces the "working" dots while a reply is worked on and
// swirls with the current step; a larger orb rises above the message box while you
// use voice typing (it follows your voice) or read aloud (it follows the speech).
//
// Loaded lazily by orb-bridge.js. Plain WebGL with a 2D canvas fallback and a still
// frame for reduced motion; frame rate capped, paused while the tab is hidden.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)

import { AGENT_RGB, AGENT_CSS, GLSL_COMMON, glslSound, glslTouch, GLOW_FS, glowContext, program, attribute, glowBlend, disposeGl,
  spherePoint, torusPoint, mat4Persp, mat4LookAt } from "./particles.js";

const VER = document.querySelector('meta[name="mewlith-version"]')?.content || "";
const q = (s) => encodeURIComponent(s);
const param = () => { try { return new URLSearchParams(location.search).get("orb") || ""; } catch { return ""; } };
const reducedMotion = () => { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } };

let L = null;            // orb-logic.js
let ready = null;        // loads logic + CSS once
let model = null;        // orb-logic model
let compact = null;      // { el, view }
let stage = null;        // { el, view, stop }
let live = null;         // polite live region
let raf = 0, lastDraw = NaN, t0 = performance.now();
const anim = { level: 0, swirl: 0, a: 1, m: 0, phaseA: 0, phaseS: 0, pulse: -10, last: NaN, bass: 0, mid: 0, high: 0 };
const bandsNow = { level: 0, bass: 0, mid: 0, high: 0 };
let T = null;            // touch-logic.js
let mic = null;          // { ctx, analyser, stream, bytes }
let stopFns = { listen: null, speak: null };

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src; s.onload = resolve; s.onerror = () => reject(new Error(`${src} did not load`));
    document.head.appendChild(s);
  });
}
function loadCss() {
  if (document.getElementById("mewlithOrbCss")) return Promise.resolve();
  return new Promise((resolve) => {
    const l = document.createElement("link");
    l.id = "mewlithOrbCss"; l.rel = "stylesheet"; l.href = `/static/orb.css?v=${q(VER)}`;
    l.onload = resolve; l.onerror = resolve;
    document.head.appendChild(l);
  });
}
function init() {
  if (!ready) {
    ready = Promise.all([
      window.MewlithOrbLogic ? Promise.resolve() : loadScript(`/static/orb-logic.js?v=${q(VER)}`),
      window.MewlithTouchLogic ? Promise.resolve() : loadScript(`/static/touch-logic.js?v=${q(VER)}`),
      loadCss(),
    ]).then(() => {
      L = window.MewlithOrbLogic;
      T = window.MewlithTouchLogic;
      model = L.initial();
      document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); else kick(); });
      addEventListener("resize", placeStage);
    });
  }
  return ready;
}

const now = () => (performance.now() - t0) / 1000;

function mode() {
  const strict = param() !== "force-3d";
  let webgl = false;
  try { webgl = !!document.createElement("canvas").getContext("webgl", { failIfMajorPerformanceCaveat: strict }); } catch { webgl = false; }
  return L.renderMode({ reducedMotion: reducedMotion(), webgl, weakDevice: param() === "force-3d" ? false : L.weakDevice(navigator) });
}

// ------------------------------------------------------------------- public API
export async function signal(ev) {
  await init();
  const prev = model;
  if (ev.type === "voice-pulse") { anim.pulse = now(); return; }
  if (ev.type === "listen-start") stopFns.listen = ev.stop || null;
  if (ev.type === "speak-start") stopFns.speak = ev.stop || null;
  if (ev.type.startsWith("run-") && ev.type !== "run-start" && compact && ev.el && ev.el !== compact.el) return; // an older reply
  model = L.reduce(model, ev);
  if (ev.type === "run-start") mountCompact(ev.el);
  if (ev.type === "run-end" && (!ev.el || ev.el === compact?.el)) unmountCompact();
  if (ev.type === "listen-start") startMic();
  if (ev.type === "listen-end" && !model.listening) stopMic();
  sync(prev);
}

/** The setting was switched off: remove everything now. */
export function shutdown() {
  unmountCompact(); unmountStage(); stopMic(); pause();
  if (L) model = L.initial();
}

// ------------------------------------------------------------------ the views
function sync(prev) {
  const v = L.views(model);
  if (v.stage) mountStage(); else unmountStage();
  if (stage) {
    stage.el.dataset.state = v.stage;
    stage.el.querySelector(".orb-stage-label").textContent = v.stage === "listening" ? "Listening…" : "Reading aloud…";
    const stopBtn = stage.el.querySelector(".orb-stop");
    stopBtn.hidden = !(v.stage === "listening" ? stopFns.listen : stopFns.speak);
    stopBtn.setAttribute("aria-label", v.stage === "listening" ? "Stop voice typing" : "Stop reading aloud");
  }
  if (compact) compact.el.querySelector(".typing")?.setAttribute("data-orb-state", v.compact || "idle");
  const say = L.announcement(prev, model);
  if (say && live) { live.textContent = ""; setTimeout(() => { if (live) live.textContent = say; }, 30); }
  if (compact?.view?.mode === "reduced") compact.view.drawStill();
  if (stage?.view?.mode === "reduced") stage.view.drawStill();
  kick();
}

function ensureLive() {
  if (live && live.isConnected) return;
  live = document.createElement("p");
  live.className = "orb-sr"; live.id = "orbLive";
  live.setAttribute("role", "status"); live.setAttribute("aria-live", "polite");
  document.body.appendChild(live);
}

function mountCompact(el) {
  unmountCompact();
  const slot = el?.querySelector?.(".status-line .typing");
  if (!slot) return;
  ensureLive();
  const canvas = document.createElement("canvas");
  canvas.className = "orb-c"; canvas.setAttribute("aria-hidden", "true");
  slot.classList.add("orb-on");
  slot.appendChild(canvas);
  compact = { el, slot, view: makeView(canvas, "compact") };
}
function unmountCompact() {
  if (!compact) return;
  compact.view.dispose();
  compact.slot.classList.remove("orb-on");
  compact.slot.removeAttribute("data-orb-state");
  compact.view.canvas.remove();
  compact = null;
}

function mountStage() {
  if (stage) return;
  ensureLive();
  const el = document.createElement("div");
  el.className = "orb-stage";
  el.innerHTML = `<div class="orb-stage-glow" aria-hidden="true"></div><canvas class="orb-s" aria-hidden="true"></canvas>
    <p class="orb-stage-label" aria-hidden="true"></p>
    <button type="button" class="orb-stop" hidden><span aria-hidden="true"></span>Stop</button>`;
  document.body.appendChild(el);
  el.querySelector(".orb-stop").addEventListener("click", () => {
    const fn = model.listening ? stopFns.listen : stopFns.speak;
    try { fn?.(); } catch { /* already stopped */ }
  });
  stage = { el, view: makeView(el.querySelector("canvas"), "stage") };
  placeStage();
  requestAnimationFrame(() => el.classList.add("on"));
}
function unmountStage() {
  if (!stage) return;
  const s = stage; stage = null;
  s.el.classList.remove("on");
  s.el.classList.add("off");
  setTimeout(() => { s.view.dispose(); s.el.remove(); }, reducedMotion() ? 0 : 260);
}
// Centred above the message box when there is one, else in the middle of the window.
function placeStage() {
  if (!stage) return;
  const box = document.querySelector(".composer");
  const r = box && box.offsetParent !== null ? box.getBoundingClientRect() : null;
  const st = stage.el.style;
  if (r && r.width) { st.left = `${r.left + r.width / 2}px`; st.top = ""; st.bottom = `${Math.max(12, innerHeight - r.top + 12)}px`; }
  else { st.left = "50%"; st.bottom = ""; st.top = "50%"; }
  stage.el.classList.toggle("centred", !(r && r.width));
}

// ---------------------------------------------------------------- render loop
// Only views that move need frames: reduced motion draws one still frame and no loop.
const animated = () => [compact?.view, stage?.view].some((v) => v && v.mode !== "reduced");
function kick() {
  if (raf || document.hidden || !animated()) return;
  raf = requestAnimationFrame(tick);
}
function pause() { if (raf) cancelAnimationFrame(raf); raf = 0; lastDraw = NaN; anim.last = NaN; }

function tick(ms) {
  raf = 0;
  if (document.hidden) return;
  // The reply's working line was replaced by the answer (done, stopped or failed): the compact orb goes with it.
  if (compact && !compact.view.canvas.isConnected) { const prev = model; unmountCompact(); model = L.reduce(model, { type: "run-end" }); sync(prev); }
  if (!(compact || stage)) return;
  if (L.shouldDraw(ms, lastDraw, L.FPS)) {
    const frameMs = Number.isFinite(lastDraw) ? ms - lastDraw : 0;
    lastDraw = ms;
    step(frameMs / 1000);
    for (const v of [compact?.view, stage?.view]) if (v && v.mode !== "reduced") v.draw(anim, frameMs);
  }
  if (!raf && animated()) raf = requestAnimationFrame(tick);
}

function step(dt) {
  const t = now();
  const v = L.views(model);
  const voice = v.stage;
  let target = 0;
  if (voice === "listening" && mic?.analyser) { mic.analyser.getByteTimeDomainData(mic.bytes); target = L.levelFromBytes(mic.bytes); }
  else if (voice) target = L.synthLevel(t, anim.pulse) * (voice === "listening" ? 0.8 : 1);
  anim.level = L.smooth(anim.level, target, dt);
  // Bass, mids and highs for the vibration: measured from the mic when we have it, else shaped from the level.
  let tb = { level: 0, bass: 0, mid: 0, high: 0 };
  if (voice === "listening" && mic?.analyser) { mic.analyser.getByteFrequencyData(mic.freq); tb = T.bandsFromBytes(mic.freq); }
  else if (voice) tb = T.synthBands(target, t, anim.pulse);
  T.easeBands(bandsNow, tb, dt);
  anim.bass = bandsNow.bass; anim.mid = bandsNow.mid; anim.high = bandsNow.high;
  anim.swirl = L.smooth(anim.swirl, model.running ? 1 : 0, dt * 0.5);
  const hasM = v.agents.includes("mew"), hasA = v.agents.includes("automoto") || !hasM;
  anim.a = L.smooth(anim.a, hasA ? 1 : 0, dt * 0.6);
  anim.m = L.smooth(anim.m, hasM ? 1 : 0, dt * 0.6);
  anim.phaseA += dt * (0.5 + anim.swirl * 1.2 + anim.level * 0.8);
  anim.phaseS += dt * anim.swirl * 1.6;
  anim.t = t;
}

// ------------------------------------------------------------------- the mic
// Voice typing uses the browser's speech recogniser, which owns the microphone. The
// orb only reads a level when the browser already has microphone permission (so no
// new prompt) and not on Android; otherwise it pulses on the recogniser's events.
async function startMic() {
  stopMic();
  let permission = "prompt";
  try { permission = (await navigator.permissions?.query({ name: "microphone" }))?.state || "prompt"; } catch { permission = "prompt"; }
  const AC = window.AudioContext || window.webkitAudioContext;
  const source = L.micSource({ getUserMedia: !!navigator.mediaDevices?.getUserMedia, audioContext: !!AC, android: /Android/i.test(navigator.userAgent), permission });
  if (source !== "analyser" || !model.listening) return;
  const token = {};
  mic = token;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    if (mic !== token || !model.listening) { stream.getTracks().forEach((tr) => tr.stop()); return; }
    const ctx = new AC();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512; analyser.smoothingTimeConstant = 0.5;
    ctx.createMediaStreamSource(stream).connect(analyser);
    Object.assign(token, { ctx, analyser, stream, bytes: new Uint8Array(analyser.fftSize), freq: new Uint8Array(analyser.frequencyBinCount) });
  } catch { if (mic === token) mic = null; }
}
function stopMic() {
  if (!mic) return;
  try { mic.stream?.getTracks().forEach((tr) => tr.stop()); } catch { /* gone */ }
  try { mic.ctx?.close(); } catch { /* gone */ }
  mic = null;
}

// ---------------------------------------------------------------- one view
function makeView(canvas, kind) {
  let m = mode();
  let scene = null;
  if (m === "3d") { try { scene = makeScene(canvas, kind, param() !== "force-3d"); } catch { scene = null; } if (!scene) m = "2d"; }
  const flat = makeFlat(canvas, kind);
  const frames = [];
  let judged = false;
  canvas.dataset.mode = m;
  // Touch: the same gravity pull, spring back and tap pulse as the website's orb (not under reduced motion).
  const touch = m === "reduced" ? null : makeTouch(canvas);
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); scene?.dispose(); scene = null; view.mode = "2d"; canvas.dataset.mode = "2d"; });
  const view = {
    canvas, mode: m, touch,
    draw(a, frameMs) {
      if (touch) touch.step(Math.min(0.05, (frameMs || 33) / 1000));
      if (view.mode === "3d" && scene) {
        scene.render(a, touch);
        // Judge the first 24 frames once: too slow, and this view drops to the 2D orb.
        if (!judged && frameMs > 0) frames.push(frameMs);
        if (!judged && frames.length >= 24) {
          judged = true;
          if (param() !== "force-3d" && L.fpsTooLow(frames)) { scene.dispose(); scene = null; view.mode = "2d"; canvas.dataset.mode = "2d"; }
        }
      } else flat.render(a, touch);
    },
    drawStill() {
      const ag = L.views(model).agents, hasM = ag.includes("mew"), hasA = ag.includes("automoto") || !hasM;
      flat.render({ level: 0, swirl: 0, a: hasA ? 1 : 0, m: hasM ? 1 : 0, phaseA: 0.6, phaseS: 0, t: 0 });
    },
    dispose() { scene?.dispose(); scene = null; touch?.dispose(); },
  };
  if (m === "reduced") requestAnimationFrame(() => view.drawStill());
  return view;
}


// ---------------------------------------------------------------- touch (pointer + finger)
// Press or touch and the particles gravitate toward the pointer; let go and they spring
// back. A quick tap sends a ring pulse (and a short buzz on a touch screen that has one).
// The state is a few numbers read by the shader (3D) or the 2D drawing; nothing here
// allocates per frame. Page scrolling still works on touch (touch-action).
function makeTouch(canvas) {
  const st = { on: false, id: null, x: 0, y: 0, px: 0, py: 0, spring: { k: 0, v: 0 }, waves: [], down: 0, moved: 0, kind: "mouse", lastBuzz: -1e9 };
  const waveU = new Float32Array(T.TUNING.maxWaves * 3).fill(-1);
  const clip = (e) => {
    const r = canvas.getBoundingClientRect();
    const w = Math.max(1, r.width), h = Math.max(1, r.height);
    return [((e.clientX - r.left) / w) * 2 - 1, 1 - ((e.clientY - r.top) / h) * 2, e.clientX - r.left, e.clientY - r.top];
  };
  const press = (e) => {
    if (st.on || (e.pointerType === "mouse" && e.button !== 0)) return;
    const [x, y, px, py] = clip(e);
    Object.assign(st, { on: true, id: e.pointerId, x, y, px, py, down: performance.now(), moved: 0, kind: e.pointerType || "mouse" });
    try { canvas.setPointerCapture(e.pointerId); } catch { /* not supported */ }
    canvas.classList.add("is-touched");
    e.preventDefault();
  };
  const move = (e) => {
    if (!st.on || e.pointerId !== st.id) return;
    const [x, y, px, py] = clip(e);
    st.moved += Math.hypot(px - st.px, py - st.py);
    Object.assign(st, { x, y, px, py });
  };
  const release = (e, cancelled) => {
    if (!st.on || e.pointerId !== st.id) return;
    st.on = false; canvas.classList.remove("is-touched");
    try { canvas.releasePointerCapture(e.pointerId); } catch { /* already released */ }
    if (!cancelled && T.isTap(st.down, performance.now(), st.moved)) {
      if (st.waves.length >= T.TUNING.maxWaves) st.waves.shift();
      st.waves.push({ x: st.x, y: st.y, px: st.px, py: st.py, age: 0 });
      anim.pulse = now();
      const t = performance.now();
      if ((st.kind === "touch" || st.kind === "pen") && navigator.vibrate && t - st.lastBuzz > T.TUNING.buzzGapMs) {
        st.lastBuzz = t;
        try { navigator.vibrate(T.TUNING.buzzMs); } catch { /* not allowed */ }
      }
    }
  };
  const onUp = (e) => release(e, false), onCancel = (e) => release(e, true);
  canvas.addEventListener("pointerdown", press);
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerup", onUp);
  canvas.addEventListener("pointercancel", onCancel);
  canvas.addEventListener("lostpointercapture", onCancel);
  canvas.classList.add("orb-live");
  return {
    state: st,
    /** Advance the finger spring and the tap rings. */
    step(dt) {
      T.stepSpring(st.spring, st.on ? 1 : 0, dt);
      for (let i = st.waves.length - 1; i >= 0; i--) { st.waves[i].age += dt; if (st.waves[i].age >= T.TUNING.waveLife) st.waves.splice(i, 1); }
      waveU.fill(-1);
      st.waves.forEach((w, i) => { waveU[i * 3] = w.x; waveU[i * 3 + 1] = w.y; waveU[i * 3 + 2] = w.age; });
    },
    get uniforms() { return { ptr: [st.x, st.y], pull: st.spring.k, waves: waveU }; },
    dispose() {
      canvas.removeEventListener("pointerdown", press); canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerup", onUp); canvas.removeEventListener("pointercancel", onCancel);
      canvas.removeEventListener("lostpointercapture", onCancel);
      canvas.classList.remove("orb-live", "is-touched");
    },
  };
}

function sizeCanvas(canvas, ctxScale) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.max(1, Math.round(canvas.clientWidth * dpr)), h = Math.max(1, Math.round(canvas.clientHeight * dpr));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  return [w, h, dpr * (ctxScale || 1)];
}

// -------------------------------------------------------------- the 3D orb
const NO_WAVES = new Float32Array(9).fill(-1);
const vertexShader = () => `
attribute vec3 aForm; attribute vec3 aNorm; attribute vec4 aRand; attribute float aKind;
uniform mat4 uProj; uniform mat4 uView; uniform float uPx;
uniform float uT; uniform float uLevel; uniform float uSwirl; uniform float uA; uniform float uM;
uniform float uPhaseA; uniform float uPhaseS;
uniform vec3 uColA; uniform vec3 uColM; uniform float uR;
varying vec3 vCol; varying float vAlpha; varying float vShard;
${GLSL_COMMON}
${glslSound(T.TUNING)}
${glslTouch(T.TUNING)}
void main(){
  float r = aRand.x;
  float isM = step(.5, aKind);
  float both = uA * uM;
  // Each particle streams round the shape's own axis at its own pace while work is
  // going on (the shape never breaks: a turn about the axis keeps it on the surface).
  float ang = uPhaseA * (isM > .5 ? 1.3 : -.8) + uPhaseS * (r - .5) * 2.4;
  vec3 f = aForm; vec3 n = aNorm;
  if (isM > .5) f.xz *= 1. + both * .62; // the ring opens out around the sphere when both work
  // Voice: a ripple that pushes the surface out with the level.
  float wob = sin(dot(n, vec3(3.1, 2.3, 1.7)) * 2.6 + uT * 7. + r * 6.283) * .5 + .5;
  f += n * uLevel * (.07 + .2 * wob);
  f *= vibe(uT, r);     // and a fast shake with the sound's mids and highs
  // Work: a gentle spiral lift.
  f.y += sin(ang * 2. + r * 12.) * .035 * uSwirl;
  mat3 rot = isM > .5 ? rotY(sin(uT * .6) * .35) * rotX(1.15) * rotY(ang) : rotY(ang) * rotX(.45);
  vec3 p = rot * f;
  vec3 nn = normalize(rot * n);
  vec3 L = normalize(vec3(-.5, .7, .8));
  float lam = max(dot(nn, L), 0.);
  float spec = pow(max(dot(reflect(-L, nn), vec3(0., 0., 1.)), 0.), 18.);
  vec3 base = isM > .5 ? uColM : uColA;
  // A bright band sweeps round while working, like a scan.
  float band = pow(.5 + .5 * sin(atan(f.z, f.x) * 2. - uPhaseS * 5.), 6.) * uSwirl;
  vec3 col = base * (.35 + .85 * lam) + vec3(spec) * .55 + base * band * .9 + vec3(.25) * uLevel * wob;
  float vis = isM > .5 ? uM : uA;
  vCol = col * 1.25; vAlpha = vis * (.8 + .2 * aRand.y); vShard = 0.;
  vec4 mv = uView * vec4(p, 1.);
  gl_Position = uProj * mv;
  // Touch and bass move the particle on screen: gravity toward the finger, tap rings, thump.
  vec2 ndc = gl_Position.xy / gl_Position.w;
  gl_Position.xy += (touchOffset(ndc, uR) + thump(ndc, uR, r, uT)) * gl_Position.w;
  gl_PointSize = uPx * (1.6 + aRand.w * 1.5) / max(-mv.z, .3) * step(.01, vis);
}`;

function makeScene(canvas, kind, strict) {
  const gl = glowContext(canvas, strict);
  if (!gl) return null;
  const prog = program(gl, vertexShader(), GLOW_FS);
  const big = kind === "stage";
  const N = big ? 1600 : 300;
  const form = new Float32Array(N * 3), norm = new Float32Array(N * 3), rnd = new Float32Array(N * 4), kd = new Float32Array(N);
  let s = 0x2545f491;
  const rand = () => { s ^= s << 13; s >>>= 0; s ^= s >> 17; s ^= s << 5; s >>>= 0; return s / 4294967296; };
  for (let i = 0; i < N; i++) {
    for (let k = 0; k < 4; k++) rnd[i * 4 + k] = rand();
    const ring = i % 2 === 1;
    const [f, n] = ring ? torusPoint(rand, 0.40, 0.10) : spherePoint(i >> 1, N >> 1, 0.42);
    form.set(f, i * 3); norm.set(n, i * 3); kd[i] = ring ? 1 : 0;
  }
  const bufs = [];
  attribute(gl, prog, bufs, "aForm", form, 3); attribute(gl, prog, bufs, "aNorm", norm, 3);
  attribute(gl, prog, bufs, "aRand", rnd, 4); attribute(gl, prog, bufs, "aKind", kd, 1);
  const U = (name) => gl.getUniformLocation(prog, name);
  gl.uniform3fv(U("uColA"), AGENT_RGB.automoto); gl.uniform3fv(U("uColM"), AGENT_RGB.mew);
  glowBlend(gl);
  const eyeZ = big ? 2.15 : 1.75;
  gl.uniformMatrix4fv(U("uView"), false, mat4LookAt([0, 0.08, eyeZ], [0, 0, 0]));
  gl.uniform1f(U("uR"), T.clipRadius(eyeZ, 0.9));
  return {
    render(a, touch) {
      const [w, h] = sizeCanvas(canvas);
      gl.viewport(0, 0, w, h);
      gl.uniformMatrix4fv(U("uProj"), false, mat4Persp(0.9, w / Math.max(h, 1), 0.05, 20));
      gl.uniform1f(U("uPx"), h * (big ? 0.03 : 0.07));
      gl.uniform1f(U("uT"), a.t || 0); gl.uniform1f(U("uLevel"), a.level); gl.uniform1f(U("uSwirl"), a.swirl);
      gl.uniform1f(U("uA"), a.a); gl.uniform1f(U("uM"), a.m);
      gl.uniform1f(U("uPhaseA"), a.phaseA); gl.uniform1f(U("uPhaseS"), a.phaseS);
      gl.uniform1f(U("uBass"), a.bass || 0); gl.uniform1f(U("uMid"), a.mid || 0); gl.uniform1f(U("uHigh"), a.high || 0);
      const tu = touch ? touch.uniforms : null;
      gl.uniform2f(U("uPtr"), tu ? tu.ptr[0] : 0, tu ? tu.ptr[1] : 0); gl.uniform1f(U("uPull"), tu ? tu.pull : 0);
      gl.uniform3fv(U("uWaves"), tu ? tu.waves : NO_WAVES);
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.POINTS, 0, N);
    },
    dispose() { disposeGl(gl, prog, bufs); },
  };
}

// ----------------------------------------------------- the 2D orb (fallback)
// No WebGL, a software GPU, a weak device or a slow first second: a soft sphere
// and ring drawn with the 2D canvas. Reduced motion draws one still frame of it.
function makeFlat(canvas, kind) {
  let g = null;
  return {
    render(a, touch) {
      if (!g) { try { g = canvas.getContext("2d"); } catch { g = null; } if (!g) return; }
      const [w, h] = sizeCanvas(canvas);
      let cx = w / 2, cy = h / 2;
      // Sound: the disc swells with the level and shakes with the mids and highs.
      const R = Math.min(w, h) * 0.2 * (1 + a.level * 0.28 + (a.bass || 0) * 0.1) * (T ? T.vibration(a.t || 0, 0.5, a.mid || 0, a.high || 0) : 1);
      g.clearRect(0, 0, w, h);
      // Touch: the whole orb leans toward the finger and springs back; a tap sends a ring.
      if (touch && T) {
        const s = touch.state, sc = w / Math.max(1, canvas.clientWidth), ref = R * 2.2;
        const [ox, oy] = T.pullOffset(s.px * sc - cx, s.py * sc - cy, ref, s.spring.k);
        cx += ox; cy += oy;
        if (s.waves.length) {
          g.save(); g.lineWidth = Math.max(1.5, R * 0.1); g.strokeStyle = "#c4b5fd";
          for (const wv of s.waves) {
            g.globalAlpha = Math.max(0, (T.TUNING.waveLife - wv.age) / T.TUNING.waveLife) * 0.55;
            g.beginPath(); g.arc(wv.px * sc, wv.py * sc, Math.max(1, wv.age * ref * T.TUNING.waveSpeed * 0.5), 0, Math.PI * 2); g.stroke();
          }
          g.restore();
        }
      }
      g.globalCompositeOperation = "lighter";
      const both = a.a * a.m;
      if (a.a > 0.01) {
        g.globalAlpha = a.a;
        const halo = g.createRadialGradient(cx, cy, R * 0.4, cx, cy, R * 2.1);
        halo.addColorStop(0, "rgba(139,92,246,.45)"); halo.addColorStop(1, "rgba(139,92,246,0)");
        g.fillStyle = halo; g.beginPath(); g.arc(cx, cy, R * 2.1, 0, Math.PI * 2); g.fill();
        const hx = cx - R * 0.35 + Math.cos(a.phaseA) * R * 0.12, hy = cy - R * 0.35;
        const ball = g.createRadialGradient(hx, hy, R * 0.05, cx, cy, R);
        ball.addColorStop(0, "#ede9fe"); ball.addColorStop(0.35, "#a78bfa"); ball.addColorStop(0.75, AGENT_CSS.automoto); ball.addColorStop(1, "rgba(76,29,149,.2)");
        g.fillStyle = ball; g.beginPath(); g.arc(cx, cy, R, 0, Math.PI * 2); g.fill();
      }
      if (a.m > 0.01) {
        g.globalAlpha = a.m;
        const rr = R * (a.a > 0.01 ? 1.25 + both * 0.35 : 1.0);
        g.save(); g.translate(cx, cy); g.rotate(Math.sin(a.phaseA * 0.5) * 0.3 - 0.35);
        g.strokeStyle = AGENT_CSS.mew; g.lineWidth = Math.max(1.5, R * (a.a > 0.01 ? 0.12 : 0.42));
        g.shadowColor = AGENT_CSS.mew; g.shadowBlur = R * 0.6;
        g.beginPath(); g.ellipse(0, 0, rr * 1.2, rr * 0.42 + (a.a > 0.01 ? 0 : rr * 0.5), 0, 0, Math.PI * 2); g.stroke();
        g.restore();
      }
      // Work: three sparks orbit the orb, spacing out as the swirl builds.
      if (a.swirl > 0.02) {
        g.globalAlpha = a.swirl; g.shadowBlur = 0;
        for (let i = 0; i < 3; i++) {
          const ang = a.phaseS * 2.2 + i * (Math.PI * 2 / 3);
          const x = cx + Math.cos(ang) * R * 1.55, y = cy + Math.sin(ang) * R * 0.6;
          g.fillStyle = i === 1 && a.m > 0.5 ? AGENT_CSS.mew : "#ddd6fe";
          g.beginPath(); g.arc(x, y, Math.max(1.2, R * (kind === "stage" ? 0.07 : 0.16)), 0, Math.PI * 2); g.fill();
        }
      }
      g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
    },
  };
}

// Test hook (read-only view of what is showing).
window.__mewlithOrb = {
  get state() { return L && model ? L.stateOf(model) : "idle"; },
  get views() { return L && model ? L.views(model) : null; },
  get modes() { return { compact: compact?.view.mode || null, stage: stage?.view.mode || null }; },
  get level() { return anim.level; },
  get mic() { return mic?.analyser ? "analyser" : "events"; },
  get running() { return !!raf; },
  get touch() { const t = stage?.view.touch || compact?.view.touch; return t ? { on: t.state.on, pull: t.state.spring.k, waves: t.state.waves.length } : null; },
  get bands() { return { ...bandsNow }; },
};
