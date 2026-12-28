# Changelog

## 5.7.4 (stable, part of Mewlith 5.7.4)
- Packaged as `mewlith-5.7.4.vsix`. Includes the 5.7.4 engine improvements: the model chosen in the chat box is sent and used, Settings can connect a FreeLLMApi gateway, free keyless providers answer with no sign-up when your own providers are unavailable, and Chat and Assistant share one composer.

## 5.7.3 (stable, part of Mewlith 5.7.3)
- Packaged as `mewlith-5.7.3.vsix`. Includes the 5.7.3 engine improvements: Assistant and Agent replies stream live with a Stop button, plain questions take a short fast path, slow models are no longer cut off and asked again, API Forge turns a website capture into a typed client and skill, and optional Enterprise licensing can be activated in Settings. No existing free feature is locked.

## 5.7.2 (stable, part of Mewlith 5.7.2)
- Packaged as `mewlith-5.7.2.vsix`. Includes the 5.7.2 engine improvements (faster online/offline AI streaming, resumable downloads, headless in-app engine updater, full-authority Mewlith Doctor, external link prompt, clean uninstall/upgrade) and Microsoft Store Policy 10.1.3 listing compliance.

## 5.7.1 (stable, part of Mewlith 5.7.1)
- Packaged as `mewlith-5.7.1.vsix`. New **Run Offline AI Doctor** command. The `semver` dependency is overridden to 7.8.6, clearing the moderate ReDoS advisory GHSA-rfgr-cjwv-66j6. The engine in this release fixes the desktop composer overlap, offline Chat and Assistant honesty, Doctor packaging in the installers, Z.ai free Flash defaults and download rate-limit retries.

## 5.7.0 (stable, part of Mewlith 5.7.0)
- Packaged as `mewlith-5.7.0.vsix`. The extension is built with `@vscode/vsce` 4.1.1 on Node 22, which clears the `css-what` npm audit advisories. The engine in this release adds the free AI router, easier AI provider setup, multi-language voice for Make a video, and file cards in chat.

## 5.6.2 (stable, part of Mewlith 5.6.2)
- Packaged as `mewlith-5.6.2.vsix`. The engine in this release adds Make a video (Director), the engine licence gate, the refreshed look and the one-click app update.

## 5.6.2 (pre-release, part of Mewlith 5.6.2-beta.2)
- Packaged as `mewlith-5.6.2-beta.2.vsix` (VS Code pre-release). The engine in this beta fixes Offline AI loading, adds the refreshed look and the one-click app update.

## 5.6.2 (pre-release, part of Mewlith 5.6.2-beta.1)
- Packaged as `mewlith-5.6.2-beta.1.vsix` (VS Code pre-release). The engine in this beta adds the 3D launch intro, the What's new tour, the in-chat assistant orb, and the brand kit sounds.

## 5.6.0 (pre-release, part of AutoMoto AI 5.6.0-beta.3)
- Packaged as `automoto-ai-5.6.0-beta.3.vsix`. An empty chat shows idea buttons (Explain this project, Fix a bug,
  Write tests, Summarise a file, Make a Word report, Research a topic) instead of asking you to know tool names.
- Steps and approval prompts use plain words (*Reading your slides*, *AutoMoto wants to: Writing your Word
  document*), with a line saying what the assistant is working with. The engine now picks the tools per task.

## 5.6.0 (pre-release, part of AutoMoto AI 5.6.0-beta.2)
- Repackaged as `automoto-ai-5.6.0-beta.2.vsix` with the beta 2 engine fixes (model fallback, clearer AI errors,
  sturdier tool calls). The panel itself is unchanged.

## 5.6.0 (pre-release, part of AutoMoto AI 5.6.0-beta.1)
- Packaged as a VS Code **pre-release** (`automoto-ai-5.6.0-beta.1.vsix`). Version in step with the AutoMoto AI
  5.6.0 beta (one account everywhere, the Windows app). The panel itself is unchanged.

## 5.5.0
- Marketplace / Open VSX ready: gallery banner, pricing, issue links; version in step with AutoMoto AI 5.5.0.
- Works with the AutoMoto AI local server (single-user). Hosted multi-user servers are for the web GUI only.

## 5.4.0
- Version in step with AutoMoto AI 5.4.0 (data files, archives, WordPress tools).

## 5.2.0
- First release: chat view, ask about selection, fix diagnostic (quick fix), explain file, run agent task on workspace, approvals as modal dialogs.
