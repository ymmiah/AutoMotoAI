// Shared WebGL particle helpers for the launch intro (intro.js) and the in-chat
// assistant orb (orb.js): the glowing point sprite, the AutoMoto sphere and Mew
// ring shapes, their colours, shader compilation and the camera maths.
// Plain WebGL 1, no library, nothing fetched.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)

/** Agent colours (linear-ish RGB, 0..1) and their CSS twins for the 2D fallbacks. */
export const AGENT_RGB = Object.freeze({ automoto: [0.58, 0.40, 1.0], mew: [0.30, 0.78, 1.0] });
export const AGENT_CSS = Object.freeze({ automoto: "#8b5cf6", mew: "#38bdf8" });

/** GLSL helpers both scenes use: ease in/out and the two rotations. */
export const GLSL_COMMON = `
float ease(float x){ x = clamp(x,0.,1.); return x<.5 ? 4.*x*x*x : 1.-pow(-2.*x+2.,3.)/2.; }
mat3 rotY(float a){ float c=cos(a), s=sin(a); return mat3(c,0.,-s, 0.,1.,0., s,0.,c); }
mat3 rotX(float a){ float c=cos(a), s=sin(a); return mat3(1.,0.,0., 0.,c,s, 0.,-s,c); }
`;

/** The glowing sprite: a soft disc that can morph into a diamond shard (vShard = 1). */
export const GLOW_FS = `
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

/** A WebGL context for a glow scene, or null. strict: a software-only GPU counts as none. */
export function glowContext(canvas, strict) {
  try {
    return canvas.getContext("webgl", { alpha: true, antialias: false, premultipliedAlpha: true, failIfMajorPerformanceCaveat: !!strict }) || null;
  } catch { return null; }
}

/** Compile, link and use a program; throws with the driver's log on failure. */
export function program(gl, vs, fs) {
  const sh = (type, src) => {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  };
  const prog = gl.createProgram();
  gl.attachShader(prog, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  gl.useProgram(prog);
  return prog;
}

/** Upload a static float attribute; the buffer is pushed onto bufs so dispose() can free it. */
export function attribute(gl, prog, bufs, name, data, size) {
  const loc = gl.getAttribLocation(prog, name);
  if (loc < 0) return;
  const b = gl.createBuffer(); bufs.push(b);
  gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
}

/** Additive glow blending, no depth: the look both scenes share. */
export function glowBlend(gl) {
  gl.disable(gl.DEPTH_TEST);
  gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
}

/** Free a scene's buffers, program and context. */
export function disposeGl(gl, prog, bufs) {
  bufs.forEach((b) => gl.deleteBuffer(b));
  gl.deleteProgram(prog);
  gl.getExtension("WEBGL_lose_context")?.loseContext();
}

/** AutoMoto: point k of n on a lit sphere of radius R (Fibonacci spiral). Returns [pos, normal]. */
export function spherePoint(k, n, R) {
  const y = 1 - (k / Math.max(n - 1, 1)) * 2, rr = Math.sqrt(Math.max(0, 1 - y * y)), a = k * 2.399963;
  return [[Math.cos(a) * rr * R, y * R, Math.sin(a) * rr * R], [Math.cos(a) * rr, y, Math.sin(a) * rr]];
}

/** Mew: a random point on a lit torus (ring radius R, tube radius r). Returns [pos, normal]. */
export function torusPoint(rand, R, r) {
  const u = rand() * Math.PI * 2, v = rand() * Math.PI * 2;
  return [[(R + r * Math.cos(v)) * Math.cos(u), r * Math.sin(v), (R + r * Math.cos(v)) * Math.sin(u)],
    [Math.cos(v) * Math.cos(u), Math.sin(v), Math.cos(v) * Math.sin(u)]];
}

export function mat4Persp(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}

export function mat4LookAt(eye, target) {
  const [ex, ey, ez] = eye;
  let zx = ex - target[0], zy = ey - target[1], zz = ez - target[2];
  let l = Math.hypot(zx, zy, zz); zx /= l; zy /= l; zz /= l;
  let xx = zz, xy = 0, xz = -zx; // up = (0,1,0) cross z
  l = Math.hypot(xx, xy, xz) || 1; xx /= l; xy /= l; xz /= l;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
    -(xx * ex + xy * ey + xz * ez), -(yx * ex + yy * ey + yz * ez), -(zx * ex + zy * ey + zz * ez), 1]);
}

// ----------------------------------------------------------------- touch and sound
// Shader twins of touch-logic.js (pullOffset, waveOffset, bassOffset, vibration). They are
// built from the same TUNING numbers, so the website, the orb and the intro feel alike.
const gf = (x) => Number(x).toFixed(5);

/** Vibration with the sound: uniforms uBass/uMid/uHigh (0..1), vibe(t, r) and thump(ndc, R, r, t). */
export const glslSound = (T) => `
uniform float uBass; uniform float uMid; uniform float uHigh;
float vibe(float t, float r){ return 1. + (sin(t*38. + r*18.84) * uHigh * ${gf(T.vibe)} + sin(t*17. + r*6.28) * uMid * ${gf(T.vibe)}) * 1.2; }
vec2 thump(vec2 ndc, float R, float r, float t){
  float rd = length(ndc) + 1e-4;
  return ndc / rd * uBass * ${gf(T.bass)} * R * (.6 + .4 * sin(r*6.283 + t*9.));
}
`;

/** Gravity well and tap rings: uniforms uPtr (clip space), uPull (spring value), uWaves[3] (x, y, age; age < 0 = unused). */
export const glslTouch = (T) => `
uniform vec2 uPtr; uniform float uPull; uniform vec3 uWaves[${T.maxWaves}];
vec2 touchOffset(vec2 ndc, float R){
  vec2 off = vec2(0.);
  if (abs(uPull) > .001) {
    vec2 d = uPtr - ndc; float dist = length(d) + 1e-4;
    float well = clamp(abs(uPull), .05, 1.) * ${gf(T.well)} * R;
    off += d / dist * uPull * ${gf(T.pull)} * R * min(1., dist / (${gf(T.core)} * R)) / (1. + dist * dist / (well * well + 1e-9));
  }
  for (int i = 0; i < ${T.maxWaves}; i++) {
    vec3 w = uWaves[i];
    if (w.z >= 0. && w.z < ${gf(T.waveLife)}) {
      vec2 rr = ndc - w.xy; float rd = length(rr) + 1e-4;
      float dd = rd - w.z * R * ${gf(T.waveSpeed)};
      float band = exp(-(dd * dd) / (R * R * ${gf(T.waveBand)}));
      off += rr / rd * band * (${gf(T.waveLife)} - w.z) * R * ${gf(T.waveGain)};
    }
  }
  return off;
}
`;
