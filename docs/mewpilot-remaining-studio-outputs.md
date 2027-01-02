# Mewlith Stage 12: Developer and Director outputs

- The existing confirmed research-to-Developer Typst/Quarto review ZIP
  export now optionally attaches the exact bounded in-memory ZIP bytes to
  the originating chat; it retains the existing base64 download and
  source evidence, and never executes a compiler or generated project.
- Director's background render receives an explicit authenticated output
  scope, retained through the worker context. Only the fixed final MP4
  the actual renderer produced inside the managed workspace is eligible.
  External user-selected project directories are never copied automatically;
  their original render stays available. Cancellation before attachment
  and capture failure do not discard local outputs. The result panel links
  back to the output chat after actual completion.
- ZIP preview lists bounded metadata only, no extraction/decompression or
  execution. MP4 container identification enables bounded managed local
  browser playback, no autoplay. Codec failures are explicit. No generated
  music or external media used in the tests.
- Bibliography formatting and manuscript starter are previews, not exports;
  do not automatically persist these. Encrypted research recovery and
  private backup flows are intentionally separate; no additional chat
  copy or passphrase persistence. The explicit review ZIP is connected.
- Tests exercise real Developer confirmed export; Director final-file
  capture is tested with a separate silent video (FFmpeg where installed),
  not a claim that every Director full rendering/voice/AI path was run.
  All new capture remains experimental and local-only.

## Actual guarded browser result

22 checks passed including silent H.264 MP4 metadata and playback, bounded ZIP
listing, prior Studio export loops and exact-revision downloads. FFprobe
confirmed a video-only stream. Initial browser blob playback was blocked by
the existing CSP; fixed with a separate local authenticated bounded MP4
playback endpoint reusing the verified attachment snapshot. No CSP widening.
No browser requests outside the fixture, no external Python requests, no page
errors. Native Tauri playback and the complete Director render pipeline remain
unverified. The silent video is an actual FFmpeg-generated test fixture only.
