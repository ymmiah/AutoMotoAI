Stand-ins for the optional `kokoro` and `faster_whisper` packages, used only by
`tests/test_director_narration_captions.py` (put on `PYTHONPATH` for the helper scripts).
They make deterministic synthetic audio / timed words so CI never downloads a model.

Also here: `piper_tts` (run as `python -m piper_tts`, writes a 22.05 kHz tone), `parler_tts` and the
`AutoTokenizer` bit of `transformers` (Indic Parler-TTS), and `KModel.__call__` on the fake `kokoro` (Canora
models use it). `../director_fake_torch` holds the bit of `torch` the Canora engine needs (voice pack load,
`no_grad`), used only by the in-process Canora test.
