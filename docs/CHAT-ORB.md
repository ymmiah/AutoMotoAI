# Animated assistant orb

The chat shows a small animated orb in the same look as the welcome intro: **AutoMoto** is a
violet sphere of light and **Mew** is a blue ring. When both are working on a reply, Mew's ring
circles AutoMoto's sphere.

## What you see

| When | Where | What it does |
|---|---|---|
| A reply is being worked on | In the reply, in place of the three "working" dots | Swirls gently, with a bright band sweeping round, next to the current step: *Thinking…*, *Searching the web…*, *Reading a web page…* and so on |
| You use voice typing (the microphone button) | A larger orb above the message box | Moves with your voice. Shows *Listening…* and a **Stop** button |
| You press **Read aloud** on a reply | The same larger orb | Pulses with each word as it's read. Shows *Reading aloud…* and a **Stop** button |
| Nothing is happening | Nowhere | Hidden |

The orb shows whichever agent is working. Most replies are AutoMoto's, so you see the sphere.
A request that Mew leads (for example one that starts with `@Mew`) shows the ring, and a reply
where both work shows both.

## How it follows your voice

Voice typing uses your browser's own speech recogniser, which handles the microphone itself.
Mewlith doesn't add a new microphone feature or a new permission prompt:

- If the browser has **already** been given microphone permission for Mewlith, the orb reads the
  microphone level with the Web Audio API and moves with how loudly you speak.
- Otherwise, and always on Android (where a second microphone reader would stop voice typing),
  it pulses whenever the recogniser hears sound or new words.

Read aloud uses the browser's speech synthesis, which doesn't let pages hear its audio, so the
orb pulses on each word the browser reports, over a gentle rhythm.

## Touch it, and it moves with sound

- **Press, drag or touch the orb** and its particles gravitate toward your finger or pointer
  (a gravity well), then spring back with a small bounce when you let go. A **quick tap** sends
  a ring pulse outward, and on a phone with a vibration motor it adds a very short buzz.
  The big voice orb keeps the gesture to itself; the small one in the message list still lets
  the page scroll (it only reacts to presses that stay on it).
- **It vibrates with the sound.** While you use voice typing and the browser already has
  microphone permission, the orb follows the bass, mids and highs of your voice. Otherwise, and
  while a reply is read aloud, it follows the same gentle rhythm and word pulses as before and
  shakes with them. The launch intro does the same with its own sting (tapping the intro still skips it).
- The strength is the one tuned on the website's orb (`TUNING` in `touch-logic.js`). Because the chat orb
  sits in a bigger canvas than the website's, its reference radius is 1.5 times the sphere's.
- Not under reduced motion (the orb is a still picture with no touch handling), and the 2D
  fallback leans toward the finger and pulses too. Turning the orb off removes all of it.

## Comfort, speed and accessibility

- **Reduced motion** (your system setting): the orb is drawn once and doesn't move.
- **No WebGL, a software-only graphics driver, a low-power device, or a slow first second**: a
  simpler 2D orb is drawn instead of the 3D particles. These are the same rules the intro uses.
- It never draws more than 30 frames a second, stops completely when nothing is showing, and
  pauses while the tab or window is hidden.
- It loads only the first time it's needed (about 36 KB, 13 KB compressed, nothing from the internet) and
  takes up exactly the space of the dots it replaces, so nothing on the page moves.
- Screen readers hear short, polite updates such as "Listening" or "Searching the web…". The
  animation itself is hidden from them.

## Turning it off

**Settings > Appearance > Assistant animation > Animated assistant orb.** On a hosted Mewlith
account the choice is kept in this browser.

## For developers

- `mewlith/web/static/particles.js`: the WebGL helpers shared with the intro (glow sprite,
  sphere and ring shapes, colours, camera maths).
- `touch-logic.js`: the pure maths for the gravity pull, finger spring, tap ring and the bass/mid/high
  bands, with the tuning numbers. `particles.js` builds the shader code from them (`glslTouch`, `glslSound`),
  so the chat orb and the launch intro share one set. Unit tests: `apps/desktop/test/touch-logic.cjs`.
- `orb-logic.js`: the pure rules (state machine, which view shows, announcements, fallbacks,
  microphone source, levels, frame cap). Unit tests: `apps/desktop/test/orb-logic.cjs`.
- `orb.js` and `orb.css`: the renderer and views, loaded on first use by `orb-bridge.js`, which is
  the only part `app.js` and `shell.js` import.
- Browser test: `apps/desktop/test/orb.cjs`. The orb never shows under browser automation unless
  the URL has `?orb=force` (or `?orb=force-3d` to keep 3D on a software GPU), so the other UI
  tests and the visual baselines don't change. `?orb=off` turns it off for one page load.
- Setting: `orb_enabled` (default on).
