# Mewlith brand assets

Official marks and the launch-intro sound for **Mewlith**, by **Yasin Mohammed Miah**.

- **Product:** Mewlith
- **Agents:** AutoMoto (default) and Mew (GitHub, CI and pipeline)
- **Licence:** AGPL-3.0-only, plus a commercial licence from Yasin Mohammed Miah

## Marks

The SVG files in this folder are the source marks (cat, wordmark, logo, tagline, app icons, favicon). The same artwork is also served to the app from `mewlith/web/static/brand/` (the AutoMoto lockup is named `automoto-agent-logo-*.svg` there; the copies here use the older filename `mewlith-agent-logo-*.svg`).

`png/` holds 512 px (long side) transparent exports of each SVG, for previews and docs. Larger 1024 and 2048 px exports, on-dark / on-light presentations, installer and store icons, colour sheets, stills and WAV masters live in the downloadable Mewlith Brand Kit zip.

There is **no standalone Mew logo SVG** in the repository yet. AutoMoto has `mewlith-agent-logo-dark.svg` and `mewlith-agent-logo-light.svg`. In the launch intro Mew is a blue ring (`#4DC7FF`) and AutoMoto is a violet sphere (`#9466FF`).

## Colour

Default UI accent: `#7C3AED`. Logo / installer violet: `#8B5CF6`.

## Type

The app uses the system sans and mono stacks and ships no font files. Logo lettering is outlined in the SVGs. Font files are omitted because we do not have redistribution rights to those system fonts.

## Sound

`sound/` has the original launch-intro sting (synthesised in the app with Web Audio, then rendered and normalised to about −14 LUFS), plus two short cuts from the same file:

| File | Use | Length |
| --- | --- | --- |
| [mewlith-intro-sting.mp3](sound/mewlith-intro-sting.mp3) / [OGG](sound/mewlith-intro-sting.ogg) | Full opening (first launch and after an update) | 8.00 s including tail |
| [mewlith-logo-lock.mp3](sound/mewlith-logo-lock.mp3) / [OGG](sound/mewlith-logo-lock.ogg) | Short hit when the cat mark locks | 1.50 s |
| [mewlith-notification.mp3](sound/mewlith-notification.mp3) / [OGG](sound/mewlith-notification.ogg) | Gentle notification chime (final bell) | 0.50 s |

Formats in the repository are **MP3 and OGG** (small). WAV masters are in the brand kit zip only. Start muted when the system is on silent, offer a sound control, and respect reduced motion.

The synthesis lives in `mewlith/web/static/intro.js` (`scheduleSting`) on the intro branch (pull request 158) until that work is on `main`.

## Credit

Yasin Mohammed Miah. Homepage: <https://mewlith.com>. Source: <https://github.com/ymmiah/AutoMotoAI>.

This folder also lists the source SVGs next to the new `png/` and `sound/` exports.
