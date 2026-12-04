# Hardware tiers (what to run where)

Numbers are the **vendors' own claims** from the model cards / READMEs (cited), not measured on the authoring box (it has no GPU). **No generation-time estimates are given unless a source states one.** Run `nvidia-smi` (or ask the user for GPU + VRAM) before planning; log the answer in PROJECT_LOG.md.

| Tier | Realistic jobs | Source for each claim |
|---|---|---|
| **CPU only** | Everything that is not generative: shot list, edit/assemble, colour match + LUTs, captions, mix, loudness, QC, Whisper transcription (`director_engines` picks `base` on most CPU-only computers, `tiny` under 6 GB RAM, `small` with 8+ cores and 16 GB; GPUs get `small`/`medium`/`large-v3` by VRAM), Kokoro-82M narration (82M, CPU is fine; speed not measured here), Piper TTS, Chatterbox-Nano voice (110M, README: "3x faster than realtime on 8 CPU cores", English only). Images/video: use **hosted** (below) or stock/CC0 footage. | Chatterbox README |
| **8 GB VRAM** | Wan2.1 **T2V-1.3B** (README: **8.19 GB**, 5 s 480p in ~4 min on an RTX 4090, unoptimised). ACE-Step 1.5 (card: <4 GB). Real-ESRGAN / RIFE ncnn-vulkan. FLUX.1-schnell only with `--sequential` offload (works in principle, **not verified**, slow). | Wan2.1 README; ACE-Step 1.5 card |
| **12-16 GB** | **FLUX.2 [klein] 4B** (card: ~13 GB, consumer RTX 3090/4070-class) for images **with reference-image consistency**. FLUX.1-schnell with `--offload`. Wan2.1 1.3B comfortably. ACE-Step. Chatterbox / OpenVoice. | FLUX.2-klein-4B card |
| **24 GB** | **Wan2.2 TI2V-5B** image-to-video 720p@24fps (README: "at least 24 GB VRAM (e.g. RTX 4090)" with offload flags; "5-second 720P video in under 9 minutes on a single consumer-grade GPU"). Everything above. | Wan2.2 README |
| **80 GB / server** | Wan2.2 A14B (T2V/I2V/S2V): README: "at least 80 GB VRAM". Not a home setup -> hosted/rented only, and only after the user confirms the cost. | Wan2.2 README |
| **No GPU anywhere (free hosted fallback)** | **HF ZeroGPU Spaces**: free, but quota is small (free account 5 min/day of GPU). **NVIDIA NIM trial**: drafts only, no production use. Plan a **still-image-led** film: generated stills + Ken-Burns/Remotion motion + real or CC0 footage, with only the hero shots as AI video. | section `models` §7 |

## Sizing the plan to the hardware
- Budget shots, not minutes: AI video clips are <= 5 s (121 frames @ 24 fps in Wan2.2). A 30 s film = 8-12 shots, of which 3-5 are AI video and the rest are stills with motion, graphics or footage.
- Generate images first (cheap), review the storyboard contact sheet, **then** spend GPU on I2V for the approved frames only.
- Keep every job resumable: `gen_jobs.py` writes one job per shot; `run_flux_jobs.py --skip-existing`.
- GPU on the user's computer: don't send heavy jobs through a chat tool; hand the user the exact `wan_commands.sh` / `run_flux_jobs.py` invocation, or run via the assistant's device-shell tool if one exists, then copy the outputs back with the assistant's file-transfer tools.
- If a model is gated (FLUX.1-schnell), tell the user to click-accept on the HF model page and run `hf auth login`; never ask for or store their token in the project.
