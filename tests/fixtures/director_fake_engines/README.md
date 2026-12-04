Stand-ins for the optional `kokoro` and `faster_whisper` packages, used only by
`tests/test_director_narration_captions.py` (put on `PYTHONPATH` for the helper scripts).
They make deterministic synthetic audio / timed words so CI never downloads a model.
