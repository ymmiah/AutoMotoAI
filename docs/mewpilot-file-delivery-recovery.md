# MewPilot integrated file experience — experimental recovery candidate

Base: 50df2d98298e5dbbfb69b055a707f9d34d63da0f. The previous cloud workspace disappeared; the exact stage4 recovery patch (E19939A442C63A80F4C57F402DD393785421E9BBF703EFD3A33608728457CD26) was securely recovered from Library and verified before applying it. This candidate is local only; the experimental setting is off by default.

## File handling

- Conversation-scoped catalogue, immutable managed snapshots, revision selection, authenticated content download and event restoration; quota and bounded copy/read workers. No model-supplied file paths or public/hosted/LAN access.
- Real PDF page navigation and rasterisation; read-only structural Office extraction, workbook sheets and formulas displayed as literals. Explicit unsupported states and inert HTML. The reconstructed common viewer does not promise Office layout-equivalent rendering.
- Managed artifacts and workspace files can explicitly open a copy in Document Assistant, Spreadsheet Studio and Visual Studio. Source documents remain unchanged; binary document import is read-only extraction and flat visual import is an editable raster layer, not reconstructed original layers.
- Direct Studio exports now take an optional explicit local conversation scope. The UI passes the originating chat when available, or creates a local Studio exports conversation on the first successful export from a standalone Studio. Output bytes are captured only in concrete trusted export handlers. The user receives a visible output card, internal preview and a link to the chat. A failed catalogue copy is separately reported; the original export is not discarded. Display names are readable; unique disk names remain internal.

## Connected routes (tested with real synthetic outputs)

Document create/export, spreadsheet XLSX/CSV export, draft invoice export, Visual Studio image/graphic export and multi-page document export, commercial documents, financial reports, reviewed research publishing, and invoice processing record export. The test suite exercises these ten distinct endpoints, authenticates scope and verifies exact stored bytes and reopening. Some other sub-features (video, Developer Studio project artifacts, research bibliography and additional editable project manifests) have separate output mechanisms and require further integration. Do not claim all outputs are already unified.

## Test evidence

- Windows stage4 earlier: 72 passed, 2 symlink skips; genuine PDF page 201 verified; eight JavaScript modules syntax checks.
- Cloud recovered source: 291 passed, 1 skipped in focused regression set, 3 warnings; includes six Studio attachment tests covering ten export endpoints. Original test for missing local OCR incorrectly depended on host installation; exact untouched baseline failed with Tesseract installed. Fixed the test precondition explicitly to simulate a missing OCR binary without weakening its assertions. No production OCR behavior changed.
- Real Chromium fixture: scripts/artifact_ui_fixture/run.py with isolated synthetic user data and strict local-only Python guard + browser request allowlist. Official Chrome for Testing headless shell 151.0.7922.34, original archive SHA-256 3cfc2bd00d1bafcf8a68dc74c9c92bb7150ddc8d26ade948a776316e1cec4f14. Final expanded run (fixture-verification-6) passed all 15 checks: eight restored cards, PDF page 4, workbook worksheet 2, DOCX text group 2, PPTX slide 2, unknown format, inert HTML, revision 1, reload deduplication, all three Studio imports, and actual Document Assistant, Spreadsheet Studio, and Visual Studio exports returning directly into the originating chat. Zero nonfixture browser requests, zero external Python attempts, zero page errors; 86 local model health probes blocked by the fixture guard. Earlier failures were test visibility/selector issues; final run uses actual controls.
- No paid service, external model call, real customer data, push, PR, release, or production-app changes.

## Remaining gates

Native external application chooser, Office layout conversion and more format/producer integration; full Windows test of newest patch and actual native Tauri/macOS acceptance; MewPilot permission broker, computer controls, Git approval and pet. All three OS release acceptance remains unfinished.
