"""Stand-ins for diffusers.utils: load_image and export_to_video (a real video, via ffmpeg). The video moves
(testsrc2) unless FAKE_I2V_STILL=1, which makes a frozen one (for the motion check and its retries)."""
import os
import subprocess

from diffusers import Image


def load_image(path):
    data = open(path, "rb").read()
    w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return Image(w, h)


def export_to_video(frames, path, fps=24):
    w, h = frames[0].size
    src = f"color=c=gray:s={w // 4}x{h // 4}:r={fps}" if os.environ.get("FAKE_I2V_STILL") else f"testsrc2=s={w // 4}x{h // 4}:r={fps}"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src,
                    "-frames:v", str(len(frames)), "-vf", f"scale={w}:{h}", "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)
