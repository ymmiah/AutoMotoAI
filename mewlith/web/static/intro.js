// Mewlith launch intro (3D, plain WebGL, no library) and the animated "What's new" tour.
//
// Plays once on first launch and once after an update: glowing shards fly in and
// lock into the Mewlith mark, the camera pulls back through a particle field and
// the mark splits into AutoMoto and Mew as two lit 3D forms, then they merge back
// into the mark, which dissolves into the normal app. It is an overlay on top of
// the page: it never changes the page underneath, and removing it leaves the
// main screen exactly as it was.
//
// The sting is synthesised at run time with the Web Audio API (see makeSting):
// original, no samples, no third-party music. Licensed like the rest of the repo.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)

const VER = document.querySelector('meta[name="mewlith-version"]')?.content || "";
const q = (s) => encodeURIComponent(s);
let logicPromise = null;
let running = null;

function loadLogic() {
  if (window.MewlithIntroLogic) return Promise.resolve(window.MewlithIntroLogic);
  if (!logicPromise) {
    logicPromise = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = `/static/intro-logic.js?v=${q(VER)}`;
      s.onload = () => resolve(window.MewlithIntroLogic);
      s.onerror = () => reject(new Error("intro logic did not load"));
      document.head.appendChild(s);
    });
  }
  return logicPromise;
}

function loadCss() {
  if (document.getElementById("mewlithIntroCss")) return Promise.resolve();
  return new Promise((resolve) => {
    const l = document.createElement("link");
    l.id = "mewlithIntroCss"; l.rel = "stylesheet"; l.href = `/static/intro.css?v=${q(VER)}`;
    l.onload = () => resolve(); l.onerror = () => resolve();
    document.head.appendChild(l);
  });
}

const reducedMotion = () => { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } };
// failIfMajorPerformanceCaveat: a software-only GPU counts as "no WebGL" and gets the 2D intro.
const webglAvailable = () => {
  try { return !!document.createElement("canvas").getContext("webgl", { failIfMajorPerformanceCaveat: true }); }
  catch { return false; }
};
const urlParam = () => { try { return new URLSearchParams(location.search).get("intro") || ""; } catch { return ""; } };

// ------------------------------------------------------------------ preferences
// Server wins (settings.json via /api/settings) on a local install, with a
// localStorage copy for hosted accounts, which cannot change server settings.
const LS = { seen: "mewlith_intro_seen", on: "mewlith_intro_on_updates", sound: "mewlith_intro_sound" };
function lsGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch { /* storage blocked */ } }

export function introPrefs(settings, hosted) {
  const s = (!hosted && settings) || {};
  const bool = (key, ls) => {
    if (typeof s[key] === "boolean") return s[key];
    const v = lsGet(ls);
    return v === null ? true : v === "1";
  };
  return {
    seenVersion: (typeof s.intro_seen_version === "string" && s.intro_seen_version) || lsGet(LS.seen) || "",
    enabled: bool("intro_on_updates", LS.on),
    sound: bool("intro_sound", LS.sound),
  };
}

async function savePref(ctx, patch) {
  if (patch.intro_seen_version !== undefined) lsSet(LS.seen, patch.intro_seen_version);
  if (patch.intro_on_updates !== undefined) lsSet(LS.on, patch.intro_on_updates ? "1" : "0");
  if (patch.intro_sound !== undefined) lsSet(LS.sound, patch.intro_sound ? "1" : "0");
  if (ctx?.hosted || !ctx?.saveQuiet) return true;
  try { await ctx.saveQuiet(patch); return true; } catch { return false; }
}
export { savePref as saveIntroPref };

// ---------------------------------------------------------------- entry points
/** Called once from app boot. Decides and, if needed, plays. */
export async function maybePlayIntro(ctx) {
  const L = await loadLogic();
  const prefs = introPrefs(ctx.settings, ctx.hosted);
  const param = urlParam();
  const decision = L.decideIntro({
    version: VER, seenVersion: prefs.seenVersion, priorUse: !!ctx.priorUse, enabled: prefs.enabled,
    automated: !!navigator.webdriver, param, reducedMotion: reducedMotion(),
    webgl: webglAvailable(), weakDevice: L.weakDevice(navigator),
  });
  if (decision.markSeen) savePref(ctx, { intro_seen_version: VER });
  if (!decision.show) { ctx.onReady?.(); return decision; }
  await playIntro(ctx, decision);
  return decision;
}

/** Replay from Settings: always plays, never opens What's new by itself. */
export async function replayIntro(ctx) {
  const L = await loadLogic();
  const mode = L.renderMode({ reducedMotion: reducedMotion(), webgl: webglAvailable(), weakDevice: L.weakDevice(navigator) });
  return playIntro(ctx, { show: true, kind: "replay", mode });
}

// --------------------------------------------------------------------- overlay
const AGENT_LINES = {
  a: ["AutoMoto", "Your everyday helper. Ask for anything and it does the steps."],
  m: ["Mew", "The GitHub and builds expert. It finds why checks fail."],
};

