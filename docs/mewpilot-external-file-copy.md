# Mewlith Stage 11: verified external-file copy

Managed chat cards, historical-revision preview and Open with now use a
separate scoped attachment endpoint. It reuses the existing hash-verified
streaming snapshot and 512 MiB catalog/2-reader bounds, not a model path.
The exact revision number and SHA-256 are included in the response.
Filename is readable, revision-specific and digest-suffixed; the browser
handles save destination/conflicts, and the original managed bytes are
never overwritten. The app does not open an external application.

Known document/image/media filename types retain their suffix for manual
use; unknown or active/executable/script/macro formats get a final
.download suffix. This is a conservative naming rule, not malware scanning,
format verification or a guarantee of safety. The original bytes are
unchanged; the user can rename the copy only if they recognise/trust it.
The menu displays the expected name and explicitly says native chooser
unavailable. The primary viewer remains internal.

Future verified Tauri integration: native UI should request a typed,
explicit conversation/artifact/revision from the authenticated local host,
stream the same verified copy to a user-selected native Save dialog with
no implicit overwrite; only after separate human selection/confirmation
of the destination application may an OS chooser open that saved copy.
Do not allow a model-supplied path, executable, shell command, URL or
webview approval. Unknown/active suffix must never be auto-launched.
No Tauri compile or actual application selection claimed here.

## Actual browser acceptance

Pinned Chrome for Testing 151.0.7922.34 with guarded synthetic local server.
19 checks passed, including exact byte downloads from historical viewer,
selected historical card, latest card and unknown neutral-suffix copy.
No external browser requests, no external Python requests, no page errors;
86 unrelated local model-health probes blocked. Revision selector updates
both preview and save choice, and filename makes the selected revision clear.
