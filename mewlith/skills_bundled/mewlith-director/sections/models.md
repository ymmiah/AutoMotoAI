# Model matrix and licence table

**Rule:** only weights usable commercially under their *real* terms go in the default pipeline (Mewlith is AGPL-3.0-only + a commercial licence, so everything made with it must stay commercially usable). Verified on **2026-12-03** from the Hugging Face API licence field, the model card / LICENSE text and the GitHub licence field. Licences change: re-check the URL before a paid or client job. This is a working summary, not legal advice.

Legend: **INCLUDE** = default allowed · **COND** = allowed only if you accept the stated conditions (never the silent default) · **EXCLUDE** = do not use.

## 1. Image generation
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| FLUX.1-schnell (12B) | Apache-2.0 | https://huggingface.co/black-forest-labs/FLUX.1-schnell | **INCLUDE** (default) | Gated on HF: click-accept once (auto-approved), then `hf auth login`. 1-4 steps, `guidance_scale=0.0` (model card). Text-only: no reference-image identity. |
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
| Wan2.2 T2V-A14B / I2V-A14B / S2V-14B | Apache-2.0 | https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B | **INCLUDE** (hosted/80 GB) | README: single-GPU command needs **>=80 GB VRAM**. S2V = speech-to-video. |
| Wan2.1 T2V-1.3B / T2V-14B / I2V-14B-480P/720P / VACE | Apache-2.0 | https://huggingface.co/Wan-AI/Wan2.1-T2V-1.3B · https://github.com/Wan-Video/Wan2.1 | **INCLUDE** | README: T2V-1.3B needs **8.19 GB VRAM**, 5 s 480p on an RTX 4090 in ~4 min (no optimisation). Best low-VRAM option. VACE = reference/edit control. |
| LTX-Video (2B/13B 0.9.x) | HF tag `other`. 2B 0.9.x: OpenRAIL-M (file `ltx-video-2b-v0.9.5.license.txt`). 13B 0.9.7+: "LTX-Video Open Weights License": entities with **>= US$10M annual revenue** need a paid licence; plus Attachment A restrictions | https://huggingface.co/Lightricks/LTX-Video (code repo is Apache-2.0, weights differ) | **COND** | Fast. Fine for a small creator; not a safe default for a product others redistribute. |
| LTX-2 (+2.3) | LTX-2 Community License (2026-01-05): same US$10M threshold | https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2 | **COND** | As above. |
| CogVideoX-5B | CogVideoX License: commercial use needs **registration**; free up to 1M visits/month; revocable; PRC law/Beijing court | https://huggingface.co/THUDM/CogVideoX-5b/blob/main/LICENSE | **COND** | Not default. |
| CogVideoX-2B | Apache-2.0 (HF tag) | https://huggingface.co/zai-org/CogVideoX-2b | **INCLUDE** (low quality) | Tag only, card text not re-read. |
| HunyuanVideo | Tencent Hunyuan Community License; **"does not apply in the European Union, United Kingdom and South Korea"** | https://huggingface.co/tencent/HunyuanVideo/blob/main/LICENSE | **EXCLUDE** | The user is in the UK: no licence granted there. Same for HunyuanVideo-Foley. |
| Real-ESRGAN (upscale) | BSD-3-Clause | https://github.com/xinntao/Real-ESRGAN | **INCLUDE** | Portable `realesrgan-ncnn-vulkan` build: no CUDA/PyTorch, needs a Vulkan GPU. |
| RIFE (interpolation) | MIT | https://github.com/hzwer/ECCV2022-RIFE · https://github.com/nihui/rife-ncnn-vulkan | **INCLUDE** | ncnn-vulkan portable build. Use to smooth 24 -> 48/60 fps or slow-mo; not for fixing bad motion. |

AI-video reality check: clips are ~5 s, drift in identity/physics, and can't spell. Plan shots at 2-5 s, cut often, anchor each shot on a still, keep hero faces short.

