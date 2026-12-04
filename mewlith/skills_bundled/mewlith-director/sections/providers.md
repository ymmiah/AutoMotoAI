# Where else to make it: providers, free first

Checked **2026-12-03**. Free tiers, prices, credits and regional availability change often. Each entry says what was read on the checked date and links the provider's own page: re-read it before you rely on it, especially before commercial work. 'Not verified' means I did not confirm it - do not assume. Nothing here is legal advice. Listing a provider is not an endorsement and the director never sends your data or keys to any of them: you use their site yourself, then import the file.

Use when a shot, still, voice line, music cue or sound effect cannot be made locally (no GPU, model missing, unsupported language, quality not good enough, or the person prefers another tool). Call `director_prompt_pack(shot_id, kind)` for the copyable prompts and the options below, let the person pick, then `director_import_asset` to bring the file back. The director never locks the person into one provider, never calls a provider, and never handles their keys.

Data: `data/providers.json` (edit there, then run `scripts/providers_md.py`).

## Video

| Provider | Cost | Free plan / limits | Commercial use | Link |
|---|---|---|---|---|
| ComfyUI on your own computer | free (your own computer) | Free. ComfyUI itself is GPL-3.0 (run it as a separate app). | Depends on the model you load. Wan2.2 weights are Apache-2.0 and FLUX.1-schnell is Apache-2.0 (see models section). Never load a non-commercial model for a paid job. | https://github.com/Comfy-Org/ComfyUI |
| Adobe Firefly | free tier with limits | Free plan: limited daily generations (number not published) on a curated set of models; no monthly credit pool. | Adobe says outputs from non-beta Firefly features can be used commercially; you are responsible for checking partner-model outputs and beta features. | https://firefly.adobe.com |
| Canva (Magic Media / AI) | free tier with limits | Free plan has a small shared AI allowance (about 20 uses per month reported by third-party reviews; confirm in your account). | Canva's AI Product Terms: you own the output and may use it commercially, subject to the terms; check trademarks and likenesses yourself. | https://www.canva.com/canva-ai/ |
| Google Colab (free tier) | free tier with limits | Free T4 GPU when available; no published weekly hours; sessions up to 12 h and can end when idle. Google's FAQ restricts running web UIs such as image-generation front ends, so use plain notebooks. | Open-model licence applies to the output; read Colab's terms for your use case. | https://research.google.com/colaboratory/faq.html |
| Google Flow (Veo) | free tier with limits | Free: 50 credits per day. Google AI Pro adds 1,000 Flow credits per month. | Governed by Google's terms; Google does not claim ownership of your original generated content, but its help page gives no blanket commercial approval - read the terms. | https://flow.google.com |
| Hailuo AI (MiniMax) | free tier with limits | Free account: one-time trial credits that expire after 3 days (amount varies); no monthly credits; watermark on free downloads. | Terms: you may use content you download on a paid plan commercially; the terms do not say the same for free accounts. Do not remove the AI watermark on free outputs. | https://hailuoai.video |
| Hugging Face Spaces (ZeroGPU) | free tier with limits | Free account: 5 minutes of GPU time per day (PRO: 40 minutes). | Each Space wraps a model with its own licence: check the model card before using the output commercially. | https://huggingface.co/docs/hub/spaces-zerogpu |
| Kaggle notebooks (free GPU) | free tier with limits | About 30 GPU hours per week, resets weekly (can vary with demand). Phone-verified account needed. | Open-model licence applies to the output; read Kaggle's Terms of Use for your use case. | https://www.kaggle.com/docs/efficient-gpu-usage |
| Kling AI | free tier with limits | Free Basic plan: sign-up and login credits (amount not published, valid 31 days); watermark on free outputs. | Free outputs are not for commercial use; paid plans remove the watermark and allow commercial use. | https://klingai.com |
| Luma Dream Machine | free tier with limits | Free generations are watermarked and personal, non-commercial only. Upgrading later does not remove the watermark or grant commercial rights to earlier outputs. | Commercial use only for outputs created while on a paid plan that includes it (Plus from $30/month). | https://lumalabs.ai |
| Runway | free tier with limits | Free plan: one-time 125 credits (no renewal), Runway watermark on videos. Gen-4.5 needs Standard ($15/month, $12 billed annually); 12 credits per second. | Runway's help says you own your outputs and may use them commercially, including on the Free plan; re-read the terms before client work. | https://runway.com |
| Pika | paid | Free plan has no monthly credits; credit packs start at $25 for 1,500 credits. Downloads carry no watermark. | Free plan (even after buying credit packs) has no commercial licence; Starter from $10/month (600 credits) or higher includes it. | https://pika.art |

