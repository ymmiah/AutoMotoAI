# Model matrix and licence table

**Rule:** only weights usable commercially under their *real* terms, **in every country**, go in the default pipeline (users are worldwide, so a licence with a regional carve-out is not a default) (Mewlith is AGPL-3.0-only + a commercial licence, so everything made with it must stay commercially usable). Verified on **2026-12-03** from the Hugging Face API licence field, the model card / LICENSE text and the GitHub licence field. Licences change: re-check the URL before a paid or client job. This is a working summary, not legal advice.

Legend: **INCLUDE** = default allowed · **COND** = allowed only if you accept the stated conditions (never the silent default) · **EXCLUDE** = do not use.
**Licences by region and size:** region-restricted licences (HunyuanVideo: not in the EU, UK or South Korea) stay EXCLUDE. Revenue-threshold licences (LTX: US$10M; Stable Audio Open: US$1M) are COND = **the person decides** with their own numbers; never the silent default. This is a working summary, not legal advice.

## 1. Image generation
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| FLUX.1-schnell (12B) | Apache-2.0 | https://huggingface.co/black-forest-labs/FLUX.1-schnell | **INCLUDE** (default) | Gated on HF: click-accept once (auto-approved), then `hf auth login`. 1-4 steps, `guidance_scale=0.0` (model card). Text-only: no reference-image identity. |
| FLUX.1-schnell GGUF (city96, Q4_K_S 6.8 GB / Q8_0 12.7 GB) | Apache-2.0 (same as the base) | https://huggingface.co/city96/FLUX.1-schnell-gguf | **INCLUDE** (Director's built-in stills) | Pinned in `data/visual_models.json`; not gated (the base repo's text encoders/VAE are, so those come as copyable sign-in steps). |
| FLUX.2 [klein] 4B | Apache-2.0 | https://huggingface.co/black-forest-labs/FLUX.2-klein-4B | **INCLUDE** | Card: text-to-image + multi-reference editing in one model, ~13 GB VRAM, in Diffusers (`Flux2KleinPipeline`) and ComfyUI. Use for **character consistency from reference images**. |
| Qwen-Image / Qwen-Image-Edit (20B) | Apache-2.0 | https://huggingface.co/Qwen/Qwen-Image-Edit | **INCLUDE** (heavy) | Strong text-in-image and edits; large. Hosted/24 GB+ only. |
| SDXL base 1.0 + h94 IP-Adapter | SDXL: `openrail++` tag; IP-Adapter: Apache-2.0 | https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0 · https://huggingface.co/h94/IP-Adapter | **COND** | OpenRAIL++ allows commercial use with use-based restrictions: read the licence text first. Fallback path for IP-Adapter identity on low VRAM. |
| FLUX.1-dev, FLUX.1-Kontext-dev | `flux-1-dev-non-commercial-license` | https://huggingface.co/black-forest-labs/FLUX.1-dev | **EXCLUDE** | Non-commercial. |
| FLUX.2-dev | `flux-non-commercial-license` | https://huggingface.co/black-forest-labs/FLUX.2-dev | **EXCLUDE** | Non-commercial. |
| InstantX FLUX.1-dev IP-Adapter | inherits FLUX.1-dev non-commercial | https://huggingface.co/InstantX/FLUX.1-dev-IP-Adapter | **EXCLUDE** | Same. |

**Character consistency ladder** (use the first that works): (1) one fixed character description pasted into every prompt + a character reference sheet made first; (2) a reference-conditioned model (FLUX.2 klein 4B / Qwen-Image-Edit) fed the sheet for every shot; (3) IP-Adapter on SDXL (COND); (4) shot the problem away: back/silhouette/over-shoulder/hands shots, cut away before drift shows. Fixed seeds alone do **not** hold identity across different prompts.

**Never AI-draw logos, brand marks or on-screen text** (garbled): `source:"graphics"` shots are built with Remotion / the brand kit.