function overlayHtml(kind) {
  const ver = kind === "first" ? "" : `Version ${VER}`;
  const letters = [...ver].map((ch, i) => `<span style="--i:${i}">${ch === " " ? "&nbsp;" : ch}</span>`).join("");
  return `
    <canvas class="mi-canvas" aria-hidden="true"></canvas>
    <div class="mi-logo2d" aria-hidden="true"><img src="/static/brand/mewlith-cat-violet.svg?v=${q(VER)}" alt="" width="180" height="180"></div>
    <div class="mi-brand" aria-hidden="true">
      <img class="mi-word" src="/static/brand/mewlith-wordmark-white.svg?v=${q(VER)}" alt="" width="240" height="60">
      ${ver ? `<p class="mi-ver">${letters}</p>` : ""}
    </div>
    <div class="mi-agents" aria-hidden="true">
      <div class="mi-cap mi-cap-a"><b>${AGENT_LINES.a[0]}</b><span>${AGENT_LINES.a[1]}</span></div>
      <div class="mi-cap mi-cap-m"><b>${AGENT_LINES.m[0]}</b><span>${AGENT_LINES.m[1]}</span></div>
    </div>
    <p class="mi-sr" id="miSummary" aria-live="polite"></p>
    <div class="mi-controls">
      <button type="button" class="mi-btn mi-sound" aria-pressed="true"><span class="mi-ico" aria-hidden="true"></span><span class="mi-lbl">Sound on</span></button>
      <button type="button" class="mi-btn mi-new">What's new</button>
      <button type="button" class="mi-btn mi-skip">Skip</button>
    </div>
    <p class="mi-hint" aria-hidden="true">Press any key to skip</p>`;
}

function playIntro(ctx, decision) {
  if (running) return running;
  running = (async () => {
    const L = await loadLogic();
    await loadCss();
    const T = L.TIMELINE;
    const el = document.createElement("div");
    el.className = `mi-intro mi-${decision.mode}`;
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "true");
    el.setAttribute("aria-label", `Welcome to Mewlith`);
    el.setAttribute("aria-describedby", "miSummary");
    el.dataset.kind = decision.kind;
    el.innerHTML = overlayHtml(decision.kind);
    const before = document.activeElement;
    // Everything else is inert while the overlay is up, then exactly restored.
    const inerted = [...document.body.children].filter((n) => n !== el && !n.inert && n.tagName !== "SCRIPT");
    document.body.appendChild(el);
    inerted.forEach((n) => { n.inert = true; });
    ctx.onReady?.(); // the overlay is up: drop the plain cover app.js put down
    const end = decision.mode === "reduced" ? L.REDUCED_END : T.end;
    el.style.setProperty("--mi-end", `${end}s`);

    const summary = el.querySelector("#miSummary");
    const intro = decision.kind === "update" ? `Mewlith has been updated to version ${VER}.` : decision.kind === "first" ? "Welcome to Mewlith." : `Mewlith ${VER}.`;
    // Announce once, a beat after the dialog opens, so screen readers read it fully.
    setTimeout(() => { summary.textContent = `${intro} Two helpers work for you: ${AGENT_LINES.a[0]}, ${AGENT_LINES.a[1]} And ${AGENT_LINES.m[0]}, ${AGENT_LINES.m[1]} The intro closes by itself. Press Escape or any key to skip.`; }, 250);
    const skipBtn = el.querySelector(".mi-skip");
    skipBtn.focus({ preventScroll: true });

    // Sound
    const prefs = introPrefs(ctx.settings, ctx.hosted);
    const sound = makeSound(prefs.sound);
    const soundBtn = el.querySelector(".mi-sound");
    const drawSound = () => {
      const blocked = sound.blocked && sound.on;
      soundBtn.setAttribute("aria-pressed", String(sound.on && !blocked));
      soundBtn.classList.toggle("off", !sound.on || blocked);
      soundBtn.querySelector(".mi-lbl").textContent = blocked ? "Tap for sound" : sound.on ? "Sound on" : "Sound off";
      soundBtn.setAttribute("aria-label", blocked ? "Play sound" : sound.on ? "Sound on. Turn sound off" : "Sound off. Turn sound on");
    };

    // Scene
    let scene = null;
    let mode = decision.mode;
    const forced3d = urlParam() === "force-3d";
    const canvas = el.querySelector("canvas");
    if (mode === "3d") {
      try { scene = makeScene(canvas, L, !forced3d); } catch { scene = null; }
      if (!scene) mode = "2d";
    }
    const setMode = (m) => { mode = m; el.classList.remove("mi-3d", "mi-2d", "mi-reduced"); el.classList.add(`mi-${m}`); el.dataset.mode = m; };
    setMode(mode);
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); scene?.dispose(); scene = null; setMode("2d"); });

    let finished = false;
    let wantWhatsNew = decision.kind === "update";
    let resolveDone;
    const done = new Promise((r) => { resolveDone = r; });
    const t0 = performance.now();
    const elapsed = () => (performance.now() - t0) / 1000;
    sound.start(0).then(drawSound);
    drawSound();

    const finish = (how) => {
      if (finished) return;
      finished = true;
      el.dataset.closing = how;
      sound.stop(how === "skip" ? 0.25 : 0.6);
      el.classList.add("mi-out");
      const ms = how === "skip" ? 320 : 700;
      setTimeout(() => {
        scene?.dispose();
        document.removeEventListener("keydown", onKey, true);
        inerted.forEach((n) => { n.inert = false; });
        el.remove();
        running = null;
        if (wantWhatsNew) openWhatsNew(ctx);
        else if (before && before.isConnected && typeof before.focus === "function") before.focus({ preventScroll: true });
        resolveDone({ how, mode });
      }, ms);
    };

    // Controls never skip; everything else does.
    soundBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (sound.blocked && sound.on) { sound.unblock(elapsed()).then(drawSound); return; }
      sound.setOn(!sound.on, elapsed());
      savePref(ctx, { intro_sound: sound.on });
      drawSound();
    });
    el.querySelector(".mi-new").addEventListener("click", (e) => { e.stopPropagation(); wantWhatsNew = true; finish("skip"); });
    skipBtn.addEventListener("click", (e) => { e.stopPropagation(); finish("skip"); });
    el.addEventListener("pointerdown", (e) => { if (!e.target.closest(".mi-btn")) finish("skip"); });
    const controls = () => [...el.querySelectorAll(".mi-btn")];
    function onKey(e) {
      if (finished) return;
      if (e.key === "Tab") { // keep focus inside the dialog
        const c = controls(); const i = c.indexOf(document.activeElement);
        e.preventDefault();
        c[(i + (e.shiftKey ? -1 : 1) + c.length) % c.length].focus();
        return;
      }
      if ((e.key === "Enter" || e.key === " ") && e.target.closest?.(".mi-btn")) return; // the button's own click
      if (!L.isSkipKey(e.key)) return;
      e.preventDefault(); e.stopPropagation();
      finish("skip");
    }
    document.addEventListener("keydown", onKey, true);

    // Timeline
    const frames = [];
    let last = performance.now();
    const tick = (now) => {
      if (finished) return;
      const t = elapsed();
      if (t >= 0.3 && t <= 1.4) frames.push(now - last);
      last = now;
      if (scene && mode === "3d") {
        scene.render(t);
        if (t > 1.4 && frames.length && !forced3d && L.fpsTooLow(frames)) { scene.dispose(); scene = null; setMode("2d"); frames.length = 0; }
        else if (t > 1.4) frames.length = 0;
      }
      el.dataset.phase = phaseAt(t, T, mode);
      if (t >= end - 0.7) { finish("end"); return; }
      requestAnimationFrame(tick);
    };
    el.dataset.phase = "fly";
    requestAnimationFrame(tick);
    window.__mewlithIntro = { el, finish, get mode() { return mode; }, get t() { return elapsed(); }, sound };
    return done;
  })();
  return running;
}

