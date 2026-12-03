# Colour: match first, then look

> In Mewlith the `director_*` tools run these helpers for you (`scripts/X.py` = `director_X`: validate_shotlist, init_project, assemble, colour_match, make_luts, mix_audio, loudnorm (loudnorm_2pass), burn_captions, brand_mark, qc (qc_check), consent_* (consent_gate)). The command lines are the same helpers for use outside the app.

Order is always **(1) conform -> (2) match shots to a hero shot -> (3) apply one look LUT -> (4) final checks**. Matching first means one look can sit on top of every shot; grading unmatched shots just makes the mismatch louder.

## 0. Colour space (keep it simple)
- AI generators and phone footage are **sRGB / Rec.709-gamma, SDR**. All LUTs from `make_luts.py` are display-referred (0-1 gamma in -> out): apply them to the conformed 8-bit/yuv420p Rec.709 clips with `lut3d`.
- Tag outputs Rec.709: `-colorspace bt709 -color_primaries bt709 -color_trc bt709` (add after the final encode if players shift colours).
- **ACES / log footage** (camera log, ProRes RAW): do a proper input transform first (camera LUT or OCIO/ACES) to Rec.709, *then* use these looks. Don't put a Rec.709 look on log footage; it will crush. HDR (PQ/HLG) is out of scope: tone-map to SDR first (`zscale`/`tonemap` filters) and say so in the log.
- Work in 8-bit for delivery; use `interp=tetrahedral` for LUT application.

## 1. Shot matching (`scripts/colour_match.py`)
```bash
python3 scripts/colour_match.py --ref gen/video/S01-01.mp4 --clips gen/video/S01-02.mp4 gen/video/S03-01.mp4 \
        --outdir match --apply [--strength 0.85] [--keep-luma] [--skin-protect 0.7]
```
- Method: Reinhard-style mean/std transfer in CIE Lab, baked into a per-clip 33^3 `.cube`. Std ratio is clamped to 0.7-1.4; skin-coloured pixels keep their own hue/chroma; `--strength` blends back toward the original.
- Pick the **hero shot** = the one with the best skin tone and exposure (usually the first close-up of the main character).
- Use `--keep-luma` when shots differ in brightness on purpose (day/night). Don't match across scenes meant to look different: match **within a scene**, then let the look unify the film.
- Check `match/report.json`: distance after should drop clearly (synthetic test: 25.0 -> 7.6 and 8.3 -> 3.4). If a clip gets worse or turns grey, lower `--strength` or regenerate the shot.
- Not magic: it fixes colour cast and exposure, not different lighting direction.

## 2. Looks (`scripts/make_luts.py`)
`python3 scripts/make_luts.py --out luts/` writes all `.cube` files (33^3, no downloads, no licence issues):

| Look | Character | Use |
|---|---|---|
| `teal-orange` | teal shadows, warm highlights, +contrast, +sat | action, trailers, product hero |
| `warm-documentary` | warm, flatter, lifted blacks, -sat | interviews, stories, community content |
| `cool-tech` | blue-cyan highlights, crisp, -sat | software demos, tech explainers |
| `mewlith-brand` | Midnight `#0D1117` / violet `#8B5CF6` shadows, hint of Mew blue `#4DC7FF` in highlights, gentle contrast | Mewlith promos, UI-heavy cuts |
| `clean-commercial` | neutral, bright, +sat, soft roll-off | ads, e-commerce |
| `neutral-s-curve` | contrast only | safe default, utility |
| `identity` | no change | testing |

Apply: `ffmpeg -i in.mp4 -vf "lut3d=file=luts/mewlith-brand.cube:interp=tetrahedral" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a copy out.mp4` (or in the same pass as captions/overlays: put `lut3d` **before** burned-in captions and logos so they stay unaltered).
- Strength: `--strength 0.6` for a lighter touch. Custom look: `--name my_look --custom '{"sat":1.1,"gain":[1.03,1,0.96],"contrast":0.3,"shadow_tint":[0,0.01,0.04]}'` (keys: gain, offset, gamma, contrast, shadow_tint, highlight_tint, sat, black_lift, rolloff, skin_protect).
- **Skin tones:** every look blends the original hue/chroma back on skin-coloured pixels (`skin_protect`). Measured with `make_luts.py --report` on five skin patches (light to dark): max hue shift **<= 5.3 deg** for all looks except `teal-orange` (8.4 deg, on the very lightest patch only). Still look at faces after grading.

## 3. Quick fixes with plain ffmpeg (when a LUT is overkill)
- Exposure/contrast/saturation: `eq=brightness=0.04:contrast=1.08:saturation=1.05:gamma=1.0`
- Curves: `curves=preset=increase_contrast` or `curves=all='0/0 0.25/0.2 0.75/0.8 1/1'`
- Colour cast: `colorbalance=rs=-.05:bs=.05` (shadows) / `rh`, `bh` (highlights); white balance: `colortemperature=temperature=5600`
- Denoise AI shimmer: `hqdn3d=2:1.5:3:3` (light), grain to glue clips: `noise=alls=6:allf=t`

## 4. Final checks
- Faces: skin looks like skin (not orange/green/grey) in every shot; same person = same skin tone.
- No clipped highlights (`signalstats` YMAX near 255 for long spans) or crushed blacks; whites stay near-white.
- Scene-to-scene: cut between the hero shots of two scenes and look at the jump.
- Brand frames (end card, logo): keep **un-graded** (apply the look before overlaying them) so brand colours stay exact.