## Images

| Provider | Cost | Free plan / limits | Commercial use | Link |
|---|---|---|---|---|
| ComfyUI on your own computer | free (your own computer) | Free. ComfyUI itself is GPL-3.0 (run it as a separate app). | Depends on the model you load. Wan2.2 weights are Apache-2.0 and FLUX.1-schnell is Apache-2.0 (see models section). Never load a non-commercial model for a paid job. | https://github.com/Comfy-Org/ComfyUI |
| Pollinations (keyless image endpoint) | free | No key or signup; about one image per IP every 45 seconds, up to 768x768, logo added on the keyless endpoint. | Not blanket-approved: the terms say model licences vary and must be checked before commercial use. Use for drafts and references. | https://pollinations.ai |
| Adobe Firefly | free tier with limits | Free plan: limited daily generations (number not published) on a curated set of models; no monthly credit pool. | Adobe says outputs from non-beta Firefly features can be used commercially; you are responsible for checking partner-model outputs and beta features. | https://firefly.adobe.com |
| Canva (Magic Media / AI) | free tier with limits | Free plan has a small shared AI allowance (about 20 uses per month reported by third-party reviews; confirm in your account). | Canva's AI Product Terms: you own the output and may use it commercially, subject to the terms; check trademarks and likenesses yourself. | https://www.canva.com/canva-ai/ |
| Google Colab (free tier) | free tier with limits | Free T4 GPU when available; no published weekly hours; sessions up to 12 h and can end when idle. Google's FAQ restricts running web UIs such as image-generation front ends, so use plain notebooks. | Open-model licence applies to the output; read Colab's terms for your use case. | https://research.google.com/colaboratory/faq.html |
| Google Flow (Veo) | free tier with limits | Free: 50 credits per day. Google AI Pro adds 1,000 Flow credits per month. | Governed by Google's terms; Google does not claim ownership of your original generated content, but its help page gives no blanket commercial approval - read the terms. | https://flow.google.com |
| Hugging Face Spaces (ZeroGPU) | free tier with limits | Free account: 5 minutes of GPU time per day (PRO: 40 minutes). | Each Space wraps a model with its own licence: check the model card before using the output commercially. | https://huggingface.co/docs/hub/spaces-zerogpu |
| Ideogram | free tier with limits | Free weekly credits only for eligible accounts (new email/password accounts get none - check yours). | Ideogram's FAQ and terms: you may use outputs commercially; every free-plan image is public. | https://ideogram.ai |
| Kaggle notebooks (free GPU) | free tier with limits | About 30 GPU hours per week, resets weekly (can vary with demand). Phone-verified account needed. | Open-model licence applies to the output; read Kaggle's Terms of Use for your use case. | https://www.kaggle.com/docs/efficient-gpu-usage |
| Kling AI | free tier with limits | Free Basic plan: sign-up and login credits (amount not published, valid 31 days); watermark on free outputs. | Free outputs are not for commercial use; paid plans remove the watermark and allow commercial use. | https://klingai.com |
| Leonardo.Ai | free tier with limits | Free plan: 150 tokens per day, no rollover. | Leonardo's own guidance says free-plan images may be used commercially under a licence, but free-plan images are public and Leonardo keeps the IP; paid Private Mode is for confidential work. Read the terms. | https://leonardo.ai |
| Luma Dream Machine | free tier with limits | Free generations are watermarked and personal, non-commercial only. Upgrading later does not remove the watermark or grant commercial rights to earlier outputs. | Commercial use only for outputs created while on a paid plan that includes it (Plus from $30/month). | https://lumalabs.ai |
| Runway | free tier with limits | Free plan: one-time 125 credits (no renewal), Runway watermark on videos. Gen-4.5 needs Standard ($15/month, $12 billed annually); 12 credits per second. | Runway's help says you own your outputs and may use them commercially, including on the Free plan; re-read the terms before client work. | https://runway.com |
| Midjourney | paid | No general free plan. A limited free trial exists only in the niji journey mobile app. Plans: Basic $10, Standard $30, Pro $60, Mega $120 per month. | Commercial use allowed; companies above US$1M annual revenue must be on Pro or Mega. | https://www.midjourney.com |

## Voice