function phaseAt(t, T, mode) {
  if (mode === "reduced") return t < 1.6 ? "logo" : t < 3.6 ? "agents" : "out";
  if (mode === "2d" && t < T.flyEnd) return t < 0.4 ? "fly" : "logo";
  if (t < T.flyEnd) return "fly";
  if (t < T.split) return "logo";
  if (t < T.captionA) return "split";
  if (t < T.merge) return "agents";
  if (t < T.merge + 0.6) return "merge";
  if (t < T.dissolve) return "reform";
  return "out";
}

// ------------------------------------------------------------------- the scene
const VS = `
attribute vec3 aStart; attribute vec3 aLogo; attribute vec3 aForm; attribute vec3 aCenter; attribute vec4 aRand; attribute float aKind; attribute vec3 aNorm;
uniform float uT; uniform mat4 uProj; uniform mat4 uView; uniform float uPx; uniform float uFlyEnd; uniform float uSplit; uniform float uMerge; uniform float uDissolve;
varying vec3 vCol; varying float vAlpha; varying float vShard;
float ease(float x){ x = clamp(x,0.,1.); return x<.5 ? 4.*x*x*x : 1.-pow(-2.*x+2.,3.)/2.; }
mat3 rotY(float a){ float c=cos(a), s=sin(a); return mat3(c,0.,-s, 0.,1.,0., s,0.,c); }
mat3 rotX(float a){ float c=cos(a), s=sin(a); return mat3(1.,0.,0., 0.,c,s, 0.,-s,c); }
void main(){
  float r = aRand.x;
  vec3 p; vec3 n; vec3 col; float alpha = 1.;
  if (aKind > 1.5) { // background dust: a soft field the camera pulls back through
    p = aStart + vec3(sin(uT*.3 + r*6.28)*.05, uT*.02*(aRand.y-.5), 0.);
    n = vec3(0.,0.,1.);
    col = mix(vec3(.55,.45,1.), vec3(.4,.8,1.), aRand.z);
    alpha = .28 * smoothstep(uSplit - 1.2, uSplit, uT) * (1. - smoothstep(uDissolve, uDissolve + .9, uT));
    vShard = 0.;
  } else {
    float fly = ease((uT - .05 - r*.55) / (uFlyEnd - .6));
    vec3 logo = rotY(sin(uT*.9)*.22) * aLogo;
    vec3 swirl = vec3(sin(r*40.+uT*3.), cos(r*31.+uT*2.), sin(r*17.)) * (1.-fly) * .35;
    p = mix(aStart, logo, fly) + swirl;
    // AutoMoto's sphere turns slowly; Mew's ring faces the camera, wobbles and
    // its particles stream around the ring.
    mat3 rot = aKind > .5 ? rotY(sin(uT*.8)*.5) * rotX(1.2) * rotY(uT*1.1) : rotY(-uT*.7) * rotX(.5);
    vec3 form = rot * aForm;
    vec3 formN = normalize(rot * aNorm);
    float split = ease((uT - uSplit - r*.35) / 1.);
    float merge = ease((uT - uMerge - r*.3) / .8);
    float f = split * (1. - merge);
    p = mix(p, aCenter + form, f);
    n = normalize(mix(normalize(vec3(aLogo.x*.4, aLogo.y*.4, 1.)), formN, f));
    float dis = clamp((uT - uDissolve - r*.25) / .8, 0., 1.);
    p += (aRand.yzw - .5) * dis * 2.2;
    alpha = 1. - dis*dis;
    vec3 logoCol = mix(vec3(.80,.72,1.), vec3(1.), aRand.y*.5);
    vec3 formCol = aKind > .5 ? vec3(.30,.78,1.) : vec3(.58,.40,1.);
    col = mix(logoCol, formCol, f);
    vec3 L = normalize(vec3(-.5,.7,.8));
    float lam = max(dot(n, L), 0.);
    float spec = pow(max(dot(reflect(-L, n), vec3(0.,0.,1.)), 0.), 18.);
    col = col * (.35 + .85*lam) + vec3(spec) * .6 * f;
    col += vec3(1.) * (1.-fly) * .25;
    vShard = 1. - fly;
  }
  vec4 mv = uView * vec4(p, 1.);
  gl_Position = uProj * mv;
  gl_PointSize = uPx * (aKind > 1.5 ? 1.4 : (1.9 + aRand.w*1.6)) / max(-mv.z, .3);
  vCol = col; vAlpha = alpha;
}`;
const FS = `
precision mediump float;
varying vec3 vCol; varying float vAlpha; varying float vShard;
void main(){
  vec2 c = gl_PointCoord - .5;
  float rd = length(c) * 2.;
  float dm = (abs(c.x) + abs(c.y)) * 2.;
  float d = mix(rd, dm, vShard);
  if (d > 1.) discard;
  float glow = pow(1. - d, 1.6);
  float a = glow * vAlpha;
  gl_FragColor = vec4(vCol * a, a);
}`;

