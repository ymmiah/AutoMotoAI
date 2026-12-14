# Mewlith: offline Chat, Assistant and Doctor

One draft PR against `main`. No merge or release until Yasin approves the final Windows test. Keep the main layout as-is.

1. **Establish a baseline.** Record app and engine version, install channel, GPU/RAM, selected model, backend and engine-log cause. With network disabled and no provider keys, time cold and warm “Hi” in fresh Chat and Assistant sessions. Compare Kimi-VL with a supported text model. Trace model selection, greeting/plan dispatch and load versus generation timeout. A model-load error alone does not establish the root cause.
2. **Fix shared handling and model choice.** Keep the actual failure visible, never treat no reply as success, and try a fitting already-downloaded model without changing the saved selection. Offer a supported text model for 8 GB GPU / 16 GB RAM based on actual free memory and model compatibility, not just a file name. Keep optional cloud keys under Advanced; no cloud fallback in Offline AI. Plain Chat never runs tools. A simple Assistant greeting should reply without generating a plan; file tasks still require the normal tool approvals.
3. **Add local Doctor.** Use stable codes and plain-language causes for unsupported/vision-only model, fit, missing/corrupt files, engine startup/crash, CUDA/DLL, port conflicts, load/generation timeouts, memory, disk and permissions. Validate GGUF header/architecture and size, use a checksum where available, then prove a tiny reply. Separate safe local fixes from changes requiring approval. Never bypass security controls or silently change permissions. Ask before downloads, replacing files or changing Windows settings. Retry a plain Chat message once only after successful repair; never replay an Assistant task that could change files automatically.
4. **Verify display and packaging.** No “Done” or stale plan after failure. Make Doctor discoverable in the installed app. Capture an error and its Fix button, Settings, Doctor, and a real offline reply. Use the installed Windows build to confirm Chat and Assistant “Hi”, plus create and reopen a synthetic PowerPoint in Assistant. Verify no network calls. Hosted tests and Linux screenshots are not substitutes for that Windows check.
5. **Review, not merge.** Post check results and the Windows evidence on this same draft. List advertised-but-unavailable features separately; do not add them to this change. No merge, release or installer update without explicit approval.

## Initial findings
- v5.7.0 EXE and MSI contain the file-creation tools but not the standalone Doctor.
- The packaged tool can create and reopen a sample PPTX on Linux without a model. The Assistant workflow on Yasin's Windows install remains unverified.
- The reported Kimi-VL error proves an engine load failure occurred; it does not prove an unsupported architecture or insufficient memory.