| Provider | Cost | Free plan / limits | Commercial use | Link |
|---|---|---|---|---|
| Kokoro / Piper on your own computer | free (your own computer) | Free. Kokoro-82M is Apache-2.0; Piper is GPL-3.0 (run as a separate CLI). | Kokoro: Apache-2.0, commercial use allowed. Piper: the licence is per voice - run director_tts_voices for your language. | https://huggingface.co/hexgrad/Kokoro-82M |
| Record it yourself (phone or microphone) | free | Free. A quiet room and a phone held 20-30 cm away is enough; record one line per file. | Your own voice: yes. Someone else's voice: get their consent first (a recorded consent statement if it will be cloned). | https://github.com/ymmiah/AutoMotoAI/blob/main/mewlith/skills_bundled/mewlith-director/sections/audio.md |
| ElevenLabs (voice and sound effects) | free tier with limits | Free plan: 10,000 shared credits per month; a sound effect costs 200 credits (or 40 per second with a set duration). | The Free plan is non-commercial and needs attribution ('elevenlabs.io' or '11.ai' in the title when published). Paid plans (from $6/month) include commercial rights. Language coverage: check their current list for yours. | https://elevenlabs.io |
| Google Cloud Text-to-Speech | free tier with limits | Monthly free usage: 4 million characters of Standard or WaveNet voices, 1 million Neural2 or Chirp 3 HD (pricing page). Billing must be enabled; you are charged above the free amount. | A paid cloud service under Google Cloud's terms; the pricing page does not limit using the audio in videos, but read the service terms for your use (not verified as legal advice). | https://cloud.google.com/text-to-speech/pricing |
| Kokoro demo on Hugging Face Spaces | free tier with limits | Free in the browser; the demo limits text per request (about 500 characters for Generate, 5,000 for Stream) and shared GPU quotas apply. | The model is Apache-2.0; read the Space's own page for anything it adds. | https://huggingface.co/spaces/hexgrad/Kokoro-TTS |
| Microsoft Azure AI Speech (text to speech) | free tier with limits | Free F0 tier: 0.5 million characters of neural text to speech per month (pricing page). Needs an Azure account; sign-up may ask for a card. | A paid cloud service under Microsoft's product terms; the pricing and terms pages do not limit using prebuilt-voice audio in your videos, but read your agreement (not verified as legal advice). Custom or cloned voices need Microsoft's separate approval and are not used here. | https://azure.microsoft.com/en-us/pricing/details/cognitive-services/speech-services/ |

## Music

| Provider | Cost | Free plan / limits | Commercial use | Link |
|---|---|---|---|---|
| ACE-Step on your own computer (music) | free (your own computer) | Free. Apache-2.0 weights (v1 3.5B); needs a GPU for sensible speed. | Apache-2.0: commercial use allowed (see the models section for limits). | https://huggingface.co/ACE-Step/ACE-Step-v1-3.5B |
| Suno (music) | free tier with limits | Free plan: for personal, non-commercial use; Suno owns songs made on the free plan. | Songs made while on Pro or Premier are yours with commercial rights (including after you cancel); commercial use requires a permitted download (Pro 20 per month, Premier 60 per month). | https://suno.com |

## Sound effects

| Provider | Cost | Free plan / limits | Commercial use | Link |
|---|---|---|---|---|
| Freesound (CC0 sounds) | free | Free account to download. | Sounds labelled CC0 can be used commercially without credit; other Freesound licences need credit or forbid commercial use, so filter for CC0 and check each sound for third-party rights. | https://freesound.org |
| Adobe Firefly | free tier with limits | Free plan: limited daily generations (number not published) on a curated set of models; no monthly credit pool. | Adobe says outputs from non-beta Firefly features can be used commercially; you are responsible for checking partner-model outputs and beta features. | https://firefly.adobe.com |
| ElevenLabs (voice and sound effects) | free tier with limits | Free plan: 10,000 shared credits per month; a sound effect costs 200 credits (or 40 per second with a set duration). | The Free plan is non-commercial and needs attribution ('elevenlabs.io' or '11.ai' in the title when published). Paid plans (from $6/month) include commercial rights. Language coverage: check their current list for yours. | https://elevenlabs.io |

## Not available or not usable

- **OpenAI Sora**: The Sora app and web product closed on 2026-04-26 and its API on 2026-09-24 (OpenAI Help Center). Not an option. (https://help.openai.com/en/articles/20001152-what-to-know-about-the-sora-discontinuation)
- **Udio**: As checked: downloads of audio, video and stems are disabled on every plan and its terms prohibit commercial use, so its output cannot be imported into a video. (https://help.udio.com/en/articles/12683565-changes-associated-with-the-universal-music-group-umg-partnership)

## Prompt syntax that differs

- **Midjourney**: --ar W:H sets aspect ratio, --seed N fixes the starting seed, --no a,b excludes things, --sref <image link> applies a style reference (parameters go after the prompt)
- Everything else: plain text prompt plus a separate negative-prompt field if the tool has one.
