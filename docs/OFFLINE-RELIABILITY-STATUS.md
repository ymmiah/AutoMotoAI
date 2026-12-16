# Mewlith offline reliability: implementation and acceptance

Baseline: `9067bb4` (PR #203 merged). This follow-up does not update a released installer or a Microsoft Store package. An installer starting its engine is not evidence of a real model reply.

| Check | Current status | Acceptance still needed |
| --- | --- | --- |
| Desktop composer | Reproduced unusable controls with a wide docked preview, Workbench, and high zoom. The layout keeps the controls separate and wraps them in a narrow centre column. Notices no longer sit over the composer, and a failed microphone start resets its button. | Confirm the originally reported layout in the installed Windows app, including display scaling and install channel. Browser coverage is not a native microphone test. |
| Offline first run | The fresh-install default is offline. The follow-up directs a user without a ready local model to **Offline AI**, not to API keys, and preserves the draft. Curated downloads are checked before publishing and tested before they are selected. | With no keys and network off after provisioning, use a supported text model for cold and warm “Hi” in both modes; record the exact app, model and engine build. |
| Provider links | The follow-up adds copyable public API-key and GGUF model links. Z.ai is optional cloud AI, not an offline dependency. Its defaults are now the models Z.ai lists as Free on its pricing page (checked 2026-12-15, https://docs.z.ai/guides/overview/pricing): `glm-4.7-flash` for text and tools, `glm-4.5-flash` as fallback, `glm-4.6v-flash` for images, key from https://z.ai/manage-apikey/apikey-list. The previous default `glm-4.6` is token-metered there ($0.60 in / $2.20 out per 1M tokens), so it is only used when the user sets `ZAI_MODEL` or `ZAI_STRONG_MODEL` themselves. No Z.ai key was available in testing, so a live Z.ai reply is **unverified**. | Confirm that Open and Copy link work in the installed Windows WebView. With a free Z.ai key, run `python scripts/model_matrix.py --live` and record the reply. |
| Local engine | The original Linux engine archive refused its own library aliases. The follow-up copies only validated same-directory library aliases as regular files. A real Qwen 2.5 0.5B GGUF passed Doctor and replied in Chat and Assistant on Linux. The built-in engine bypasses environment proxies; a configured local provider never falls back to the OpenAI SDK’s default URL. | Check Windows separately. The reported Kimi-VL load failure does not establish a driver, memory or model-format cause. Compare against a supported text model and collect the first engine error. |
| Conversation and file work | #203 improves incomplete/failed Chat replies; the packaged office tools separately created and reopened a sample PowerPoint in isolation on Linux. | A bare offline greeting now gets a text-only response without planning or previous tool context. Confirm this and failed-turn rendering in the installed app. Have Assistant create and reopen a fictional one-slide PowerPoint under normal approvals. |
| Doctor and packaging | Offline AI Doctor is part of the app renderer and opens from local error cards. It checks the selected GGUF header and tests a local reply with separate timings, failure codes and next steps. If an engine is missing, it offers an explicit download confirmation. It never replays a user message or switches the saved model. | Test on the actual Windows installer. The Doctor does not authenticate arbitrary imported models, repair Windows drivers or diagnose Ollama; downloaded-file checks and llama.cpp loading remain separate from full model integrity checks. |

The Desktop run on the merge commit can be used as a Windows control, but does not contain the follow-up patch. Keep any Windows comparison isolated from the existing install. Do not publish or merge the follow-up before review and explicit approval.

## Model matrix (2026-12-15)

`python scripts/model_matrix.py` lists every advertised model/mode and checks catalogue
integrity (URLs, download sizes, RAM, licence fields, free-claim consistency). The default
run is offline-safe, downloads nothing, and labels every row unverified with its reason.
`--live` asks for one real reply only where that needs no download and no payment (free-tier
cloud providers with a key already configured, already-downloaded GGUF/Ollama models up to
3 GB); paid providers need `--live-paid`. A 429 stops further calls to that provider and
leaves its rows unverified, never verified.

Run on 2026-12-15 in the PR #204 workstream copy (no provider keys, no cached GGUF model):

| Kind | Advertised | Verified | Failed | Unverified |
|---|---:|---:|---:|---:|
| Cloud models (11 providers, defaults + fallbacks) | 47 | 0 | 0 | 47 |
| User-chosen modes (custom, Ollama, built-in) | 3 | 0 | 0 | 3 |
| Built-in GGUF catalogue (19 downloadable + Kimi K2 listed-only) | 20 | 0 | 0 | 20 |
| Ollama catalogue | 23 | 0 | 0 | 23 |
| Free-router catalogue gaps (not wired / missing) | 5 | 0 | 0 | 5 |
| **Total** | **98** | **0** | **0** | **98** |

Integrity errors: 0. Warnings: 22, kept visible by the script — 17 GGUF rows whose
size/licence check is not dated, the Kimi K2 distill licence field naming no licence
("Community quant of a Qwen3 distill"), Cerebras labelled free-tier while it is a
time-limited trial, the Ollama catalogue carrying no licence field, and Z.ai missing from
`mewlith/data/free_providers.json` (so it cannot yet be added under Free AI keychain;
its key works via Settings/`ZAI_API_KEY`). The one real reply verified before this run —
Qwen 2.5 0.5B GGUF through Doctor, Chat and Assistant on Linux — is recorded in the
Local engine row above; it is not counted here because no cached model was present for
this run. Nothing in this table is an all-model or all-platform result.
