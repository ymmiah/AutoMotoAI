# MewPet — Stage 15 local companion prototype

The prototype is in Mewlith's local `#/mewpet` route, separately opt-in
with MEWLITH_MEWPET_EXPERIMENTAL=1 and a local authenticated session.
It shows an original purple companion in a **simulated desktop region**.
Windows/macOS/Linux are visual concepts, not detected or real operating
system desktops. Native OS overlay, Tauri build, startup shortcut and
macOS acceptance are not implemented.

- Size between 56 and 176 pixels, clamped to responsive preview bounds.
- Explicit walk/pause, walking animation and boundary reversal; paused
  by default. Reduced-motion system preference disables walking.
- Drag only its own button or move using arrow keys. Hide/show, reset
  and platform concept selector. Motion stops when the preview closes.
- Clicking opens a local companion menu, a chat link and preview-only
  permission status. It cannot approve or execute any operation.
- No screen reading, global input, background tracking, auto-start,
  persistence, network access or real app launch. No new production
  authority, no native overlay claims.

Acceptance: deterministic model and authenticated capability tests; real
guarded Chromium interaction and silent recording of the actual app
preview, if available. No user desktop captured and no generated music.

## Actual acceptance and recording

8/8 live Chromium interaction checks passed, including move, drag, pause,
resize, concept switching, hide/show, reduced-motion and responsive bounds.
The 11.3-second 1280x800 H.264 video is assembled from 113 actual browser
screenshots sampled sequentially while testing the live UI; it is silent,
with no audio stream. Screenshots are genuine source-app preview captures,
not native desktop screenshots. No nonfixture browser requests, external
Python requests or page errors; 20 unrelated local health probes blocked.