## 3. Speech (TTS)
| Model | Licence (verified) | Source | Verdict | Notes |
|---|---|---|---|---|
| Kokoro-82M | Apache-2.0 | https://huggingface.co/hexgrad/Kokoro-82M | **INCLUDE** (default EN etc.) | Languages in README: en-US, en-GB, es, fr, hi, it, ja, pt-BR, zh. **No Bangla/Arabic/Urdu.** Needs `espeak-ng`. |
| Piper (engine) + `rhasspy/piper-voices` | Engine now `OHF-Voice/piper1-gpl`: **GPL-3.0** (old `rhasspy/piper` MIT, archived). Voices: each has its **own dataset licence** in its MODEL_CARD | https://github.com/OHF-Voice/piper1-gpl · https://huggingface.co/rhasspy/piper-voices | **COND** | Run as an external CLI (don't link into the AGPL/commercial app). Check the voice's MODEL_CARD. **Bangla `bn_BD-google-medium`: trained on OpenSLR-37 (CC-BY-SA-4.0) + CMU licence**: credit it and have the share-alike question reviewed before commercial release. Also has ar_JO, hi, ur, fa, ne, ta... voices. |
| MMS-TTS (Bangla etc.) | CC-BY-NC-4.0 | https://huggingface.co/facebook/mms-tts-ben | **EXCLUDE** | Non-commercial. |
| XTTS-v2 | Coqui Public Model License: "allows only non-commercial use of a machine learning model **and its outputs**" (checked on the archived licence text; coqui.ai/cpml now 404) | https://huggingface.co/coqui/XTTS-v2 | **EXCLUDE** | Non-commercial, and outputs too. |
| F5-TTS | Weights CC-BY-NC-4.0 (trained on Emilia) | https://huggingface.co/SWivid/F5-TTS | **EXCLUDE** | Code is MIT; the **weights** are not commercial. |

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
| faster-whisper / Whisper large-v3 | MIT code · Apache-2.0 weights (HF tag) | https://huggingface.co/openai/whisper-large-v3 | **INCLUDE** | Transcription, captions, consent-statement check. |
| Demucs | MIT | https://github.com/adefossez/demucs | **INCLUDE** | Stems / voice isolation. |

**SFX default (no good open generator is commercially clean):** CC0 libraries (Freesound CC0, openfilm `sfx-search`) -> FFmpeg-synthesised foley (filtered noise / sine sweeps for whooshes, hits, risers) -> Stable Audio Open only under its conditions.

## 6. Tools (licence of the tool, not of the output)
FFmpeg (use as an external binary; the Debian build here is `--enable-gpl`) · diffusers Apache-2.0 · ComfyUI GPL-3.0 (run as a separate app) · faster-whisper MIT · PySceneDetect BSD-3 · auto-editor Unlicense · rembg MIT · **Remotion: free for individuals, for-profit orgs up to 3 employees and non-profits; a company licence above that** (https://github.com/remotion-dev/remotion/blob/main/LICENSE.md) · Pillow/numpy (helper scripts).

## 7. Free hosted GPU fallbacks
| Service | Real terms (verified) | Use for |
|---|---|---|
| Hugging Face **ZeroGPU Spaces** | Free to use; daily GPU quota: unauthenticated 2 min, **free account 5 min**, PRO 40 min; each GPU is half an RTX Pro 6000 Blackwell (48 GB). Gradio Spaces only. https://huggingface.co/docs/hub/spaces-zerogpu | A few images / short clips when the user's GPU is away. **Check the Space's own model licence** (a Space can wrap a non-commercial model). |
| **NVIDIA NIM** trial API (build.nvidia.com) | **API Trial Terms: "without use of the API Service or Generated Content in production"**; internal testing and evaluation only; rate limits vary. https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf | **Drafts, previews and look-development only. Never final deliverables.** |
| Google Colab / Kaggle | Not verified here | Mention as options only; confirm quota and terms first. |
Paid APIs/services: only after the user confirms the cost.

## 8. Not verified
- Piper/Kokoro/ACE-Step CPU-only speed, FLUX.1-schnell minimum VRAM, OpenVoice Bangla quality, ACE-Step 1.5 "<4 GB VRAM", Wan2.2 TI2V-5B vertical-clip quality: not measured on this box (no GPU). Numbers above are the vendors' own claims, labelled as such.