function mat4Persp(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}
function mat4LookAt(eye, target) {
  const [ex, ey, ez] = eye;
  let zx = ex - target[0], zy = ey - target[1], zz = ez - target[2];
  let l = Math.hypot(zx, zy, zz); zx /= l; zy /= l; zz /= l;
  let xx = zz, xy = 0, xz = -zx; // up = (0,1,0) cross z
  l = Math.hypot(xx, xy, xz) || 1; xx /= l; xy /= l; xz /= l;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
    -(xx * ex + xy * ey + xz * ez), -(yx * ex + yy * ey + yz * ez), -(zx * ex + zy * ey + zz * ez), 1]);
}

function makeScene(canvas, L, strict) {
  const gl = canvas.getContext("webgl", { alpha: true, antialias: false, premultipliedAlpha: true, failIfMajorPerformanceCaveat: strict });
  if (!gl) return null;
  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  gl.useProgram(prog);

  const small = Math.min(innerWidth, innerHeight) < 600;
  const N = small ? 1500 : 2600, D = small ? 350 : 700;
  const rand = L.rng(42);
  const logo = L.sampleCatMark(N, 11);
  const tall = innerHeight > innerWidth * 1.1;
  const cA = tall ? [0, 0.5, 0] : [-0.78, 0.02, 0];
  const cM = tall ? [0, -0.5, 0] : [0.78, 0.02, 0];
  const total = N + D;
  const start = new Float32Array(total * 3), lg = new Float32Array(total * 3), form = new Float32Array(total * 3),
    center = new Float32Array(total * 3), norm = new Float32Array(total * 3), rnd = new Float32Array(total * 4), kind = new Float32Array(total);
  for (let i = 0; i < total; i++) {
    for (let k = 0; k < 4; k++) rnd[i * 4 + k] = rand();
    if (i < N) {
      // Shards start far out on a wide shell and fly in.
      const th = rand() * Math.PI * 2, ph = Math.acos(2 * rand() - 1), rad = 2.2 + rand() * 2.5;
      start.set([Math.sin(ph) * Math.cos(th) * rad * 1.4, Math.sin(ph) * Math.sin(th) * rad, Math.cos(ph) * rad - 1.5], i * 3);
      lg.set([logo[i][0] * 0.6, logo[i][1] * 0.6 + 0.2, logo[i][2]], i * 3);
      if (i % 2 === 0) { // AutoMoto: a lit sphere (Fibonacci points)
        const k = i / 2, n = N / 2, y = 1 - (k / (n - 1)) * 2, rr = Math.sqrt(1 - y * y), a = k * 2.399963;
        const R = 0.36;
        form.set([Math.cos(a) * rr * R, y * R, Math.sin(a) * rr * R], i * 3);
        norm.set([Math.cos(a) * rr, y, Math.sin(a) * rr], i * 3);
        center.set(cA, i * 3); kind[i] = 0;
      } else { // Mew: a lit torus
        const u = rand() * Math.PI * 2, v = rand() * Math.PI * 2, R = 0.30, r = 0.11;
        form.set([(R + r * Math.cos(v)) * Math.cos(u), r * Math.sin(v), (R + r * Math.cos(v)) * Math.sin(u)], i * 3);
        norm.set([Math.cos(v) * Math.cos(u), Math.sin(v), Math.cos(v) * Math.sin(u)], i * 3);
        center.set(cM, i * 3); kind[i] = 1;
      }
    } else {
      start.set([(rand() - 0.5) * 7, (rand() - 0.5) * 4.5, -rand() * 4 + 0.5], i * 3);
      norm.set([0, 0, 1], i * 3);
      kind[i] = 2;
    }
  }
  const bufs = [];
  const attr = (name, data, size) => {
    const loc = gl.getAttribLocation(prog, name);
    if (loc < 0) return;
    const b = gl.createBuffer(); bufs.push(b);
    gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
  };
  attr("aStart", start, 3); attr("aLogo", lg, 3); attr("aForm", form, 3); attr("aCenter", center, 3); attr("aRand", rnd, 4); attr("aKind", kind, 1); attr("aNorm", norm, 3);
  const U = (n) => gl.getUniformLocation(prog, n);
  const T = L.TIMELINE;
  gl.uniform1f(U("uFlyEnd"), T.flyEnd); gl.uniform1f(U("uSplit"), T.split); gl.uniform1f(U("uMerge"), T.merge); gl.uniform1f(U("uDissolve"), T.dissolve);
  gl.disable(gl.DEPTH_TEST);
  gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); // additive glow, premultiplied
  const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
  const resize = () => {
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    gl.uniformMatrix4fv(U("uProj"), false, mat4Persp(0.9, w / Math.max(h, 1), 0.05, 30));
    gl.uniform1f(U("uPx"), h * 0.0085 * (small ? 1.25 : 1));
  };
  resize();
  addEventListener("resize", resize);
  const ease = (x) => { x = Math.min(1, Math.max(0, x)); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
  return {
    render(t) {
      // Close on the mark, then pull back (and orbit a little) to reveal both agents.
      const pull = ease((t - T.pullBack) / 1.4) * (1 - ease((t - T.merge - 0.3) / 1.2) * 0.45);
      const z = (tall ? 2.6 : 2.0) + pull * (tall ? 1.4 : 1.1);
      const yaw = Math.sin(t * 0.35) * 0.12 + pull * 0.08;
      gl.uniformMatrix4fv(U("uView"), false, mat4LookAt([Math.sin(yaw) * z, 0.05, Math.cos(yaw) * z], [0, 0, 0]));
      gl.uniform1f(U("uT"), t);
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.POINTS, 0, total);
    },
    dispose() {
      removeEventListener("resize", resize);
      bufs.forEach((b) => gl.deleteBuffer(b));
      gl.deleteProgram(prog);
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}

// ------------------------------------------------------------------- the sting
// An original ~7 s sting, synthesised live (nothing is downloaded or sampled):
// a shimmer of pentatonic plucks while the shards fly in, a soft impact and a
// D add9 chord when the mark locks, a warm pad under the agent reveal with a
// three-note motif each for AutoMoto and Mew, a swell as they merge, and a
// final bell chord as the mark dissolves.
function makeSound(initialOn) {
  const AC = window.AudioContext || window.webkitAudioContext;
  const state = { on: !!initialOn, blocked: false, ctx: null, master: null, scheduledFrom: null };
  const level = 0.7;
  const api = {
    get on() { return state.on; },
    get blocked() { return state.blocked; },
    async start(offset) {
      if (!AC || !state.on) return;
      try {
        state.ctx = new AC();
        if (state.ctx.state === "suspended") {
          await Promise.race([state.ctx.resume(), new Promise((r) => setTimeout(r, 180))]);
        }
        if (state.ctx.state !== "running") { state.blocked = true; return; } // autoplay policy: wait for a tap
        schedule(offset);
      } catch { state.blocked = true; }
    },
    async unblock(offset) {
      try {
        if (!state.ctx) state.ctx = new AC();
        await state.ctx.resume();
        state.blocked = state.ctx.state !== "running";
        if (!state.blocked && state.scheduledFrom === null) schedule(offset);
      } catch { /* still blocked */ }
    },
    setOn(on, offset) {
      state.on = on;
      if (!state.ctx) { if (on) api.start(offset); return; }
      if (on && state.scheduledFrom === null && state.ctx.state === "running") schedule(offset);
      if (state.master) {
        const g = state.master.gain, now = state.ctx.currentTime;
        g.cancelScheduledValues(now); g.setValueAtTime(g.value, now); g.linearRampToValueAtTime(on ? level : 0, now + 0.2);
      }
    },
    stop(fade) {
      if (!state.ctx) return;
      try {
        if (state.master) { const g = state.master.gain, now = state.ctx.currentTime; g.cancelScheduledValues(now); g.setValueAtTime(g.value, now); g.linearRampToValueAtTime(0, now + fade); }
        const c = state.ctx; setTimeout(() => c.close().catch(() => {}), (fade + 0.2) * 1000);
      } catch { /* already closed */ }
    },
    get scheduled() { return state.scheduledFrom !== null; },
  };
  function schedule(offset) {
    state.scheduledFrom = offset;
    state.master = scheduleSting(state.ctx, offset, state.on ? level : 0);
  }
  return api;
}

/** Schedule the sting on any AudioContext (live or OfflineAudioContext), starting
 *  `offset` seconds in. Returns the master gain node (mute/fade go through it). */
export function scheduleSting(ctx, offset, gain) {
  const master = ctx.createGain(); master.gain.value = gain;
  const comp = ctx.createDynamicsCompressor(); comp.threshold.value = -16; comp.ratio.value = 4;
  master.connect(comp); comp.connect(ctx.destination);
  const verb = ctx.createConvolver();
  const len = Math.floor(ctx.sampleRate * 2.4), ir = ctx.createBuffer(2, len, ctx.sampleRate);
  let seed = 1234567;
  const noise = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x3fffffff - 1; };
  for (let ch = 0; ch < 2; ch++) { const d = ir.getChannelData(ch); for (let i = 0; i < len; i++) d[i] = noise() * Math.pow(1 - i / len, 3); }
  verb.buffer = ir;
  const wet = ctx.createGain(); wet.gain.value = 0.35; verb.connect(wet); wet.connect(master);
  const dry = ctx.createGain(); dry.gain.value = 0.8; dry.connect(master);
  const base = ctx.currentTime + 0.03 - offset;
  const at = (t) => base + t;
  const live = (t, dur) => t + dur >= offset; // skip what has already passed
  const hz = (midi) => 440 * Math.pow(2, (midi - 69) / 12);
  const voice = (t, midi, dur, { type = "sine", gain = 0.2, attack = 0.005, pan = 0, to = dry, detune = 0, harm = 0 } = {}) => {
    if (!live(t, dur)) return;
    const o = ctx.createOscillator(); o.type = type; o.frequency.value = hz(midi); o.detune.value = detune;
    const g = ctx.createGain(); const s = Math.max(at(t), ctx.currentTime);
    g.gain.setValueAtTime(0, s); g.gain.linearRampToValueAtTime(gain, s + attack); g.gain.exponentialRampToValueAtTime(0.0001, s + dur);
    const p = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
    o.connect(g);
    if (p) { p.pan.value = pan; g.connect(p); p.connect(to); p.connect(verb); } else { g.connect(to); g.connect(verb); }
    o.start(s); o.stop(s + dur + 0.05);
    if (harm) voice(t, midi + 12, dur * 0.6, { type: "sine", gain: gain * harm, attack, pan, to });
  };
  // 1. Shimmer: plucks speeding up as the shards fly in (D major pentatonic).
  const penta = [86, 88, 90, 93, 95, 98];
  let r = 99;
  const rr = () => { r = (r * 16807) % 2147483647; return r / 2147483647; };
  for (let k = 0; k < 16; k++) {
    const t = 1.5 * Math.pow(k / 16, 0.75);
    voice(t, penta[Math.floor(rr() * penta.length)], 0.5, { type: "triangle", gain: 0.07 + k * 0.005, pan: rr() * 1.6 - 0.8 });
  }
  // Riser: filtered noise sweeping up to the lock.
  if (live(0, 1.6)) {
    const nb = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate), nd = nb.getChannelData(0);
    for (let i = 0; i < nd.length; i++) nd[i] = noise();
    const src = ctx.createBufferSource(); src.buffer = nb;
    const bp = ctx.createBiquadFilter(); bp.type = "bandpass"; bp.Q.value = 3;
    const g = ctx.createGain(); const s = Math.max(at(0), ctx.currentTime);
    bp.frequency.setValueAtTime(400, s); bp.frequency.exponentialRampToValueAtTime(6000, at(1.6));
    g.gain.setValueAtTime(0.0001, s); g.gain.exponentialRampToValueAtTime(0.09, at(1.55)); g.gain.linearRampToValueAtTime(0, at(1.65));
    src.connect(bp); bp.connect(g); g.connect(dry); src.start(s); src.stop(at(1.7));
  }
  // 2. Lock: soft low impact + D add9 chord.
  if (live(1.6, 0.6)) {
    const o = ctx.createOscillator(); const g = ctx.createGain(); const s = Math.max(at(1.6), ctx.currentTime);
    o.frequency.setValueAtTime(90, s); o.frequency.exponentialRampToValueAtTime(42, s + 0.45);
    g.gain.setValueAtTime(0.5, s); g.gain.exponentialRampToValueAtTime(0.001, s + 0.6);
    o.connect(g); g.connect(dry); o.start(s); o.stop(s + 0.65);
  }
  [62, 66, 69, 76].forEach((m, i) => voice(1.6, m, 1.6, { type: "sawtooth", gain: 0.035, attack: 0.01, pan: (i - 1.5) * 0.3, detune: (i % 2 ? 6 : -6) }));
  [62, 66, 69, 76].forEach((m) => voice(1.6, m, 1.8, { type: "sine", gain: 0.06, attack: 0.01 }));
  // 3. Pad under the reveal: Dmaj7 -> Bm9.
  [[2.6, [50, 62, 66, 69, 73]], [4.1, [47, 62, 66, 69, 73]]].forEach(([t, ch]) =>
    ch.forEach((m, i) => voice(t, m, 2.0, { type: i === 0 ? "sine" : "triangle", gain: i === 0 ? 0.12 : 0.05, attack: 0.6, pan: (i - 2) * 0.25 })));
  // AutoMoto motif (warm, low-left) and Mew motif (bright, high-right).
  [69, 74, 78].forEach((m, i) => voice(3.5 + i * 0.16, m, 0.9, { gain: 0.13, pan: -0.45, harm: 0.4 }));
  [76, 81, 83].forEach((m, i) => voice(3.8 + i * 0.13, m, 0.8, { type: "triangle", gain: 0.09, pan: 0.45, harm: 0.3 }));
  // 4. Merge swell.
  [57, 62, 69, 74].forEach((m) => voice(5.2, m, 1.3, { type: "triangle", gain: 0.06, attack: 0.8 }));
  // 5. Final bell chord and a low root.
  [74, 81, 86].forEach((m, i) => voice(6.25 + i * 0.03, m, 1.6, { gain: 0.11, harm: 0.5, pan: (i - 1) * 0.3 }));
  voice(6.25, 38, 1.6, { gain: 0.12, attack: 0.02 });
  return master;
}

