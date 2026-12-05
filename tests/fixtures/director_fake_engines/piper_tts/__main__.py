"""Same command line as piper's: -m model.onnx -c config.json -f out.wav [-s speaker] [--length-scale x]; text on stdin."""
import argparse
import json
import math
import os
import struct
import sys
import wave
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("-m", "--model", required=True); ap.add_argument("-c", "--config"); ap.add_argument("-f", "--output-file")
ap.add_argument("-s", "--speaker", type=int); ap.add_argument("--length-scale", type=float, default=1.0)
ap.add_argument("--sentence-silence", type=float, default=0.0)
a = ap.parse_args()
assert Path(a.model).is_file() and a.model.endswith(".onnx"), "model must be the local pinned .onnx"
assert os.environ.get("HF_HUB_OFFLINE") == "1"
text = sys.stdin.read().strip()
log = os.environ.get("FAKE_KOKORO_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"event": "piper", "model": Path(a.model).name, "speaker": a.speaker, "text": text,
                             "length_scale": a.length_scale}, ensure_ascii=False) + "\n")
rate = 22050
n = int(rate * max(0.3, 0.05 * len(text)) * a.length_scale)
with wave.open(a.output_file, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
    w.writeframes(struct.pack(f"<{n}h", *(int(8000 * math.sin(2 * math.pi * 200 * i / rate)) for i in range(n))))
