# Delivery: platform presets, loudness, brand mark, AI label

Worldwide defaults, nothing tied to one country. `director_presets` lists everything; data lives in `data/presets.json` (add a platform there, no code change).

## Platforms (aspect | loudness | where it comes from)
Pick the platform from the brief, then use its aspect for the shot list and its loudness for `director_loudnorm`.

| Platform | Aspect | Loudness preset |
|---|---|---|
| YouTube | 16:9 (Shorts 9:16) | social -14 LUFS (reported, not a requirement) |
| TikTok, Douyin, Kuaishou, Instagram Reels, Facebook Reels, WhatsApp Status, VK Clips | 9:16 | social -14 (assumed) |
| Instagram feed, Facebook feed, LinkedIn | 4:5 or 1:1 (LinkedIn 1:1) | social -14 (assumed) |
| X, Bilibili, VK Video | 16:9 | social -14 (assumed) |
| Broadcast Europe (EBU R128) | 16:9 | **-23 LUFS, -1 dBTP (official)** |
| Broadcast US (ATSC A/85) | 16:9 | **-24 LKFS, -2 dBTP (official)** |
| Broadcast Japan (ARIB TR-B32) | 16:9 | **-24 LKFS, -1 dBTP (official)** |

Source tags: **official** = a published standard or spec; **reported** = widely reported, not published by the platform; **assumed** = a safe default with no public spec. Only broadcast is official. Instagram's official minimums are 720 px width and 30 fps. Confirm limits (length, size, codec) on the platform's own upload page before a client delivery. Safe zone for vertical video: keep text out of the top 14% and bottom 22%. China-bound platforms (Douyin, Kuaishou, Bilibili): label AI content visibly and in metadata (section `legal`).

Units and dates: seconds, pixels and ISO dates (YYYY-MM-DD) everywhere; never assume the person's country or locale: ask for the platform and the audience.

## Brand mark: the person's own, off by default
`director_brand_mark(src, dst)` uses `brand.json` in the project (created by `director_init_project` with `mark_text` / `mark_logo`) or the arguments: text (any script) and/or a PNG logo, position (tl tr bl br tc bc c), opacity, scale. **No mark is added unless one is configured**; the tool says SKIPPED and writes nothing. Ask once whether they have a logo or mark text; do not invent one, and do not use anyone else's.

## AI label
`director_ai_label(src, dst, visible="start")` writes `ai_generated` metadata (no re-encode) and, with `visible: start|always`, a label at least 5% of the short side for at least 2 s. Use it by default on the final export; see section `legal` for why. Put the label text in the viewer's language.
