# Welcome intro and What's new

Mewlith plays a short welcome the first time you open it and once after each update.

## What you see

1. Glowing shards fly in and lock together into the Mewlith cat mark. After an update, the
   new version number appears under the logo.
2. The camera pulls back through a soft field of light, and the mark splits into two shapes:
   **AutoMoto**, your everyday helper, and **Mew**, the GitHub and builds expert. Each gets a
   one-line introduction.
3. They merge back into the logo, which fades away and shows the app exactly as it was.
4. After an update, a few **What's new** cards explain what changed in plain words, one idea per
   card. Use **Next**, **Back** and **Done**, the arrow keys, or swipe on a touch screen.

The whole intro lasts about 7 seconds. Press any key, click or tap anywhere, press **Esc**, or
press **Skip** to close it straight away. **What's new** in the corner closes it and opens the
cards.

## Sound

A short original tune plays with the intro. It's made live in the app with the Web Audio API
(no recording, no third-party music), and it's covered by the same licence as the rest of
Mewlith. Use the sound button in the intro, or the **Intro sound** switch in Settings, to turn
it off; your choice is remembered. If the system blocks sound until you interact, the button
shows **Tap for sound**.

## Settings

**Settings > Appearance > Welcome animation**:

- **Play intro on updates**: on or off. The very first launch always plays it once.
- **Intro sound**: on or off.
- **Replay intro** and **Show what's new**.

**Help** has a **What's new** button too, and Quick commands (Ctrl+K) has **What's new** and
**Replay intro**.

## Slow computers and reduced motion

- With **reduce motion** turned on in your system, the intro has no movement: the logo and the
  two introductions simply fade in and out.
- Without WebGL, on a software-only graphics driver, on a low-power device, or if the 3D scene
  runs below about 24 frames a second, the intro switches to a simple 2D version.

## The particles follow the sound

The sting is tapped by a Web Audio analyser (not connected to the speakers), and the intro's
particles shake with its mids and highs and thump with its bass, using the same maths as the
chat orb (`touch-logic.js`). While sound is off or blocked the bands are zero, so nothing
shakes. Tapping or pressing a key still skips the intro, so there is no touch pull here.

## For maintainers

- Code: `mewlith/web/static/intro.js` (scene, sound, overlay and cards), `intro-logic.js`
  (the show/skip rules and data checks, unit-tested), `intro.css`. They are loaded only when
  the intro or the cards open. The 3D scene is plain WebGL with no library and nothing fetched
  from the internet.
- Text: `mewlith/web/static/whats-new.json`. Changes merged to `main` but not yet released go
  in the `unreleased` block; the release PR renames that block to the new version. Only list
  what is in `main`, in plain words. `apps/desktop/test/intro-logic.cjs` and
  `tests/test_whats_new.py` check the file.
- Browser automation (`navigator.webdriver`) never sees the intro, so screenshots and UI tests
  are unchanged. Add `?intro=force` to the URL to play it anyway (`?intro=force-3d` also
  allows a software GPU), or `?intro=off` to stop it for one load.
- Saved settings: `intro_on_updates`, `intro_sound` and `intro_seen_version` in
  `settings.json` (hosted accounts keep them in the browser).