// ---------------------------------------------------------------- What's new
const ICONS = {
  mew: '<path d="M15 45 L24 10 L42 22 Q50 20 58 22 L76 10 L85 45 Q89 58 82 69 Q77 80 65 85 L65 63 L50 75 L35 63 L35 85 Q23 80 18 69 Q11 58 15 45 Z" stroke-width="6"/><path d="M35 37 L44 44 L35 51 M52 51 H62" stroke-width="5"/>',
  automoto: '<rect x="22" y="30" width="56" height="44" rx="14" stroke-width="6"/><path d="M50 30 V16 M42 16 H58" stroke-width="6"/><circle cx="38" cy="52" r="5" fill="currentColor" stroke="none"/><circle cx="62" cy="52" r="5" fill="currentColor" stroke="none"/><path d="M40 64 Q50 70 60 64" stroke-width="5"/>',
  palette: '<path d="M50 14 C28 14 14 30 14 50 C14 70 30 86 48 86 C56 86 56 78 52 74 C48 70 50 64 58 64 H70 C80 64 86 58 86 48 C86 28 70 14 50 14 Z" stroke-width="6"/><circle cx="34" cy="44" r="5" fill="currentColor" stroke="none"/><circle cx="48" cy="30" r="5" fill="currentColor" stroke="none"/><circle cx="66" cy="34" r="5" fill="currentColor" stroke="none"/>',
  layout: '<rect x="14" y="20" width="72" height="60" rx="8" stroke-width="6"/><path d="M62 20 V80 M24 36 H52 M24 50 H52 M24 64 H44" stroke-width="5"/>',
  wand: '<path d="M22 78 L62 38" stroke-width="7"/><path d="M58 30 L70 42" stroke-width="7"/><path d="M74 14 L77 22 L85 25 L77 28 L74 36 L71 28 L63 25 L71 22 Z" fill="currentColor" stroke-width="2"/><path d="M36 18 L38 23 L43 25 L38 27 L36 32 L34 27 L29 25 L34 23 Z" fill="currentColor" stroke-width="2"/>',
  touch: '<path d="M44 52 V22 a7 7 0 0 1 14 0 V48 L72 52 a8 8 0 0 1 6 9 L74 84 H44 L30 66 a6 6 0 0 1 9 -8 Z" stroke-width="6"/>',
  sparkle: '<path d="M50 12 L57 40 L86 50 L57 60 L50 88 L43 60 L14 50 L43 40 Z" stroke-width="6"/>',
  gauge: '<path d="M16 66 A34 34 0 1 1 84 66" stroke-width="6"/><path d="M50 62 L68 38" stroke-width="7"/><circle cx="50" cy="62" r="5" fill="currentColor"/>',
  sidebar: '<rect x="14" y="18" width="72" height="64" rx="8" stroke-width="6"/><path d="M38 18 V82 M22 32 H30 M22 68 H30" stroke-width="5"/>',
  queue: '<rect x="18" y="18" width="64" height="16" rx="5" stroke-width="6"/><rect x="18" y="42" width="64" height="16" rx="5" stroke-width="6"/><rect x="18" y="66" width="40" height="16" rx="5" stroke-width="6"/>',
  settings: '<circle cx="50" cy="50" r="13" stroke-width="6"/><path d="M50 14 V24 M50 76 V86 M14 50 H24 M76 50 H86 M24 24 L31 31 M69 69 L76 76 M76 24 L69 31 M31 69 L24 76" stroke-width="6"/>',
  shield: '<path d="M50 12 L82 24 V48 C82 68 68 82 50 88 C32 82 18 68 18 48 V24 Z" stroke-width="6"/><path d="M36 50 L46 60 L66 40" stroke-width="6"/>',
  chip: '<rect x="26" y="26" width="48" height="48" rx="6" stroke-width="6"/><rect x="40" y="40" width="20" height="20" rx="3" stroke-width="5"/><path d="M38 14 V26 M50 14 V26 M62 14 V26 M38 74 V86 M50 74 V86 M62 74 V86 M14 38 H26 M14 50 H26 M14 62 H26 M74 38 H86 M74 50 H86 M74 62 H86" stroke-width="5"/>',
};
const iconSvg = (name) => `<svg viewBox="0 0 100 100" width="96" height="96" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.sparkle}</svg>`;
const escText = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let wnOpen = null;
/** The animated "What's new" carousel. Resolves when it closes. */
export async function openWhatsNew(ctx) {
  if (wnOpen) return wnOpen;
  wnOpen = (async () => {
    const L = await loadLogic();
    await loadCss();
    let data = null;
    try { const r = await fetch(`/static/whats-new.json?v=${q(VER)}`, { credentials: "same-origin" }); if (r.ok) data = await r.json(); } catch { /* offline */ }
    const { title, cards } = data && !L.validateWhatsNew(data).length ? L.whatsNewFor(data, VER) : { title: "What's new", cards: [] };
    const before = document.activeElement;
    const el = document.createElement("div");
    el.className = "wn-wrap";
    el.innerHTML = `
      <div class="wn" role="dialog" aria-modal="true" aria-labelledby="wnTitle" aria-describedby="wnPos">
        <header class="wn-head"><h2 id="wnTitle">${escText(title)}</h2>
          <button type="button" class="wn-x" aria-label="Close what's new">&times;</button></header>
        <div class="wn-track" aria-roledescription="carousel">
          ${cards.length ? cards.map((c, i) => `
          <article class="wn-card" data-i="${i}" role="group" aria-roledescription="card" aria-label="${i + 1} of ${cards.length}: ${escText(c.title)}" ${i ? "hidden" : ""}>
            <div class="wn-art wn-art-${escText(c.icon)}">${iconSvg(c.icon)}</div>
            <h3>${escText(c.title)}</h3>
            <p class="wn-body">${escText(c.body)}</p>
            <p class="wn-why"><b>Why it helps:</b> ${escText(c.why)}</p>
          </article>`).join("") : `<article class="wn-card" data-i="0"><h3>Nothing new to show</h3><p class="wn-body">The notes for this version could not be loaded.</p></article>`}
        </div>
        <div class="wn-dots" aria-hidden="true">${cards.map((_, i) => `<span class="wn-dot${i ? "" : " on"}"></span>`).join("")}</div>
        <p class="wn-pos" id="wnPos" aria-live="polite"></p>
        <footer class="wn-foot">
          <button type="button" class="btn wn-back">Back</button>
          <button type="button" class="btn primary wn-next">Next</button>
        </footer>
      </div>`;
    const inerted = [...document.body.children].filter((n) => n !== el && !n.inert && n.tagName !== "SCRIPT");
    document.body.appendChild(el);
    inerted.forEach((n) => { n.inert = true; });
    const n = Math.max(cards.length, 1);
    let i = 0;
    const cardEls = [...el.querySelectorAll(".wn-card")];
    const dots = [...el.querySelectorAll(".wn-dot")];
    const back = el.querySelector(".wn-back"), next = el.querySelector(".wn-next"), pos = el.querySelector("#wnPos");
    let resolveClose;
    const closed = new Promise((r) => { resolveClose = r; });
    const show = (to, dir) => {
      const from = i; i = Math.max(0, Math.min(n - 1, to));
      if (from !== i) {
        const a = cardEls[from], b = cardEls[i];
        a.hidden = true; a.classList.remove("in-l", "in-r");
        b.hidden = false; b.classList.remove("in-l", "in-r"); void b.offsetWidth; b.classList.add(dir < 0 ? "in-l" : "in-r");
      }
      dots.forEach((d, k) => d.classList.toggle("on", k === i));
      back.disabled = i === 0;
      next.textContent = i === n - 1 ? "Done" : "Next";
      pos.textContent = `Card ${i + 1} of ${n}`;
      el.dataset.index = String(i);
    };
    const close = () => {
      document.removeEventListener("keydown", onKey, true);
      el.classList.add("wn-out");
      setTimeout(() => {
        inerted.forEach((x) => { x.inert = false; });
        el.remove(); wnOpen = null;
        if (before && before.isConnected && typeof before.focus === "function") before.focus({ preventScroll: true });
        resolveClose();
      }, reducedMotion() ? 0 : 220);
    };
    back.onclick = () => show(i - 1, -1);
    next.onclick = () => (i === n - 1 ? close() : show(i + 1, 1));
    el.querySelector(".wn-x").onclick = close;
    el.addEventListener("click", (e) => { if (e.target === el) close(); });
    function onKey(e) {
      if (e.key === "Escape") { e.preventDefault(); close(); }
      else if (e.key === "ArrowRight" && !e.target.closest?.("input,textarea")) { e.preventDefault(); show(i + 1, 1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); show(i - 1, -1); }
      else if (e.key === "Tab") {
        const f = [...el.querySelectorAll("button:not([disabled])")];
        const k = f.indexOf(document.activeElement);
        e.preventDefault(); f[(k + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
      }
    }
    document.addEventListener("keydown", onKey, true);
    // Swipe on touch (and mouse drag): left for next, right for back.
    let sx = null, sy = 0;
    const track = el.querySelector(".wn-track");
    track.addEventListener("pointerdown", (e) => { sx = e.clientX; sy = e.clientY; });
    track.addEventListener("pointerup", (e) => {
      if (sx === null) return;
      const dx = e.clientX - sx, dy = e.clientY - sy; sx = null;
      if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.2) show(i + (dx < 0 ? 1 : -1), dx < 0 ? 1 : -1);
    });
    track.addEventListener("pointercancel", () => { sx = null; });
    show(0, 1);
    next.focus({ preventScroll: true });
    window.__mewlithWhatsNew = { el, show, close, get index() { return i; }, count: n };
    await closed;
  })();
  return wnOpen;
}