## 2. Video generation
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| Wan2.2 TI2V-5B (T2V + I2V, 720p@24fps) | Apache-2.0 | https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B · https://github.com/Wan-Video/Wan2.2 | **INCLUDE** (default I2V) | README: runs on **>=24 GB VRAM** (e.g. RTX 4090) with `--offload_model True --convert_model_dtype --t5_cpu`. Official sizes `704*1280`, `1280*704` (from `wan/configs`). `--frame_num` must be 4n+1. |
| Wan2.2 TI2V-5B GGUF (QuantStack, Q4_K_M 3.4 GB / Q8_0 5.4 GB) | Apache-2.0 (same as the base) | https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF | **INCLUDE** (Director's built-in I2V) | Pinned in `data/visual_models.json` (revision + SHA-256). Runs on 8 GB with the text encoder on the CPU: measured 1258 s for a 2 s 1280x704 clip on an RTX 5060 8 GB (section `hardware`). |
| Wan2.2 T2V-A14B / I2V-A14B / S2V-14B | Apache-2.0 | https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B | **INCLUDE** (hosted/80 GB) | README: single-GPU command needs **>=80 GB VRAM**. S2V = speech-to-video. |
| Wan2.1 T2V-1.3B / T2V-14B / I2V-14B-480P/720P / VACE | Apache-2.0 | https://huggingface.co/Wan-AI/Wan2.1-T2V-1.3B · https://github.com/Wan-Video/Wan2.1 | **INCLUDE** | README: T2V-1.3B needs **8.19 GB VRAM**, 5 s 480p on an RTX 4090 in ~4 min (no optimisation). Best low-VRAM option. VACE = reference/edit control. |
| LTX-Video (2B/13B 0.9.x) | HF tag `other`. 2B 0.9.x: OpenRAIL-M (file `ltx-video-2b-v0.9.5.license.txt`). 13B 0.9.7+: "LTX-Video Open Weights License": entities with **>= US$10M annual revenue** need a paid licence; plus Attachment A restrictions | https://huggingface.co/Lightricks/LTX-Video (code repo is Apache-2.0, weights differ) | **COND** | Fast. Fine for a small creator; not a safe default for a product others redistribute. |
| LTX-2 (+2.3) | LTX-2 Community License (2026-01-05): same US$10M threshold | https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2 | **COND** | As above. |
| CogVideoX-5B | CogVideoX License: commercial use needs **registration**; free up to 1M visits/month; revocable; PRC law/Beijing court | https://huggingface.co/THUDM/CogVideoX-5b/blob/main/LICENSE | **COND** | Not default. |
| CogVideoX-2B | Apache-2.0 (HF tag) | https://huggingface.co/zai-org/CogVideoX-2b | **INCLUDE** (low quality) | Tag only, card text not re-read. |
| HunyuanVideo | Tencent Hunyuan Community License; **"does not apply in the European Union, United Kingdom and South Korea"** | https://huggingface.co/tencent/HunyuanVideo/blob/main/LICENSE | **EXCLUDE** | The licence grants nothing in those regions, so it cannot be a worldwide default. Same for HunyuanVideo-Foley. A person outside those regions may decide for themselves after reading it. |
| Real-ESRGAN (upscale) | BSD-3-Clause | https://github.com/xinntao/Real-ESRGAN | **INCLUDE** | Portable `realesrgan-ncnn-vulkan` build: no CUDA/PyTorch, needs a Vulkan GPU. |
| RIFE (interpolation) | MIT | https://github.com/hzwer/ECCV2022-RIFE · https://github.com/nihui/rife-ncnn-vulkan | **INCLUDE** | ncnn-vulkan portable build. Use to smooth 24 -> 48/60 fps or slow-mo; not for fixing bad motion. |

AI-video reality check: clips are ~5 s, drift in identity/physics, and can't spell. Plan shots at 2-5 s, cut often, anchor each shot on a still, keep hero faces short.

## 3. Speech (TTS)
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| Kokoro-82M v1.0 | Apache-2.0 (card; training data credited: Koniwa CC BY 3.0, SIWIS CC BY 4.0) | https://huggingface.co/hexgrad/Kokoro-82M | **INCLUDE** (default narration, `director_narrate`) | Languages in README: en-US, en-GB, es, fr, hi, it, ja, pt-BR, zh (54 stock voices). Pinned: revision `f3ff3571791e39611d31c381e3a41a3af07b4987`, `kokoro-v1_0.pth` SHA-256 `496dba11...` (matches the card); every voice file pinned in `data/engines.json`. Engine: `kokoro` 0.9.4 (Apache-2.0, **Python 3.10-3.12 only**) + `misaki` (Apache-2.0). Its phonemizer is `phonemizer-fork` (**GPL-3.0-or-later**) with **eSpeak NG (GPL-3.0-or-later)** for es/fr/hi/it/pt-BR and English fallback: both allow commercial use; they are a separate optional install in the Director environment, never bundled with Mewlith (a commercial-licence customer who redistributes them must follow the GPL for those parts). English also needs spaCy `en_core_web_sm` 3.8.0 (MIT, pinned wheel hash). For every other language see "Voice coverage" below. |
| Piper (engine) + `rhasspy/piper-voices` | Engine now `OHF-Voice/piper1-gpl`: **GPL-3.0** (old `rhasspy/piper` MIT, archived). Voices: each has its **own dataset licence** in its MODEL_CARD | https://github.com/OHF-Voice/piper1-gpl · https://huggingface.co/rhasspy/piper-voices | **COND** | Run as an external CLI (don't link into the AGPL/commercial app). Check the voice's MODEL_CARD. **Bangla `bn_BD-google-medium`: trained on OpenSLR-37 (CC-BY-SA-4.0) + CMU licence**: credit it and have the share-alike question reviewed before commercial release. Per-voice verdicts for all 190 voices: `data/piper_voices.tsv`. |
| Canora (Polish, German, French, Spain Spanish, Italian, Portuguese PT, Russian, Dutch, Turkish, Norwegian, Korean) | Apache-2.0 (each repo's LICENSE + NOTICE; checked 2026-12-04) | https://huggingface.co/empiriolabsai | **INCLUDE** (`director_narrate`, engine `canora`) | Kokoro-82M architecture, loaded by the same `kokoro` package; 1-2 designed stock voices per language ("not of real people"); the card does not list the training data. Phonemes come from the repo's own `g2p_xx.py` (pinned by SHA-256 and checked on every run before it is executed), which runs the **eSpeak NG** program (GPL-3.0, separate program). Pinned revisions: pl `63cffee2`, de `eae7fd96`, fr `ad819cc0`, es `37d88fb2`, it `0f2f3437`, pt `31b9c7c9`, ru `a94b594f`, nl `4a4920ea`, tr `26d21703`, no `1beb26bf`, ko `ad11531a`. No Romanian or Ukrainian model. |
| Piper voices used by Director (`data/voices.json`) | Per voice (MODEL_CARD): CC0, public domain, CC BY 4.0 (credit), Apache-2.0, Unlicense; `bn_BD-google-medium` CC BY-SA 4.0 (offered, never picked by default) | https://huggingface.co/rhasspy/piper-voices (revision `0e65c26a`) | **INCLUDE** (engine `piper`) | Romanian (mihai, CC0), Ukrainian (tetiana, mykyta, Apache-2.0), Arabic MSA (ClArTTS, CC BY 4.0; Piper adds diacritics itself), Mexican Spanish (claude Apache-2.0, ald Unlicense), Spain Spanish (davefx CC0), Polish (gosia, darkman CC0), German (thorsten CC0), French (siwis CC BY), British (cori public domain, alba Scottish CC BY, vctk 109 UK/Irish speakers CC BY), US (ljspeech PD, joe, kathleen CC0). The engine `piper-tts` is **GPL-3.0-or-later** and is only ever run as its own program (`python -m piper_tts`), never imported into Mewlith. |
| Indic Parler-TTS | Apache-2.0 (card; training data credited: IndicTTS, LIMMITS, Rasa CC BY 4.0, GLOBE) | https://huggingface.co/ai4bharat/indic-parler-tts (revision `660bc53c`) | **INCLUDE** (engine `parler`, Bangla and Hindi) | Gated on Hugging Face (sign in and accept once), so Mewlith prints copyable `hf download` steps instead of fetching it; weights pinned by SHA-256, small files by git blob id. Named speakers: Bengali Aditi, Arjun, Tapan, Rashmi, Arnav, Riya; Hindi Divya, Rohit. About 3.75 GB; `parler-tts==0.2.3` (Apache-2.0) needs transformers 4.46.1. The Bengali recordings are from India; a Bangladesh-accent voice exists only as the share-alike Piper voice. |
| Audar-TTS Flash (Arabic MSA + Gulf) | AudarAI Open License v1.0 (commercial use allowed, no revenue cap; Singapore law) | https://huggingface.co/audarai | **LATER** | Candidate for Gulf/Saudi Arabic; needs llama.cpp + NeuCodec, not shipped yet. Egyptian/Levantine/Maghrebi claims are for the larger family and were not verified for Flash. |
| Habibi-TTS (EGY/IRQ/MAR/ALG), VoiceTuT (Egyptian), Replica Harf (EG/SA/SY) | Repos say Apache/MIT, but Habibi is initialised from F5-TTS (CC-BY-NC weights), VoiceTuT from OmniVoice (CC-BY-NC), Harf is a custom non-commercial licence | - | **EXCLUDE** | Non-commercial at the base: Arabic dialects other than MSA get the copy-ready fallback. |
| MMS-TTS (Bangla etc.) | CC-BY-NC-4.0 | https://huggingface.co/facebook/mms-tts-ben | **EXCLUDE** | Non-commercial. |
| XTTS-v2 | Coqui Public Model License: "allows only non-commercial use of a machine learning model **and its outputs**" (checked on the archived licence text; coqui.ai/cpml now 404) | https://huggingface.co/coqui/XTTS-v2 | **EXCLUDE** | Non-commercial, and outputs too. |
| F5-TTS | Weights CC-BY-NC-4.0 (trained on Emilia) | https://huggingface.co/SWivid/F5-TTS | **EXCLUDE** | Code is MIT; the **weights** are not commercial. |

### Voices by language and accent (checked 2026-12-04; `director_voices` shows the same)
Every voice below allows commercial use worldwide, UK included; credit lines go into CREDITS.md automatically. **local** = spoken on this computer once its files are downloaded; **fallback** = the lines come back as copy blocks with free-first options (record it, or a voice service the person chooses) - nothing is faked or read in the wrong accent. Pick a voice per line with `engine:voice`.

<!-- ACCENTS:begin -->
| Language / accent | Code | Status | Local stock voices (engine:voice) | Notes |
|---|---|---|---|---|
| English - British | `en-GB` | **local** | `kokoro:bf_emma`, `kokoro:bm_george`, `kokoro:bf_isabella`, `kokoro:bm_lewis` (+7) | Southern British (Kokoro, cori); Scottish (alba); many UK and Irish regional accents (vctk). |
| English - American | `en-US` | **local** | `kokoro:af_heart`, `kokoro:am_michael`, `kokoro:af_bella`, `kokoro:am_adam` (+7) |  |
| Bangla (Bengali) | `bn` | **local** | `parler:Aditi`, `parler:Arjun`, `parler:Tapan`, `parler:Rashmi` (+3) | Indic Parler speakers are from India's Bengali recordings (IndicTTS); the Bangladesh voice (piper bn_BD) is share-alike, so it is offered only when you pick it. Indic Parler needs a free Hugging Face sign-in once (gated download). |
| Hindi | `hi` | **local** | `kokoro:hf_alpha`, `kokoro:hf_beta`, `kokoro:hm_omega`, `kokoro:hm_psi` (+2) |  |
| Arabic - Modern Standard (fusha) | `ar` | **local** | `piper:ar_JO-clartts-medium` | One male MSA/Classical voice. Piper adds the diacritics (tashkeel) itself; text with your own diacritics reads best for names and religious text. |
| Arabic - Gulf / Saudi | `ar-SA` | fallback (copy-ready lines + options) | - | No local model is shipped yet. Candidate checked: Audar-TTS Flash (AudarAI Open License v1.0, commercial use allowed) speaks MSA and Gulf/Emirati; it is planned for a later Director update. Today: record it, or a voice service you choose. |
| Arabic - Egyptian | `ar-EG` | fallback (copy-ready lines + options) | - | Every open Egyptian model checked is non-commercial at its base (Habibi-TTS from F5-TTS CC-BY-NC, VoiceTuT from OmniVoice CC-BY-NC, Replica Harf custom NC). Record it or use a voice service you choose. |
| Arabic - Levantine (Syria, Lebanon, Jordan, Palestine) | `ar-LEV` | fallback (copy-ready lines + options) | - | No commercially licensed local Levantine voice found. Record it or use a voice service you choose. |
| Arabic - Maghrebi (Morocco, Algeria, Tunisia) | `ar-MA` | fallback (copy-ready lines + options) | - | No commercially licensed local Maghrebi voice found (Habibi-TTS MAR/ALG are non-commercial at the base). Record it or use a voice service you choose. |
| Arabic - Iraqi | `ar-IQ` | fallback (copy-ready lines + options) | - | No commercially licensed local Iraqi voice found. Record it or use a voice service you choose. |
| French - France | `fr-FR` | **local** | `canora:camille`, `canora:louis`, `kokoro:ff_siwis`, `piper:fr_FR-siwis-medium` |  |
| French - Canada (Quebec) | `fr-CA` | fallback (copy-ready lines + options) | - | No commercially licensed local Canadian French voice found; the France voices are a stand-in only if you accept the accent. |
| German | `de-DE` | **local** | `canora:lena`, `canora:jonas`, `piper:de_DE-thorsten-high` |  |
| Polish | `pl-PL` | **local** | `canora:zofia`, `canora:jakub`, `piper:pl_PL-gosia-medium`, `piper:pl_PL-darkman-medium` |  |
| Romanian | `ro-RO` | **local** | `piper:ro_RO-mihai-medium` | One male voice (CC0). |
| Ukrainian | `uk-UA` | **local** | `piper:uk_UA-tetiana-high`, `piper:uk_UA-mykyta-high` |  |
| Spanish - Spain | `es-ES` | **local** | `canora:lucia`, `canora:mateo`, `piper:es_ES-davefx-medium` |  |
| Spanish - Latin America | `es-419` | **local** | `piper:es_MX-claude-high`, `piper:es_MX-ald-medium`, `kokoro:ef_dora`, `kokoro:em_alex` | Mexican (Piper). Kokoro's Spanish voices are a general stand-in (the model card does not name their accent). Argentine/Colombian: no commercial voice found (es_AR daniela is share-alike). |
| Italian | `it` | **local** | `canora:giulia`, `kokoro:if_sara`, `kokoro:im_nicola` |  |
| Portuguese - Brazil | `pt-BR` | **local** | `kokoro:pf_dora`, `kokoro:pm_alex` |  |
| Portuguese - Portugal | `pt-PT` | **local** | `canora:beatriz`, `canora:rafael` |  |
| Dutch | `nl` | **local** | `canora:noor`, `canora:daan` |  |
| Russian | `ru` | **local** | `canora:vera` |  |
| Turkish | `tr` | **local** | `canora:elif`, `canora:emre` |  |
| Norwegian | `no` | **local** | `canora:ingrid`, `canora:lars` |  |
| Korean | `ko` | **local** | `canora:seoyeon`, `canora:minjun` |  |
| Japanese | `ja` | **local** | `kokoro:jf_alpha`, `kokoro:jm_kumo` |  |
| Mandarin Chinese | `zh` | **local** | `kokoro:zf_xiaoxiao`, `kokoro:zm_yunxi` |  |
<!-- ACCENTS:end -->

### Voice coverage by language (checked 2026-12-03)
Kokoro and Chatterbox from their READMEs; Piper counted per voice from each voice's own MODEL_CARD licence (`data/piper_voices.tsv`, regenerate with `scripts/tts_voices.py --table`). **OK** = commercial use allowed (CC0, public domain, CC-BY with credit, Apache, MIT); **share-alike** = commercial use allowed with credit but derivatives stay share-alike (the person decides); **unverified** = the card does not state a clear licence, treat as not usable until read; **excluded** = non-commercial or no licence. Chatterbox Multilingual is retired research (MIT) and clones voices, so it needs the consent gate. Transcription (captions) with faster-whisper covers about 99 languages (MIT).

<!-- TABLE:begin -->
| Language | Kokoro (Apache-2.0) | Chatterbox Multilingual (MIT) | Piper voices: OK / share-alike / unverified / excluded | Default voice? |
|---|---|---|---|---|
| Afrikaans (`af`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Albanian (`sq`) | - | - | 1 / 0 / 0 / 0 | yes |
| Arabic (`ar`) | - | yes | 1 / 0 / 2 / 0 | yes |
| Armenian (`hy`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Basque (`eu`) | - | - | 2 / 0 / 0 / 0 | yes |
| Bengali (`bn`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Bulgarian (`bg`) | - | - | 1 / 0 / 0 / 0 | yes |
| Catalan (`ca`) | - | - | 0 / 3 / 0 / 0 | share-alike only |
| Chinese (`zh`) | yes | yes | 1 / 0 / 2 / 1 | yes |
| Czech (`cs`) | - | - | 3 / 0 / 0 / 0 | yes |
| Danish (`da`) | - | yes | 1 / 0 / 0 / 0 | yes |
| Dutch (`nl`) | - | yes | 11 / 0 / 0 / 0 | yes |
| English (`en`) | yes | yes | 20 / 2 / 9 / 9 | yes |
| Estonian (`et`) | - | - | 1 / 0 / 0 / 0 | yes |
| Farsi (`fa`) | - | - | 4 / 0 / 1 / 1 | yes |
| Finnish (`fi`) | - | yes | 2 / 0 / 0 / 0 | yes |
| French (`fr`) | yes | yes | 5 / 2 / 0 / 0 | yes |
| Georgian (`ka`) | - | - | 0 / 0 / 1 / 0 | **no open voice** |
| German (`de`) | - | yes | 7 / 0 / 3 / 1 | yes |
| Greek (`el`) | - | yes | 2 / 0 / 0 / 1 | yes |
| Gujarati (`gu`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Hebrew (`he`) | - | yes | 0 / 0 / 1 / 0 | Chatterbox only (retired; cloning needs consent) |
| Hindi (`hi`) | yes | yes | 0 / 0 / 1 / 2 | yes |
| Hungarian (`hu`) | - | - | 3 / 0 / 0 / 0 | yes |
| Icelandic (`is`) | - | - | 0 / 0 / 4 / 0 | **no open voice** |
| Indonesian (`id`) | - | - | 0 / 0 / 1 / 0 | **no open voice** |
| Italian (`it`) | yes | yes | 3 / 0 / 1 / 0 | yes |
| Japanese (`ja`) | yes | yes | 0 / 0 / 0 / 1 | yes |
| Kannada (`kn`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Kazakh (`kk`) | - | - | 3 / 0 / 0 / 0 | yes |
| Korean (`ko`) | - | yes | 0 / 0 / 0 / 1 | Chatterbox only (retired; cloning needs consent) |
| Kurmanji Kurdish (`ku`) | - | - | 0 / 0 / 1 / 0 | **no open voice** |
| Latvian (`lv`) | - | - | 1 / 0 / 0 / 0 | yes |
| Lithuanian (`lt`) | - | - | 1 / 0 / 1 / 0 | yes |
| Luxembourgish (`lb`) | - | - | 0 / 0 / 0 / 1 | **no open voice** |
| Malay (`ms`) | - | yes | 0 / 0 / 0 / 0 | Chatterbox only (retired; cloning needs consent) |
| Malayalam (`ml`) | - | - | 0 / 0 / 2 / 0 | **no open voice** |
| Marathi (`mr`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Nepali (`ne`) | - | - | 1 / 2 / 0 / 0 | yes |
| Norwegian (`no`) | - | yes | 2 / 0 / 0 / 0 | yes |
| Polish (`pl`) | - | yes | 4 / 0 / 1 / 0 | yes |
| Portuguese (`pt`) | yes | yes | 4 / 0 / 1 / 0 | yes |
| Romanian (`ro`) | - | - | 1 / 0 / 0 / 0 | yes |
| Russian (`ru`) | - | yes | 2 / 0 / 1 / 1 | yes |
| Serbian (`sr`) | - | - | 0 / 0 / 0 / 1 | **no open voice** |
| Sinhala (`si`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Slovak (`sk`) | - | - | 1 / 0 / 0 / 0 | yes |
| Slovenian (`sl`) | - | - | 1 / 0 / 0 / 0 | yes |
| Spanish (`es`) | yes | yes | 7 / 1 / 1 / 0 | yes |
| Swahili (`sw`) | - | yes | 0 / 0 / 1 / 0 | Chatterbox only (retired; cloning needs consent) |
| Swedish (`sv`) | - | yes | 1 / 0 / 2 / 0 | yes |
| Tamil (`ta`) | - | - | 0 / 1 / 0 / 0 | share-alike only |
| Telugu (`te`) | - | - | 2 / 0 / 1 / 0 | yes |
| Thai (`th`) | - | - | 0 / 0 / 0 / 1 | **no open voice** |
| Turkish (`tr`) | - | yes | 0 / 0 / 0 / 1 | Chatterbox only (retired; cloning needs consent) |
| Ukrainian (`uk`) | - | - | 6 / 0 / 0 / 0 | yes |
| Urdu (`ur`) | - | - | 0 / 0 / 2 / 0 | **no open voice** |
| Vietnamese (`vi`) | - | - | 1 / 0 / 1 / 1 | yes |
| Welsh (`cy`) | - | - | 1 / 0 / 1 / 0 | yes |
<!-- TABLE:end -->

**"No open voice" is a real answer.** For a language marked so: subtitles only, a voice-over the person records (their own, or with a consent record), or a hosted voice service they choose (section `providers` lists terms by plan). Never a non-commercial model, and never a standard voice presented as a dialect. `director_tts_voices(lang)` gives this answer for one language.

## 4. Voice cloning (consent-gated; see section `audio`)
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| Chatterbox (Turbo 350M / Nano 110M / Multilingual V3 500M) | MIT | https://github.com/resemble-ai/chatterbox · https://huggingface.co/ResembleAI/chatterbox | **INCLUDE** | Built-in **Perth** implicit watermark on every output (README; Perth is MIT). **README: "As of August 2026, Chatterbox is retired research and is no longer maintained"** (code stays public, MIT): pin a version, expect no fixes. Multilingual list: ar, da, de, el, en, es, fi, fr, he, hi, it, ja, ko, ms, nl, no, pl, pt, ru, sv, sw, tr, zh. **No Bengali, no Urdu.** Nano claims 3x realtime on 8 CPU cores. |
| OpenVoice V2 | MIT ("free for commercial use") | https://github.com/myshell-ai/OpenVoice · https://huggingface.co/myshell-ai/OpenVoiceV2 | **INCLUDE** | Native: en, es, fr, zh, ja, ko. README claims zero-shot **cross-lingual** cloning (neither language must be in its training set): so a Bangla base voice (Piper) + OpenVoice tone-colour conversion is the route for Bangla. **Not tested here.** No built-in watermark: apply AudioSeal. |
| AudioSeal (watermark) | MIT (code + HF model) | https://github.com/facebookresearch/audioseal · https://huggingface.co/facebook/audioseal | **INCLUDE** | Use on any cloned output that lacks a built-in watermark. |

## 5. Music, SFX, audio tools
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| ACE-Step v1 3.5B | Apache-2.0 | https://huggingface.co/ACE-Step/ACE-Step-v1-3.5B | **INCLUDE** (music) | Card: 27-step RTF 34.48x on RTX 4090, 12.76x on RTX 3090, 2.27x on M2 Max. Limits: coarse vocals, seed-sensitive, best in top-10 languages. |
| ACE-Step v1.5 | MIT (HF card) | https://huggingface.co/ACE-Step/Ace-Step1.5 | **INCLUDE** | Card claims <4 GB VRAM, 50+ languages, commercial use OK (card claims, not tested here). |
| Stable Audio Open 1.0 / small | Stability AI Community License: free incl. commercial **if registered and total revenue (you + affiliates) < US$1M/yr**, else enterprise licence | https://huggingface.co/stabilityai/stable-audio-open-1.0 · https://stability.ai/license | **COND** | Card: up to 47 s stereo 44.1 kHz; good at SFX/field recordings, **no realistic vocals**, English prompts. Not default. |
| MusicGen | CC-BY-NC-4.0 weights (code MIT) | https://huggingface.co/facebook/musicgen-small | **EXCLUDE** | Non-commercial. |
| MMAudio / AudioLDM2 | CC-BY-NC-4.0 / CC-BY-NC-SA-4.0 | https://huggingface.co/hkchengrex/MMAudio · https://huggingface.co/cvssp/audioldm2 | **EXCLUDE** | Non-commercial SFX generators. |
| faster-whisper 1.x + `Systran/faster-whisper-{tiny,base,small,medium,large-v3}` | MIT (engine, CTranslate2 and the converted weights; original Whisper code MIT, OpenAI's HF weights tagged Apache-2.0) | https://github.com/SYSTRAN/faster-whisper · https://huggingface.co/Systran/faster-whisper-small · https://huggingface.co/openai/whisper-large-v3 | **INCLUDE** (default captions, `director_transcribe`) | Transcription, auto-captions, VO-vs-script check, consent-statement check. Each size pinned to a revision with every file's SHA-256 (`data/engines.json`). Deps: ctranslate2 MIT, onnxruntime MIT (voice-activity filter), PyAV BSD-3, tokenizers Apache-2.0. Default size by hardware: CPU-only `base` (`tiny` under 6 GB RAM, `small` with 8+ cores and 16 GB), NVIDIA 2 GB+ `small`, 5 GB+ `medium`, 10 GB+ `large-v3`. |
| Demucs | MIT | https://github.com/adefossez/demucs | **INCLUDE** | Stems / voice isolation. |

**SFX default (no good open generator is commercially clean):** CC0 libraries (Freesound CC0, openfilm `sfx-search`) -> FFmpeg-synthesised foley (filtered noise / sine sweeps for whooshes, hits, risers) -> Stable Audio Open only under its conditions.

## 6. Tools (licence of the tool, not of the output)
FFmpeg (use as an external binary; the Debian build here is `--enable-gpl`) · diffusers Apache-2.0 · ComfyUI GPL-3.0 (run as a separate app) · faster-whisper MIT · PySceneDetect BSD-3 · auto-editor Unlicense · rembg MIT · **Remotion: free for individuals, for-profit orgs up to 3 employees and non-profits; a company licence above that** (https://github.com/remotion-dev/remotion/blob/main/LICENSE.md) · Pillow/numpy (helper scripts).

## 7. Free hosted GPU fallbacks
| Service | Real terms (verified) | Use for |
|---|---|---|
| Hugging Face **ZeroGPU Spaces** | Free to use; daily GPU quota: unauthenticated 2 min, **free account 5 min**, PRO 40 min; each GPU is half an RTX Pro 6000 Blackwell (48 GB). Gradio Spaces only. https://huggingface.co/docs/hub/spaces-zerogpu | A few images / short clips when the user's GPU is away. **Check the Space's own model licence** (a Space can wrap a non-commercial model). |
| **NVIDIA NIM** trial API (build.nvidia.com) | **API Trial Terms: "without use of the API Service or Generated Content in production"**; internal testing and evaluation only; rate limits vary. https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf | **Drafts, previews and look-development only. Never final deliverables.** |
| Google Colab / Kaggle | Colab free: T4 when available, no published weekly hours, sessions up to 12 h; its FAQ restricts running web UIs. Kaggle free: about 30 GPU hours per week. Both verified 2026-12-03 (see section `providers`) | Notebook runs of open models; the open model's own licence applies to the output. |
Paid APIs/services: only after the user confirms the cost. Provider options with verified free tiers and commercial terms: section `providers`.

## 8. Not verified
- Voices by accent (Canora, Piper voices, Indic Parler-TTS) are tested in CI with stand-in engines and placeholder files only; their real output quality per accent was not judged here. Canora's training data is not disclosed on its cards. Indic Parler's Bengali speakers are from Indian recordings.
- Phase 2 engines were tested in CI with stand-in engines and placeholder weights only: real Kokoro and faster-whisper output quality and speed, Kokoro on Python 3.12 with the real wheels, and faster-whisper on a GPU (CUDA, cuDNN) were **not** run on the authoring box.
- Piper/Kokoro/ACE-Step CPU-only speed, FLUX.1-schnell minimum VRAM, OpenVoice Bengali quality, ACE-Step 1.5 "<4 GB VRAM", Wan2.2 TI2V-5B vertical-clip quality: not measured on this box (no GPU). Numbers above are the vendors' own claims, labelled as such.

## 9. Engine registry (the licence gate in code)
Every engine above with a verdict is listed in `data/engine_registry.json`; `scripts/_registry.py` enforces it. Each run and download asks the gate first: **INCLUDE** runs, **COND** only after the person accepts the stated conditions (never the silent default), **EXCLUDE**, unknown, retired and not-wired engines are refused (exit 6, or a licence-gate error in the app). Share-alike Piper voices are offered, never picked by default. `MEWLITH_ENGINE_REGISTRY=legacy` switches dispatch back to the built-in engine lists (same result today); the gate still runs. Check: `python scripts/_registry.py`.

Adding an engine: (1) re-check its licence at the source; (2) add an entry with `kind`, `licence`, `licence_source`, `verdict`, `status`, `run` (GPL/share-alike engines: `subprocess`), `conditions` (COND) or `reason` (EXCLUDE); (3) to wire it in, write an adapter (a class with `say()` in `narrate.py`, or a function) and set `adapter` to `module:Name`, `pins` to the pinned file entry and `status` to `active`; (4) add tests. A test keeps this table in sync.

<!-- REGISTRY:begin -->
| Engine id | Kind | Licence | Verdict | Status |
|---|---|---|---|---|
| `kokoro` Kokoro-82M v1.0 | tts | Apache-2.0 | **INCLUDE** | active |
| `canora` Canora (Kokoro-82M architecture) | tts | Apache-2.0 | **INCLUDE** | active |
| `piper` Piper voices (rhasspy/piper-voices) | tts | GPL-3.0-or-later | **INCLUDE** | active |
| `parler` Indic Parler-TTS (AI4Bharat) | tts | Apache-2.0 | **INCLUDE** | active |
| `whisper` faster-whisper | asr | MIT | **INCLUDE** | active |
| `flux` FLUX.1-schnell (GGUF) | image | Apache-2.0 | **INCLUDE** | active |
| `qwen3-4b` Qwen3 4B Instruct (GGUF, Q4_K_M) | planner | Apache-2.0 | **INCLUDE** | active |
| `wan` Wan2.2 TI2V-5B (GGUF) | video | Apache-2.0 | **INCLUDE** | active |
| `chatterbox` Chatterbox | clone | MIT | **INCLUDE** | retired |
| `openvoice` OpenVoice V2 | clone | MIT | **INCLUDE** | not-wired |
| `ace-step` ACE-Step v1.5 | music | MIT | **INCLUDE** | not-wired |
| `stable-audio-open` Stable Audio Open 1.0 | sfx | Stability AI Community License | **COND** | not-wired |
| `ltx-video` LTX-Video / LTX-2 | video | LTX-Video Open Weights License | **COND** | not-wired |
| `cogvideox-5b` CogVideoX-5B | video | CogVideoX License | **COND** | not-wired |
| `sdxl` SDXL base 1.0 | image | OpenRAIL++ | **COND** | not-wired |
| `hunyuanvideo` HunyuanVideo | video | Tencent Hunyuan Community License | **EXCLUDE** | not-wired |
| `flux-dev` FLUX.1-dev / Kontext-dev / FLUX.2-dev | image | flux-1-dev-non-commercial-license | **EXCLUDE** | not-wired |
| `xtts-v2` XTTS-v2 | clone | CPML | **EXCLUDE** | not-wired |
| `f5-tts` F5-TTS | clone | CC-BY-NC-4.0 | **EXCLUDE** | not-wired |
| `mms-tts` MMS-TTS | tts | CC-BY-NC-4.0 | **EXCLUDE** | not-wired |
| `habibi-tts` Habibi-TTS / VoiceTuT / Replica Harf | tts | Non-commercial base (F5-TTS / OmniVoice CC-BY-NC-4.0) | **EXCLUDE** | not-wired |
| `musicgen` MusicGen | music | CC-BY-NC-4.0 | **EXCLUDE** | not-wired |
| `mmaudio` MMAudio | sfx | CC-BY-NC-4.0 | **EXCLUDE** | not-wired |
| `audioldm2` AudioLDM2 | sfx | CC-BY-NC-SA-4.0 | **EXCLUDE** | not-wired |
<!-- REGISTRY:end -->
